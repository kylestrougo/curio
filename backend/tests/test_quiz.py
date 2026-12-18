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


def _stub_quiz_llm(monkeypatch, review_answers=None, review_bonus=None, calls=None):
    """Answer review prompts by echoing each page's own source text as the
    true option (so the grounding check passes or fails exactly as the test
    dictates), and fresh prompts with a canned list."""

    def fake_post(model, system, user, *a, **k):
        if calls is not None:
            calls.append(system)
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
        assert len(calls) == 1  # no pages, no review call

        # Dealt once: the second ask replays the cached deck, no generation.
        r = signed_in.post("/api/quiz/today", json={"level": 1})
        assert r.get_json()["level"] == 4  # the dial waits for tomorrow
        assert len(calls) == 1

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
