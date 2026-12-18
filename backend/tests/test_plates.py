"""Door plates: key/fetch helpers and the /plate endpoints.

No real network anywhere — requests.get and fetch_plate are monkeypatched.
plate_dir is pointed at a tmp dir so tests never touch backend/instance.
"""
import pytest

from curio import plates


FAKE_JPEG = b"\xff\xd8\xff" + b"x" * 4096


@pytest.fixture()
def plate_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(plates, "plate_dir", lambda: tmp_path)
    return tmp_path


class TestPlateKey:
    def test_stable_across_case_and_whitespace(self):
        assert plates.plate_key("The  Maillard\nReaction ") == plates.plate_key("the maillard reaction")

    def test_is_forty_hex(self):
        key = plates.plate_key("Antikythera mechanism")
        assert plates.valid_key(key)

    def test_different_titles_differ(self):
        assert plates.plate_key("tides") != plates.plate_key("dreams")

    def test_valid_key_rejects_junk(self):
        assert not plates.valid_key("../etc/passwd")
        assert not plates.valid_key("A" * 40)
        assert not plates.valid_key(None)


class TestPlateUrl:
    def test_encodes_title_and_style(self):
        url = plates.plate_url("Why do cats knead?")
        assert url.startswith("https://image.pollinations.ai/prompt/")
        assert "Why%20do%20cats%20knead%3F" in url
        assert "antique%20scientific%20engraving" in url
        assert "nologo=true" in url and "seed=" in url

    def test_seed_is_stable(self):
        assert plates.plate_url("tides") == plates.plate_url("tides")


class TestFetchPlate:
    @pytest.fixture(autouse=True)
    def _no_spacing(self, monkeypatch):
        monkeypatch.setattr(plates, "MIN_SPACING", 0.0)

    def _resp(self, status=200, ctype="image/jpeg", content=FAKE_JPEG):
        class R:
            status_code = status
            headers = {"Content-Type": ctype}
            text = content.decode("utf-8", "replace")
        R.content = content
        return R()

    def test_happy_path(self, monkeypatch):
        monkeypatch.setattr(plates.requests, "get", lambda url, timeout: self._resp())
        assert plates.fetch_plate("tides") == FAKE_JPEG

    def test_non_image_content_type_rejected(self, monkeypatch):
        monkeypatch.setattr(
            plates.requests, "get",
            lambda url, timeout: self._resp(ctype="text/html", content=b"<html>" + b"x" * 4096),
        )
        assert plates.fetch_plate("tides") is None

    def test_content_rejection_is_a_strike(self, monkeypatch):
        monkeypatch.setattr(
            plates.requests, "get",
            lambda url, timeout: self._resp(status=400, ctype="application/json", content=b"{}" * 200),
        )
        assert plates.fetch_plate("tides") is None

    def test_load_shedding_is_transient_not_a_failure(self, monkeypatch):
        """402/429/5xx mean the service is busy, not that the title is bad."""
        for status in (402, 429, 502):
            monkeypatch.setattr(
                plates.requests, "get",
                lambda url, timeout, s=status: self._resp(status=s, ctype="application/json", content=b"{}" * 200),
            )
            assert plates.fetch_plate("tides") is plates.TRANSIENT

    def test_tiny_body_rejected(self, monkeypatch):
        monkeypatch.setattr(plates.requests, "get", lambda url, timeout: self._resp(content=b"nope"))
        assert plates.fetch_plate("tides") is None

    def test_network_exception_is_transient(self, monkeypatch):
        def boom(url, timeout):
            raise plates.requests.ConnectionError("no route")
        monkeypatch.setattr(plates.requests, "get", boom)
        assert plates.fetch_plate("tides") is plates.TRANSIENT


