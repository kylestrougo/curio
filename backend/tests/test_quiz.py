"""The daily quiz: deck composition helpers and the /api/quiz endpoints."""
import json
import random

import pytest

from curio import llm, quiz


# ── pure helpers ─────────────────────────────────────────────────────────


class TestAnswerGrounded:
    def test_accepts_tight_paraphrase(self):
        source = "ELIZA was a chatbot built in 1966 at MIT by Joseph Weizenbaum."
        assert quiz.answer_grounded("Joseph Weizenbaum built it at MIT in 1966.", source)

    def test_rejects_outside_facts(self):
        source = "ELIZA was a chatbot built in 1966 at MIT by Joseph Weizenbaum."
        assert not quiz.answer_grounded("It pioneered neural networks in Paris.", source)

    def test_empty_answer_is_not_grounded(self):
        assert not quiz.answer_grounded("", "anything")
        assert not quiz.answer_grounded("the of and", "anything")


def _row(pid, title, blurb, more="[]", qa="[]", realm=None):
    return {
        "id": pid, "title": title, "blurb": blurb,
        "more_json": more, "qa_json": qa, "realm": realm,
    }


LONG = "A blurb easily long enough to carry a quiz question about its subject."


class TestPickReviewPages:
    def test_unquizzed_oldest_first_then_rotation(self):
        rows = [_row(i, f"Page {i}", LONG) for i in range(1, 7)]
        picked = quiz.pick_review_pages(rows, quizzed_ids={1, 2}, count=4)
        # The four never-quizzed pages win, oldest first.
        assert [r["id"] for r in picked] == [3, 4, 5, 6]
        # When the unquizzed run out, the rotation comes back around.
        picked = quiz.pick_review_pages(rows, quizzed_ids={1, 2, 3, 4, 5}, count=4)
        assert [r["id"] for r in picked] == [6, 1, 2, 3]

    def test_duplicate_titles_count_once_and_thin_blurbs_skip(self):
        rows = [
            _row(1, "Same Door", LONG),
            _row(2, "same door?", LONG),     # the same label, re-opened
            _row(3, "Thin", "Too short."),   # nothing to ask about
            _row(4, "Rich", LONG),
        ]
        picked = quiz.pick_review_pages(rows, quizzed_ids=set(), count=4)
        assert [r["id"] for r in picked] == [1, 4]


class TestReviewSourceText:
    def test_gathers_blurb_more_and_qa_stripping_markers(self):
        row = _row(
            1, "T", "The blurb.",
            more=json.dumps(["Deeper with [[Fritz Haber]] marked."]),
            qa=json.dumps([{"q": "Why?", "a": "Because [[nitrogen]]."}]),
        )
        text = quiz.review_source_text(row)
        assert "The blurb." in text
        assert "Fritz Haber" in text and "[[" not in text
        assert "Why?" in text and "nitrogen" in text

    def test_survives_malformed_json(self):
        row = _row(1, "T", "The blurb.", more="not json", qa="{broken")
        assert quiz.review_source_text(row) == "The blurb."


class TestBalanceRealms:
    def test_least_quizzed_realms_deal_first(self):
        counts = {"technology": 9, "history": 7}
        rng = random.Random(0)
        dealt = quiz.balance_realms(counts, 6, rng)
        # Six slots, eight realms: the two heavily-quizzed ones sit out.
        assert "technology" not in dealt and "history" not in dealt
        assert len(set(dealt)) == 6

    def test_more_questions_than_realms_cycles(self):
        dealt = quiz.balance_realms({}, 10, random.Random(1))
        assert len(dealt) == 10 and len(set(dealt)) == 8


class TestStreakDays:
    def test_counts_consecutive_days_ending_today(self):
        assert quiz.streak_days(["2026-12-14", "2026-12-13", "2026-12-12"], "2026-12-14") == 3

    def test_yesterday_anchored_streak_still_stands(self):
        assert quiz.streak_days(["2026-12-13", "2026-12-12"], "2026-12-14") == 2

    def test_two_silent_days_end_it(self):
        assert quiz.streak_days(["2026-12-11", "2026-12-10"], "2026-12-14") == 0

    def test_gap_inside_the_run_stops_the_count(self):
        assert quiz.streak_days(["2026-12-14", "2026-12-12"], "2026-12-14") == 1

    def test_no_days_no_streak(self):
        assert quiz.streak_days([], "2026-12-14") == 0


