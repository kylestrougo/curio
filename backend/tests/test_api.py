"""Auth, ownership isolation, rate limits, and the generation endpoints."""
import pytest

from curio import llm


@pytest.fixture()
def stub_llm(monkeypatch):
    """Deterministic generation so endpoint tests don't need a network."""
    payload = {
        "title": "A title",
        "blurb": "A blurb.",
        "buttons": [{"label": f"door {i}", "type": "fact"} for i in range(5)],
        "seeds": [{"label": f"seed {i}", "type": "question"} for i in range(4)],
        "more": "Deeper.",
        "answer": "An answer.",
        "synthesis": "A synthesis.",
        "thread": "A thread?",
    }
    monkeypatch.setattr(llm, "_post", lambda *a, **k: __import__("json").dumps(payload))
    return payload


class TestAuth:
    def test_signup_login_logout(self, client):
        r = client.post("/api/auth/signup", json={"email": "a@b.com", "password": "longenoughpw"})
        assert r.status_code == 201
        assert r.get_json()["user"]["role"] == "user"

        client.post("/api/auth/logout")
        assert client.get("/api/auth/me").get_json()["user"] is None

        r = client.post("/api/auth/login", json={"email": "a@b.com", "password": "longenoughpw"})
        assert r.status_code == 200

    def test_me_never_401s(self, client):
        assert client.get("/api/auth/me").status_code == 200

    def test_configured_admin_email_is_promoted(self, client):
        r = client.post(
            "/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"}
        )
        assert r.get_json()["user"]["role"] == "admin"

    def test_only_one_admin(self, client):
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})
        client.post("/api/auth/logout")
        # Even the configured email can't mint a second admin.
        r = client.post("/api/auth/signup", json={"email": "other@example.com", "password": "longenoughpw"})
        assert r.get_json()["user"]["role"] == "user"

    def test_duplicate_email_rejected(self, client):
        client.post("/api/auth/signup", json={"email": "a@b.com", "password": "longenoughpw"})
        client.post("/api/auth/logout")
        r = client.post("/api/auth/signup", json={"email": "A@B.com", "password": "longenoughpw"})
        assert r.status_code == 409

    def test_short_password_rejected(self, client):
        r = client.post("/api/auth/signup", json={"email": "a@b.com", "password": "short"})
        assert r.status_code == 400

    def test_bad_login_is_indistinguishable(self, client):
        client.post("/api/auth/signup", json={"email": "a@b.com", "password": "longenoughpw"})
        client.post("/api/auth/logout")
        unknown = client.post("/api/auth/login", json={"email": "nope@b.com", "password": "longenoughpw"})
        wrong = client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrongpassword"})
        assert unknown.status_code == wrong.status_code == 401
        assert unknown.get_json() == wrong.get_json()

    def test_signup_rate_limited_per_ip(self, client):
        for i in range(3):
            client.post("/api/auth/signup", json={"email": f"u{i}@b.com", "password": "longenoughpw"})
            client.post("/api/auth/logout")
        r = client.post("/api/auth/signup", json={"email": "over@b.com", "password": "longenoughpw"})
        assert r.status_code == 429


class TestOwnershipIsolation:
    """One user must never reach another user's wanders, pages, or saves."""

    def _make_user(self, client, email):
        client.post("/api/auth/logout")
        client.post("/api/auth/signup", json={"email": email, "password": "longenoughpw"})

    def test_cannot_read_another_users_wander(self, client):
        self._make_user(client, "one@b.com")
        wander = client.post("/api/wanders").get_json()["id"]
        client.post(
            f"/api/wanders/{wander}/pages",
            json={"clientNodeId": 1, "title": "Secret", "blurb": "b"},
        )

        self._make_user(client, "two@b.com")
        assert client.get(f"/api/wanders/{wander}").status_code == 404

    def test_cannot_append_to_another_users_wander(self, client):
        self._make_user(client, "one@b.com")
        wander = client.post("/api/wanders").get_json()["id"]

        self._make_user(client, "two@b.com")
        r = client.post(f"/api/wanders/{wander}/pages", json={"clientNodeId": 1, "title": "x"})
        assert r.status_code == 404

    def test_cannot_patch_another_users_page(self, client):
        self._make_user(client, "one@b.com")
        wander = client.post("/api/wanders").get_json()["id"]
        page = client.post(
            f"/api/wanders/{wander}/pages", json={"clientNodeId": 1, "title": "x", "blurb": "b"}
        ).get_json()["id"]

        self._make_user(client, "two@b.com")
        assert client.patch(f"/api/pages/{page}", json={"more": ["hi"]}).status_code == 404

    def test_cannot_save_another_users_page(self, client):
        self._make_user(client, "one@b.com")
        wander = client.post("/api/wanders").get_json()["id"]
        page = client.post(
            f"/api/wanders/{wander}/pages", json={"clientNodeId": 1, "title": "x", "blurb": "b"}
        ).get_json()["id"]

        self._make_user(client, "two@b.com")
        assert client.post("/api/saves", json={"pageId": page}).status_code == 404

    def test_persistence_requires_auth(self, client):
        for call in (
            lambda: client.post("/api/wanders"),
            lambda: client.get("/api/wanders"),
            lambda: client.get("/api/saves"),
            lambda: client.get("/api/resume"),
            lambda: client.get("/api/email-prefs"),
        ):
            assert call().status_code == 401


