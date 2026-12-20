"""The app's own API: generation, then persistence.

Generation endpoints are intent-based rather than a `{system, user}` passthrough
— see docs/API.md for why. They all funnel into one `llm.generate()`.
"""
from __future__ import annotations

import json
import logging
import random
import re
from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, request, send_file, stream_with_context
from flask_login import current_user, login_required

from . import email_, pagecache, plates, prompts, quiz, seedpool, wiki
from .realms import REALMS, REALM_DOMAINS, REGION_REALM, valid_realm, valid_region
from .db import execute, get_db, query
from .llm import LLMError, generate, generate_stream, generate_stream_events
from .ratelimit import check_and_count_generation, refund_generation

log = logging.getLogger(__name__)
bp = Blueprint("api", __name__, url_prefix="/api")

VALID_KINDS = {"fact", "question", "topic"}
VALID_MOODS = frozenset(prompts.MOODS)
VALID_MOVES = frozenset(prompts.MOVES)


def valid_mood(value) -> str | None:
    """The mascot director's pick, or None for anything off-menu."""
    return value if isinstance(value, str) and value in VALID_MOODS else None


def valid_move(value) -> str | None:
    """The director's entrance pick — same contract as valid_mood."""
    return value if isinstance(value, str) and value in VALID_MOVES else None



MAX_PATH_STEPS = 4        # unbounded history slows every deep tap
MAX_SAID_CHARS = 4000     # keep the prompt bounded no matter how deep the page goes
MAX_TEXT_IN = 500         # any single user-supplied string


# ── helpers ─────────────────────────────────────────────────────────────


def _err(code: str, message: str, status: int):
    return jsonify({"error": code, "message": message}), status


def _body() -> dict:
    return request.get_json(silent=True) or {}