class TestComposeMC:
    def test_shuffles_and_tracks_the_truth(self):
        rng = random.Random(3)
        options, answer_index = quiz.compose_mc("The truth", ["Lie one", "Lie two", "Lie three"], rng)
        assert sorted(options) == sorted(["The truth", "Lie one", "Lie two", "Lie three"])
        assert options[answer_index] == "The truth"

    def test_lies_that_restate_the_truth_are_dropped(self):
        options, answer_index = quiz.compose_mc(
            "The Truth", ["the truth?", "Lie one", "Lie two", "Lie three"], random.Random(0)
        )
        assert len(options) == 4 and options.count("The Truth") == 1
        assert options[answer_index] == "The Truth"

    def test_too_few_distinct_options_kills_the_question(self):
        assert quiz.compose_mc("Truth", ["truth", "TRUTH"], random.Random(0)) is None
        assert quiz.compose_mc("", ["a", "b", "c"], random.Random(0)) is None

    def test_three_options_is_still_a_question(self):
        options, answer_index = quiz.compose_mc("Truth", ["Lie", "lie", "Other lie"], random.Random(0))
        assert len(options) == 3 and options[answer_index] == "Truth"


class TestApplyVerification:
    def _q(self, answer_index):
        return {"question": "Q?", "options": ["w", "x", "y", "z"], "answerIndex": answer_index}

    def test_agreement_keeps_disagreement_drops(self):
        qs = [self._q(0), self._q(1)]
        checks = [
            {"n": 1, "truth": "A", "giveaway": False},
            {"n": 2, "truth": "D", "giveaway": False},  # deck keys B: built backwards
        ]
        assert quiz.apply_verification(qs, checks) == [qs[0]]

    def test_no_true_option_and_giveaways_drop(self):
        qs = [self._q(0), self._q(0), self._q(0)]
        checks = [
            {"n": 1, "truth": "none"},
            {"n": 2, "truth": "A", "giveaway": True},
            {"n": 3, "truth": "A", "giveaway": False},
        ]
        assert quiz.apply_verification(qs, checks) == [qs[2]]

    def test_missing_or_garbled_verdicts_keep_the_question(self):
        # The checker is a guard, not a gate: no verdict (q1) and an
        # unintelligible one (q2) both leave the question standing.
        qs = [self._q(2), self._q(2)]
        assert quiz.apply_verification(qs, [{"n": 2, "truth": "probably?", "giveaway": "no"}]) == qs
        assert quiz.apply_verification(qs, "not a list") == qs
        assert quiz.apply_verification(qs, [{"n": "x", "truth": "A"}, "junk"]) == qs

    def test_checker_that_rejects_the_whole_deck_is_distrusted(self):
        qs = [self._q(0), self._q(0)]
        checks = [{"n": 1, "truth": "none"}, {"n": 2, "truth": "B"}]
        assert quiz.apply_verification(qs, checks) == qs


class TestPastFreshTopics:
    def test_only_fresh_topics_deduped(self):
        decks = [
            {"deck_json": json.dumps({"questions": [
                {"source": "fresh", "topic": "The Maillard reaction"},
                {"source": "review", "topic": "A wandered page"},
                {"source": "fresh", "topic": "the maillard reaction"},
            ]})},
            {"deck_json": "broken"},
            {"deck_json": json.dumps({"questions": [{"source": "fresh", "topic": "Plate tectonics"}]})},
        ]
        assert quiz.past_fresh_topics(decks) == ["The Maillard reaction", "Plate tectonics"]


# ── the endpoints ────────────────────────────────────────────────────────


LIES = ["A confident invention", "Another plausible lie", "The tempting misconception"]

FRESH_QUESTIONS = [
    {
        "realm": "universe", "topic": f"Common subject {i}",
        "question": f"Why does common thing {i} happen?",
        "answer": f"Because of mechanism {i}, in short.",
        "lies": LIES,
        "why": "A satisfying bit of context.",
        "bonus": "A deeper story as the prize for answering right.",
    }
    for i in range(8)
]