class TestSavedRecaps:
    """'Save & close': the kept-recap flag and the recap it protects."""

    RECAP = {"path": ["a", "b", "c"], "synthesis": "The thread that ran through.", "thread": "What next?"}

    def _wander(self, client, email="w@b.com"):
        client.post("/api/auth/logout")
        client.post("/api/auth/signup", json={"email": email, "password": "longenoughpw"})
        return client.post("/api/wanders").get_json()["id"]

    def _listed(self, client, wander_id):
        rows = client.get("/api/wanders").get_json()["wanders"]
        return next(w for w in rows if w["id"] == wander_id)

    def test_requires_auth(self, client):
        assert client.post("/api/wanders/1/save-recap", json={}).status_code == 401
        assert client.delete("/api/wanders/1/save-recap").status_code == 401

    def test_cannot_touch_another_users_recap(self, client):
        wander = self._wander(client, "one@b.com")
        self._wander(client, "two@b.com")
        assert client.post(f"/api/wanders/{wander}/save-recap", json={}).status_code == 404
        assert client.delete(f"/api/wanders/{wander}/save-recap").status_code == 404

    def test_wander_list_counts_doors_and_branches(self, client):
        wander = self._wander(client)

        def page(node, parent, title):
            r = client.post(
                f"/api/wanders/{wander}/pages",
                json={"clientNodeId": node, "parentClientNodeId": parent, "title": title, "blurb": "b"},
            )
            assert r.status_code == 201

        # A walk with one doubling-back: a → b → c, back to b → d, plus a
        # fresh start e. Leaves (branch tips): c, d, e.
        page(1, None, "a")
        page(2, 1, "b")
        page(3, 2, "c")
        page(4, 2, "d")
        page(5, None, "e")
        row = self._listed(client, wander)
        assert row["pageCount"] == 5
        assert row["branchCount"] == 3

    def test_branch_count_is_one_for_a_straight_walk_and_zero_when_empty(self, client):
        wander = self._wander(client)
        assert self._listed(client, wander)["branchCount"] == 0
        for i in range(3):
            client.post(
                f"/api/wanders/{wander}/pages",
                json={"clientNodeId": i + 1, "parentClientNodeId": i or None, "title": "t", "blurb": "b"},
            )
        row = self._listed(client, wander)
        assert row["pageCount"] == 3
        assert row["branchCount"] == 1

    def test_save_flags_the_recap_the_close_stored(self, client):
        wander = self._wander(client)
        client.post(f"/api/wanders/{wander}/close", json={"recap": self.RECAP})
        assert self._listed(client, wander)["recapSaved"] is False

        assert client.post(f"/api/wanders/{wander}/save-recap", json={}).status_code == 201
        row = self._listed(client, wander)
        assert row["recapSaved"] is True
        assert row["recap"] == self.RECAP
        # The single-wander read agrees.
        assert client.get(f"/api/wanders/{wander}").get_json()["recap"] == self.RECAP

    def test_unsave_clears_the_flag_but_keeps_the_recap(self, client):
        wander = self._wander(client)
        client.post(f"/api/wanders/{wander}/close", json={"recap": self.RECAP})
        client.post(f"/api/wanders/{wander}/save-recap", json={})

        assert client.delete(f"/api/wanders/{wander}/save-recap").status_code == 200
        row = self._listed(client, wander)
        assert row["recapSaved"] is False
        assert row["recap"] == self.RECAP  # /api/resume still needs it
        # Deleting again is a quiet no-op, like DELETE /api/saves.
        assert client.delete(f"/api/wanders/{wander}/save-recap").status_code == 200

    def test_save_body_fills_a_recap_the_close_never_stored(self, client):
        # The close persist is fire-and-forget on the client; if it failed,
        # the copy in the save request is all there is.
        wander = self._wander(client)
        client.post(f"/api/wanders/{wander}/save-recap", json={"recap": self.RECAP})
        row = self._listed(client, wander)
        assert row["recapSaved"] is True
        assert row["recap"] == self.RECAP

    def test_close_stored_recap_wins_over_the_save_body(self, client):
        wander = self._wander(client)
        client.post(f"/api/wanders/{wander}/close", json={"recap": self.RECAP})
        other = {"path": ["x"], "synthesis": "Something else entirely.", "thread": ""}
        client.post(f"/api/wanders/{wander}/save-recap", json={"recap": other})
        assert self._listed(client, wander)["recap"] == self.RECAP

    def test_garbage_body_sets_the_flag_and_nothing_else(self, client):
        wander = self._wander(client)
        r = client.post(f"/api/wanders/{wander}/save-recap", json={"recap": {"synthesis": ""}})
        assert r.status_code == 201
        row = self._listed(client, wander)
        assert row["recapSaved"] is True
        assert row["recap"] is None  # the client filters flag-without-recap out


