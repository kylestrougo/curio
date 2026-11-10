"""The atlas: realm vocabulary, tagging at birth, the map endpoint, backfill.

The map's whole trustworthiness rests on two invariants pinned here: the
realm vocabulary partitions the seed domains exactly (a domain added to
prompts.py must be filed in realms.py), and no unvalidated realm string ever
reaches the database from a model or a client.
"""
import json as _json

import pytest

from curio import llm, prompts
from curio.realms import REALMS, REALM_DOMAINS, REALM_GLOSS, valid_realm


class TestVocabulary:
    def test_eight_realms(self):
        assert len(REALMS) == 8

    def test_realm_domains_partition_the_seed_domains(self):
        filed = [d for domains in REALM_DOMAINS.values() for d in domains]
        assert sorted(filed) == sorted(prompts._DOMAINS)
        assert len(filed) == len(set(filed))  # no domain in two realms

    def test_every_realm_has_domains(self):
        assert set(REALM_DOMAINS) == set(REALMS)
        assert all(REALM_DOMAINS[r] for r in REALMS)

    @pytest.mark.parametrize("raw,expect", [
        ("history", "history"),
        (" Cosmos ", "cosmos"),
        ("astronomy", None),
        ("", None),
        (None, None),
        (42, None),
        (["history"], None),
    ])
    def test_valid_realm(self, raw, expect):
        assert valid_realm(raw) == expect

    def test_page_shape_offers_the_realm_choices(self):
        system, _ = prompts.page("Why do we dream?", "question", [], False, [])
        assert '"realm"' in system
        for realm in REALMS:
            assert f'"{realm}"' in system

    def test_every_realm_has_a_gloss(self):
        assert set(REALM_GLOSS) == set(REALMS)
        assert all(REALM_GLOSS[r] for r in REALMS)

    def test_both_taggers_see_the_realm_scopes(self):
        # Bare ids are too vague to file fiction, pop culture, or health;
        # every tagging prompt must carry each realm's scope gloss.
        page_system, _ = prompts.page("Why do we dream?", "question", [], False, [])
        tag_system, _ = prompts.tag_realms([(1, "The Antikythera mechanism")])
        for system in (page_system, tag_system):
            for rid, gloss in REALM_GLOSS.items():
                assert f"{rid} = {gloss}" in system


class TestRealmScopedSeeds:
    def test_domains_narrow_the_draw(self):
        import random
        system, _ = prompts.seeds(4, [], rng=random.Random(1), domains=REALM_DOMAINS["life"])
        for named in REALM_DOMAINS["machines"]:
            assert named not in system
        assert any(d in system for d in REALM_DOMAINS["life"])

    def test_small_realm_cycles_to_fill_the_hand(self):
        import random
        system, _ = prompts.seeds(6, [], rng=random.Random(1), domains=REALM_DOMAINS["arts"])
        # arts has 3 domains; a 6-door hand names each at least once.
        for d in REALM_DOMAINS["arts"]:
            assert d in system

    def test_endpoint_accepts_a_realm(self, client, monkeypatch):
        captured = {}

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            captured["system"] = system
            return _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]})

        monkeypatch.setattr(llm, "_post", fake_post)
        r = client.post("/api/seeds", json={"count": 4, "realm": "life"})
        assert r.status_code == 200
        assert any(d in captured["system"] for d in REALM_DOMAINS["life"])
        for named in REALM_DOMAINS["history"]:
            assert named not in captured["system"]

    def test_bogus_realm_falls_back_to_the_whole_map(self, client, monkeypatch):
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]}),
        )
        assert client.post("/api/seeds", json={"count": 4, "realm": "narnia"}).status_code == 200