def _approve_all_checks(user):
    """The honest fact-checker: for each question block, pick the letter of
    the option that is actually true — the canned fresh answer, or the
    option quoted from the review source line — approving the whole deck."""
    checks = []
    for block in user.split("\n\n"):
        lines = [l for l in block.splitlines() if l.strip()]
        if not lines or not lines[0][:1].isdigit():
            continue
        n = int(lines[0].split(".", 1)[0])
        source, opts = None, []
        for line in lines[1:]:
            s = line.strip()
            if s.startswith("source:"):
                source = s.split("source:", 1)[1].strip()
            elif len(s) > 2 and s[0] in "ABCD" and s[1] == ".":
                opts.append((s[0], s[2:].strip()))
        truth = opts[0][0] if opts else "A"
        for letter, text in opts:
            if text.startswith("Because of mechanism") or (source and text and text in source):
                truth = letter
                break
        checks.append({"n": n, "truth": truth, "giveaway": False})
    return {"checks": checks}


def _stub_quiz_llm(monkeypatch, review_answers=None, review_bonus=None, calls=None,
                   verify_response=None):
    """Answer review prompts by echoing each page's own source text as the
    true option (so the grounding check passes or fails exactly as the test
    dictates), fresh prompts with a canned list, and the fact-check prompt
    by approving everything — unless `verify_response` overrides it."""

    def fake_post(model, system, user, *a, **k):
        if calls is not None:
            calls.append(system)
        if "fact-checker" in system:
            if verify_response is not None:
                return json.dumps(verify_response)
            return json.dumps(_approve_all_checks(user))
        if "test what stuck" in system:
            questions = []
            for line in user.splitlines():
                if ":" not in line or not line.split(":")[0].strip().isdigit():
                    continue
                pid = int(line.split(":")[0])
                answer = (review_answers or {}).get(pid)
                if answer is None:
                    # Default: quote the source line back — always grounded.
                    answer = line.split("—", 1)[-1].strip()[:200]
                bonus = (review_bonus or {}).get(pid)
                if bonus is None:
                    # Default: also quoted from the source — always grounded.
                    bonus = line.split("—", 1)[-1].strip()[:150]
                questions.append({
                    "id": pid, "question": f"What did page {pid} say?",
                    "answer": answer, "lies": LIES, "bonus": bonus,
                })
            return json.dumps({"questions": questions})
        return json.dumps({"questions": FRESH_QUESTIONS})

    monkeypatch.setattr(llm, "_post", fake_post)


def _add_page(client, wander_id, node, title, blurb):
    r = client.post(
        f"/api/wanders/{wander_id}/pages",
        json={"clientNodeId": node, "kind": "topic", "title": title, "blurb": blurb},
    )
    assert r.status_code == 201
    return r.get_json()["id"]