class TestGeneration:
    def test_page(self, client, stub_llm):
        r = client.post("/api/page", json={"label": "Why do we dream?", "kind": "question"})
        assert r.status_code == 200
        body = r.get_json()
        assert body["title"] == "A title"
        assert len(body["buttons"]) == 5

    def test_page_requires_a_label_unless_surprise(self, client, stub_llm):
        assert client.post("/api/page", json={}).status_code == 400
        assert client.post("/api/page", json={"surprise": True}).status_code == 200

    def test_page_terms_survive_only_if_the_blurb_says_them(self, client, monkeypatch):
        """Terms become tap-to-wander links, so each must be a verbatim
        (case-insensitive) substring of the blurb — anything else is either
        the model paraphrasing or inventing, and both get dropped. So do
        duplicates and the page's own title."""
        import json as _json
        payload = {
            "title": "Radium",
            "blurb": "The Radium Girls painted dials for the United States Radium Corporation.",
            "buttons": [{"label": f"d{i}", "type": "fact"} for i in range(5)],
            "terms": [
                "radium girls",                        # in blurb (case differs) — kept
                "United States Radium Corporation",    # in blurb — kept
                "Marie Curie",                         # never in the blurb — dropped
                "RADIUM GIRLS",                        # duplicate of the first — dropped
                "Radium",                              # equals the title — dropped
                {"label": "not a string"},             # wrong shape — dropped
            ],
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        body = client.post("/api/page", json={"label": "x", "kind": "topic"}).get_json()
        assert body["terms"] == ["radium girls", "United States Radium Corporation"]

    def test_page_without_terms_still_works(self, client, stub_llm):
        # Free models will forget the key constantly; the page must not care.
        body = client.post("/api/page", json={"label": "y", "kind": "topic"}).get_json()
        assert body["terms"] == []

    def test_page_mood_rides_along_and_survives_the_cache(self, client, monkeypatch):
        """The mascot director's pick: one extra field on the same call, kept
        by the page cache like realm."""
        import json as _json
        payload = {
            "title": "Tides",
            "blurb": "Pulled by the moon.",
            "buttons": [{"label": f"d{i}", "type": "fact"} for i in range(5)],
            "mood": "awed",
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        body = client.post("/api/page", json={"label": "tides", "kind": "topic"}).get_json()
        assert body["mood"] == "awed"
        # Break generation: the second ask must be a cache hit, mood intact.
        monkeypatch.setattr(llm, "_post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refetched")))
        again = client.post("/api/page", json={"label": "tides", "kind": "topic"}).get_json()
        assert again["mood"] == "awed"

    def test_page_move_rides_along_and_is_validated(self, client, monkeypatch):
        """The director's second pick: an entrance movement, validated like
        mood — off-menu choreography becomes None."""
        import json as _json
        payload = {
            "title": "Bioluminescence",
            "blurb": "Cold light from living chemistry.",
            "buttons": [{"label": f"d{i}", "type": "fact"} for i in range(5)],
            "mood": "eerie",
            "move": "bounce",
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        body = client.post("/api/page", json={"label": "glow", "kind": "topic"}).get_json()
        assert body["move"] == "bounce"
        # Cache keeps it.
        monkeypatch.setattr(llm, "_post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refetched")))
        assert client.post("/api/page", json={"label": "glow", "kind": "topic"}).get_json()["move"] == "bounce"

        payload2 = dict(payload, move="moonwalk", title="Else", blurb="Other.")
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload2))
        body2 = client.post("/api/page", json={"label": "other", "kind": "topic"}).get_json()
        assert body2["move"] is None

    def test_page_mood_off_menu_is_dropped(self, client, monkeypatch):
        """The director only ever selects from the menu — an invented mood
        (or a hallucinated essay in the field) becomes None, and the client
        falls back by realm."""
        import json as _json
        payload = {
            "title": "A title",
            "blurb": "A blurb.",
            "buttons": [{"label": f"d{i}", "type": "fact"} for i in range(5)],
            "mood": "smug",
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        body = client.post("/api/page", json={"label": "z", "kind": "topic"}).get_json()
        assert body["mood"] is None

    def test_page_prompt_offers_the_mood_menu(self):
        from curio import prompts
        system, _ = prompts.page("tides", "topic", [], False, [])
        assert '"mood"' in system and '"move"' in system
        for mood in prompts.MOODS:
            assert mood in system
        for move in prompts.MOVES:
            assert move in system

    def test_more_passes_term_markers_through_untouched(self, client, monkeypatch):
        """[[term]] markers in deeper prose are the client's contract — the
        server must never strip or mangle them."""
        import json as _json
        marked = "It was [[Fritz Haber]] who made air into bread."
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps({"more": marked}))
        body = client.post("/api/more", json={"title": "T", "said": "s"}).get_json()
        assert body["more"] == marked

    def test_seeds(self, client, stub_llm):
        r = client.post("/api/seeds", json={"count": 4})
        assert r.status_code == 200
        assert len(r.get_json()["seeds"]) == 4

    def test_seeds_enforce_the_exclude_list(self, client, stub_llm):
        """The prompt asks the model to avoid excluded doors; the server now
        checks the answer — case, spacing and trailing punctuation included.
        Models ignoring the polite request was the engine of 'the home doors
        keep recurring'."""
        r = client.post(
            "/api/seeds", json={"count": 4, "exclude": ["SEED 1", "seed 3?"]}
        )
        assert r.status_code == 200
        labels = [s["label"] for s in r.get_json()["seeds"]]
        assert labels == ["seed 0", "seed 2"]

    def test_all_excluded_hand_walks_the_chain(self, client, app, monkeypatch):
        import json as _json

        replies = [
            _json.dumps({"seeds": [{"label": "Old door", "type": "topic"}]}),  # a, try 1
            _json.dumps({"seeds": [{"label": "old door!", "type": "topic"}]}),  # a, try 2
            _json.dumps({"seeds": [{"label": "A brand new door", "type": "topic"}]}),  # b
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: replies.pop(0))
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["a", "b"])
        r = client.post("/api/seeds", json={"count": 4, "exclude": ["Old door"]})
        assert r.status_code == 200
        assert [s["label"] for s in r.get_json()["seeds"]] == ["A brand new door"]

    def test_prompt_examples_never_reach_the_screen(self, client, monkeypatch):
        """A model sometimes copies a worked example out of its own prompt —
        'The woman who mapped the ocean floor' really did turn up as a path
        on a Maillard-reaction page. Those labels are dropped from seeds and
        page buttons alike."""
        import json as _json

        payload = {
            "title": "The Maillard Reaction",
            "blurb": "Browning is chemistry.",
            "buttons": [
                {"label": "The woman who mapped the ocean floor", "type": "topic"},
                {"label": "Why are there no green mammals?", "type": "question"},
                {"label": "Umami and the science of savory", "type": "topic"},
            ],
            "seeds": [
                {"label": "Australia is wider than the Moon", "type": "fact"},
                {"label": "The clock that runs on melting ice", "type": "topic"},
                {"label": "The hum heard only in Taos", "type": "topic"},
            ],
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))

        page = client.post("/api/page", json={"label": "The Maillard Reaction"}).get_json()
        assert [b["label"] for b in page["buttons"]] == ["Umami and the science of savory"]

        seeds = client.post("/api/seeds", json={"count": 3}).get_json()["seeds"]
        assert [s["label"] for s in seeds] == ["The hum heard only in Taos"]

    def test_page_buttons_never_restate_the_page(self, client, monkeypatch):
        """A 'Where to next?' door pointing back at the page the user is
        already reading is dead weight — dropped whether it echoes the
        tapped label or the title the model wrote."""
        import json as _json

        payload = {
            "title": "The Maillard Reaction",
            "blurb": "Browning is chemistry.",
            "buttons": [
                {"label": "The Maillard reaction", "type": "topic"},  # the page
                {"label": "Maillard Reaction", "type": "topic"},  # sans "the"
                {"label": "Umami and the science of savory", "type": "topic"},
            ],
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))

        page = client.post("/api/page", json={"label": "The Maillard Reaction"}).get_json()
        assert [b["label"] for b in page["buttons"]] == ["Umami and the science of savory"]

    def test_page_doors_deal_a_fresh_hand(self, client, stub_llm):
        """The page view's shuffle: a new hand of onward doors for a page
        already on screen, in the seeds wire shape."""
        r = client.post(
            "/api/page/doors",
            json={"title": "The Maillard Reaction", "said": "Browning is chemistry."},
        )
        assert r.status_code == 200
        assert len(r.get_json()["seeds"]) == 4

    def test_page_doors_need_a_title(self, client, stub_llm, app):
        r = client.post("/api/page/doors", json={"said": "words"})
        assert r.status_code == 400
        # The refusal happened before the gate, so no quota unit was spent.
        with app.app_context():
            from curio.db import query
            n = query(
                "SELECT COUNT(*) AS n FROM usage_counters WHERE subject LIKE 'ip:%'",
                (), one=True,
            )["n"]
        assert n == 0

    def test_page_doors_enforce_exclude_and_never_restate_the_page(self, client, monkeypatch):
        import json as _json

        seeds = [
            {"label": "The Maillard reaction", "type": "topic"},  # the page itself
            {"label": "Seared scallops", "type": "topic"},  # already on screen
            {"label": "Why does bread crust smell nutty?", "type": "question"},
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps({"seeds": seeds}))
        r = client.post(
            "/api/page/doors",
            json={
                "title": "The Maillard Reaction",
                "said": "Browning is chemistry.",
                "exclude": ["seared scallops"],
            },
        )
        assert r.status_code == 200
        assert [s["label"] for s in r.get_json()["seeds"]] == [
            "Why does bread crust smell nutty?"
        ]

    def test_topical_seeds_require_login(self, client, stub_llm):
        assert client.post("/api/seeds/topical", json={}).status_code == 401

    def test_topical_seeds_without_topics_is_empty_and_free(self, signed_in, stub_llm, app):
        r = signed_in.post("/api/seeds/topical", json={})
        assert r.status_code == 200
        assert r.get_json()["seeds"] == []
        # Nothing was generated, so nothing was counted against the generation
        # quota (signup itself writes a separate signup: counter row).
        with app.app_context():
            from curio.db import query
            n = query(
                "SELECT COUNT(*) AS n FROM usage_counters WHERE subject LIKE 'user:%'",
                (), one=True,
            )["n"]
            assert n == 0

    def test_topical_seeds_use_saved_topics_server_side(self, signed_in, app, monkeypatch):
        signed_in.put("/api/email-prefs", json={"topics": ["deep sea biology", "old maps"]})
        prompts_seen = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            prompts_seen.append((system, user))
            return __import__("json").dumps(
                {"seeds": [{"label": f"near {i}", "type": "topic"} for i in range(6)]}
            )

        monkeypatch.setattr(llm, "_post", fake_post)
        r = signed_in.post(
            "/api/seeds/topical", json={"count": 6, "exclude": ["already shown"]}
        )
        assert r.status_code == 200
        assert len(r.get_json()["seeds"]) == 6
        system, user = prompts_seen[0]
        # The topics reached the prompt without the client ever sending them…
        assert "deep sea biology" in user
        assert "already shown" in user
        # …and the brief demands adjacency, not restatement.
        assert "adjacent" in system

    def test_topical_seeds_never_restate_a_topic(self, signed_in, monkeypatch):
        """Even a disobedient model can't put a saved interest on screen as
        a door — the server drops verbatim restatements (case, a leading
        'the', and trailing punctuation don't disguise them)."""
        import json as _json

        signed_in.put("/api/email-prefs", json={"topics": ["astronomy"]})
        seeds = [
            {"label": "Astronomy", "type": "topic"},
            {"label": "The telescope buried under a Chilean mountain", "type": "topic"},
            {"label": "The Astronomy.", "type": "topic"},
            {"label": "astronomy!", "type": "topic"},
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps({"seeds": seeds}))
        r = signed_in.post("/api/seeds/topical", json={})
        assert r.status_code == 200
        labels = [s["label"] for s in r.get_json()["seeds"]]
        assert labels == ["The telescope buried under a Chilean mountain"]

    def test_topical_seeds_interleave_across_interests(self, signed_in, monkeypatch):
        """The model's echo drives the order: however the hand comes grouped,
        the front — all the home row ever shows — spans distinct interests."""
        import json as _json

        signed_in.put("/api/email-prefs", json={"topics": ["old maps", "bees"]})
        seeds = [
            {"label": "m1", "type": "topic", "interest": "old maps"},
            {"label": "m2", "type": "topic", "interest": "old maps"},
            {"label": "m3", "type": "topic", "interest": "Old Maps"},
            {"label": "b1", "type": "topic", "interest": "bees"},
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps({"seeds": seeds}))
        r = signed_in.post("/api/seeds/topical", json={"count": 4})
        assert r.status_code == 200
        out = r.get_json()["seeds"]
        assert [s["label"] for s in out] == ["m1", "b1", "m2", "m3"]
        # The echo never leaves the server — the wire carries labels only.
        assert all(set(s) == {"label", "type"} for s in out)

    def test_topical_seeds_latched_hand_walks_the_chain(self, signed_in, monkeypatch):
        """Every door echoing one interest, with several saved, means the
        model latched — that hand is rejected like any other unusable one,
        and the next model gets its turn."""
        import json as _json

        signed_in.put("/api/email-prefs", json={"topics": ["old maps", "bees"]})
        calls = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            calls.append(model)
            if len(set(calls)) == 1:  # the first model, every attempt
                return _json.dumps(
                    {"seeds": [{"label": f"m{i}", "type": "topic", "interest": "old maps"} for i in range(4)]}
                )
            return _json.dumps(
                {"seeds": [
                    {"label": "fine 1", "type": "topic", "interest": "old maps"},
                    {"label": "fine 2", "type": "topic", "interest": "bees"},
                ]}
            )

        monkeypatch.setattr(llm, "_post", fake_post)
        r = signed_in.post("/api/seeds/topical", json={"count": 2})
        assert r.status_code == 200
        assert [s["label"] for s in r.get_json()["seeds"]] == ["fine 1", "fine 2"]
        assert len(set(calls)) > 1

    def test_topical_seeds_count_against_quota(self, signed_in, stub_llm, app):
        signed_in.put("/api/email-prefs", json={"topics": ["astronomy"]})
        assert signed_in.post("/api/seeds/topical", json={}).status_code == 200
        with app.app_context():
            from curio.db import query
            row = query(
                "SELECT count FROM usage_counters WHERE subject LIKE 'user:%'",
                (), one=True,
            )
            assert row["count"] == 1

    def test_empty_answer_walks_the_chain_not_a_502(self, client, app, monkeypatch):
        """Valid JSON with an empty answer used to 502 on the spot, the rest
        of the chain never consulted — the main culprit behind 'That one
        didn't come through — try asking again.'"""
        import json as _json

        replies = [
            _json.dumps({"answer": ""}),       # model a, attempt 1
            _json.dumps({"answer": ""}),       # model a, attempt 2
            _json.dumps({"answer": "Real."}),  # model b
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: replies.pop(0))
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["a", "b"])
        r = client.post("/api/ask", json={"title": "t", "said": "s", "question": "why?"})
        assert r.status_code == 200
        assert r.get_json()["answer"] == "Real."

    def test_all_restatement_hand_retries_the_chain(self, signed_in, app, monkeypatch):
        # A hand that is nothing but restatements is as useless as no hand:
        # the chain keeps walking instead of 502ing on the first model's say.
        import json as _json

        replies = [
            _json.dumps({"seeds": [{"label": "Astronomy", "type": "topic"}]}),
            _json.dumps({"seeds": [{"label": "astronomy!", "type": "topic"}]}),
            _json.dumps(
                {"seeds": [{"label": "The telescope buried under a Chilean mountain", "type": "topic"}]}
            ),
        ]
        monkeypatch.setattr(llm, "_post", lambda *a, **k: replies.pop(0))
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["a", "b"])
        signed_in.put("/api/email-prefs", json={"topics": ["astronomy"]})
        r = signed_in.post("/api/seeds/topical", json={})
        assert r.status_code == 200
        labels = [s["label"] for s in r.get_json()["seeds"]]
        assert labels == ["The telescope buried under a Chilean mountain"]

    def test_more_and_ask_and_recap(self, client, stub_llm):
        assert client.post("/api/more", json={"title": "t", "said": "s"}).get_json()["more"]
        assert client.post(
            "/api/ask", json={"title": "t", "said": "s", "question": "why?"}
        ).get_json()["answer"]
        assert client.post("/api/recap", json={"path": ["a", "b"]}).get_json()["thread"]

    def test_recap_rejects_an_empty_synthesis(self, client, monkeypatch):
        # A model answering {"synthesis": ""} must walk the chain like any
        # other bad reply — recaps can be saved now, so an empty one would
        # be kept forever.
        import json as _json

        monkeypatch.setattr(
            llm, "_post", lambda *a, **k: _json.dumps({"synthesis": "", "thread": "x?"})
        )
        assert client.post("/api/recap", json={"path": ["a", "b"]}).status_code == 502

    def test_failed_generation_refunds_the_quota_unit(self, client, app, monkeypatch):
        """The gate charges before generating, but a walked-out chain delivers
        nothing — same refund as a failed stream. The client quietly retries
        502s now, and without the refund each quiet retry would eat quota."""
        def dead(*a, **k):
            raise llm.LLMError("dead")

        monkeypatch.setattr(llm, "_post", dead)
        r = client.post("/api/page", json={"label": "x", "kind": "topic"})
        assert r.status_code == 502
        assert r.get_json()["error"] == "generation_failed"
        with app.app_context():
            from curio.db import query
            row = query(
                "SELECT count FROM usage_counters WHERE subject LIKE 'ip:%'", (), one=True
            )
            assert row["count"] == 0

    def test_successful_generation_keeps_the_charge(self, client, app, stub_llm):
        assert client.post("/api/page", json={"label": "x", "kind": "topic"}).status_code == 200
        with app.app_context():
            from curio.db import query
            row = query(
                "SELECT count FROM usage_counters WHERE subject LIKE 'ip:%'", (), one=True
            )
            assert row["count"] == 1

    def test_ask_needs_a_question(self, client, stub_llm):
        assert client.post("/api/ask", json={"title": "t", "said": "s"}).status_code == 400

    def test_anonymous_generation_is_allowed(self, client, stub_llm):
        """The prototype's 'tap a door immediately' feel must survive signed-out."""
        assert client.post("/api/page", json={"label": "x", "kind": "fact"}).status_code == 200

    def test_anonymous_daily_cap(self, client, stub_llm):
        # Distinct labels: repeating one would hit the page cache, which is
        # deliberately quota-free (quota counts generations, not requests).
        for i in range(3):
            assert client.post("/api/page", json={"label": f"x{i}", "kind": "fact"}).status_code == 200
        r = client.post("/api/page", json={"label": "x99", "kind": "fact"})
        assert r.status_code == 429
        assert r.get_json()["error"] == "quota"

    def test_signed_in_users_get_the_higher_cap(self, client, stub_llm):
        client.post("/api/auth/signup", json={"email": "a@b.com", "password": "longenoughpw"})
        # Distinct labels so every request is a real (counted) generation.
        for i in range(4):  # past the anonymous cap of 3
            assert client.post("/api/page", json={"label": f"y{i}", "kind": "fact"}).status_code == 200

    def test_generation_failure_is_a_502_not_a_crash(self, client, monkeypatch):
        monkeypatch.setattr(llm, "_post", lambda *a, **k: "not json at all")
        r = client.post("/api/page", json={"label": "x", "kind": "fact"})
        assert r.status_code == 502
        assert r.get_json()["error"] == "generation_failed"

    def test_malformed_button_shapes_are_coerced(self, client, monkeypatch):
        monkeypatch.setattr(
            llm,
            "_post",
            lambda *a, **k: '{"title":"t","blurb":"b","buttons":["a plain string",'
            '{"text":"alt key","kind":"fact"},{"label":"ok","type":"nonsense"}]}',
        )
        buttons = client.post("/api/page", json={"label": "x", "kind": "fact"}).get_json()["buttons"]
        assert buttons[0] == {"label": "a plain string", "type": "topic"}
        assert buttons[1] == {"label": "alt key", "type": "fact"}
        assert buttons[2]["type"] == "topic"  # unknown type falls back

    def test_question_badge_follows_the_question_mark(self, client, monkeypatch):
        """The kind badge is user-visible, and models deal types at random.

        The one phrasing rule a machine can enforce is the question mark:
        a label that asks is a question whatever the model typed it, and a
        "question" that doesn't ask is demoted to a plain topic."""
        monkeypatch.setattr(
            llm,
            "_post",
            lambda *a, **k: '{"title":"t","blurb":"b","buttons":['
            '{"label":"Why do rivers meander?","type":"fact"},'
            '{"label":"The secret map that sold a nation","type":"question"},'
            '{"label":"Wombats produce cube-shaped droppings","type":"fact"}]}',
        )
        buttons = client.post("/api/page", json={"label": "x", "kind": "fact"}).get_json()["buttons"]
        assert buttons[0]["type"] == "question"  # asks → question, whatever was typed
        assert buttons[1]["type"] == "topic"     # doesn't ask → not a question
        assert buttons[2]["type"] == "fact"      # well-typed statements pass through

    def test_type_prefixes_are_stripped_from_labels(self, client, monkeypatch):
        """A model that writes 'Fact: …' into the label doubles the badge the
        user already sees (a real hand read Fact: / Question: / Topic: five
        times over). The prefix comes off and stands as the type hint it was,
        with the question-mark rule still ruling last."""
        import json as _json

        payload = {
            "title": "t",
            "blurb": "b",
            "buttons": [
                {"label": "Fact: The first named hurricane was actually a man", "type": "topic"},
                {"label": "Question: Why do we stop naming storms after real people?", "type": "topic"},
                {"label": "Topic: The woman who named the first storm", "type": "fact"},
                {"label": "Path — tracking a storm by its name", "type": "fact"},
                {"label": "Question: Names retire after deadly storms", "type": "question"},
            ],
        }
        monkeypatch.setattr(llm, "_post", lambda *a, **k: _json.dumps(payload))
        buttons = client.post("/api/page", json={"label": "x", "kind": "fact"}).get_json()["buttons"]
        assert buttons == [
            {"label": "The first named hurricane was actually a man", "type": "fact"},
            {"label": "Why do we stop naming storms after real people?", "type": "question"},
            {"label": "The woman who named the first storm", "type": "topic"},
            {"label": "tracking a storm by its name", "type": "topic"},
            # the prefix claimed question, but the label doesn't ask
            {"label": "Names retire after deadly storms", "type": "topic"},
        ]


