"""The daily email: scheduling rules and the anti-dark-pattern guarantees."""
import json
from datetime import datetime, timezone

import pytest

from curio import email_, llm, seedpool
from curio.db import execute, query


def _prefs(frequency="daily", send_hour=8, last_sent_on=None, tz="UTC"):
    # tz defaults to UTC explicitly: these fixtures exercise the hour and
    # frequency gates, where the instants below must read as written. '' would
    # pull in DEFAULT_TZ (Eastern), which has its own tests.
    return {
        "frequency": frequency,
        "send_hour": send_hour,
        "last_sent_on": last_sent_on,
        "timezone": tz,
    }


def _due(prefs, utc_now, app):
    """Compose exactly what production composes: localize once, then gate.

    Tests go through this shim rather than calling _is_due directly so the
    localization step — where the bug lived — is always part of what's tested.
    """
    with app.app_context():
        return email_._is_due(prefs, email_._local_now(prefs, utc_now))


# 2026-07-27 is a Monday, 2026-08-01 a Saturday.
MON = datetime(2026, 7, 27, 9, tzinfo=timezone.utc)
SAT = datetime(2026, 8, 1, 9, tzinfo=timezone.utc)


class TestIsDue:
    def test_daily_after_send_hour(self, app):
        assert _due(_prefs(send_hour=8), MON, app) is True

    def test_not_before_send_hour(self, app):
        assert _due(_prefs(send_hour=10), MON, app) is False

    def test_never_twice_in_one_day(self, app):
        assert _due(_prefs(last_sent_on="2026-07-27"), MON, app) is False

    def test_weekdays_skips_saturday(self, app):
        assert _due(_prefs(frequency="weekdays"), SAT, app) is False
        assert _due(_prefs(frequency="weekdays"), MON, app) is True

    def test_weekly_is_monday_only(self, app):
        assert _due(_prefs(frequency="weekly"), MON, app) is True
        assert _due(_prefs(frequency="weekly"), SAT, app) is False


class TestTimezones:
    """The 11pm-arrives-at-7pm bug: send_hour must be the user's hour."""

    def test_evening_hour_is_not_due_at_utc_hour(self, app):
        # 23:00 UTC on Monday = 19:00 in New York. A New Yorker who asked for
        # 11pm is NOT due yet — this exact comparison used to pass.
        utc_11pm = datetime(2026, 7, 27, 23, tzinfo=timezone.utc)
        assert _due(_prefs(send_hour=23, tz="America/New_York"), utc_11pm, app) is False

    def test_evening_hour_is_due_after_utc_midnight(self, app):
        # 03:00 UTC Tuesday = 23:00 Monday in New York → due.
        utc_3am_tue = datetime(2026, 7, 28, 3, tzinfo=timezone.utc)
        assert _due(_prefs(send_hour=23, tz="America/New_York"), utc_3am_tue, app) is True

    def test_local_date_guards_the_send_not_the_utc_date(self, app):
        # Same instant as above, but already sent on the LOCAL Monday: the UTC
        # date is Tuesday, and a UTC-dated guard would wrongly resend.
        utc_3am_tue = datetime(2026, 7, 28, 3, tzinfo=timezone.utc)
        prefs = _prefs(send_hour=23, tz="America/New_York", last_sent_on="2026-07-27")
        assert _due(prefs, utc_3am_tue, app) is False

    def test_weekly_uses_local_monday(self, app):
        # 12:30 UTC Sunday = Monday 00:30 in Auckland → weekly is due there,
        # and not for a UTC user at the same instant.
        utc_sun = datetime(2026, 7, 26, 12, 30, tzinfo=timezone.utc)
        assert _due(_prefs(frequency="weekly", send_hour=0, tz="Pacific/Auckland"), utc_sun, app) is True
        assert _due(_prefs(frequency="weekly", send_hour=0, tz="UTC"), utc_sun, app) is False

    def test_invalid_timezone_falls_back_to_default(self, app):
        app.config["DEFAULT_TZ"] = "America/New_York"
        utc_11pm = datetime(2026, 7, 27, 23, tzinfo=timezone.utc)
        # Garbage zone → behaves as the configured default (Eastern), not UTC.
        assert _due(_prefs(send_hour=23, tz="Mars/Olympus"), utc_11pm, app) is False

    def test_bad_default_tz_degrades_to_utc_not_a_crash(self, app):
        app.config["DEFAULT_TZ"] = "Not/AZone"
        utc_11pm = datetime(2026, 7, 27, 23, tzinfo=timezone.utc)
        assert _due(_prefs(send_hour=23, tz=""), utc_11pm, app) is True

    def test_valid_tz_helper(self):
        assert email_._valid_tz("America/New_York") == "America/New_York"
        assert email_._valid_tz("Mars/Olympus") == ""
        assert email_._valid_tz(None) == ""
        assert email_._valid_tz("x" * 65) == ""

    def test_put_prefs_stores_browser_timezone(self, client):
        client.post("/api/auth/signup", json={"email": "z@example.com", "password": "longenoughpw"})
        r = client.put("/api/email-prefs", json={"timezone": "America/New_York"})
        assert r.get_json()["timezone"] == "America/New_York"
        # Garbage clamps to '', the same shape as the other fields.
        r = client.put("/api/email-prefs", json={"timezone": "Definitely/Fake"})
        assert r.get_json()["timezone"] == ""