class TestQuizEndpoints:
    def test_requires_login(self, client):
        assert client.get("/api/quiz/today").status_code == 401
        assert client.post("/api/quiz/today", json={}).status_code == 401
        assert client.post("/api/quiz/answer", json={}).status_code == 401

    def test_peek_before_deal_is_empty_and_free(self, signed_in, monkeypatch):
        calls = []
        _stub_quiz_llm(monkeypatch, calls=calls)
        r = signed_in.get("/api/quiz/today")
        assert r.status_code == 200
        body = r.get_json()
        assert body["questions"] is None and body["streak"] == 0
        assert calls == []

    def test_deal_all_fresh_when_no_trail(self, signed_in, monkeypatch):
        calls = []
        _stub_quiz_llm(monkeypatch, calls=calls)
        r = signed_in.post("/api/quiz/today", json={"level": 4})
        assert r.status_code == 200
        body = r.get_json()
        assert body["level"] == 4
        qs = body["questions"]
        assert len(qs) == quiz.DECK_SIZE
        assert all(q["source"] == "fresh" for q in qs)
        assert [q["qnum"] for q in qs] == list(range(quiz.DECK_SIZE))
        assert all(q["answered"] is False for q in qs)
        # Every question is multiple choice: four options, truth where the
        # index says, and not always in first position (the server shuffles).
        assert all(len(q["options"]) == 4 for q in qs)
        assert all(q["options"][q["answerIndex"]].startswith("Because of mechanism") for q in qs)
        assert any(q["answerIndex"] != 0 for q in qs)
        # The right-answer prize rides along on every fresh question.
        assert all(q["bonus"] for q in qs)
        assert len(calls) == 2  # fresh + fact-check; no pages, no review call

        # Dealt once: the second ask replays the cached deck, no generation.
        r = signed_in.post("/api/quiz/today", json={"level": 1})
        assert r.get_json()["level"] == 4  # the dial waits for tomorrow
        assert len(calls) == 2

    def test_deal_mixes_review_and_drops_ungrounded_answers(self, signed_in, monkeypatch):
        w = signed_in.post("/api/wanders", json={}).get_json()["id"]
        good = _add_page(
            signed_in, w, 1, "The Maillard reaction",
            "Browning food is a cascade of reactions between amino acids and sugars above 140 °C.",
        )
        bad = _add_page(
            signed_in, w, 2, "The Antikythera mechanism",
            "A geared bronze device from ancient Greece that predicted eclipses decades ahead.",
        )
        _stub_quiz_llm(
            monkeypatch,
            review_answers={bad: "Napoleon took it to Paris after the revolution."},
        )
        r = signed_in.post("/api/quiz/today", json={"level": 3})
        assert r.status_code == 200
        qs = r.get_json()["questions"]
        review = [q for q in qs if q["source"] == "review"]
        # The grounded true option survives; the invented one is dropped, and
        # the fresh half fills the deck back to size.
        assert [q["pageId"] for q in review] == [good]
        assert review[0]["topic"] == "The Maillard reaction"
        assert len(review[0]["options"]) == 4
        assert "amino acids" in review[0]["options"][review[0]["answerIndex"]]
        assert review[0]["bonus"]  # quoted from the source → kept
        assert len(qs) == quiz.DECK_SIZE

    def test_ungrounded_review_bonus_dropped_question_kept(self, signed_in, monkeypatch):
        w = signed_in.post("/api/wanders", json={}).get_json()["id"]
        pid = _add_page(
            signed_in, w, 1, "The Maillard reaction",
            "Browning food is a cascade of reactions between amino acids and sugars above 140 °C.",
        )
        _stub_quiz_llm(
            monkeypatch,
            review_bonus={pid: "Napoleon reportedly loved browned onions at Austerlitz."},
        )
        qs = signed_in.post("/api/quiz/today", json={}).get_json()["questions"]
        review = [q for q in qs if q["source"] == "review"]
        # An invented garnish is cut; the verified question still serves.
        assert [q["pageId"] for q in review] == [pid]
        assert review[0]["bonus"] is None

    def test_fact_check_drops_caught_questions(self, signed_in, monkeypatch):
        """The blind checker's verdicts bite: a question it finds no true
        option for (the keyed answer is wrong) and a giveaway both leave the
        deck; the survivors renumber cleanly."""
        _stub_quiz_llm(monkeypatch, verify_response={"checks": [
            {"n": 1, "truth": "none", "giveaway": False},
            {"n": 2, "truth": "A", "giveaway": True},
        ]})
        qs = signed_in.post("/api/quiz/today", json={}).get_json()["questions"]
        assert len(qs) == quiz.DECK_SIZE - 2
        assert [q["qnum"] for q in qs] == list(range(quiz.DECK_SIZE - 2))

    def test_fact_check_failure_ships_the_deck_unchecked(self, signed_in, monkeypatch):
        """A dead or babbling checker never costs the user their quiz."""
        _stub_quiz_llm(monkeypatch, verify_response={"nonsense": True})
        qs = signed_in.post("/api/quiz/today", json={}).get_json()["questions"]
        assert len(qs) == quiz.DECK_SIZE

    def test_grade_merge_regrade_and_streak(self, signed_in, monkeypatch):
        _stub_quiz_llm(monkeypatch)
        body = signed_in.post("/api/quiz/today", json={}).get_json()
        day = body["day"]

        r = signed_in.post("/api/quiz/answer", json={"day": day, "qnum": 0, "correct": True})
        assert r.status_code == 200 and r.get_json()["streak"] == 1

        merged = signed_in.get("/api/quiz/today").get_json()["questions"]
        assert merged[0]["answered"] is True and merged[0]["correct"] is True
        assert merged[1]["answered"] is False

        # Self-grading allows second thoughts: the regrade replaces, not stacks.
        signed_in.post("/api/quiz/answer", json={"day": day, "qnum": 0, "correct": False})
        merged = signed_in.get("/api/quiz/today").get_json()["questions"]
        assert merged[0]["correct"] is False

    def test_grading_needs_a_dealt_deck_and_sane_input(self, signed_in, monkeypatch):
        _stub_quiz_llm(monkeypatch)
        r = signed_in.post("/api/quiz/answer", json={"day": "2020-01-01", "qnum": 0, "correct": True})
        assert r.status_code == 404
        day = signed_in.post("/api/quiz/today", json={}).get_json()["day"]
        r = signed_in.post("/api/quiz/answer", json={"day": day, "qnum": 99, "correct": True})
        assert r.status_code == 404
        r = signed_in.post("/api/quiz/answer", json={"day": day, "qnum": 0, "correct": "yes"})
        assert r.status_code == 400

    def test_quizzed_pages_rotate_out_of_review(self, signed_in, monkeypatch):
        """A page already graded isn't re-picked while unquizzed pages wait —
        checked through pick_review_pages against the real tables."""
        from curio.db import query

        w = signed_in.post("/api/wanders", json={}).get_json()["id"]
        first = _add_page(
            signed_in, w, 1, "First page",
            "A perfectly serviceable blurb, long enough to question somebody on later.",
        )
        _stub_quiz_llm(monkeypatch)
        body = signed_in.post("/api/quiz/today", json={}).get_json()
        review_q = next(q for q in body["questions"] if q["source"] == "review")
        assert review_q["pageId"] == first
        signed_in.post(
            "/api/quiz/answer", json={"day": body["day"], "qnum": review_q["qnum"], "correct": True}
        )
        with signed_in.application.app_context():
            rows = query("SELECT page_id FROM quiz_answers WHERE page_id IS NOT NULL")
            assert {r["page_id"] for r in rows} == {first}


