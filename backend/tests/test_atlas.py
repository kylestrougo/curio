"""The atlas: realm vocabulary, tagging at birth, the map endpoint, backfill.

The map's whole trustworthiness rests on two invariants pinned here: the
realm vocabulary partitions the seed domains exactly (a domain added to
prompts.py must be filed in realms.py), and no unvalidated realm string ever
reaches the database from a model or a client.
"""
import json as _json

import pytest

from curio import llm, prompts
from curio.realms import (
    REALMS, REALM_DOMAINS, REALM_GLOSS, REGION_REALM, valid_realm, valid_region,
)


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
        (" Nature ", "nature"),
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

    def test_every_region_belongs_to_exactly_one_realm(self):
        assert set(REGION_REALM.values()) <= set(REALMS)
        # No region filed twice: the dict comprehension would have collapsed a
        # duplicate, so the count must match the flat domain list.
        assert len(REGION_REALM) == sum(len(d) for d in REALM_DOMAINS.values())

    @pytest.mark.parametrize("raw,expect", [
        ("computing and networks", "computing and networks"),
        (" Myth and Folklore ", "myth and folklore"),
        ("technology", None),  # a realm is not a region
        ("", None),
        (None, None),
        (7, None),
    ])
    def test_valid_region(self, raw, expect):
        assert valid_region(raw) == expect

    def test_page_prompt_sees_the_realm_scopes(self):
        # Bare ids are too vague to file fiction, pop culture, or health;
        # the birth tagger must carry each realm's scope gloss.
        system, _ = prompts.page("Why do we dream?", "question", [], False, [])
        for rid, gloss in REALM_GLOSS.items():
            assert f"{rid} = {gloss}" in system

    def test_backfill_prompt_lists_every_region_and_pins_known_realms(self):
        system, user = prompts.tag_realms([
            (1, "The Antikythera mechanism", None),
            (2, "Cordyceps", "nature"),
        ])
        for region in REGION_REALM:
            assert region in system
        assert "1: The Antikythera mechanism" in user
        assert "2: Cordyceps [realm: nature]" in user