class TestSending:
    @pytest.fixture()
    def stub_doors(self, monkeypatch):
        monkeypatch.setattr(
            llm,
            "_post",
            lambda *a, **k: json.dumps(
                {"seeds": [{"label": f"door {i}", "type": "topic"} for i in range(3)]}
            ),
        )

    def _enable(self, client):
        client.post("/api/auth/signup", json={"email": "w@example.com", "password": "longenoughpw"})
        client.put("/api/email-prefs", json={"enabled": True, "topics": ["astronomy"]})

    def test_email_doors_never_restate_a_topic(self, client, app, monkeypatch):
        """The restatement guard covers the email path too."""
        seeds = [
            {"label": "astronomy", "type": "topic"},
            {"label": "The telescope that was buried in ice", "type": "fact"},
            {"label": "A comet only photographed once", "type": "fact"},
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: json.dumps({"seeds": seeds}))
        self._enable(client)
        client.put("/api/email-prefs", json={"enabled": True, "topics": ["astronomy"]})
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            assert email_.send_due_emails(force_user_id=user_id)["sent"] == 1
            labels = {t["label"] for t in query("SELECT label FROM door_tokens", ())}
            assert "astronomy" not in labels
            # The two surviving interest doors lead; the pool fills to six.
            assert {"The telescope that was buried in ice", "A comet only photographed once"} <= labels
            assert len(labels) == 6

    def test_pool_sampling_prefers_distinct_domains(self):
        import random

        doors = seedpool.sample_doors(4, rng=random.Random(0))
        assert len(doors) == 4
        assert all(d["label"] and d["type"] in {"fact", "question", "topic"} for d in doors)
        # Reproducible under a seeded rng, like the prompt helpers.
        assert doors == seedpool.sample_doors(4, rng=random.Random(0))

    def test_signup_prefs_default_on_at_8pm_eastern(self, client):
        """Emails are opt-out now: a fresh account is already scheduled."""
        client.post("/api/auth/signup", json={"email": "w@example.com", "password": "longenoughpw"})
        prefs = client.get("/api/email-prefs").get_json()
        assert prefs["enabled"] is True
        assert prefs["sendHour"] == 20
        assert prefs["timezone"] == "America/New_York"

    def test_rowless_user_is_healed_and_mailed_by_the_cron(self, app):
        """A user with no prefs row at all — an account from before signup
        seeded one — gets the default row and that evening's email, instead
        of being invisible to the cron forever."""
        with app.app_context():
            user_id = execute(
                "INSERT INTO users (email, password_hash, role) VALUES (?, ?, 'user')",
                ("old-timer@example.com", "x"),
            )
            assert query("SELECT * FROM email_prefs WHERE user_id = ?", (user_id,), one=True) is None
            result = email_.send_due_emails(force_user_id=user_id)
            assert result["sent"] == 1
            row = query("SELECT * FROM email_prefs WHERE user_id = ?", (user_id,), one=True)
            assert row["enabled"] == 1
            assert row["send_hour"] == 20
            assert row["timezone"] == "America/New_York"

    def test_unsubscribed_user_is_not_resurrected_by_the_heal(self, client, app):
        """The heal only fills missing rows: an explicit unsubscribe (the row
        stays, enabled = 0) is final until the user flips it back."""
        client.post("/api/auth/signup", json={"email": "w@example.com", "password": "longenoughpw"})
        with app.app_context():
            row = query("SELECT user_id, unsub_token FROM email_prefs", (), one=True)
        client.get(f"/unsub/{row['unsub_token']}")
        with app.app_context():
            result = email_.send_due_emails(force_user_id=row["user_id"])
            assert result["sent"] == 0
            after = query("SELECT enabled FROM email_prefs WHERE user_id = ?", (row["user_id"],), one=True)
            assert after["enabled"] == 0

    def test_default_tz_fallback_is_eastern(self, app):
        """'8pm EST unless changed' — a row whose browser never reported a
        zone must schedule on the Eastern clock, not UTC's."""
        assert app.config["DEFAULT_TZ"] == "America/New_York"
        with app.app_context():
            tz = email_._user_tz({"timezone": ""})
        assert str(tz) == "America/New_York"

    def test_unconfigured_user_gets_curated_doors(self, client, app, monkeypatch):
        """No saved topics → doors come from the pool, and no LLM is called."""

        def boom(*_a, **_k):
            raise AssertionError("topic-less emails must not call the LLM")

        monkeypatch.setattr(llm, "_post", boom)
        client.post("/api/auth/signup", json={"email": "w@example.com", "password": "longenoughpw"})
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            result = email_.send_due_emails(force_user_id=user_id)
            assert result["sent"] == 1
            tokens = query("SELECT * FROM door_tokens", ())
            assert len(tokens) == 6
            pool_labels = {s["label"] for s in seedpool.load_pool()}
            assert all(t["label"] in pool_labels for t in tokens)

    def test_settings_note_only_when_topicless(self, app):
        with app.app_context():
            doors = [{"label": "A door", "kind": "topic", "token": "tok123"}]
            with_note = email_._render("w@example.com", doors, "u", settings_note=True)
            without = email_._render("w@example.com", doors, "u")
        for body in with_note:
            assert "save what you're curious about in settings" in body
            # The note walks the reader to the settings page itself.
            assert "/?view=settings" in body
        for body in without:
            assert "save what you're curious about" not in body
        # The note keeps the anti-dark-pattern promises too.
        lowered = with_note[1].lower()
        for banned in ("miss you", "streak", "don't miss", "last chance", "hurry", "expire"):
            assert banned not in lowered

    def test_forced_send_produces_doors_and_tokens(self, client, app, stub_doors):
        self._enable(client)
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            result = email_.send_due_emails(force_user_id=user_id)
            assert result["sent"] == 1
            tokens = query("SELECT * FROM door_tokens", ())
            # Six doors: the first two from interests, the rest from the pool.
            assert len(tokens) == 6
            assert tokens[0]["label"].startswith("door")
            assert sum(1 for t in tokens if t["label"].startswith("door")) == 2

    def test_deep_link_token_resolves_then_opens(self, client, app, stub_doors):
        self._enable(client)
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            email_.send_due_emails(force_user_id=user_id)
            # ORDER BY rowid: selecting only the indexed token column lets
            # SQLite walk the primary-key index, which is ordered by the
            # random token strings — "the first door of the email" needs
            # insert order asked for explicitly.
            token = query(
                "SELECT token FROM door_tokens ORDER BY rowid LIMIT 1", (), one=True
            )["token"]

        body = client.get(f"/api/door/{token}").get_json()
        assert body["label"].startswith("door")
        assert body["type"] == "topic"
        assert client.get(f"/d/{token}").status_code == 302

    def test_unknown_door_token_404s(self, client):
        assert client.get("/api/door/nope").status_code == 404

    def test_email_body_has_no_tracking_and_an_unsubscribe(self, app):
        """Anti-dark-pattern guardrails, asserted rather than merely intended."""
        with app.app_context():
            doors = [{"label": "A door", "kind": "topic", "token": "tok123"}]
            text, html_body = email_._render("w@example.com", doors, "unsub-token")

        for body in (text, html_body):
            assert "unsub/unsub-token" in body
        # No tracking pixel, no click-through redirector.
        assert "<img" not in html_body
        # No re-engagement / urgency language.
        lowered = html_body.lower()
        for banned in ("miss you", "streak", "don't miss", "last chance", "hurry", "expire"):
            assert banned not in lowered

    def test_send_marks_last_sent_so_it_cannot_repeat(self, client, app, stub_doors):
        self._enable(client)
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            email_.send_due_emails(force_user_id=user_id)
            # The guard date is the user's own: this row has no browser zone,
            # so it resolves to the Eastern default, not UTC.
            from zoneinfo import ZoneInfo

            today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
            row = query("SELECT last_sent_on FROM email_prefs WHERE user_id = ?", (user_id,), one=True)
            assert row["last_sent_on"] == today
            # A normal (non-forced) run now skips them.
            assert email_.send_due_emails()["sent"] == 0

    def test_send_writes_the_local_date_not_utc(self, client, app, stub_doors, monkeypatch):
        """23:00 Monday in New York is 03:00 Tuesday UTC. The guard must say
        Monday, or the same evening becomes eligible again an hour later."""
        self._enable(client)
        client.put(
            "/api/email-prefs",
            json={"enabled": True, "topics": ["astronomy"], "sendHour": 23,
                  "timezone": "America/New_York"},
        )

        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 7, 28, 3, tzinfo=timezone.utc)

        monkeypatch.setattr(email_, "datetime", FrozenDatetime)
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            # Not forced: the schedule itself must fire at this instant…
            assert email_.send_due_emails()["sent"] == 1
            row = query("SELECT last_sent_on FROM email_prefs WHERE user_id = ?", (user_id,), one=True)
            # …and record the LOCAL Monday, not the UTC Tuesday.
            assert row["last_sent_on"] == "2026-07-27"
            # Still the same New York evening → nothing more goes out.
            assert email_.send_due_emails() == {"sent": 0, "skipped": 1, "failed": 0}

    def test_generation_failure_falls_back_to_the_pool(self, client, app, monkeypatch):
        """A quiet LLM must not silence the email: the pool fills all six."""
        self._enable(client)
        monkeypatch.setattr(llm, "_post", lambda *a, **k: "not json")
        with app.app_context():
            user_id = query("SELECT id FROM users LIMIT 1", (), one=True)["id"]
            assert email_.send_due_emails(force_user_id=user_id)["sent"] == 1
            tokens = query("SELECT * FROM door_tokens", ())
            assert len(tokens) == 6
            pool_labels = {s["label"] for s in seedpool.load_pool()}
            assert all(t["label"] in pool_labels for t in tokens)


