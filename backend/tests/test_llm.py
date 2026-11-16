"""The tolerant parser and the fallback chain.

This is the highest-risk logic in the app: free models emit malformed JSON
routinely, and the whole product breaks if we can't recover from it.
"""
import pytest

from curio import llm


class TestParseJsonLoose:
    def test_clean_json(self):
        assert llm.parse_json_loose('{"a": 1}') == {"a": 1}

    def test_fenced(self):
        assert llm.parse_json_loose('```json\n{"a": 1}\n```') == {"a": 1}

    def test_bare_fence(self):
        assert llm.parse_json_loose('```\n{"a": 1}\n```') == {"a": 1}

    def test_chatty_preamble_and_suffix(self):
        raw = 'Sure! Here is the JSON you asked for:\n{"a": 1}\nHope that helps!'
        assert llm.parse_json_loose(raw) == {"a": 1}

    def test_trailing_comma(self):
        assert llm.parse_json_loose('{"a": 1, "b": 2,}') == {"a": 1, "b": 2}

    def test_trailing_comma_in_array(self):
        assert llm.parse_json_loose('{"a": [1, 2,]}') == {"a": [1, 2]}

    def test_smart_quotes(self):
        assert llm.parse_json_loose('{“a”: “b”}') == {"a": "b"}

    def test_raw_newline_inside_string(self):
        # A very common small-model failure: a literal newline in a value.
        assert llm.parse_json_loose('{"blurb": "line one\nline two"}') == {
            "blurb": "line one\nline two"
        }

    def test_nested_object_keeps_outermost(self):
        raw = '{"title": "t", "buttons": [{"label": "x", "type": "fact"}]}'
        assert llm.parse_json_loose(raw)["buttons"][0]["label"] == "x"

    def test_escaped_quote_survives(self):
        assert llm.parse_json_loose(r'{"a": "she said \"hi\""}') == {"a": 'she said "hi"'}

    @pytest.mark.parametrize("bad", ["", "no json here", "[1,2,3]", "{{{", "}{"])
    def test_unparseable_raises(self, bad):
        with pytest.raises(ValueError):
            llm.parse_json_loose(bad)