class TestRealmScopedSeeds:
    def test_domains_narrow_the_draw(self):
        import random
        system, _ = prompts.seeds(4, [], rng=random.Random(1), domains=REALM_DOMAINS["nature"])
        for named in REALM_DOMAINS["technology"]:
            assert named not in system
        assert any(d in system for d in REALM_DOMAINS["nature"])

    def test_small_realm_cycles_to_fill_the_hand(self):
        import random
        system, _ = prompts.seeds(6, [], rng=random.Random(1), domains=REALM_DOMAINS["arts"])
        # arts has fewer domains than a 6-door hand; each is named at least once.
        for d in REALM_DOMAINS["arts"]:
            assert d in system

    def test_endpoint_accepts_a_realm(self, client, monkeypatch):
        captured = {}

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            captured["system"] = system
            return _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]})

        monkeypatch.setattr(llm, "_post", fake_post)
        r = client.post("/api/seeds", json={"count": 4, "realm": "nature"})
        assert r.status_code == 200
        assert any(d in captured["system"] for d in REALM_DOMAINS["nature"])
        for named in REALM_DOMAINS["history"]:
            assert named not in captured["system"]

    def test_bogus_realm_falls_back_to_the_whole_map(self, client, monkeypatch):
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]}),
        )
        assert client.post("/api/seeds", json={"count": 4, "realm": "narnia"}).status_code == 200

    def test_a_region_narrows_the_deal_to_one_domain(self, client, monkeypatch):
        captured = {}

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            captured["system"] = system
            return _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]})

        monkeypatch.setattr(llm, "_post", fake_post)
        r = client.post(
            "/api/seeds",
            json={"count": 4, "realm": "technology", "region": "energy and power"},
        )
        assert r.status_code == 200
        assert "energy and power" in captured["system"]
        for other in REALM_DOMAINS["technology"]:
            if other != "energy and power":
                assert other not in captured["system"]

    def test_a_bogus_region_falls_back_to_the_realm_pool(self, client, monkeypatch):
        captured = {}

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            captured["system"] = system
            return _json.dumps({"seeds": [{"label": "A door", "type": "fact"}]})

        monkeypatch.setattr(llm, "_post", fake_post)
        r = client.post("/api/seeds", json={"count": 4, "realm": "arts", "region": "narnia"})
        assert r.status_code == 200
        assert any(d in captured["system"] for d in REALM_DOMAINS["arts"])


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
        r = self._page_post(client, monkeypatch, "technology")
        assert r.get_json()["realm"] == "technology"

    def test_off_list_realm_becomes_none(self, client, monkeypatch):
        r = self._page_post(client, monkeypatch, "clockpunk")
        assert r.get_json()["realm"] is None

    def test_cache_keeps_the_tag(self, client, monkeypatch):
        self._page_post(client, monkeypatch, "technology")
        # Second request hits the cache; the stub would now say nothing.
        monkeypatch.setattr(llm, "_post", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
        r = client.post("/api/page", json={"label": "ice clocks", "kind": "topic"})
        assert r.get_json()["realm"] == "technology"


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
        _add_page(signed_in, wid, "Cordyceps", realm="nature", node=3)
        _add_page(signed_in, wid, "Mystery page", node=4)  # untagged

        atlas = signed_in.get("/api/atlas").get_json()
        by = {r["realm"]: r for r in atlas["realms"]}
        assert set(by) == set(REALMS)  # fog realms still present
        assert by["history"]["count"] == 1
        assert by["history"]["pages"][0]["visits"] == 2
        assert by["nature"]["count"] == 1
        assert by["nature"]["pages"][0]["title"] == "Cordyceps"
        assert by["arts"]["count"] == 0 and by["arts"]["pages"] == []
        assert atlas["untagged"] == 1

    def test_regions_count_dots_not_rows(self, app, signed_in):
        from curio.db import execute

        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "The Radium Girls", realm="history", node=1)
        _add_page(signed_in, wid, "the radium girls", realm="history", node=2)  # same dot
        _add_page(signed_in, wid, "Enigma", realm="history", node=3)
        with app.app_context():
            # Regions arrive via the backfill, not the client; plant them here.
            execute("UPDATE pages SET region = 'the history of medicine' "
                    "WHERE title LIKE '%adium%'")
            execute("UPDATE pages SET region = 'espionage and secrecy' "
                    "WHERE title = 'Enigma'")
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["history"]["regions"] == [
            {"id": "espionage and secrecy", "name": "espionage and secrecy", "count": 1},
            {"id": "the history of medicine", "name": "the history of medicine", "count": 1},
        ]
        dots = {p["title"]: p for p in by["history"]["pages"]}
        assert dots["Enigma"]["region"] == "espionage and secrecy"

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
        _add_page(signed_in, wid, "Filed child", realm="nature", node=2, parent=1)

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["nature"]["pages"][0]["parentId"] is None

    def test_title_collapse_onto_parent_is_not_a_self_loop(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Echo", realm="mind", node=1)
        _add_page(signed_in, wid, "echo", realm="mind", node=2, parent=1)  # child == parent's dot

        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        dot = by["mind"]["pages"][0]
        assert dot["visits"] == 2
        assert dot["parentId"] is None

    def test_cross_realm_hop_builds_a_bridge(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "The Antikythera wreck", realm="history", node=1)
        _add_page(signed_in, wid, "Gear ratios", realm="technology", node=2, parent=1)
        _add_page(signed_in, wid, "Differential gears", realm="technology", node=3, parent=2)  # same realm

        atlas = signed_in.get("/api/atlas").get_json()
        assert atlas["bridges"] == [{"a": "history", "b": "technology", "crossings": 1}]

    def test_crossings_aggregate_and_ignore_untagged(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "Rome", realm="history", node=1)
        _add_page(signed_in, wid, "Aqueduct physics", realm="technology", node=2, parent=1)
        _add_page(signed_in, wid, "Roman concrete", realm="history", node=3, parent=2)  # back again
        _add_page(signed_in, wid, "Mystery", node=4, parent=3)  # untagged child: no bridge

        bridges = signed_in.get("/api/atlas").get_json()["bridges"]
        assert bridges == [{"a": "history", "b": "technology", "crossings": 2}]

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

    def test_tags_untagged_pages_with_region_and_derived_realm(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "The Antikythera mechanism", node=1)
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps({"regions": {str(pid): "computing and networks"}}),
        )
        out = self._run(app)
        assert "tagged 1" in out.output
        atlas = signed_in.get("/api/atlas").get_json()
        assert atlas["untagged"] == 0
        by = {r["realm"]: r for r in atlas["realms"]}
        assert by["technology"]["count"] == 1
        assert by["technology"]["regions"] == [
            {"id": "computing and networks", "name": "computing and networks", "count": 1}
        ]

    def test_off_list_answers_stay_uncharted(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "Oddity", node=1)
        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"regions": {str(pid): "atlantis"}})
        )
        out = self._run(app)
        assert "tagged 0" in out.output
        assert signed_in.get("/api/atlas").get_json()["untagged"] == 1

    def test_fills_a_region_on_the_stored_realms_continent(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "Cordyceps", realm="nature", node=1)
        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"regions": {str(pid): "plants and fungi"}})
        )
        self._run(app)
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["nature"]["regions"][0]["id"] == "plants and fungi"

    def test_nightly_run_never_moves_a_dot_to_another_continent(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "Already filed", realm="history", node=1)
        # The answer's region lives in arts; keeping the page unfiled beats moving it.
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps({"regions": {str(pid): "film and performance"}}),
        )
        out = self._run(app)
        assert "tagged 0" in out.output
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["history"]["count"] == 1
        assert by["history"]["regions"] == []
        assert by["arts"]["count"] == 0

    def test_nothing_to_do_is_quiet(self, app):
        out = self._run(app)
        assert "nothing unfiled" in out.output

    def test_retag_all_refiles_an_already_tagged_page(self, app, signed_in, monkeypatch):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(signed_in, wid, "The Epic of Gilgamesh", realm="history", node=1)
        monkeypatch.setattr(
            llm, "_post",
            lambda *a, **k: _json.dumps({"regions": {str(pid): "literature and storytelling"}}),
        )
        out = self._run(app, ["--retag-all"])
        assert "tagged 1" in out.output
        by = {r["realm"]: r for r in signed_in.get("/api/atlas").get_json()["realms"]}
        assert by["arts"]["count"] == 1
        assert by["arts"]["regions"][0]["id"] == "literature and storytelling"
        assert by["history"]["count"] == 0