class TestTips:
    def test_tips_are_wellformed_and_calm(self):
        assert len(email_.TIPS) >= 6
        for t in email_.TIPS:
            assert t["view"] in {"home", "saved", "map", "atlas", "recap", "settings"}
            assert t["tip"] and t["label"]
            lowered = t["tip"].lower()
            for banned in ("miss you", "streak", "don't miss", "last chance", "hurry", "expire"):
                assert banned not in lowered

    def test_tip_rotates_with_the_calendar(self):
        a = email_._tip_of_the_day(datetime(2026, 7, 27))
        b = email_._tip_of_the_day(datetime(2026, 7, 28))
        assert a in email_.TIPS and b in email_.TIPS
        assert a is not b
        # Deterministic: the same date always picks the same tip.
        assert email_._tip_of_the_day(datetime(2026, 7, 27)) is a

    def test_tip_renders_in_both_bodies_with_a_view_link(self, app):
        with app.app_context():
            doors = [{"label": "A door", "kind": "topic", "token": "tok123"}]
            tip = {"tip": "The Atlas draws a map.", "label": "Open your atlas", "view": "atlas"}
            text, html_body = email_._render("w@example.com", doors, "u", tip=tip)
        for body in (text, html_body):
            assert "Tip of the day" in body
            assert "The Atlas draws a map." in body
            assert "/?view=atlas" in body
        assert "Open your atlas" in html_body
        assert "<img" not in html_body