class TestTaggedAtBirth:
    def _page_post(self, client, monkeypatch, realm):
        payload = {
            "title": "The clock that runs on ice",
            "blurb": "A blurb.",
            "buttons": [{"label": "door", "type": "fact"}],
            "realm": realm,
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        return client.post("/api/page", json={"label": "ice clocks", "kind": "topic"})

    def test_page_returns_a_valid_realm(self, client, monkeypatch):
        r = self._page_post(client, monkeypatch, "machines")
        assert r.get_json()["realm"] == "machines"

    def test_off_list_realm_becomes_none(self, client, monkeypatch):
        r = self._page_post(client, monkeypatch, "clockpunk")
        assert r.get_json()["realm"] is None

    def test_cache_keeps_the_tag(self, client, monkeypatch):
        self._page_post(client, monkeypatch, "machines")
        # Second request hits the cache; the stub would now say nothing.
        monkeypatch.setattr(llm, "_post", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
        r = client.post("/api/page", json={"label": "ice clocks", "kind": "topic"})
        assert r.get_json()["realm"] == "machines"


def _add_page(client, wid, title, realm=None, node=None, parent=None):
    body = {"title": title, "kind": "topic", "clientNodeId": node, "parentClientNodeId": parent}
    if realm is not None:
        body["realm"] = realm
    r = client.post(f"/api/wanders/{wid}/pages", json=body)
    assert r.status_code == 201
    return r.get_json()["id"]


class TestAtlasEndpoint:
    def test_requires_login(self, client):
        assert client.get("/api/atlas").status_code == 401

    def test_groups_dedupes_and_counts_fog(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "The Radium Girls", realm="history", node=1)
        _add_page(signed_in, wid, "the radium girls", realm="history", node=2)  # same dot
        _add_page(signed_in, wid, "Cordyceps", realm="life", node=3)
        _add_page(signed_in, wid, "Mystery page", node=4)  # untagged

        atlas = signed_in.get("/api/atlas").get_json()
        by = {r["realm"]: r for r in atlas["realms"]}
        assert set(by) == set(REALMS)  # fog realms still present
        assert by["history"]["count"] == 1
        assert by["history"]["pages"][0]["visits"] == 2
        assert by["life"]["count"] == 1
        assert by["life"]["pages"][0]["title"] == "Cordyceps"
        assert by["arts"]["count"] == 0 and by["arts"]["pages"] == []
        assert atlas["untagged"] == 1

    def test_client_cannot_store_a_bogus_realm(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Sneaky", realm="atlantis", node=1)
        atlas = signed_in.get("/api/atlas").get_json()
        assert atlas["untagged"] == 1
        assert all(r["count"] == 0 for r in atlas["realms"])

    def test_parent_links_resolve_within_a_realm(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        a = _add_page(signed_in, wid, "The Radium Girls", realm="history", node=1)
        b = _add_page(signed_in, wid, "Luminous paint", realm="history", node=2, parent=1)

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        dots = {p["title"]: p for p in by["history"]["pages"]}
        assert dots["Luminous paint"]["parentId"] == a
        assert dots["The Radium Girls"]["parentId"] is None
        assert b  # ids are real rows, not client node ids

    def test_dedupe_remaps_parent_to_the_canonical_dot(self, signed_in):
        # The child was opened from the OLDER copy of a twice-read title; its
        # trail must point at the one dot that title keeps (the newest copy).
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Twin door", realm="history", node=1)
        newer = _add_page(signed_in, wid, "twin door", realm="history", node=2)
        _add_page(signed_in, wid, "Opened from the old copy", realm="history", node=3, parent=1)

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        dots = {p["title"]: p for p in by["history"]["pages"]}
        assert dots["twin door"]["id"] == newer and dots["twin door"]["visits"] == 2
        assert dots["Opened from the old copy"]["parentId"] == newer

    def test_untagged_parent_resolves_to_null(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Still uncharted", node=1)  # no realm yet
        _add_page(signed_in, wid, "Filed child", realm="life", node=2, parent=1)

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["life"]["pages"][0]["parentId"] is None

    def test_title_collapse_onto_parent_is_not_a_self_loop(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Echo", realm="ideas", node=1)
        _add_page(signed_in, wid, "echo", realm="ideas", node=2, parent=1)  # child == parent's dot

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        dot = by["ideas"]["pages"][0]
        assert dot["visits"] == 2
        assert dot["parentId"] is None

    def test_cross_realm_hop_builds_a_bridge(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "The Antikythera wreck", realm="history", node=1)
        _add_page(signed_in, wid, "Gear ratios", realm="machines", node=2, parent=1)
        _add_page(signed_in, wid, "Differential gears", realm="machines", node=3, parent=2)  # same realm

        atlas = signed_in.get("/api/atlas").get_json()
        assert atlas["bridges"] == [{"a": "history", "b": "machines", "crossings": 1}]

    def test_crossings_aggregate_and_ignore_untagged(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Rome", realm="history", node=1)
        _add_page(signed_in, wid, "Aqueduct physics", realm="machines", node=2, parent=1)
        _add_page(signed_in, wid, "Roman concrete", realm="history", node=3, parent=2)  # back again
        _add_page(signed_in, wid, "Mystery", node=4, parent=3)  # untagged child: no bridge

        bridges = signed_in.get("/api/atlas").get_json()["bridges"]
        assert bridges == [{"a": "history", "b": "machines", "crossings": 2}]

    def test_other_users_pages_stay_off_my_map(self, app):
        c1 = app.test_client()
        c1.post("/api/auth/signup", json={"email": "one@example.com", "password": "longenoughpw"})
        wid = c1.post("/api/wanders", json={}).get_json()["id"]
        _add_page(c1, wid, "Private door", realm="history", node=1)

        c2 = app.test_client()
        c2.post("/api/auth/signup", json={"email": "two@example.com", "password": "longenoughpw"})
        atlas = c2.get("/api/atlas").get_json()
        assert all(r["count"] == 0 for r in atlas["realms"])


class TestTagRealmsBackfill:
    def _run(self, app, args=()):
        from curio import cli as cli_mod
        return app.test_cli_runner().invoke(cli_mod.tag_realms_command, list(args))

    def test_tags_untagged_pages(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "The Antikythera mechanism", node=1)
        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"realms": {str(pid): "machines"}})
        )
        out = self._run(app)
        assert "tagged 1" in out.output
        atlas = signed_in.get("/api/atlas").get_json()
        assert atlas["untagged"] == 0
        by = {r["realm"]: r for r in atlas["realms"]}
        assert by["machines"]["count"] == 1

    def test_off_list_answers_stay_uncharted(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "Oddity", node=1)
        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"realms": {str(pid): "atlantis"}})
        )
        out = self._run(app)
        assert "tagged 0" in out.output
        assert signed_in.get("/api/atlas").get_json()["untagged"] == 1

    def test_never_overwrites_an_existing_tag(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        tagged_id = _add_page(signed_in, wid, "Already filed", realm="history", node=1)
        untagged_id = _add_page(signed_in, wid, "Waiting", node=2)
        # Even a model answer naming the tagged page must not move its dot.
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps(
                {"realms": {str(tagged_id): "arts", str(untagged_id): "life"}}
            ),
        )
        self._run(app)
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["history"]["count"] == 1
        assert by["life"]["count"] == 1
        assert by["arts"]["count"] == 0

    def test_nothing_to_do_is_quiet(self, app):
        out = self._run(app)
        assert "nothing untagged" in out.output

    def test_retag_all_refiles_an_already_tagged_page(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "The Epic of Gilgamesh", realm="history", node=1)
        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"realms": {str(pid): "arts"}})
        )
        out = self._run(app, ["--retag-all"])
        assert "tagged 1" in out.output
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["arts"]["count"] == 1
        assert by["history"]["count"] == 0