class TestFallbackChain:
    """generate() must walk the chain and give each model its second chance."""

    def _patch(self, monkeypatch, responses):
        """responses: list of (raw_or_exception) consumed per _post call."""
        calls = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            calls.append(model)
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(llm, "_post", fake_post)
        return calls

    def test_first_model_succeeds(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(monkeypatch, ['{"ok": true}'])
            assert llm.generate("s", "u", models=["a", "b"]) == {"ok": True}
            assert calls == ["a"]

    def test_retries_same_model_once_on_bad_json(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(monkeypatch, ["garbage", '{"ok": true}'])
            assert llm.generate("s", "u", models=["a", "b"]) == {"ok": True}
            # Two attempts against 'a' before ever touching 'b'.
            assert calls == ["a", "a"]

    def test_falls_through_after_two_bad_parses(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(monkeypatch, ["garbage", "still garbage", '{"ok": true}'])
            assert llm.generate("s", "u", models=["a", "b"]) == {"ok": True}
            assert calls == ["a", "a", "b"]

    def test_transport_error_skips_rest_of_that_model(self, app, monkeypatch):
        """A rate limit or 500 shouldn't burn the model's second parse attempt."""
        with app.app_context():
            calls = self._patch(monkeypatch, [llm.LLMError("HTTP 429"), '{"ok": true}'])
            assert llm.generate("s", "u", models=["a", "b"]) == {"ok": True}
            assert calls == ["a", "b"]

    def test_all_models_fail_raises(self, app, monkeypatch):
        with app.app_context():
            self._patch(monkeypatch, ["x", "y", "x", "y"])
            with pytest.raises(llm.LLMError):
                llm.generate("s", "u", models=["a", "b"])

    def test_empty_chain_raises(self, app):
        with app.app_context():
            with pytest.raises(llm.LLMError):
                llm.generate("s", "u", models=[])

    def test_stats_are_recorded(self, app, monkeypatch):
        with app.app_context():
            self._patch(monkeypatch, ["garbage", '{"ok": true}'])
            llm.generate("s", "u", intent="page", models=["a"])
            rollup = llm.stats_rollup(days=1)
            stats = {m["model"]: m for m in rollup["models"]}
            assert stats["a"]["calls"] == 2
            assert stats["a"]["okRate"] == 0.5


class TestValidateHook:
    """Parsed-but-unusable JSON must walk the chain like unparseable JSON.

    Before the hook, `{"answer": ""}` counted as a success: the endpoint
    502'd with two perfectly good fallback models never consulted, and the
    admin stats recorded the empty reply as the model behaving."""

    def _patch(self, monkeypatch, responses):
        calls = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            calls.append(model)
            return responses.pop(0)

        monkeypatch.setattr(llm, "_post", fake_post)
        return calls

    def test_empty_answer_walks_the_chain(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(
                monkeypatch, ['{"answer": ""}', '{"answer": ""}', '{"answer": "real"}']
            )
            got = llm.generate(
                "s", "u", models=["a", "b"],
                validate=lambda p: str(p.get("answer") or "").strip(),
            )
            assert got == {"answer": "real"}
            # Both of a's attempts spent before b is consulted, same as bad JSON.
            assert calls == ["a", "a", "b"]

    def test_without_a_validator_nothing_changes(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(monkeypatch, ['{"answer": ""}'])
            assert llm.generate("s", "u", models=["a", "b"]) == {"answer": ""}
            assert calls == ["a"]

    def test_every_model_failing_validation_raises(self, app, monkeypatch):
        with app.app_context():
            self._patch(monkeypatch, ['{"answer": ""}'] * 4)
            with pytest.raises(llm.LLMError, match="validation"):
                llm.generate("s", "u", models=["a", "b"], validate=lambda p: p.get("answer"))

    def test_validation_failures_land_in_stats_as_failures(self, app, monkeypatch):
        with app.app_context():
            self._patch(monkeypatch, ['{"answer": ""}', '{"answer": "ok"}'])
            llm.generate("s", "u", intent="ask", models=["a"], validate=lambda p: p.get("answer"))
            stats = {m["model"]: m for m in llm.stats_rollup(days=1)["models"]}
            assert stats["a"]["calls"] == 2
            assert stats["a"]["okRate"] == 0.5


class TestChainConfig:
    def test_default_chain_from_config(self, app):
        with app.app_context():
            assert llm.get_chain() == app.config["DEFAULT_MODEL_CHAIN"]

    def test_saved_chain_wins(self, app):
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["z:free"])
            assert llm.get_chain() == ["z:free"]

    def test_override_leads_but_chain_still_backs_it_up(self, app):
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["a", "b"])
            llm.set_config_json(llm.CONFIG_KEY_OVERRIDES, {"seeds": "b"})
            assert llm.chain_for("seeds") == ["b", "a"]
            assert llm.chain_for("page") == ["a", "b"]


class TestDeadModelCooldown:
    """A retired model (404 upstream) must stop costing a request per tap.

    The nightly tune-chain eventually evicts it from the stored chain; this
    in-process cooldown is what spares every tap in between. Only the
    permanently-dead error shapes trigger it — a timeout or 429 is a bad
    moment, not a funeral."""

    def _patch(self, monkeypatch, chain, behaviours):
        """behaviours: model -> exception to raise or raw string to return."""
        calls = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            calls.append(model)
            item = behaviours[model]
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(llm, "_post", fake_post)
        monkeypatch.setattr(llm, "get_chain", lambda: list(chain))
        monkeypatch.setattr(llm, "get_overrides", lambda: {})
        return calls

    def test_404_skips_the_model_on_the_next_call(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(
                monkeypatch, ["dead", "alive"],
                {"dead": llm.LLMError("HTTP 404: No endpoints found"), "alive": '{"ok": true}'},
            )
            assert llm.generate("s", "u", intent="page") == {"ok": True}
            assert calls == ["dead", "alive"]  # first tap pays once
            assert llm.generate("s", "u", intent="page") == {"ok": True}
            assert calls == ["dead", "alive", "alive"]  # then it's skipped

    @pytest.mark.parametrize("error", ["HTTP 429: rate limited", "HTTP 500: upstream", "boom"])
    def test_transient_failures_never_mark(self, app, monkeypatch, error):
        with app.app_context():
            calls = self._patch(
                monkeypatch, ["flaky", "alive"],
                {"flaky": llm.LLMError(error), "alive": '{"ok": true}'},
            )
            llm.generate("s", "u", intent="page")
            llm.generate("s", "u", intent="page")
            # Both calls still try flaky first — no cooldown for a bad moment.
            assert calls == ["flaky", "alive", "flaky", "alive"]

    def test_cooldown_expiry_restores_the_model(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(
                monkeypatch, ["dead", "alive"],
                {"dead": llm.LLMError("HTTP 404: gone"), "alive": '{"ok": true}'},
            )
            llm.generate("s", "u", intent="page")
            llm._dead["dead"] = 0  # cooldown long past
            llm.generate("s", "u", intent="page")
            assert calls == ["dead", "alive", "dead", "alive"]

    def test_an_all_dead_chain_is_still_tried(self):
        llm._dead["a"] = llm._dead["b"] = 10**12
        assert llm._skip_dead(["a", "b"]) == ["a", "b"]

    def test_explicit_model_list_bypasses_the_skip(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(
                monkeypatch, ["dead", "alive"],
                {"dead": llm.LLMError("HTTP 404: gone"), "alive": '{"ok": true}'},
            )
            llm.generate("s", "u", intent="page")  # marks dead
            with pytest.raises(llm.LLMError):
                llm.generate("s", "u", models=["dead"])  # admin insists: still called
            assert calls == ["dead", "alive", "dead"]

    def test_streaming_marks_a_retired_model_too(self, app, monkeypatch):
        with app.app_context():
            monkeypatch.setattr(llm, "get_chain", lambda: ["dead", "alive"])
            monkeypatch.setattr(llm, "get_overrides", lambda: {})

            def fake_stream(model, system, user, max_tokens, temperature, timeout=None):
                if model == "dead":
                    raise llm.LLMError("HTTP 404: No endpoints found")
                yield "words"

            monkeypatch.setattr(llm, "_post_stream", fake_stream)
            events = list(llm.generate_stream_events("s", "u", intent="more"))
            assert ("delta", "words") in events
            assert "dead" in llm._dead

    @pytest.mark.parametrize(
        "error,retired",
        [
            ("LLMError: HTTP 404: No endpoints found", True),
            ("No endpoints found for x/y:free", True),
            ("x is not a valid model ID", True),
            ("LLMError: HTTP 429: rate limited", False),
            ("ReadTimeout: timed out", False),
            ("unparseable: no JSON object found", False),
        ],
    )
    def test_looks_retired(self, error, retired):
        assert llm._looks_retired(error) is retired


class TestGenerationBudget:
    """One deadline across the whole chain — no more 6 × 90s worst cases."""

    def test_budget_stops_the_chain(self, app, monkeypatch):
        clock = {"t": 0.0}
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["t"])
        calls = []

        def slow_post(model, *a, **k):
            calls.append(model)
            clock["t"] += 40  # each attempt eats 40 "seconds"
            raise llm.LLMError("HTTP 500")

        monkeypatch.setattr(llm, "_post", slow_post)
        app.config["GENERATION_BUDGET"] = 60
        with app.app_context():
            with pytest.raises(llm.LLMError, match="budget exhausted"):
                llm.generate("s", "u", models=["a", "b", "c"])
        # a (t=0→40) runs, b (t=40) starts inside budget, c (t=80) never does.
        assert calls == ["a", "b"]

    def test_per_request_timeout_shrinks_to_the_remainder(self, app, monkeypatch):
        clock = {"t": 0.0}
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["t"])
        seen = []

        def capture(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            seen.append(timeout)
            clock["t"] += 40
            raise llm.LLMError("HTTP 500")

        monkeypatch.setattr(llm, "_post", capture)
        app.config["GENERATION_BUDGET"] = 60
        app.config["OPENROUTER_TIMEOUT"] = 45
        with app.app_context():
            with pytest.raises(llm.LLMError):
                llm.generate("s", "u", models=["a", "b"])
        assert seen[0] == 45   # full budget left, capped by the request timeout
        assert seen[1] == 20   # only 20s of budget remained


class TestTemperature:
    """The request must carry a temperature suited to the intent.

    Before this, no temperature was sent at all — every free model ran at its
    own default, and small models at ~1.0 are where invented events come from.
    """

    def _capture(self, app, monkeypatch):
        bodies = []

        class FakeRes:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": '{"ok": true}'}}]}

        def fake_request_post(url, headers=None, json=None, timeout=None):
            bodies.append(json)
            return FakeRes()

        monkeypatch.setattr(llm._session, "post", fake_request_post)
        return bodies

    def test_factual_intents_run_cool(self, app, monkeypatch):
        bodies = self._capture(app, monkeypatch)
        with app.app_context():
            llm.generate("s", "u", intent="page", models=["a"])
            llm.generate("s", "u", intent="ask", models=["a"])
        assert bodies[0]["temperature"] == 0.4
        assert bodies[1]["temperature"] == 0.3

    def test_variety_intents_run_hot(self, app, monkeypatch):
        bodies = self._capture(app, monkeypatch)
        with app.app_context():
            llm.generate("s", "u", intent="seeds", models=["a"])
        assert bodies[0]["temperature"] == 0.9

    def test_unknown_intent_sends_no_temperature(self, app, monkeypatch):
        bodies = self._capture(app, monkeypatch)
        with app.app_context():
            llm.generate("s", "u", intent="generic", models=["a"])
        assert "temperature" not in bodies[0]

    def test_benchmarks_measure_what_production_runs(self, app, monkeypatch):
        # bench and admin_test mirror the page temperature; a benchmark run at
        # a different temperature vets a model Curio never actually runs.
        assert llm._temperature_for("bench") == llm._temperature_for("page")
        assert llm._temperature_for("admin_test") == llm._temperature_for("page")
        bodies = self._capture(app, monkeypatch)
        with app.app_context():
            llm.generate_raw("a", "s", "u", intent="bench")
        assert bodies[0]["temperature"] == llm.INTENT_TEMPERATURE["page"]


class TestReasoningOff:
    """2026-11-09: every model in the chain under 50% success, the common failure
    "empty response". Thinking models spend max_tokens on reasoning and return an
    empty message. The request now asks OpenRouter not to think, and a reply that
    is all reasoning is named as such instead of counted as an empty response."""

    def _capture(self, app, monkeypatch, reply):
        bodies = []

        class FakeRes:
            status_code = 200

            @staticmethod
            def json():
                return reply

        def fake_request_post(url, headers=None, json=None, timeout=None, stream=False):
            bodies.append(json)
            return FakeRes()

        monkeypatch.setattr(llm._session, "post", fake_request_post)
        return bodies

    def test_every_request_switches_reasoning_off_by_default(self, app, monkeypatch):
        bodies = self._capture(app, monkeypatch, {"choices": [{"message": {"content": '{"ok": true}'}}]})
        with app.app_context():
            assert llm.generate("s", "u", intent="page", models=["a"]) == {"ok": True}
        assert bodies[0]["reasoning"] == {"enabled": False}
        assert bodies[0]["temperature"] == 0.4            # nothing else about the body changed

    def test_the_switch_lets_models_think(self, app, monkeypatch):
        bodies = self._capture(app, monkeypatch, {"choices": [{"message": {"content": '{"ok": true}'}}]})
        app.config["OPENROUTER_REASONING"] = True
        with app.app_context():
            llm.generate("s", "u", intent="page", models=["a"])
        assert "reasoning" not in bodies[0]

    def test_a_reasoning_only_reply_is_named(self, app, monkeypatch):
        self._capture(app, monkeypatch, {"choices": [{"message": {
            "content": "", "reasoning": "Let me think about this at length..."}}]})
        with app.app_context():
            with pytest.raises(llm.LLMError, match="reasoning-only reply"):
                llm._post("a", "s", "u", 100, json_mode=False)

    def test_streaming_requests_carry_the_same_flag(self, app, monkeypatch):
        bodies = []

        def fake_post(url, headers=None, json=None, timeout=None, stream=False):
            bodies.append(json)
            raise llm.requests.ConnectionError("no network in tests")

        monkeypatch.setattr(llm._session, "post", fake_post)
        with app.app_context():
            with pytest.raises(Exception):
                list(llm._post_stream("a", "s", "u", 100, None))
        assert bodies[0]["reasoning"] == {"enabled": False} and bodies[0]["stream"] is True


class TestLosingStreak:
    """A model that is alive but failing stops going first (2026-11-09): the Pi's
    backup model failed most page calls for a day and every tap paid it two
    requests before reaching a model that worked."""

    def _patch(self, monkeypatch, chain, responses):
        calls = []

        def fake_post(model, system, user, max_tokens, json_mode, temperature=None, timeout=None):
            calls.append(model)
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(llm, "_post", fake_post)
        monkeypatch.setattr(llm, "get_chain", lambda: list(chain))
        return calls

    def test_two_failed_calls_move_a_model_to_the_back_until_it_works(self, app, monkeypatch):
        with app.app_context():
            calls = self._patch(monkeypatch, ["a", "b"], [
                "junk", "junk", '{"ok": true}',                    # call 1: a fails twice, b answers
                llm.LLMError("HTTP 500: boom"), '{"ok": true}',    # call 2: a fails again, b answers
                '{"ok": true}',                                     # call 3: b goes first now
            ])
            for _ in range(3):
                assert llm.generate("s", "u", intent="page") == {"ok": True}
            assert calls == ["a", "a", "b", "a", "b", "b"]
            assert llm.chain_for("page") == ["b", "a"]
            # one usable answer clears the streak
            llm._note_success("a")
            assert llm.chain_for("page") == ["a", "b"]

    def test_a_single_bad_call_does_not_demote(self, app, monkeypatch):
        with app.app_context():
            monkeypatch.setattr(llm, "get_chain", lambda: ["a", "b"])
            llm._note_failure("a")
            assert llm.chain_for("page") == ["a", "b"]

    def test_a_dead_model_is_skipped_and_a_streaky_one_demoted_together(self, app, monkeypatch):
        with app.app_context():
            monkeypatch.setattr(llm, "get_chain", lambda: ["gone", "shaky", "solid"])
            llm._mark_dead_if_retired("gone", "HTTP 404: No endpoints found")
            llm._note_failure("shaky"); llm._note_failure("shaky")
            assert llm.chain_for("page") == ["solid", "shaky"]
            llm.reset_process_memory()
            assert llm.chain_for("page") == ["gone", "shaky", "solid"]

    def test_streaming_walk_learns_too(self, app, monkeypatch):
        with app.app_context():
            monkeypatch.setattr(llm, "get_chain", lambda: ["shaky", "solid"])

            def fake_stream(model, system, user, max_tokens, temperature, timeout=None):
                if model == "shaky":
                    raise llm.LLMError("HTTP 500: bad hour")
                yield "hello"
            monkeypatch.setattr(llm, "_post_stream", fake_stream)
            for _ in range(2):
                assert list(llm.generate_stream_events("s", "u", "page")) == [("status", {"attempt": 2}), ("delta", "hello")]
            assert list(llm.generate_stream_events("s", "u", "page")) == [("delta", "hello")]