class TestAdmin:
    def test_admin_endpoints_require_admin(self, client):
        client.post("/api/auth/signup", json={"email": "plain@b.com", "password": "longenoughpw"})
        assert client.get("/api/admin/config").status_code == 403
        assert client.put("/api/admin/config", json={"chain": ["x"]}).status_code == 403

    def test_admin_endpoints_401_when_signed_out(self, client):
        assert client.get("/api/admin/config").status_code == 401

    def test_admin_can_set_chain(self, admin):
        r = admin.put("/api/admin/config", json={"chain": ["m1:free", "m2:free"]})
        assert r.status_code == 200
        assert r.get_json()["chain"] == ["m1:free", "m2:free"]

    def test_chain_dedupes_and_rejects_empty(self, admin):
        assert admin.put("/api/admin/config", json={"chain": []}).status_code == 400
        r = admin.put("/api/admin/config", json={"chain": ["a", "a", "b"]})
        assert r.get_json()["chain"] == ["a", "b"]

    def test_overrides_limited_to_known_intents(self, admin):
        r = admin.put("/api/admin/config", json={"overrides": {"seeds": "cheap:free", "bogus": "x"}})
        assert r.get_json()["overrides"] == {"seeds": "cheap:free"}

    def test_email_override_round_trips(self, admin):
        # Was silently dropped: 'email' wasn't in TEST_INTENTS, which doubles
        # as the override allow-list, so the UI showed a save that reverted.
        r = admin.put("/api/admin/config", json={"overrides": {"email": "strong:free"}})
        assert r.get_json()["overrides"] == {"email": "strong:free"}

    def test_admin_test_exercises_the_email_prompt(self, admin, stub_llm):
        r = admin.post("/api/admin/test", json={"model": "m:free", "intent": "email"})
        assert r.status_code == 200
        assert r.get_json()["ok"] is True

    def test_usage_requires_admin(self, client):
        client.post("/api/auth/signup", json={"email": "pleb@example.com", "password": "longenoughpw"})
        assert client.get("/api/admin/usage").status_code == 403
        client.post("/api/auth/logout")
        assert client.get("/api/admin/usage").status_code == 401

    def test_usage_counts_doors_per_user(self, client):
        client.post("/api/auth/signup", json={"email": "one@b.com", "password": "longenoughpw"})
        wander = client.post("/api/wanders").get_json()["id"]
        for i in range(3):
            client.post(
                f"/api/wanders/{wander}/pages",
                json={"clientNodeId": i + 1, "title": f"Door {i}", "blurb": "b"},
            )
        client.post("/api/auth/logout")
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})

        body = client.get("/api/admin/usage").get_json()
        # Every account is listed — the quiet admin shows zeros, not a missing
        # row (a vanished name once read as two deleted users).
        assert [u["email"] for u in body["users"]] == ["one@b.com", "admin@example.com"]
        u = body["users"][0]
        assert (u["today"], u["week"], u["month"]) == (3, 3, 3)
        assert u["lastDoor"] is not None
        quiet = body["users"][1]
        assert (quiet["today"], quiet["week"], quiet["month"]) == (0, 0, 0)
        assert quiet["lastDoor"] is None

    def test_usage_windows_split_by_age(self, client, app):
        client.post("/api/auth/signup", json={"email": "one@b.com", "password": "longenoughpw"})
        wander = client.post("/api/wanders").get_json()["id"]
        client.post(
            f"/api/wanders/{wander}/pages", json={"clientNodeId": 1, "title": "Now", "blurb": "b"}
        )
        with app.app_context():
            from curio.db import execute

            execute(
                "INSERT INTO pages (wander_id, kind, title, blurb, created_at) "
                "VALUES (?, 'topic', 'Older', 'b', datetime('now', '-10 days'))",
                (wander,),
            )
        client.post("/api/auth/logout")
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})

        u = client.get("/api/admin/usage").get_json()["users"][0]
        assert (u["today"], u["week"], u["month"]) == (1, 1, 2)

    def test_usage_keeps_users_whose_doors_aged_out(self, client, app):
        """A wanderer quiet for over 30 days stays on the board with zeros.

        This was a real incident: two accounts whose last doors crossed the
        30-day edge vanished from the admin table and read as deleted users.
        """
        client.post("/api/auth/signup", json={"email": "quiet@b.com", "password": "longenoughpw"})
        wander = client.post("/api/wanders").get_json()["id"]
        with app.app_context():
            from curio.db import execute

            execute(
                "INSERT INTO pages (wander_id, kind, title, blurb, created_at) "
                "VALUES (?, 'topic', 'Long ago', 'b', datetime('now', '-45 days'))",
                (wander,),
            )
        client.post("/api/auth/logout")
        client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "longenoughpw"})

        users = client.get("/api/admin/usage").get_json()["users"]
        quiet = next(u for u in users if u["email"] == "quiet@b.com")
        assert (quiet["today"], quiet["week"], quiet["month"]) == (0, 0, 0)
        assert quiet["lastDoor"] is not None  # the old door still dates the row