class TestRealmsV2Migration:
    def test_old_vocabulary_is_renamed_or_sent_back_to_fog(self, app, signed_in):
        from curio.db import execute, init_db, query

        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        renamed = _add_page(signed_in, wid, "Cordyceps", realm="history", node=1)
        split = _add_page(signed_in, wid, "Gear ratios", realm="history", node=2)
        kept = _add_page(signed_in, wid, "The Radium Girls", realm="history", node=3)
        with app.app_context():
            # Plant pre-migration tags (the API would reject off-list ids),
            # un-claim the flag, and boot again: exactly what a Pi running the
            # old vocabulary sees on its first start after the deploy.
            execute("UPDATE pages SET realm = 'life' WHERE id = ?", (renamed,))
            execute("UPDATE pages SET realm = 'machines' WHERE id = ?", (split,))
            execute("DELETE FROM app_config WHERE key = 'migrated:realms_v2'")
            init_db()
            realms = {
                r["id"]: r["realm"] for r in query("SELECT id, realm FROM pages")
            }
        assert realms[renamed] == "nature"  # life maps whole into nature
        assert realms[split] is None  # machines split across new realms -> fog
        assert realms[kept] == "history"

    def test_migration_runs_once(self, app):
        from curio.db import init_db, query

        with app.app_context():
            init_db()  # the fixture's boot already claimed the flag
            rows = query(
                "SELECT COUNT(*) AS n FROM app_config WHERE key = 'migrated:realms_v2'",
                one=True,
            )
        assert rows["n"] == 1