class TestPlateEndpoints:
    def test_login_required(self, client):
        assert client.post("/api/plate", json={"title": "tides"}).status_code == 401
        assert client.get("/api/plate/" + "0" * 40).status_code == 401

    def test_post_fetches_writes_and_get_serves(self, signed_in, plate_tmp, monkeypatch):
        calls = []

        def fake_fetch(title):
            calls.append(title)
            return FAKE_JPEG

        monkeypatch.setattr(plates, "fetch_plate", fake_fetch)
        r = signed_in.post("/api/plate", json={"title": "The Maillard Reaction"})
        assert r.status_code == 200
        body = r.get_json()
        assert body["status"] == "ok"
        key = body["key"]
        assert plates.valid_key(key)
        assert (plate_tmp / f"{key}.jpg").read_bytes() == FAKE_JPEG

        got = signed_in.get(f"/api/plate/{key}")
        assert got.status_code == 200
        assert got.mimetype == "image/jpeg"
        assert got.data == FAKE_JPEG
        assert "immutable" in got.headers.get("Cache-Control", "") or "max-age" in got.headers.get("Cache-Control", "")

        # A second POST is a disk hit, not a refetch.
        again = signed_in.post("/api/plate", json={"title": "the maillard  reaction"})
        assert again.get_json()["status"] == "ok"
        assert calls == ["The Maillard Reaction"]

    def test_three_strikes_then_failed_without_refetch(self, signed_in, plate_tmp, monkeypatch):
        calls = []

        def fake_fetch(title):
            calls.append(title)
            return None

        monkeypatch.setattr(plates, "fetch_plate", fake_fetch)
        statuses = [
            signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"]
            for _ in range(4)
        ]
        assert statuses == ["retry", "retry", "failed", "failed"]
        assert len(calls) == 3  # the fourth POST never fetched

    def test_busy_press_is_retry_without_a_strike(self, signed_in, plate_tmp, monkeypatch):
        """BUSY (another fetch holds the line) must never burn an attempt —
        however many times it happens, the title still gets its real tries."""
        monkeypatch.setattr(plates, "fetch_plate", lambda title: plates.BUSY)
        for _ in range(5):
            r = signed_in.post("/api/plate", json={"title": "tides"})
            assert r.get_json()["status"] == "retry"
        monkeypatch.setattr(plates, "fetch_plate", lambda title: FAKE_JPEG)
        assert signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"] == "ok"

    def test_load_shedding_never_strikes(self, signed_in, plate_tmp, monkeypatch):
        """Days of 402s cost a title nothing: its three real tries remain."""
        monkeypatch.setattr(plates, "fetch_plate", lambda title: plates.TRANSIENT)
        for _ in range(4):
            assert signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"] == "retry"
        # Now three real failures: the full strike budget is still there.
        monkeypatch.setattr(plates, "fetch_plate", lambda title: None)
        statuses = [
            signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"]
            for _ in range(3)
        ]
        assert statuses == ["retry", "retry", "failed"]

    def test_struck_out_title_gets_a_fresh_look_after_six_hours(
        self, app, signed_in, plate_tmp, monkeypatch
    ):
        from curio.db import execute

        monkeypatch.setattr(plates, "fetch_plate", lambda title: None)
        for _ in range(3):
            signed_in.post("/api/plate", json={"title": "tides"})
        assert signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"] == "failed"
        # Six hours pass; the service has a better day; the door heals.
        with app.app_context():
            execute("UPDATE plates SET last_try = datetime('now', '-7 hours')")
        monkeypatch.setattr(plates, "fetch_plate", lambda title: FAKE_JPEG)
        assert signed_in.post("/api/plate", json={"title": "tides"}).get_json()["status"] == "ok"

    def test_daily_cap_defers(self, app, signed_in, plate_tmp, monkeypatch):
        monkeypatch.setattr(plates, "fetch_plate", lambda title: FAKE_JPEG)
        app.config["PLATES_DAILY_CAP"] = 1
        assert signed_in.post("/api/plate", json={"title": "one"}).get_json()["status"] == "ok"
        assert signed_in.post("/api/plate", json={"title": "two"}).get_json()["status"] == "later"
        # But an already-cached plate still answers ok under the cap.
        assert signed_in.post("/api/plate", json={"title": "one"}).get_json()["status"] == "ok"

    def test_flag_off_is_404(self, app, signed_in, plate_tmp, monkeypatch):
        monkeypatch.setattr(plates, "fetch_plate", lambda title: FAKE_JPEG)
        app.config["PLATES_ENABLED"] = False
        assert signed_in.post("/api/plate", json={"title": "tides"}).status_code == 404
        assert signed_in.get("/api/plate/" + "0" * 40).status_code == 404

    def test_admin_toggle_turns_plates_off_everywhere(self, client, plate_tmp, monkeypatch):
        """The admin switch: off 404s the endpoints and tells every client
        via /auth/me; on restores everything; non-admins can't flip it."""
        monkeypatch.setattr(plates, "fetch_plate", lambda title: FAKE_JPEG)
        # ADMIN_EMAIL in TestConfig promotes this signup to admin.
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})

        assert client.get("/api/auth/me").get_json()["plates"] is True
        r = client.put("/api/admin/config", json={"plates": False})
        assert r.status_code == 200 and r.get_json()["plates"] is False

        assert client.get("/api/auth/me").get_json()["plates"] is False
        assert client.post("/api/plate", json={"title": "tides"}).status_code == 404
        assert client.get("/api/plate/" + "0" * 40).status_code == 404
        # Everything else still breathes: the other API surface is untouched.
        assert client.get("/api/quiz/today").status_code == 200

        client.put("/api/admin/config", json={"plates": True})
        assert client.get("/api/auth/me").get_json()["plates"] is True
        assert client.post("/api/plate", json={"title": "tides"}).get_json()["status"] == "ok"

    def test_plates_toggle_needs_admin(self, signed_in):
        r = signed_in.put("/api/admin/config", json={"plates": False})
        assert r.status_code in (401, 403)

    def test_env_kill_switch_beats_the_admin_toggle(self, app, client, plate_tmp):
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})
        client.put("/api/admin/config", json={"plates": True})
        app.config["PLATES_ENABLED"] = False
        assert client.get("/api/auth/me").get_json()["plates"] is False
        assert client.post("/api/plate", json={"title": "tides"}).status_code == 404

    def test_bad_requests(self, signed_in, plate_tmp):
        assert signed_in.post("/api/plate", json={}).status_code == 400
        assert signed_in.get("/api/plate/not-a-key").status_code == 404
        assert signed_in.get("/api/plate/" + "f" * 40).status_code == 404