class TestQuizDay:
    """The deck turns at the *user's* midnight, not UTC's."""

    def test_deck_size_is_five(self):
        assert quiz.DECK_SIZE == 5

    def test_day_runs_on_the_users_saved_zone(self, signed_in, monkeypatch):
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo

        from curio.db import execute, query

        _stub_quiz_llm(monkeypatch)
        # Kiritimati (UTC+14) and American Samoa (UTC-11) are 25 hours apart:
        # whatever the wall clock says, at least one of them disagrees with
        # UTC about the date — so this test bites at any hour it runs.
        with signed_in.application.app_context():
            uid = query("SELECT id FROM users", one=True)["id"]
            execute(
                "INSERT INTO email_prefs (user_id, enabled, send_hour, timezone, unsub_token) "
                "VALUES (?, 0, 20, 'Pacific/Kiritimati', 'tok') "
                "ON CONFLICT(user_id) DO UPDATE SET timezone = 'Pacific/Kiritimati'",
                (uid,),
            )
        now = datetime.now(timezone.utc)
        expected = now.astimezone(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        assert signed_in.get("/api/quiz/today").get_json()["day"] == expected

        with signed_in.application.app_context():
            execute("UPDATE email_prefs SET timezone = 'Pacific/Pago_Pago'")
        expected = now.astimezone(ZoneInfo("Pacific/Pago_Pago")).strftime("%Y-%m-%d")
        assert signed_in.get("/api/quiz/today").get_json()["day"] == expected

    def test_no_prefs_row_falls_to_default_tz(self, signed_in):
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo

        tz = signed_in.application.config["DEFAULT_TZ"]
        expected = datetime.now(timezone.utc).astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d")
        assert signed_in.get("/api/quiz/today").get_json()["day"] == expected

    def test_device_zone_rides_the_peek_and_sticks(self, signed_in):
        """?tz= is the device's own clock: the day follows it immediately, and
        it is remembered — so the overnight pre-dealer runs on the same
        midnight the phone will ask about."""
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo

        from curio.db import query

        now = datetime.now(timezone.utc)
        expected = now.astimezone(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        r = signed_in.get("/api/quiz/today?tz=Pacific/Kiritimati")
        assert r.get_json()["day"] == expected
        with signed_in.application.app_context():
            row = query("SELECT timezone FROM email_prefs", one=True)
            assert row["timezone"] == "Pacific/Kiritimati"
        # The remembered zone now serves even a peek that doesn't say.
        assert signed_in.get("/api/quiz/today").get_json()["day"] == expected

    def test_invalid_device_zone_changes_nothing(self, signed_in):
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo

        tz = signed_in.application.config["DEFAULT_TZ"]
        expected = datetime.now(timezone.utc).astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d")
        r = signed_in.get("/api/quiz/today?tz=Definitely/Fake")
        assert r.get_json()["day"] == expected

    def test_quiz_json_is_never_cached(self, signed_in):
        """A stale cached "today" is yesterday's quiz on this morning's phone:
        every API JSON answer forbids storing."""
        r = signed_in.get("/api/quiz/today")
        assert r.headers.get("Cache-Control") == "no-store"


class TestQuizLevelDial:
    def test_requires_login(self, client):
        assert client.post("/api/quiz/level", json={"level": 3}).status_code == 401

    def test_rejects_off_dial_values(self, signed_in):
        assert signed_in.post("/api/quiz/level", json={"level": 9}).status_code == 400
        assert signed_in.post("/api/quiz/level", json={"level": "4"}).status_code == 400

    def test_dial_persists_for_the_pre_dealer(self, signed_in):
        from curio.db import query

        assert signed_in.post("/api/quiz/level", json={"level": 5}).status_code == 200
        with signed_in.application.app_context():
            assert query("SELECT quiz_level FROM users", one=True)["quiz_level"] == 5

    def test_manual_deal_also_records_the_dial(self, signed_in, monkeypatch):
        from curio.db import query

        _stub_quiz_llm(monkeypatch)
        signed_in.post("/api/quiz/today", json={"level": 4})
        with signed_in.application.app_context():
            assert query("SELECT quiz_level FROM users", one=True)["quiz_level"] == 4


class TestDealQuizzesCron:
    """The pre-dealer: a fresh deck waiting before the user wakes."""

    def _make_recent_quizzer(self, app, uid):
        """A recent deck row marks the user an active quizzer with a hole
        where today's deck should be. Dated three days back: a local "today"
        is never more than one calendar day from UTC's, so this can't collide
        with the day the pre-dealer is about to fill, at any hour."""
        from curio.db import execute

        with app.app_context():
            execute(
                "INSERT INTO quiz_decks (user_id, day, level, deck_json) "
                "VALUES (?, date('now', '-3 day'), 3, '{\"questions\": []}')",
                (uid,),
            )

    def test_pre_deals_for_recent_quizzers(self, signed_in, monkeypatch):
        from curio.db import query

        app = signed_in.application
        with app.app_context():
            uid = query("SELECT id FROM users", one=True)["id"]
        self._make_recent_quizzer(app, uid)
        _stub_quiz_llm(monkeypatch)

        out = app.test_cli_runner().invoke(args=["deal-quizzes"]).output
        assert "dealt=1" in out and "failed=0" in out

        body = signed_in.get("/api/quiz/today").get_json()
        assert body["questions"] is not None
        assert len(body["questions"]) == quiz.DECK_SIZE
        # The cron used the stored/last level and charged no user quota.
        assert body["level"] == 3
        with app.app_context():
            assert not query("SELECT * FROM usage_counters WHERE subject LIKE 'user:%'")

    def test_skips_dealt_dormant_and_respects_the_dial(self, signed_in, monkeypatch):
        from curio.db import query

        app = signed_in.application
        with app.app_context():
            uid = query("SELECT id FROM users", one=True)["id"]
        self._make_recent_quizzer(app, uid)
        signed_in.post("/api/quiz/level", json={"level": 5})
        _stub_quiz_llm(monkeypatch)

        runner = app.test_cli_runner()
        assert "dealt=1" in runner.invoke(args=["deal-quizzes"]).output
        assert signed_in.get("/api/quiz/today").get_json()["level"] == 5
        # Second run the same day: the deck is there, nothing is re-dealt.
        assert "dealt=0 skipped=1" in runner.invoke(args=["deal-quizzes"]).output

    def test_never_quizzed_users_are_not_dealt_for(self, signed_in, monkeypatch):
        _stub_quiz_llm(monkeypatch)
        out = signed_in.application.test_cli_runner().invoke(args=["deal-quizzes"]).output
        assert "dealt=0 skipped=0 failed=0" in out
        assert signed_in.get("/api/quiz/today").get_json()["questions"] is None

    def test_generation_failure_is_counted_not_fatal(self, signed_in, monkeypatch):
        from curio.db import query
        from curio import llm as _llm

        app = signed_in.application
        with app.app_context():
            uid = query("SELECT id FROM users", one=True)["id"]
        self._make_recent_quizzer(app, uid)

        def dead_post(*a, **k):
            raise _llm.LLMError("every model is down")

        monkeypatch.setattr(_llm, "_post", dead_post)
        out = app.test_cli_runner().invoke(args=["deal-quizzes"]).output
        assert "failed=1" in out
        assert signed_in.get("/api/quiz/today").get_json()["questions"] is None
