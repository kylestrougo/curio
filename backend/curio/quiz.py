"""Daily quiz: the pure helpers behind the /api/quiz endpoints.

Deck *composition* lives here where it can be tested without a network or a
database row: which pages the review half draws from, how a review answer is
verified against its source, how the fresh half spreads across realms, and
how a run of quiz days becomes a streak. The endpoint glue (gates, generate
calls, SQL) stays in api.py with its siblings.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from .prompts import label_key
from .realms import REALMS

DECK_SIZE = 5
REVIEW_MAX = 2

# Review sources shorter than this can't carry a question worth asking.
MIN_SOURCE_CHARS = 40

# ── review half ─────────────────────────────────────────────────────────

_TERM_MARK_RE = re.compile(r"\[\[|\]\]")


def review_source_text(row, cap: int = 700) -> str:
    """The text a review question may draw on: the blurb, the first deeper
    paragraph (term markers stripped — they're client syntax, not prose), and
    the user's own first follow-up Q&A. Capped so four of these plus the
    prompt stay well inside a small model's attention."""
    parts = [str(row["blurb"] or "").strip()]
    try:
        more = json.loads(row["more_json"] or "[]")
    except (TypeError, ValueError):
        more = []
    if more and isinstance(more[0], str):
        parts.append(_TERM_MARK_RE.sub("", more[0]).strip())
    try:
        qa = json.loads(row["qa_json"] or "[]")
    except (TypeError, ValueError):
        qa = []
    if qa and isinstance(qa[0], dict):
        q, a = str(qa[0].get("q") or "").strip(), str(qa[0].get("a") or "").strip()
        if q and a:
            parts.append(f"The user asked: {q} — {_TERM_MARK_RE.sub('', a)}")
    return " ".join(p for p in parts if p)[:cap]


def pick_review_pages(rows, quizzed_ids: set, count: int = REVIEW_MAX) -> list:
    """Which of the user's pages get quizzed today.

    Unquizzed pages first, oldest first — the page most at risk of being
    forgotten is the one read longest ago and never tested. Only when the
    unquizzed run out does the rotation come back around, again oldest
    first. Duplicate titles (the same door opened on two wanders) count
    once. Rows arrive ordered by id ascending."""
    fresh_picks, seen_titles = [], set()
    revisit = []
    for row in rows:
        key = label_key(row["title"])
        if not key or key in seen_titles:
            continue
        if len(str(row["blurb"] or "").strip()) < MIN_SOURCE_CHARS:
            continue
        seen_titles.add(key)
        (revisit if row["id"] in quizzed_ids else fresh_picks).append(row)
    picked = fresh_picks[:count]
    if len(picked) < count:
        picked += revisit[: count - len(picked)]
    return picked


# Small words carry no meaning worth matching; everything else in the answer
# should trace back to the source.
_STOP = frozenset(
    "the a an and or but of to in on at for from with by as is are was were be been "
    "being it its this that these those they them their there then than has have had "
    "do does did not no so if into over under about after before while which who whom "
    "what when where why how all any both each few more most other some such only own "
    "same very can will just also because between during through".split()
)

_WORD_RE = re.compile(r"[a-z0-9']+")


def _content_words(text: str) -> set[str]:
    return {
        w
        for w in _WORD_RE.findall(str(text).lower().replace("’", "'"))
        if len(w) > 2 and w not in _STOP
    }


def answer_grounded(answer: str, source: str, threshold: float = 0.55) -> bool:
    """Does the answer live in the source text?

    A strict substring test punishes legitimate paraphrase, so this checks
    word overlap instead: most of the answer's content words must appear in
    the source. An answer that fails is an answer the model brought from
    outside the text — exactly what a review question must never do — and
    the question is dropped, not served."""
    words = _content_words(answer)
    if not words:
        return False
    hits = sum(1 for w in words if w in _content_words(source))
    return hits / len(words) >= threshold


# ── multiple choice ─────────────────────────────────────────────────────


def compose_mc(answer: str, lies: list, rng) -> tuple[list[str], int] | None:
    """One true answer + invented lies → a shuffled option list.

    The server shuffles because models put the truth first with suspicious
    regularity — an unshuffled quiz is solvable by position. Options that
    collapse to the same label (a lie restating the answer, or two lies
    alike) are dropped; fewer than three survivors means the question isn't
    multiple choice any more, so the caller drops it entirely."""
    answer = str(answer).strip()
    if not answer:
        return None
    options, seen = [answer], {label_key(answer)}
    for lie in lies if isinstance(lies, list) else []:
        lie = str(lie).strip()
        key = label_key(lie)
        if lie and key and key not in seen:
            seen.add(key)
            options.append(lie)
        if len(options) == 4:
            break
    if len(options) < 3:
        return None
    rng.shuffle(options)
    return options, options.index(answer)


# ── the fact-check pass ─────────────────────────────────────────────────

_TRUTH_LETTERS = "ABCD"


def apply_verification(questions: list, checks) -> list:
    """Drop the questions the fact-check call caught.

    `checks` is the checker's verdict list: for deck position n (1-based),
    which lettered option is actually true — or "none" when no option is —
    plus a giveaway flag for questions that answer themselves. A question
    is dropped when the checker, answering blind, lands on a different
    option than the deck keys (either the keyed answer is wrong or the
    question is too ambiguous to serve), when it finds no true option at
    all, or when the question is a giveaway. Anything the checker didn't
    rule on, or ruled on unintelligibly, is kept — the checker is a guard,
    not a gate. A verdict that rejects the whole deck is distrusted
    wholesale (a checker gone mad is likelier than every question being
    wrong at once) and the deck ships as built."""
    by_n = {}
    for c in checks if isinstance(checks, list) else []:
        if not isinstance(c, dict):
            continue
        try:
            by_n[int(c.get("n"))] = c
        except (TypeError, ValueError):
            continue
    kept = []
    for i, q in enumerate(questions):
        c = by_n.get(i + 1)
        if c is None:
            kept.append(q)
            continue
        truth = str(c.get("truth") or "").strip().upper()
        if truth.startswith("NONE"):
            continue
        idx = _TRUTH_LETTERS.find(truth[:1]) if truth else -1
        if 0 <= idx < len(q["options"]) and idx != q["answerIndex"]:
            continue
        if str(c.get("giveaway")).strip().lower() in ("true", "yes", "1"):
            continue
        kept.append(q)
    return kept or list(questions)


# ── fresh half ──────────────────────────────────────────────────────────


def balance_realms(counts: dict[str, int], count: int, rng) -> list[str]:
    """The realms today's fresh questions draw from: the least-quizzed first,
    ties shuffled so two equally-untouched realms alternate across days. More
    questions than realms cycles the ordering."""
    ordered = sorted(REALMS, key=lambda r: (counts.get(r, 0), rng.random()))
    return [ordered[i % len(ordered)] for i in range(count)]


def past_fresh_topics(deck_rows, cap: int = 40) -> list[str]:
    """Fresh topics from recent decks, newest first — the exclude list that
    keeps the quiz from circling back to Tuesday's questions."""
    out, seen = [], set()
    for row in deck_rows:
        try:
            deck = json.loads(row["deck_json"])
        except (TypeError, ValueError):
            continue
        for q in deck.get("questions", []):
            topic = str(q.get("topic") or "").strip()
            key = label_key(topic)
            if q.get("source") == "fresh" and topic and key not in seen:
                seen.add(key)
                out.append(topic)
                if len(out) >= cap:
                    return out
    return out


# ── streak ──────────────────────────────────────────────────────────────


def streak_days(days: list[str], today: str) -> int:
    """Consecutive quiz days ending today or yesterday.

    `days` is the distinct YYYY-MM-DD days the user answered anything, any
    order. A streak the user hasn't extended *yet* today still stands (it
    would read as broken at breakfast otherwise); two days of silence ends
    it."""
    have = set(days)
    anchor = date.fromisoformat(today)
    if today not in have:
        anchor -= timedelta(days=1)
        if anchor.isoformat() not in have:
            return 0
    run = 0
    while anchor.isoformat() in have:
        run += 1
        anchor -= timedelta(days=1)
    return run