def _clean_text(value, limit: int = MAX_TEXT_IN) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _clean_list(value, limit: int = 20, item_limit: int = MAX_TEXT_IN) -> list[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value[:limit]:
        text = _clean_text(item, item_limit)
        if text:
            out.append(text)
    return out


# A label that opens by naming its own kind: "Fact: …", "Question — …",
# "Topic:…", "Path: …". The dash variants show up too.
_TYPE_PREFIX = re.compile(r"^(fact|question|topic|path)\s*[:\-–—]\s*", re.IGNORECASE)


def _normalise_buttons(raw, limit: int = 5) -> list[dict]:
    """Free models are loose about the button shape. Coerce it into ours."""
    buttons = []
    if not isinstance(raw, list):
        return buttons
    for item in raw[:limit]:
        if isinstance(item, str):
            label, kind = item, "topic"
        elif isinstance(item, dict):
            label = item.get("label") or item.get("text") or item.get("title") or ""
            kind = item.get("type") or item.get("kind") or "topic"
        else:
            continue
        label = _clean_text(label, 160)
        # Some models write the type into the label on top of the type field
        # ("Fact: Names retire after deadly storms"), doubling the badge the
        # user already sees. Strip the prefix and let it stand as the type
        # hint it was — the phrasing rules below still have the final say.
        m = _TYPE_PREFIX.match(label)
        while m:
            label = label[m.end():]
            kind = {"path": "topic"}.get(m.group(1).lower(), m.group(1).lower())
            m = _TYPE_PREFIX.match(label)
        if not label:
            continue
        # A model sometimes copies a worked example straight out of its own
        # instructions ("The woman who mapped the ocean floor" as a path on a
        # cooking page). Those labels can never be legitimate output.
        if prompts.label_key(label) in prompts.EXAMPLE_LABELS:
            continue
        kind = kind if kind in VALID_KINDS else "topic"
        # The badge the user sees is this field verbatim, and the one shape
        # rule a machine can hold the model to is the question mark: a label
        # that asks is a question whatever the model typed it, and a
        # "question" that doesn't ask is just a topic.
        if label.endswith("?"):
            kind = "question"
        elif kind == "question":
            kind = "topic"
        buttons.append({"label": label, "type": kind})
    return buttons


def _normalise_terms(raw, blurb: str, title: str = "", limit: int = 4) -> list[str]:
    """Key terms the blurb mentions, kept only if the blurb really says them.

    The verbatim check is the anti-hallucination guard: a term the model
    invented that isn't in its own prose can't be linked, so it's dropped.
    """
    if not isinstance(raw, list):
        return []
    haystack = blurb.lower()
    seen = set()
    terms = []
    for item in raw:
        term = _clean_text(item, 80) if isinstance(item, str) else ""
        key = term.lower()
        if not term or key in seen or key not in haystack:
            continue
        if title and key == title.strip().lower():
            continue  # linking the page to itself helps nobody
        seen.add(key)
        terms.append(term)
        if len(terms) >= limit:
            break
    return terms


def _normalise_seeds(raw) -> list[dict]:
    # Seeds allow up to 8 per request; the page-button cap of 5 was silently
    # trimming any bigger hand (a count=6 call really did return 5).
    return _normalise_buttons(raw, limit=8) if isinstance(raw, list) else []


def drop_excluded(seeds: list[dict], exclude: list[str]) -> list[dict]:
    """Enforce the exclude list the prompt only politely requests.

    Models ignore "Excluded (already shown)" often enough that repeats were
    sailing straight back to the home screen — the client sends the list, the
    prompt carries it, and nothing checked the answer against it until here.
    """
    taken = {prompts.label_key(x) for x in exclude}
    return [s for s in seeds if prompts.label_key(s["label"]) not in taken]


def drop_restatements(seeds: list[dict], topics: list[str]) -> list[dict]:
    """A saved interest can never BE a door, no matter what the model says."""

    def norm(s: str) -> str:
        s = s.strip().lower().rstrip(".!?")
        return s[4:] if s.startswith("the ") else s

    banned = {norm(t) for t in topics}
    return [s for s in seeds if norm(s["label"]) not in banned]


def spread_interests(raw, topics: list[str], exclude: list[str], require_spread: bool = False) -> list[dict]:
    """Normalise interest-anchored seeds and deal them fairly across interests.

    The prompt deals one interest per door, but small models latch onto the
    first listed interest however firmly the pairing is worded — and the user
    learns that the row (or the evening email) only ever reflects their "top"
    topic. Each door echoes the interest it grew from; here the doors are
    interleaved round-robin across distinct interests, so the front of the
    list — all the client ever shows at once — spans them. With
    `require_spread`, a multi-interest user whose hand echoes a single
    interest is rejected outright, walking the chain to the next model. Doors
    with no usable echo go to the back rather than out: a model that drops
    the field still serves, just without the fairness guarantee. The echo
    itself never leaves this function — the wire carries only labels, and the
    interests stay where the user put them.
    """
    if not isinstance(raw, list):
        return []
    by_key = {prompts.label_key(t): t for t in topics}
    pairs: list[tuple[dict, str | None]] = []
    for item in raw[:8]:
        norm = _normalise_buttons([item], limit=1)
        if not norm:
            continue
        interest = None
        if isinstance(item, dict):
            echoed = item.get("interest") or item.get("anchor") or item.get("topic")
            if isinstance(echoed, str):
                interest = by_key.get(prompts.label_key(echoed))
        pairs.append((norm[0], interest))

    kept = {
        prompts.label_key(s["label"])
        for s in drop_excluded(drop_restatements([s for s, _ in pairs], topics), exclude)
    }
    pairs = [(s, i) for s, i in pairs if prompts.label_key(s["label"]) in kept]

    matched = {i for _, i in pairs if i is not None}
    if require_spread and len(topics) >= 2 and len(pairs) >= 2 and matched and len(matched) < 2:
        return []

    buckets: dict[str, list[dict]] = {}
    tail: list[dict] = []
    for s, i in pairs:
        (tail if i is None else buckets.setdefault(i, [])).append(s)
    hand: list[dict] = []
    queues = [b for b in buckets.values()]
    while queues:
        nxt = []
        for q in queues:
            hand.append(q.pop(0))
            if q:
                nxt.append(q)
        queues = nxt
    hand.extend(tail)
    return hand


def _gate():
    """Shared rate-limit gate for every generation endpoint."""
    allowed, message = check_and_count_generation()
    if not allowed:
        return _err("quota", message, 429)
    return None


def _generate(system: str, user: str, intent: str, validate=None):
    try:
        return generate(system, user, intent=intent, validate=validate), None
    except LLMError as exc:
        log.error("generation failed for %s: %s", intent, exc)
        # The gate charged up front and the caller got nothing for the unit;
        # give it back, exactly as the stream endpoints do. The client quietly
        # retries these failures — without the refund each retry would eat
        # quota, and a user near the cap would see the quota message for what
        # was really a model outage.
        refund_generation()
        return None, _err(
            "generation_failed",
            "That door didn't open. Every model in the chain came back empty.",
            502,
        )


def _has_text(key: str):
    """Validator: the reply carries a non-empty string under `key`."""
    return lambda parsed: isinstance(parsed.get(key), str) and parsed[key].strip()


# ── generation ──────────────────────────────────────────────────────────


@bp.post("/seeds")
def seeds():
    if (blocked := _gate()):
        return blocked
    data = _body()
    count = data.get("count", 4)
    count = count if isinstance(count, int) and 1 <= count <= 8 else 4
    # Deliberately roomier than the other endpoints' exclude lists. This one is
    # the only thing stopping a long session being served the same doors twice,
    # and 20 labels stopped covering that once the client started remembering
    # everything it had dealt. (Raised again to 80 when the client's dealt
    # memory grew — a trimmed list is an invitation to repeat the trimmed part.)
    exclude = _clean_list(data.get("exclude"), limit=80, item_limit=160)
    # The atlas's "open doors in this territory": same dealing, narrower map.
    # A region narrows further still — one domain, cycled to fill the hand.
    realm = valid_realm(data.get("realm"))
    region = valid_region(data.get("region"))
    if region:
        domains = [region]
    elif realm:
        domains = REALM_DOMAINS[realm]
    else:
        domains = None

    system, user = prompts.seeds(count, exclude, domains=domains)
    # Inside validate so a hand that is nothing but repeats makes the chain
    # try the next model instead of 502ing on the first one's say.
    parsed, error = _generate(
        system, user, "seeds",
        validate=lambda p: drop_excluded(_normalise_seeds(p.get("seeds")), exclude),
    )
    if error:
        # A territory deal is a user-visible tap with nothing behind it, so a
        # dead model chain falls back to the curated pool, narrowed to the
        # realm (the generation was already refunded inside _generate). The
        # realm-less home call keeps the 502 — that client carries its own
        # static pool and quietly retries.
        if realm:
            doors = seedpool.sample_doors(count, realm=realm, exclude=exclude)
            if doors:
                return jsonify({"seeds": doors})
        return error

    result = drop_excluded(_normalise_seeds(parsed.get("seeds")), exclude)
    if not result:
        return _err("generation_failed", "No doors came back. Try again.", 502)
    return jsonify({"seeds": result})


@bp.post("/seeds/topical")
@login_required
def topical_seeds():
    """Doors anchored to the user's saved interests, for the home page row.

    The topics come from email_prefs server-side — the client never sends
    them, so the wire carries only generated labels and the interests stay
    where the user put them.
    """
    row = query(
        "SELECT topics_json FROM email_prefs WHERE user_id = ?",
        (current_user.id,),
        one=True,
    )
    try:
        topics = [t for t in json.loads(row["topics_json"]) if isinstance(t, str) and t.strip()] if row else []
    except (ValueError, TypeError):
        topics = []
    if not topics:
        # Before the gate on purpose: nothing is generated for an empty topic
        # list, and quota counts generations, not requests.
        return jsonify({"seeds": []})

    if (blocked := _gate()):
        return blocked
    data = _body()
    count = data.get("count", 6)
    count = count if isinstance(count, int) and 1 <= count <= 8 else 6
    exclude = _clean_list(data.get("exclude"), limit=80, item_limit=160)

    system, user = prompts.topical_seeds(topics, exclude, count)
    # A hand that is nothing but restatements — or nothing but repeats of the
    # exclude list — is as useless as no hand at all; and a hand whose echoes
    # all name one interest when the user saved several means the model
    # latched. Both walk the chain rather than 502 on the first model's say.
    def _usable(p):
        return spread_interests(p.get("seeds"), topics, exclude, require_spread=True)

    parsed, error = _generate(system, user, "topical_seeds", validate=_usable)
    if error:
        return error

    result = _usable(parsed)
    if not result:
        return _err("generation_failed", "No doors came back. Try again.", 502)
    return jsonify({"seeds": result})


@bp.post("/page")
def page():
    data = _body()
    surprise = bool(data.get("surprise"))
    label = _clean_text(data.get("label"), 300)
    kind = data.get("kind")
    kind = kind if kind in VALID_KINDS else "topic"

    if not surprise and not label:
        return _err("bad_request", "Nothing to open.", 400)

    # Cache first, gate second — deliberately. The quota exists to protect the
    # shared free-model budget, and a cache hit spends none of it; charging
    # quota for a SQLite read would punish exactly the taps we made cheap.
    # Surprise pages skip the cache both ways: their promise is somewhere new.
    if not surprise:
        cached = pagecache.get_page(label, kind)
        if cached:
            return jsonify(cached)

    if (blocked := _gate()):
        return blocked
    path = _clean_list(data.get("path"), limit=MAX_PATH_STEPS, item_limit=200)[-MAX_PATH_STEPS:]
    exclude = _clean_list(data.get("exclude"), limit=20, item_limit=200)

    system, user = prompts.page(label, kind, path, surprise, exclude)
    parsed, error = _generate(system, user, "page", validate=_has_text("blurb"))
    if error:
        return error

    title = _clean_text(parsed.get("title"), 300) or label or "Somewhere unexpected"
    # The shuffle endpoint already refuses a door that restates its page;
    # the page's own hand deserves the same floor — a "Where to next?" that
    # points back at the page the user is reading is dead weight.
    buttons = drop_restatements(
        _normalise_buttons(parsed.get("buttons")), [title, label]
    )
    blurb = _clean_text(parsed.get("blurb"), 1200)
    if not blurb:
        return _err("generation_failed", "The page came back empty. Try again.", 502)
    terms = _normalise_terms(parsed.get("terms"), blurb, title)
    realm = valid_realm(parsed.get("realm"))
    mood = valid_mood(parsed.get("mood"))
    move = valid_move(parsed.get("move"))
    if not surprise:
        # Cached pages ignore the path context ("do not repeat recent steps"),
        # so a hit's buttons may point somewhere already visited. Accepted:
        # the page for a label is coherent from any approach, and keying on
        # path would gut the hit rate this exists for.
        pagecache.store_page(
            label, kind, title, blurb, buttons, terms, realm=realm, mood=mood, move=move
        )
    return jsonify(
        {
            "title": title,
            "blurb": blurb,
            "buttons": buttons,
            "terms": terms,
            "realm": realm,
            "mood": mood,
            "move": move,
        }
    )


@bp.post("/page/doors")
def page_doors():
    """A fresh hand of onward doors for a page already on screen — the page
    view's shuffle button. Pure generation, no cache: the whole point is
    doors the page didn't come with."""
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    # Validation before the gate: _gate() charges a quota unit, and a bad
    # request must not spend one.
    if not title:
        return _err("bad_request", "Which page?", 400)
    if (blocked := _gate()):
        return blocked
    exclude = _clean_list(data.get("exclude"), limit=80, item_limit=160)

    system, user = prompts.page_doors(title, said, exclude)

    # A hand that repeats the exclude list — or restates the page itself —
    # is as useless as no hand; let the chain try the next model rather than
    # 502 on the first one's say.
    def _usable(p):
        return drop_excluded(
            drop_restatements(_normalise_seeds(p.get("seeds")), [title]), exclude
        )

    parsed, error = _generate(system, user, "seeds", validate=_usable)
    if error:
        return error
    result = _usable(parsed)
    if not result:
        return _err("generation_failed", "No doors came back. Try again.", 502)
    return jsonify({"seeds": result[:5]})


@bp.post("/more")
def more():
    if (blocked := _gate()):
        return blocked
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    if not title:
        return _err("bad_request", "Which page?", 400)

    system, user = prompts.more(title, said)
    parsed, error = _generate(system, user, "more", validate=_has_text("more"))
    if error:
        return error
    text = _clean_text(parsed.get("more"), 2000)
    if not text:
        return _err("generation_failed", "Nothing deeper came back.", 502)
    return jsonify({"more": text})


@bp.post("/lens")
def lens():
    """A lens is "tell me more", turned: same wire shape, different angle."""
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    # Validation before the gate: _gate() charges a quota unit, and a bad
    # request must not spend one.
    if not title:
        return _err("bad_request", "Which page?", 400)
    if data.get("lens") not in prompts.LENSES:
        return _err("bad_request", "No such lens.", 400)
    if (blocked := _gate()):
        return blocked

    system, user = prompts.lens(title, said, data["lens"])
    parsed, error = _generate(system, user, "more", validate=_has_text("more"))
    if error:
        return error
    text = _clean_text(parsed.get("more"), 2000)
    if not text:
        return _err("generation_failed", "Nothing came of that look.", 502)
    return jsonify({"more": text})


@bp.post("/ask")
def ask():
    if (blocked := _gate()):
        return blocked
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    question = _clean_text(data.get("question"), 500)
    if not question:
        return _err("bad_request", "Ask something first.", 400)

    system, user = prompts.ask(title, said, question)
    parsed, error = _generate(system, user, "ask", validate=_has_text("answer"))
    if error:
        return error
    answer = _clean_text(parsed.get("answer"), 2000)
    if not answer:
        return _err("generation_failed", "That one didn't come through.", 502)
    return jsonify({"answer": answer})


class BlurbExtractor:
    """Watches JSON stream out of a model and plucks the blurb text live.

    The page prompt fixes the key order — title, blurb, buttons — so once
    `"blurb"` and its opening quote have gone past, everything up to the
    closing unescaped quote is prose the reader can start reading. This is
    strictly cosmetic: the authoritative page is parsed from the complete
    text afterwards, so when a model mangles its JSON too badly to track the
    extractor just stops emitting and the reader waits for the whole page,
    exactly as before streaming existed.

    Handles: chunk boundaries anywhere (including mid-escape), \\" and \\n
    escapes, \\uXXXX escapes (surrogate pairs included), and models that use
    curly quotes for the delimiters themselves.

    The streamed characters match the final parsed blurb exactly — leading
    whitespace is swallowed like the final `.strip()` and \\uXXXX decodes to
    the same code point json parsing yields — so the words the reader watched
    arrive don't mutate (and re-wrap) when the finished page lands.
    """

    _QUOTES = '"“”'
    _HEX = set("0123456789abcdefABCDEF")

    def __init__(self):
        self._buf = ""          # everything seen, used to find the key
        self._in_blurb = False
        self._done = False
        self._pending_escape = False
        self._u_hex = None       # collecting the 4 hex digits of \uXXXX
        self._hi_surrogate = None  # first half of a \uXXXX\uXXXX pair
        self._started = False    # a non-space character has been emitted

    def feed(self, chunk: str) -> str:
        """Consume the next raw chunk, return blurb text ready to show."""
        if self._done:
            return ""
        out = []
        for ch in chunk:
            if self._done:
                break
            if not self._in_blurb:
                self._buf += ch
                if not self._blurb_open():
                    continue
                self._in_blurb = True
                continue
            self._take(ch, out)
        return "".join(out)

    def _take(self, ch: str, out: list) -> None:
        if self._u_hex is not None:
            if ch in self._HEX:
                self._u_hex += ch
                if len(self._u_hex) == 4:
                    self._finish_unicode(out)
                return
            # Malformed \uXXXX: give back the literal characters we held,
            # then let the offending char run through the ordinary path.
            self._emit("u" + self._u_hex, out)
            self._u_hex = None
        if self._pending_escape:
            self._pending_escape = False
            if ch == "u":
                self._u_hex = ""
                return
            self._emit({"n": "\n", "t": "\t"}.get(ch, ch), out)
            return
        if ch == "\\":
            self._pending_escape = True
            return
        if ch in self._QUOTES:
            self._done = True
            return
        self._emit(ch, out)

    def _finish_unicode(self, out: list) -> None:
        code = int(self._u_hex, 16)
        self._u_hex = None
        if 0xD800 <= code <= 0xDBFF:
            # High surrogate: hold it for the low half of the pair.
            self._hi_surrogate = code
            return
        if self._hi_surrogate is not None and 0xDC00 <= code <= 0xDFFF:
            code = 0x10000 + ((self._hi_surrogate - 0xD800) << 10) + (code - 0xDC00)
        self._hi_surrogate = None
        self._emit(chr(code), out)

    def _emit(self, text: str, out: list) -> None:
        # Mirror the final page's .strip(): whitespace before the first real
        # character never hits the screen, so the streamed text starts on the
        # same character the landed page does.
        if not self._started:
            text = text.lstrip()
            if not text:
                return
            self._started = True
        out.append(text)

    def _blurb_open(self) -> bool:
        """True the moment the buffer ends at `"blurb" ... : ... "`."""
        return re.search(r'["“”]blurb["“”]\s*:\s*["“”]$', self._buf) is not None


# ── streaming variants of more/ask ──────────────────────────────────────
#
# These two intents are single prose fields, so their tokens can go straight
# to the screen. The JSON endpoints above remain the client's fallback: the
# fallback chain only operates BEFORE the first streamed token (switching
# models after bytes have shipped would splice two answers), so a mid-stream
# death surfaces as an SSE error event and the client re-asks non-streaming.


def _sse_response(system: str, user: str, intent: str) -> Response:
    def events():
        sent_any = False
        held = ""  # buffer until we know the reply doesn't open with a fence
        try:
            for chunk in generate_stream(system, user, intent):
                if not sent_any:
                    held += chunk
                    stripped = held.lstrip()
                    if not stripped:
                        continue
                    if stripped.startswith("`"):
                        # Model opened with a code fence despite the prose
                        # prompt. Hold until its line ends, then drop it.
                        if "\n" not in stripped:
                            continue
                        held = stripped.split("\n", 1)[1]
                        if not held.strip():
                            continue
                    else:
                        held = stripped
                    sent_any = True
                    yield f"data: {json.dumps(held)}\n\n"
                    continue
                yield f"data: {json.dumps(chunk)}\n\n"
            if not sent_any:
                # The reader got nothing for their quota unit; give it back.
                # The client's very next move is the non-streaming fallback,
                # which charges afresh — without the refund a failed question
                # costs double, and a user at the cap sees the quota message
                # for what was really a model failure.
                refund_generation()
                yield f"event: error\ndata: {json.dumps('Nothing came back.')}\n\n"
                return
            yield "event: done\ndata: {}\n\n"
        except LLMError as exc:
            log.error("stream failed for %s: %s", intent, exc)
            refund_generation()
            yield f"event: error\ndata: {json.dumps('That answer broke off.')}\n\n"

    return Response(
        # stream_with_context: the generator runs while the response is being
        # consumed, after the view returned — without this, current_app and
        # the per-request DB connection are gone by the first chunk.
        stream_with_context(events()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Tells buffering proxies to pass chunks through as they come.
            "X-Accel-Buffering": "no",
        },
    )


@bp.post("/more/stream")
def more_stream():
    if (blocked := _gate()):
        return blocked
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    if not title:
        return _err("bad_request", "Which page?", 400)
    system, user = prompts.more_prose(title, said)
    return _sse_response(system, user, "more")


@bp.post("/lens/stream")
def lens_stream():
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    if not title:
        return _err("bad_request", "Which page?", 400)
    if data.get("lens") not in prompts.LENSES:
        return _err("bad_request", "No such lens.", 400)
    if (blocked := _gate()):
        return blocked
    system, user = prompts.lens_prose(title, said, data["lens"])
    return _sse_response(system, user, "more")


@bp.post("/ask/stream")
def ask_stream():
    if (blocked := _gate()):
        return blocked
    data = _body()
    title = _clean_text(data.get("title"), 300)
    said = _clean_text(data.get("said"), MAX_SAID_CHARS)
    question = _clean_text(data.get("question"), 500)
    if not question:
        return _err("bad_request", "Ask something first.", 400)
    system, user = prompts.ask_prose(title, said, question)
    return _sse_response(system, user, "ask")


@bp.post("/page/stream")
def page_stream():
    """Streaming door-open: blurb words as they're written, full page at done.

    The page stays structured JSON on the wire from the model; the
    BlurbExtractor forwards just the blurb's characters as they stream, and
    the complete text is then parsed with the same tolerant path as
    /api/page. Cache and quota semantics are identical to /api/page — a
    cache hit is a single immediate done event and costs nothing.
    """
    data = _body()
    surprise = bool(data.get("surprise"))
    label = _clean_text(data.get("label"), 300)
    kind = data.get("kind")
    kind = kind if kind in VALID_KINDS else "topic"

    if not surprise and not label:
        return _err("bad_request", "Nothing to open.", 400)

    if not surprise:
        cached = pagecache.get_page(label, kind)
        if cached:
            return Response(
                f"event: done\ndata: {json.dumps(cached)}\n\n",
                mimetype="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    if (blocked := _gate()):
        return blocked
    path = _clean_list(data.get("path"), limit=MAX_PATH_STEPS, item_limit=200)[-MAX_PATH_STEPS:]
    exclude = _clean_list(data.get("exclude"), limit=20, item_limit=200)
    system, user = prompts.page(label, kind, path, surprise, exclude)

    def events():
        extractor = BlurbExtractor()
        raw_parts = []
        try:
            for kind_, payload in generate_stream_events(system, user, "page"):
                if kind_ == "status":
                    # The chain moved on to another model. Just the attempt
                    # number crosses the wire — the client turns it into a
                    # caption; model names stay server-side.
                    yield f"event: status\ndata: {json.dumps(payload)}\n\n"
                    continue
                raw_parts.append(payload)
                text = extractor.feed(payload)
                if text:
                    yield f"data: {json.dumps(text)}\n\n"
        except LLMError as exc:
            log.error("page stream failed: %s", exc)
            # No page reached the reader; give the quota unit back. The
            # client's next move is the non-streaming fallback, which charges
            # afresh — without this a failed door cost double.
            refund_generation()
            yield f"event: error\ndata: {json.dumps('That door did not open.')}\n\n"
            return

        # The streamed blurb was cosmetic; this parse is the real page.
        from .llm import parse_json_loose

        try:
            parsed = parse_json_loose("".join(raw_parts))
        except ValueError:
            refund_generation()
            yield f"event: error\ndata: {json.dumps('The page came back scrambled. Try again.')}\n\n"
            return
        title = _clean_text(parsed.get("title"), 300) or label or "Somewhere unexpected"
        # Same floor as the non-streaming page: no door that restates the
        # page the user is already reading.
        buttons = drop_restatements(
            _normalise_buttons(parsed.get("buttons")), [title, label]
        )
        blurb = _clean_text(parsed.get("blurb"), 1200)
        if not blurb:
            refund_generation()
            yield f"event: error\ndata: {json.dumps('The page came back empty. Try again.')}\n\n"
            return
        terms = _normalise_terms(parsed.get("terms"), blurb, title)
        realm = valid_realm(parsed.get("realm"))
        mood = valid_mood(parsed.get("mood"))
        move = valid_move(parsed.get("move"))
        if not surprise:
            pagecache.store_page(
                label, kind, title, blurb, buttons, terms, realm=realm, mood=mood, move=move
            )
        done_payload = {
            "title": title, "blurb": blurb, "buttons": buttons, "terms": terms,
            "realm": realm, "mood": mood, "move": move,
        }
        yield f"event: done\ndata: {json.dumps(done_payload)}\n\n"

    return Response(
        stream_with_context(events()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@bp.post("/recap")
def recap():
    if (blocked := _gate()):
        return blocked
    path = _clean_list(_body().get("path"), limit=40, item_limit=200)
    if not path:
        return _err("bad_request", "No path to close.", 400)

    system, user = prompts.recap(path)
    # Without the validator a model answering {"synthesis": ""} would be
    # accepted — and now that recaps can be saved, kept.
    parsed, error = _generate(system, user, "recap", validate=_has_text("synthesis"))
    if error:
        return error
    return jsonify({
        "synthesis": _clean_text(parsed.get("synthesis"), 1500),
        "thread": _clean_text(parsed.get("thread"), 300),
    })


@bp.get("/wiki")
@login_required
def wiki_footnote():
    """The Wikipedia footnote for a page topic. No quota gate: _gate()
    protects the shared LLM budget, and this spends none of it — a cache
    miss costs two small Wikimedia calls, a hit costs one SQLite read."""
    topic = _clean_text(request.args.get("topic"), 300)
    if not topic:
        return _err("bad_request", "Which topic?", 400)
    return jsonify(wiki.lookup(topic))


# ── the daily quiz ──────────────────────────────────────────────────────
#
# Five multiple-choice questions a day: up to two *review* questions recalled
# from pages the user actually wandered (the true option verified against the
# stored text before serving — the model cannot test them on an invention),
# the rest *fresh* questions on widely known subjects, spread across the
# realms they've quizzed least. Fibbage-style safety: each question is one
# guarded truth among three invented lies, and a lie is supposed to be false,
# so the model's creativity lands where it can't hallucinate. The server
# shuffles the options (models put the truth first with suspicious
# regularity). One deck per user per day — the day on the *user's* clock —
# dealt once and cached in quiz_decks, so reopening the quiz is free. The
# deal-quizzes cron normally writes the deck overnight (see cli.py); the POST
# here is the fallback that builds one on demand.


def _quiz_day(user_id: int) -> str:
    """Today on the user's own clock (their saved zone, else CURIO_DEFAULT_TZ).

    This used to be the UTC date, which rolls over at 7pm New York time: an
    evening quiz was recorded against "tomorrow", and the next morning the
    deck looked already played — the daily reset appeared to lag. The deck
    now turns at the user's own midnight.
    """
    return (
        datetime.now(timezone.utc)
        .astimezone(email_.user_zone(user_id))
        .strftime("%Y-%m-%d")
    )


def _quiz_streak(user_id: int, today: str) -> int:
    rows = query("SELECT DISTINCT day FROM quiz_answers WHERE user_id = ?", (user_id,))
    return quiz.streak_days([r["day"] for r in rows], today)


def _quiz_deck_json(user_id: int, day: str, row) -> dict:
    deck = json.loads(row["deck_json"])
    graded = {
        r["qnum"]: bool(r["correct"])
        for r in query(
            "SELECT qnum, correct FROM quiz_answers WHERE user_id = ? AND day = ?",
            (user_id, day),
        )
    }
    questions = []
    for q in deck.get("questions", []):
        q = dict(q)
        q["answered"] = q["qnum"] in graded
        q["correct"] = graded.get(q["qnum"])
        questions.append(q)
    return {
        "day": day,
        "level": row["level"],
        "questions": questions,
        "streak": _quiz_streak(user_id, day),
    }


@bp.get("/quiz/today")
@login_required
def quiz_peek():
    """Today's deck if it has been dealt, else just the streak. The quiz view
    opens on this; peeking never spends a generation. The device's zone rides
    along (?tz=) so "today" rolls at the midnight the user is watching."""
    email_.remember_timezone(current_user.id, request.args.get("tz"))
    day = _quiz_day(current_user.id)
    row = query(
        "SELECT * FROM quiz_decks WHERE user_id = ? AND day = ?",
        (current_user.id, day),
        one=True,
    )
    if row:
        return jsonify(_quiz_deck_json(current_user.id, day, row))
    return jsonify({"day": day, "questions": None, "streak": _quiz_streak(current_user.id, day)})


def build_quiz_questions(user_id: int, level: int, gen, gate=None):
    """The deck itself: the review half recalled from the user's own trail,
    the fresh half spread across their least-quizzed realms.

    Shared between the /quiz/today route (gen=_generate, gate=_gate — user
    quota charged per LLM call) and the deal-quizzes cron pre-dealer
    (gate=None — the shared OpenRouter budget, never user quota; gen returns
    its error as a string). Returns (questions, abort): abort non-None means
    give it to the caller and store nothing; otherwise questions may still be
    a review-only half-deck, or empty when every question was dropped.
    """
    questions: list[dict] = []
    review_sources: dict[int, str] = {}  # page id → source text, for the fact-check

    # The review half: recall questions from the user's own trail.
    rows = query(
        "SELECT p.id, p.title, p.blurb, p.more_json, p.qa_json, p.realm "
        "FROM pages p JOIN wanders w ON w.id = p.wander_id "
        "WHERE w.user_id = ? ORDER BY p.id ASC",
        (user_id,),
    )
    quizzed = {
        r["page_id"]
        for r in query(
            "SELECT DISTINCT page_id FROM quiz_answers "
            "WHERE user_id = ? AND page_id IS NOT NULL",
            (user_id,),
        )
    }
    picks = quiz.pick_review_pages(rows, quizzed)
    if picks:
        if gate and (blocked := gate()):
            return None, blocked
        by_id = {p["id"]: p for p in picks}
        sources = review_sources = {p["id"]: quiz.review_source_text(p) for p in picks}
        system, user = prompts.quiz_review(
            [(p["id"], p["title"], sources[p["id"]]) for p in picks], level
        )

        def _usable_review(parsed):
            out = []
            for q in parsed.get("questions") or []:
                if not isinstance(q, dict):
                    continue
                try:
                    pid = int(q.get("id"))
                except (TypeError, ValueError):
                    continue
                question = _clean_text(q.get("question"))
                answer = _clean_text(q.get("answer"), 200)
                if pid in by_id and question and answer:
                    out.append({
                        "pid": pid, "question": question, "answer": answer,
                        "lies": q.get("lies"), "bonus": _clean_text(q.get("bonus"), 400),
                    })
            return out

        parsed, error = gen(system, user, "quiz_review", validate=_usable_review)
        if not error:
            for q in _usable_review(parsed):
                page = by_id[q["pid"]]
                # The whole review contract: a true option the source text
                # can't account for is one brought from outside it. Dropped,
                # never served — the fresh half fills the hole. The lies are
                # not checked: a wrong option is supposed to be false.
                if not quiz.answer_grounded(q["answer"], sources[q["pid"]] + " " + page["title"]):
                    continue
                mc = quiz.compose_mc(
                    q["answer"], [_clean_text(l, 200) for l in q["lies"] or []], random
                )
                if not mc:
                    continue
                options, answer_index = mc
                # The right-answer bonus holds to the same contract as the
                # answer: it must live in the source text, or it isn't shown.
                # A dropped bonus keeps its question — it's a garnish.
                bonus = q["bonus"]
                if bonus and not quiz.answer_grounded(bonus, sources[q["pid"]] + " " + page["title"]):
                    bonus = None
                questions.append({
                    "source": "review",
                    "question": q["question"],
                    "options": options,
                    "answerIndex": answer_index,
                    "why": None,
                    "bonus": bonus or None,
                    "topic": page["title"],
                    "pageId": page["id"],
                    "pageTitle": page["title"],
                    "realm": page["realm"],
                })
        # A failed review call is not fatal — the fresh half can carry the deck.

    fresh_count = quiz.DECK_SIZE - len(questions)
    if fresh_count > 0:
        if gate and (blocked := gate()):
            if not questions:
                return None, blocked
            # Quota died between the two calls: serve the review-only half-deck.
        else:
            counts = {
                r["realm"]: r["n"]
                for r in query(
                    "SELECT realm, COUNT(*) AS n FROM quiz_answers "
                    "WHERE user_id = ? AND realm IS NOT NULL GROUP BY realm",
                    (user_id,),
                )
            }
            realms = quiz.balance_realms(counts, fresh_count, random)
            deck_rows = query(
                "SELECT deck_json FROM quiz_decks WHERE user_id = ? "
                "ORDER BY day DESC LIMIT 14",
                (user_id,),
            )
            exclude = quiz.past_fresh_topics(deck_rows)
            system, user = prompts.quiz_fresh(realms, level, fresh_count, exclude)

            def _usable_fresh(parsed):
                out, seen = [], {prompts.label_key(t) for t in exclude}
                for i, q in enumerate(parsed.get("questions") or []):
                    if not isinstance(q, dict):
                        continue
                    question = _clean_text(q.get("question"))
                    answer = _clean_text(q.get("answer"), 200)
                    if not (question and answer):
                        continue
                    mc = quiz.compose_mc(
                        answer,
                        [_clean_text(l, 200) for l in (
                            q.get("lies") if isinstance(q.get("lies"), list) else []
                        )],
                        random,
                    )
                    if not mc:
                        continue
                    topic = _clean_text(q.get("topic"), 120) or " ".join(question.split()[:8])
                    key = prompts.label_key(topic)
                    if key in seen:
                        continue
                    seen.add(key)
                    realm = q.get("realm")
                    if realm not in REALMS:
                        realm = realms[i] if i < len(realms) else None
                    options, answer_index = mc
                    out.append({
                        "source": "fresh",
                        "question": question,
                        "options": options,
                        "answerIndex": answer_index,
                        "why": _clean_text(q.get("why"), 300) or None,
                        "bonus": _clean_text(q.get("bonus"), 400) or None,
                        "topic": topic,
                        "pageId": None,
                        "pageTitle": None,
                        "realm": realm,
                    })
                return out

            parsed, error = gen(system, user, "quiz_fresh", validate=_usable_fresh)
            if error and not questions:
                return None, error
            if not error:
                questions.extend(_usable_fresh(parsed)[:fresh_count])

    # The fact-check pass: one more call that answers every surviving
    # question blind — source text in hand for the review half, general
    # knowledge for the fresh half — and flags giveaways. It exists because
    # the cheap checks above can't catch a question built backwards
    # ("Which country first used the atomic bomb?" keyed to the country it
    # was dropped on passes answer_grounded: "Japan" is right there in the
    # source) or a question any adult answers without thinking. Non-fatal
    # by design: if the check call fails or quota dies here, a deck built
    # from two good calls ships unchecked rather than not at all.
    if questions and not (gate and gate()):
        system, user = prompts.quiz_verify([
            (
                i + 1,
                q["question"],
                q["options"],
                review_sources.get(q["pageId"]) if q["source"] == "review" else None,
            )
            for i, q in enumerate(questions)
        ])

        def _usable_checks(parsed):
            checks = parsed.get("checks")
            return checks if isinstance(checks, list) and checks else None

        parsed, error = gen(system, user, "quiz_verify", validate=_usable_checks)
        if not error:
            questions = quiz.apply_verification(questions, parsed.get("checks"))

    return questions, None


def store_quiz_deck(user_id: int, day: str, level: int, questions: list[dict]):
    """Number the questions and write the deck; returns the stored row."""
    for i, q in enumerate(questions):
        q["qnum"] = i
    execute(
        "INSERT OR REPLACE INTO quiz_decks (user_id, day, level, deck_json) VALUES (?, ?, ?, ?)",
        (user_id, day, level, json.dumps({"questions": questions})),
    )
    return query(
        "SELECT * FROM quiz_decks WHERE user_id = ? AND day = ?",
        (user_id, day),
        one=True,
    )


@bp.post("/quiz/today")
@login_required
def quiz_deal():
    """Deal today's deck — normally a no-op that returns the deck the
    deal-quizzes cron already wrote; the build path below is the fallback for
    a first-ever quiz or a Pi whose cron line isn't installed."""
    email_.remember_timezone(current_user.id, _body().get("tz"))
    day = _quiz_day(current_user.id)
    row = query(
        "SELECT * FROM quiz_decks WHERE user_id = ? AND day = ?",
        (current_user.id, day),
        one=True,
    )
    if row:
        # Already dealt — the dial, if it moved, applies to tomorrow's deck.
        return jsonify(_quiz_deck_json(current_user.id, day, row))

    level = _body().get("level")
    level = level if isinstance(level, int) and 1 <= level <= 5 else 3
    # Remember the dial server-side: the pre-dealer writes tomorrow's deck
    # before the client is awake to send a level with it.
    execute("UPDATE users SET quiz_level = ? WHERE id = ?", (level, current_user.id))

    questions, abort = build_quiz_questions(current_user.id, level, _generate, gate=_gate)
    if abort is not None:
        return abort
    if not questions:
        return _err("generation_failed", "The quiz wouldn't deal. Try again in a moment.", 502)

    row = store_quiz_deck(current_user.id, day, level, questions)
    return jsonify(_quiz_deck_json(current_user.id, day, row))


@bp.post("/quiz/level")
@login_required
def quiz_level():
    """The challenge dial, persisted. Today's deck is already dealt by the
    time anyone touches the dial, so it sets how *tomorrow's* pre-dealt deck
    is written."""
    level = _body().get("level")
    if not (isinstance(level, int) and 1 <= level <= 5):
        return _err("bad_request", "level 1-5, please.", 400)
    execute("UPDATE users SET quiz_level = ? WHERE id = ?", (level, current_user.id))
    return jsonify({"level": level})


@bp.post("/quiz/answer")
@login_required
def quiz_answer():
    data = _body()
    day = _clean_text(data.get("day"), 10)
    qnum = data.get("qnum")
    correct = data.get("correct")
    if not day or not isinstance(qnum, int) or not isinstance(correct, bool):
        return _err("bad_request", "day, qnum and correct, please.", 400)
    row = query(
        "SELECT * FROM quiz_decks WHERE user_id = ? AND day = ?",
        (current_user.id, day),
        one=True,
    )
    if not row:
        return _err("not_found", "No quiz dealt for that day.", 404)
    deck = json.loads(row["deck_json"])
    match = next((q for q in deck.get("questions", []) if q.get("qnum") == qnum), None)
    if match is None:
        return _err("not_found", "No such question in that deck.", 404)
    execute(
        "INSERT INTO quiz_answers (user_id, day, qnum, source, page_id, realm, level, correct) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id, day, qnum) DO UPDATE SET "
        "correct = excluded.correct, answered_at = datetime('now')",
        (
            current_user.id,
            day,
            qnum,
            match.get("source") or "fresh",
            match.get("pageId"),
            match.get("realm"),
            row["level"],
            1 if correct else 0,
        ),
    )
    return jsonify({"streak": _quiz_streak(current_user.id, _quiz_day(current_user.id))})


# ── door plates ──────────────────────────────────────────────────────────
#
# One engraving per door title (see plates.py). POST asks for a plate to
# exist — fetching it from the free image API if needed — and GET serves the
# cached file. Neither touches _gate(): the image budget is Pollinations',
# not OpenRouter's. Failures are three-strike bookkept so a title the API
# keeps botching stops costing fetches, and a global daily cap keeps Curio a
# polite guest of a free endpoint.

PLATE_ATTEMPT_MAX = 3


def _plates_off():
    if not plates.plates_on():
        return _err("not_found", "Plates are turned off.", 404)
    return None


@bp.get("/plate/<key>")
@login_required
def plate_file(key):
    if (off := _plates_off()):
        return off
    if not plates.valid_key(key):
        return _err("not_found", "No such plate.", 404)
    path = plates.plate_path(key)
    if not path.exists():
        return _err("not_found", "No such plate.", 404)
    # Immutable by construction — the key is a hash and the file is written
    # once — so the browser may cache it for good.
    return send_file(path, mimetype="image/jpeg", max_age=31536000, conditional=True)


@bp.post("/plate")
@login_required
def plate_make():
    if (off := _plates_off()):
        return off
    title = _clean_text(_body().get("title"), 300)
    if not title:
        return _err("bad_request", "Which door?", 400)
    key = plates.plate_key(title)
    if plates.plate_path(key).exists():
        return jsonify({"key": key, "status": "ok"})

    row = query("SELECT * FROM plates WHERE key = ?", (key,), one=True)
    if row and row["attempts"] >= PLATE_ATTEMPT_MAX:
        # A struck-out title earns one fresh look every six hours — a bad
        # day at the image service must not condemn a door forever.
        recent = query(
            "SELECT 1 FROM plates WHERE key = ? AND last_try > datetime('now', '-6 hours')",
            (key,),
            one=True,
        )
        if recent:
            return jsonify({"key": key, "status": "failed"})

    made_today = query(
        "SELECT COUNT(*) AS n FROM plates WHERE created_at >= date('now')",
        one=True,
    )["n"]
    if made_today >= current_app.config.get("PLATES_DAILY_CAP", 80):
        return jsonify({"key": key, "status": "later"})

    if not row:
        execute("INSERT OR IGNORE INTO plates (key, title) VALUES (?, ?)", (key, title))

    data = plates.fetch_plate(title)
    if data is plates.BUSY:
        # Someone else's plate is on the press. No strike, no thread camped
        # on the lock — the client quietly asks again in a little while.
        return jsonify({"key": key, "status": "retry"})
    if data is plates.TRANSIENT:
        # The service itself is overloaded (it load-sheds the free tier).
        # No strike — the title did nothing wrong — but stamp the clock so
        # the six-hour fresh look doesn't spin.
        execute("UPDATE plates SET last_try = datetime('now') WHERE key = ?", (key,))
        return jsonify({"key": key, "status": "retry"})
    if data:
        plates.plate_path(key).write_bytes(data)
        execute("UPDATE plates SET status = 'ok' WHERE key = ?", (key,))
        return jsonify({"key": key, "status": "ok"})

    execute(
        "UPDATE plates SET attempts = attempts + 1, status = 'failed', "
        "last_try = datetime('now') WHERE key = ?",
        (key,),
    )
    attempts = (row["attempts"] if row else 0) + 1
    return jsonify({"key": key, "status": "failed" if attempts >= PLATE_ATTEMPT_MAX else "retry"})


# ── persistence ─────────────────────────────────────────────────────────


def _page_json(row) -> dict:
    def _load(raw, fallback):
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return fallback

    return {
        "id": row["id"],
        "wanderId": row["wander_id"],
        "parentId": row["parent_id"],
        "clientNodeId": row["client_node_id"],
        "parentClientNodeId": row["parent_client_node_id"],
        "kind": row["kind"],
        "title": row["title"],
        "blurb": row["blurb"],
        "more": _load(row["more_json"], []),
        "qa": _load(row["qa_json"], []),
        "buttons": _load(row["buttons_json"], []),
        "realm": row["realm"],
        "createdAt": row["created_at"],
    }


def _own_wander(wander_id: int):
    return query(
        "SELECT * FROM wanders WHERE id = ? AND user_id = ?",
        (wander_id, current_user.id),
        one=True,
    )


# How many of the user's opened titles /walked hands back. The filter is
# only honest if it covers the WHOLE atlas — a real reader passed 300 within
# weeks and watched their oldest doors come back as "fresh". This is a
# guard against pathology, not a working limit: thousands of short titles
# still gzip down to a few dozen kilobytes.
WALKED_TITLES = 5000


@bp.get("/walked")
@login_required
def walked():
    """Every distinct page title this user has opened, newest first.

    The client keeps a walked memory per browser, but browsers forget — a new
    phone, a cleared cache — while the atlas remembers. Home folds these
    titles into that memory so a door the reader has already walked through
    stops being offered as fresh, whichever device they open today.
    """
    rows = query(
        "SELECT p.title, MAX(p.id) AS latest FROM pages p "
        "JOIN wanders w ON w.id = p.wander_id "
        "WHERE w.user_id = ? GROUP BY lower(p.title) "
        "ORDER BY latest DESC LIMIT ?",
        (current_user.id, WALKED_TITLES),
    )
    return jsonify({"titles": [r["title"] for r in rows]})


ATLAS_PAGES_PER_REALM = 48  # the map shows this many dots a territory, newest first


@bp.get("/atlas")
@login_required
def atlas():
    """The all-time map: every page this user has read, grouped by realm.

    Repeat visits to the same title collapse into one dot that remembers how
    often it was opened — a map dotted with twelve copies of the same door
    reads as noise, not travel. Every realm is returned, visited or not, so
    the client's fog is just `count == 0`. Untagged pages (born before the
    realm field, or from a model that skipped it) are counted but not placed;
    the nightly tag-realms backfill files them.

    parent_id rides along twice over: each dot carries the dot its page was
    opened from (so a territory draws as trails, not confetti), and every
    parent→child hop that jumps realms is tallied into `bridges` — the routes
    a reader's own wandering has worn between territories."""
    rows = query(
        "SELECT p.id, p.parent_id, p.kind, p.title, p.blurb, p.realm, p.region, "
        "p.buttons_json, p.created_at "
        "FROM pages p JOIN wanders w ON w.id = p.wander_id "
        "WHERE w.user_id = ? ORDER BY p.id DESC",
        (current_user.id,),
    )

    def _buttons(raw):
        try:
            loaded = json.loads(raw)
            return loaded if isinstance(loaded, list) else []
        except (ValueError, TypeError):
            return []

    by_realm = {r: [] for r in REALMS}
    seen = {}  # lower(title) -> the page dict that already holds its dot
    dot_of = {}  # every row id (repeats included) -> its canonical dot
    realm_of = {}  # row id -> stored realm (valid or not), for the bridge tally
    parent_of = {}  # row id -> raw parent page id
    untagged = 0
    for row in rows:
        realm_of[row["id"]] = row["realm"]
        parent_of[row["id"]] = row["parent_id"]
        key = row["title"].strip().lower()
        if key in seen:
            seen[key]["visits"] += 1
            dot_of[row["id"]] = seen[key]
            continue
        if row["realm"] not in REALMS:
            untagged += 1
            continue
        page = {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "blurb": row["blurb"],
            "buttons": _buttons(row["buttons_json"]),
            "visits": 1,
            "createdAt": row["created_at"],
            "region": row["region"],
            "rawParent": row["parent_id"],
        }
        seen[key] = page
        dot_of[row["id"]] = page
        by_realm[row["realm"]].append(page)

    # Second pass: a dot's parent is the *dot* its page was opened from, which
    # after title-dedupe may not be the raw parent row. Untagged or missing
    # parents resolve to null, as does a dedupe that collapsed child onto
    # parent (a self-loop draws as a smudge, not a trail).
    for dots in by_realm.values():
        for page in dots:
            parent_dot = dot_of.get(page.pop("rawParent"))
            page["parentId"] = (
                parent_dot["id"] if parent_dot and parent_dot["id"] != page["id"] else None
            )

    # Bridges: every raw parent→child hop whose two pages sit in different
    # (valid) realms wears the route between those territories a little deeper.
    crossings = {}
    for pid, parent in parent_of.items():
        if parent is None:
            continue
        a, b = realm_of.get(pid), realm_of.get(parent)
        if a in REALMS and b in REALMS and a != b:
            pair = (a, b) if a < b else (b, a)
            crossings[pair] = crossings.get(pair, 0) + 1

    # The granular layer: how many dots sit in each region of a territory.
    # Only regions with a dot are listed — the rest is simply unmaterialized
    # for this user, which is what makes the same map personal.
    def _regions(realm):
        counts = {}
        for page in by_realm[realm]:
            reg = page["region"]
            if reg and REGION_REALM.get(reg) == realm:
                counts[reg] = counts.get(reg, 0) + 1
        return [
            {"id": reg, "name": reg, "count": n}
            for reg, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    return jsonify(
        {
            "realms": [
                {
                    "realm": realm,
                    "name": name,
                    "count": len(by_realm[realm]),
                    "regions": _regions(realm),
                    "pages": by_realm[realm][:ATLAS_PAGES_PER_REALM],
                }
                for realm, name in REALMS.items()
            ],
            "bridges": [
                {"a": a, "b": b, "crossings": n}
                for (a, b), n in sorted(crossings.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
            "untagged": untagged,
        }
    )


@bp.post("/wanders")
@login_required
def create_wander():
    wander_id = execute("INSERT INTO wanders (user_id) VALUES (?)", (current_user.id,))
    row = query("SELECT * FROM wanders WHERE id = ?", (wander_id,), one=True)
    return jsonify({"id": wander_id, "startedAt": row["started_at"]}), 201


@bp.get("/wanders")
@login_required
def list_wanders():
    rows = query(
        """
        SELECT w.id, w.started_at, w.closed_at, w.recap_json, w.recap_saved,
               COUNT(p.id) AS page_count,
               COUNT(DISTINCT p.parent_client_node_id) AS parent_count,
               MIN(p.id)   AS first_page,
               MAX(p.id)   AS last_page
        FROM wanders w
        LEFT JOIN pages p ON p.wander_id = w.id
        WHERE w.user_id = ?
        GROUP BY w.id
        ORDER BY w.started_at DESC
        LIMIT 50
        """,
        (current_user.id,),
    )
    # One title lookup for the whole list — per-row queries made this view
    # pay up to 50 extra round-trips for 50 wanders.
    title_ids = {r[k] for r in rows for k in ("first_page", "last_page") if r[k] is not None}
    titles = {}
    if title_ids:
        marks = ",".join("?" * len(title_ids))
        titles = {
            t["id"]: t["title"]
            for t in query(f"SELECT id, title FROM pages WHERE id IN ({marks})", tuple(title_ids))
        }
    out = []
    for r in rows:
        try:
            recap_data = json.loads(r["recap_json"]) if r["recap_json"] else None
        except ValueError:
            recap_data = None
        # Branches = leaves of the tree: every page minus the ones some other
        # page hangs off (distinct parents). A straight walk counts as one.
        branch_count = max(r["page_count"] - r["parent_count"], 1 if r["page_count"] else 0)
        out.append({
            "id": r["id"],
            "startedAt": r["started_at"],
            "closedAt": r["closed_at"],
            "pageCount": r["page_count"],
            "branchCount": branch_count,
            "firstTitle": titles.get(r["first_page"]),
            "lastTitle": titles.get(r["last_page"]),
            "recap": recap_data,
            "recapSaved": bool(r["recap_saved"]),
        })
    return jsonify({"wanders": out})


@bp.get("/wanders/<int:wander_id>")
@login_required
def get_wander(wander_id: int):
    w = _own_wander(wander_id)
    if not w:
        return _err("not_found", "No such wander.", 404)
    pages = query("SELECT * FROM pages WHERE wander_id = ? ORDER BY id", (wander_id,))
    recap_data = None
    if w["recap_json"]:
        try:
            recap_data = json.loads(w["recap_json"])
        except ValueError:
            recap_data = None
    return jsonify({
        "id": w["id"],
        "startedAt": w["started_at"],
        "closedAt": w["closed_at"],
        "recap": recap_data,
        "pages": [_page_json(p) for p in pages],
    })


@bp.post("/wanders/<int:wander_id>/pages")
@login_required
def append_page(wander_id: int):
    if not _own_wander(wander_id):
        return _err("not_found", "No such wander.", 404)
    data = _body()

    title = _clean_text(data.get("title"), 300)
    if not title:
        return _err("bad_request", "A page needs a title.", 400)

    client_node_id = data.get("clientNodeId")
    parent_client_node_id = data.get("parentClientNodeId")

    # Resolve the client's parent node into our own row id.
    parent_id = None
    if parent_client_node_id is not None:
        parent = query(
            "SELECT id FROM pages WHERE wander_id = ? AND client_node_id = ?",
            (wander_id, parent_client_node_id),
            one=True,
        )
        parent_id = parent["id"] if parent else None

    kind = data.get("kind")
    page_id = execute(
        """
        INSERT INTO pages
            (wander_id, parent_id, client_node_id, parent_client_node_id,
             kind, title, blurb, buttons_json, realm)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(wander_id, client_node_id) WHERE client_node_id IS NOT NULL DO UPDATE SET
            title = excluded.title, blurb = excluded.blurb, buttons_json = excluded.buttons_json,
            realm = COALESCE(excluded.realm, realm)
        """,
        (
            wander_id,
            parent_id,
            client_node_id,
            parent_client_node_id,
            kind if kind in VALID_KINDS else None,
            title,
            _clean_text(data.get("blurb"), 4000),
            json.dumps(_normalise_buttons(data.get("buttons"))),
            valid_realm(data.get("realm")),
        ),
    )
    # On the UPDATE path lastrowid isn't the row we want — look it up.
    if client_node_id is not None:
        row = query(
            "SELECT id FROM pages WHERE wander_id = ? AND client_node_id = ?",
            (wander_id, client_node_id),
            one=True,
        )
        if row:
            page_id = row["id"]
    return jsonify({"id": page_id}), 201


@bp.patch("/pages/<int:page_id>")
@login_required
def patch_page(page_id: int):
    row = query(
        "SELECT p.id FROM pages p JOIN wanders w ON w.id = p.wander_id "
        "WHERE p.id = ? AND w.user_id = ?",
        (page_id, current_user.id),
        one=True,
    )
    if not row:
        return _err("not_found", "No such page.", 404)

    data = _body()
    sets, args = [], []
    if isinstance(data.get("more"), list):
        sets.append("more_json = ?")
        args.append(json.dumps(_clean_list(data["more"], limit=20, item_limit=4000)))
    if isinstance(data.get("qa"), list):
        qa = []
        for item in data["qa"][:20]:
            if isinstance(item, dict):
                q, a = _clean_text(item.get("q"), 500), _clean_text(item.get("a"), 4000)
                if q:
                    qa.append({"q": q, "a": a})
        sets.append("qa_json = ?")
        args.append(json.dumps(qa))

    if not sets:
        return jsonify({"ok": True})
    args.append(page_id)
    execute(f"UPDATE pages SET {', '.join(sets)} WHERE id = ?", tuple(args))
    return jsonify({"ok": True})


@bp.post("/wanders/<int:wander_id>/close")
@login_required
def close_wander(wander_id: int):
    if not _own_wander(wander_id):
        return _err("not_found", "No such wander.", 404)
    recap_data = _body().get("recap")
    execute(
        "UPDATE wanders SET closed_at = datetime('now'), recap_json = ? WHERE id = ?",
        (json.dumps(recap_data) if recap_data else None, wander_id),
    )
    return jsonify({"ok": True})


def _clean_recap(raw) -> dict | None:
    """The recap as the client sends it, clamped to the shapes we generate."""
    if not isinstance(raw, dict):
        return None
    synthesis = _clean_text(raw.get("synthesis"), 1500)
    if not synthesis:
        return None
    return {
        "path": _clean_list(raw.get("path"), limit=40, item_limit=200),
        "synthesis": synthesis,
        "thread": _clean_text(raw.get("thread"), 300),
    }


@bp.post("/wanders/<int:wander_id>/save-recap")
@login_required
def save_recap(wander_id: int):
    w = _own_wander(wander_id)
    if not w:
        return _err("not_found", "No such wander.", 404)
    # The close call persists the recap fire-and-forget; if it hasn't landed
    # (or failed), the copy in the save request fills the gap. A recap the
    # close already stored wins — it is the same content, sent first.
    recap_data = _clean_recap(_body().get("recap"))
    if not w["recap_json"] and recap_data:
        execute(
            "UPDATE wanders SET recap_saved = 1, recap_json = ? WHERE id = ?",
            (json.dumps(recap_data), wander_id),
        )
    else:
        execute("UPDATE wanders SET recap_saved = 1 WHERE id = ?", (wander_id,))
    return jsonify({"ok": True}), 201


@bp.delete("/wanders/<int:wander_id>/save-recap")
@login_required
def unsave_recap(wander_id: int):
    if not _own_wander(wander_id):
        return _err("not_found", "No such wander.", 404)
    execute("UPDATE wanders SET recap_saved = 0 WHERE id = ?", (wander_id,))
    return jsonify({"ok": True})


@bp.get("/saves")
@login_required
def list_saves():
    rows = query(
        "SELECT p.* FROM saved_pages s JOIN pages p ON p.id = s.page_id "
        "WHERE s.user_id = ? ORDER BY s.created_at DESC",
        (current_user.id,),
    )
    return jsonify({"saves": [_page_json(r) for r in rows]})


@bp.post("/saves")
@login_required
def add_save():
    page_id = _body().get("pageId")
    if not isinstance(page_id, int):
        return _err("bad_request", "Which page?", 400)
    owns = query(
        "SELECT p.id FROM pages p JOIN wanders w ON w.id = p.wander_id "
        "WHERE p.id = ? AND w.user_id = ?",
        (page_id, current_user.id),
        one=True,
    )
    if not owns:
        return _err("not_found", "No such page.", 404)
    execute(
        "INSERT OR IGNORE INTO saved_pages (user_id, page_id) VALUES (?, ?)",
        (current_user.id, page_id),
    )
    return jsonify({"ok": True}), 201


@bp.delete("/saves/<int:page_id>")
@login_required
def remove_save(page_id: int):
    execute(
        "DELETE FROM saved_pages WHERE user_id = ? AND page_id = ?",
        (current_user.id, page_id),
    )
    return jsonify({"ok": True})


@bp.get("/resume")
@login_required
def resume():
    """The return hook. An invitation — shown once, quietly, never counted."""
    w = query(
        "SELECT id FROM wanders WHERE user_id = ? AND closed_at IS NULL "
        "ORDER BY started_at DESC LIMIT 1",
        (current_user.id,),
        one=True,
    )
    wander = None
    if w:
        last = query(
            "SELECT title FROM pages WHERE wander_id = ? ORDER BY id DESC LIMIT 1",
            (w["id"],),
            one=True,
        )
        count = query(
            "SELECT COUNT(*) AS n FROM pages WHERE wander_id = ?", (w["id"],), one=True
        )
        if last:
            wander = {"id": w["id"], "lastTitle": last["title"], "pageCount": count["n"]}

    # A door to come back to, if the last closed wander left a thread hanging.
    door = None
    closed = query(
        "SELECT recap_json FROM wanders WHERE user_id = ? AND recap_json IS NOT NULL "
        "ORDER BY closed_at DESC LIMIT 1",
        (current_user.id,),
        one=True,
    )
    if closed:
        try:
            thread = (json.loads(closed["recap_json"]) or {}).get("thread")
            if thread:
                door = {"label": thread, "type": "question"}
        except (ValueError, TypeError, AttributeError):
            pass

    return jsonify({"wander": wander, "door": door})