class TestEmailPrefs:
    def test_default_is_on_at_8pm(self, signed_in):
        prefs = signed_in.get("/api/email-prefs").get_json()
        assert prefs["enabled"] is True
        assert prefs["sendHour"] == 20

    def test_round_trip(self, signed_in):
        r = signed_in.put(
            "/api/email-prefs",
            json={
                "enabled": True,
                "topics": ["astronomy", "medieval history"],
                "wildcard": False,
                "sendHour": 7,
                "frequency": "weekdays",
            },
        )
        body = r.get_json()
        assert body["enabled"] is True
        assert body["topics"] == ["astronomy", "medieval history"]
        assert body["frequency"] == "weekdays"
        assert body["sendHour"] == 7

    def test_invalid_values_fall_back(self, signed_in):
        body = signed_in.put(
            "/api/email-prefs", json={"enabled": True, "frequency": "hourly", "sendHour": 99}
        ).get_json()
        assert body["frequency"] == "daily"
        assert body["sendHour"] == 20

    def test_unsubscribe_is_one_click(self, signed_in, app):
        signed_in.put("/api/email-prefs", json={"enabled": True})
        with app.app_context():
            from curio.db import query

            token = query("SELECT unsub_token FROM email_prefs LIMIT 1", (), one=True)["unsub_token"]
        assert signed_in.get(f"/unsub/{token}").status_code == 200
        assert signed_in.get("/api/email-prefs").get_json()["enabled"] is False

    def test_bad_unsub_token_does_not_leak(self, client):
        # Same page as a valid token — never confirms whether an account exists.
        assert client.get("/unsub/definitely-not-a-real-token").status_code == 200