class TestRealmPoolFallback:
    """A dead model chain must not dead-end the territory deal: the curated
    pool, narrowed to the realm, stands in — and the realm-less home call
    keeps its 502, because that client has its own pool and retry cadence."""

    def _pool_realms(self):
        from curio import seedpool
        from curio.realms import POOL_DOMAIN_REALM

        return {s["label"]: POOL_DOMAIN_REALM.get(s.get("domain")) for s in seedpool.load_pool()}

    def test_every_pool_domain_is_filed_into_a_real_realm(self):
        from curio import seedpool
        from curio.realms import POOL_DOMAIN_REALM

        pool = seedpool.load_pool()
        assert pool  # the shared pool file must be readable here
        assert {s.get("domain") for s in pool} <= set(POOL_DOMAIN_REALM)
        assert set(POOL_DOMAIN_REALM.values()) <= set(REALMS)

    def test_every_realm_can_fill_a_hand_from_the_pool(self):
        import random

        from curio import seedpool

        for realm in REALMS:
            doors = seedpool.sample_doors(4, rng=random.Random(1), realm=realm)
            assert len(doors) == 4, f"{realm} can't fill a hand of 4 from the pool"

    def test_sample_doors_narrowed_to_a_realm_stays_in_it(self):
        import random

        from curio import seedpool

        realm_of = self._pool_realms()
        for door in seedpool.sample_doors(4, rng=random.Random(3), realm="nature"):
            assert realm_of[door["label"]] == "nature"

    def test_sample_doors_honours_exclude(self):
        import random

        from curio import seedpool

        taken = [d["label"] for d in seedpool.sample_doors(4, rng=random.Random(1), realm="arts")]
        again = seedpool.sample_doors(4, rng=random.Random(2), realm="arts", exclude=taken)
        assert not set(taken) & {d["label"] for d in again}

    def test_dead_chain_realm_deal_falls_back_to_the_pool(self, client, app, monkeypatch):
        def dead(*a, **k):
            raise llm.LLMError("dead")

        monkeypatch.setattr(llm, "_post", dead)
        r = client.post("/api/seeds", json={"count": 4, "realm": "history"})
        assert r.status_code == 200
        seeds = r.get_json()["seeds"]
        assert len(seeds) == 4
        realm_of = self._pool_realms()
        for s in seeds:
            assert realm_of[s["label"]] == "history"
        # The failed generation was refunded — the fallback hand is free.
        with app.app_context():
            from curio.db import query

            row = query(
                "SELECT count FROM usage_counters WHERE subject LIKE 'ip:%'", (), one=True
            )
            assert row["count"] == 0

    def test_dead_chain_without_a_realm_still_502s(self, client, monkeypatch):
        def dead(*a, **k):
            raise llm.LLMError("dead")

        monkeypatch.setattr(llm, "_post", dead)
        r = client.post("/api/seeds", json={"count": 4})
        assert r.status_code == 502
        assert r.get_json()["error"] == "generation_failed"


class TestWalkedEndpoint:
    """/walked: the atlas's memory handed back as a flat exclude list."""

    def test_requires_login(self, client):
        assert client.get("/api/walked").status_code == 401

    def test_distinct_titles_newest_first(self, signed_in):
        wid = signed_in.post("/api/wanders", json={}).get_json()["id"]
        _add_page(signed_in, wid, "The Radium Girls", realm="history", node=1)
        _add_page(signed_in, wid, "Cordyceps", realm="nature", node=2)
        _add_page(signed_in, wid, "the radium girls", realm="history", node=3)  # revisit

        titles = signed_in.get("/api/walked").get_json()["titles"]
        # The revisit collapses into one entry, ranked by its newest reading.
        assert titles == ["the radium girls", "Cordyceps"]

    def test_empty_history_is_an_empty_list(self, signed_in):
        assert signed_in.get("/api/walked").get_json() == {"titles": []}