class TestSpreadInterests:
    """Fair dealing across saved interests — the model's echo, enforced.

    These run against the helper directly, so the matrix of echo shapes
    stays cheap; the endpoint tests above cover the wiring."""

    @staticmethod
    def _doors(*pairs):
        return [{"label": l, "type": "topic", "interest": i} for l, i in pairs]

    def _spread(self, app, *args, **kw):
        from curio.api import spread_interests

        with app.app_context():
            return spread_interests(*args, **kw)

    def test_interleaves_round_robin(self, app):
        raw = self._doors(("a1", "maps"), ("a2", "maps"), ("b1", "bees"), ("b2", "bees"))
        out = self._spread(app, raw, ["maps", "bees"], [])
        assert [s["label"] for s in out] == ["a1", "b1", "a2", "b2"]

    def test_front_of_hand_spans_every_echoed_interest(self, app):
        # Four doors about one interest, one each about two others — the first
        # three (all the client shows) must still cover all three.
        raw = self._doors(
            ("a1", "x"), ("a2", "x"), ("a3", "x"), ("b1", "y"), ("c1", "z"), ("a4", "x")
        )
        out = self._spread(app, raw, ["x", "y", "z"], [])
        assert {s["label"] for s in out[:3]} == {"a1", "b1", "c1"}

    def test_echo_is_stripped_before_the_wire(self, app):
        out = self._spread(app, self._doors(("a", "maps")), ["maps"], [])
        assert set(out[0]) == {"label", "type"}

    def test_strict_rejects_a_latched_hand(self, app):
        raw = self._doors(("a1", "maps"), ("a2", "maps"), ("a3", "maps"))
        assert self._spread(app, raw, ["maps", "bees"], [], require_spread=True) == []

    def test_strict_allows_one_interest_when_only_one_is_saved(self, app):
        raw = self._doors(("a1", "maps"), ("a2", "maps"))
        assert len(self._spread(app, raw, ["maps"], [], require_spread=True)) == 2

    def test_strict_allows_an_echoless_hand(self, app):
        # A model that drops the field entirely still serves — rejecting it
        # would 502 a row the user can see, for a guarantee we can't check.
        raw = [{"label": "a", "type": "topic"}, {"label": "b", "type": "fact"}]
        out = self._spread(app, raw, ["maps", "bees"], [], require_spread=True)
        assert [s["label"] for s in out] == ["a", "b"]

    def test_unmatched_echo_goes_to_the_back(self, app):
        raw = self._doors(("mystery", "made-up thing"), ("a1", "maps"), ("b1", "bees"))
        out = self._spread(app, raw, ["maps", "bees"], [])
        assert out[-1]["label"] == "mystery"

    def test_excludes_and_restatements_still_drop(self, app):
        raw = self._doors(("old maps", "old maps"), ("shown", "old maps"), ("good", "bees"))
        out = self._spread(app, raw, ["old maps", "bees"], ["shown"])
        assert [s["label"] for s in out] == ["good"]

    def test_echo_matching_forgives_case_and_spacing(self, app):
        raw = self._doors(("a1", "Old  Maps"), ("b1", "BEES"))
        out = self._spread(app, raw, ["old maps", "bees"], [], require_spread=True)
        assert len(out) == 2
