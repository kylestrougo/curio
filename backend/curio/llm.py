"""The OpenRouter layer: ordered fallback chain + tolerant JSON parsing.

Design notes, carried from the handoff brief:

* Free models churn, have daily caps, and have wildly variable JSON discipline
  and latency. So we never trust a single model and never trust clean JSON.
* An ordered chain is configured by the admin. We fall through to the next model
  on a transport error, a rate limit, or **two consecutive unparseable responses**
  from the same model.
* Every attempt — success or failure — is logged to `model_stats`, which is what
  makes the admin page able to say which free models are behaving this week.
* One LLM call per tap remains law. Nothing here fans out or prefetches.
"""
from __future__ import annotations

import json
from collections.abc import Callable
import logging
import re
import time

import requests
from flask import current_app

from .db import execute, query

log = logging.getLogger(__name__)

# Shared request ledger for the OpenRouter account (agent-platform, shared/ledger.py,
# reached via ~/shared/ledger.py). Additive logging only: it records that a request
# happened, never blocks one, and Curio runs exactly the same if it is missing.
try:
    import os as _os
    import sys as _sys
    _sys.path.append(_os.path.expanduser("~/shared"))
    from ledger import Ledger as _Ledger
    _ledger = _Ledger()
except Exception:  # noqa: BLE001 - optional, and must never stop Curio importing
    _ledger = None

# One pooled session for every OpenRouter call. Each bare requests.post paid
# a fresh TCP + TLS handshake — real CPU and ~100-300ms on the Pi's A53, per
# tap, and per model on a chain walk even though every attempt hits the same
# host. urllib3's pool is thread-safe; a stale kept-alive socket surfaces as
# one transport error, which the chain walk already absorbs like any blip.
_session = requests.Session()

CONFIG_KEY_CHAIN = "model_chain"
CONFIG_KEY_OVERRIDES = "model_overrides"

# A model gets this many parse attempts before we give up on it and move on.
PARSE_ATTEMPTS_PER_MODEL = 2

# A model that answered with a permanently-dead error (OpenRouter's 404 for a
# retired id) is skipped for this long before being retried. The nightly
# tune-chain eventually evicts it from the stored chain; this is the stopgap
# that keeps every tap in between from paying one doomed request to it.
DEAD_MODEL_COOLDOWN_S = 600

# model id -> time.monotonic() at which it may be tried again. Per-process on
# purpose: a worker restart forgets everything and the next tap re-checks.
_dead: dict[str, float] = {}

# Only the shapes OpenRouter uses for a model that is *gone*. Timeouts, 429s,
# 5xxs and parse failures are the model having a bad moment, not a funeral.
_RETIRED_MARKERS = ("HTTP 404", "No endpoints found", "not a valid model")


def _looks_retired(error: str) -> bool:
    return any(marker in error for marker in _RETIRED_MARKERS)


def _mark_dead_if_retired(model: str, error: str) -> None:
    if _looks_retired(error):
        _dead[model] = time.monotonic() + DEAD_MODEL_COOLDOWN_S
        log.warning("model %s looks retired — skipping it for %ds", model, DEAD_MODEL_COOLDOWN_S)


def _skip_dead(chain: list[str]) -> list[str]:
    """Drop models still in their dead cooldown — unless that empties the
    chain, where retrying the dead beats failing without trying."""
    now = time.monotonic()
    live = [m for m in chain if _dead.get(m, 0) <= now]
    return live or chain


# A model that is alive but failing (unparseable twice, 5xx, timeouts) is not
# dead, yet walking to it first on every tap costs a wasted request each time
# while it has its bad hour. After this many consecutive failed calls it moves
# to the back of the walk; one usable answer puts it back where it was.
DEMOTE_AFTER = 2
_streak: dict[str, int] = {}   # model id -> consecutive failed calls, this process


def _note_failure(model: str) -> None:
    _streak[model] = _streak.get(model, 0) + 1


def _note_success(model: str) -> None:
    _streak.pop(model, None)


def _demote(chain: list[str]) -> list[str]:
    """Configured order, except models on a losing streak go last (stable)."""
    return sorted(chain, key=lambda m: _streak.get(m, 0) >= DEMOTE_AFTER)


def reset_process_memory() -> None:
    """Forget dead cooldowns and losing streaks (tests; a manual chain change)."""
    _dead.clear()
    _streak.clear()

# Sampling temperature by intent. Before this table existed the request sent
# no temperature at all, so every free model ran at its own default — often
# around 1.0, which on small models is where invented events and terminology
# come from. Temperature is a variance dial, not a truth dial (a model can
# hallucinate at 0), so this works alongside the anti-fabrication clauses in
# prompts.py, not instead of them.
#
# Low for anything presented as fact; high where the whole point is variety.
# bench/admin_test mirror `page` so benchmarks measure what production runs.
INTENT_TEMPERATURE = {
    "page": 0.4,
    "more": 0.4,
    "ask": 0.3,
    "recap": 0.4,
    "seeds": 0.9,
    "email": 0.85,
    "topical_seeds": 0.9,
    "bench": 0.4,
    "admin_test": 0.4,
    "tag": 0.2,  # atlas backfill is classification; variety is the enemy
    "quiz_review": 0.3,  # fidelity to the source text beats flair
    "quiz_fresh": 0.8,   # the topics should range; the answers are self-graded
    "quiz_verify": 0.1,  # fact-checking: determinism is the whole point
}


def _temperature_for(intent: str) -> float | None:
    """None means: send no temperature field, let the provider default stand."""
    return INTENT_TEMPERATURE.get(intent)


class LLMError(RuntimeError):
    """Every model in the chain failed."""


# ── configuration ───────────────────────────────────────────────────────


def _config_json(key: str, default):
    row = query("SELECT value FROM app_config WHERE key = ?", (key,), one=True)
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except (ValueError, TypeError):
        return default


def set_config_json(key: str, value) -> None:
    execute(
        "INSERT INTO app_config (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value)),
    )


def get_chain() -> list[str]:
    """The active ordered fallback chain, admin-set, env default until then."""
    chain = _config_json(CONFIG_KEY_CHAIN, None)
    if isinstance(chain, list) and chain:
        return [str(m) for m in chain]
    return list(current_app.config["DEFAULT_MODEL_CHAIN"])


def get_overrides() -> dict:
    """Optional per-intent model override, e.g. a cheap model for seeds."""
    ov = _config_json(CONFIG_KEY_OVERRIDES, {})
    return ov if isinstance(ov, dict) else {}


def chain_for(intent: str) -> list[str]:
    override = get_overrides().get(intent)
    chain = get_chain()
    if override:
        # The override leads; the rest of the chain still backs it up.
        chain = [override] + [m for m in chain if m != override]
    return _demote(_skip_dead(chain))


# ── tolerant parsing ────────────────────────────────────────────────────

_FENCE_RE = re.compile(r"```(?:json)?", re.IGNORECASE)


def parse_json_loose(text: str):
    """Extract a JSON object from whatever the model actually emitted.

    Handles: clean JSON, fenced JSON, JSON with a chatty preamble/suffix, and
    the common free-model habit of emitting smart quotes or a trailing comma.
    Returns a dict, or raises ValueError.
    """
    if not text:
        raise ValueError("empty response")

    cleaned = _FENCE_RE.sub("", text).strip()

    # Prefer the outermost balanced object — models like to append commentary.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object found")
    candidate = cleaned[start : end + 1]

    for attempt in (candidate, _repair(candidate)):
        try:
            parsed = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("unparseable JSON object")


def _repair(s: str) -> str:
    """Best-effort cleanup of the mistakes small models actually make."""
    # Curly quotes around keys/values.
    s = s.replace("“", '"').replace("”", '"')
    s = s.replace("‘", "'").replace("’", "'")
    # Trailing commas before a close.
    s = re.sub(r",\s*([}\]])", r"\1", s)
    # Literal newlines inside string values break json.loads; escape them.
    out, in_string, escaped = [], False, False
    for ch in s:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
        if in_string and ch == "\n":
            out.append("\\n")
            continue
        out.append(ch)
    return "".join(out)


# ── stats ───────────────────────────────────────────────────────────────


def _record(model: str, intent: str, ok: bool, latency_ms: int | None, error: str | None) -> None:
    if _ledger is not None:  # never raises; returns False on any problem
        _ledger.record(model, intent, ok, app="curio", latency_ms=latency_ms or 0)
    try:
        execute(
            "INSERT INTO model_stats (model, intent, ok, latency_ms, error) VALUES (?, ?, ?, ?, ?)",
            (model, intent, 1 if ok else 0, latency_ms, (error or "")[:300] or None),
        )
    except Exception:  # stats must never break a user-facing call
        log.exception("failed to record model stats")


# ── the call ────────────────────────────────────────────────────────────


def _body(model: str, system: str, user: str, max_tokens: int,
          temperature: float | None) -> dict:
    """The request body both call paths share. Reasoning is switched off
    unless OPENROUTER_REASONING says otherwise: a thinking model burns the
    whole max_tokens on reasoning tokens and returns an empty message, which
    the chain then counts as a failure of a perfectly good model."""
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if temperature is not None:
        body["temperature"] = temperature
    if not current_app.config.get("OPENROUTER_REASONING", False):
        body["reasoning"] = {"enabled": False}
    return body


def _post(
    model: str,
    system: str,
    user: str,
    max_tokens: int,
    json_mode: bool,
    temperature: float | None = None,
    timeout: float | None = None,
) -> str:
    cfg = current_app.config
    key = cfg["OPENROUTER_API_KEY"]
    if not key:
        raise LLMError("OPENROUTER_API_KEY is not set")

    body = _body(model, system, user, max_tokens, temperature)
    if json_mode:
        # Sent when we think the model supports it — but never relied upon.
        body["response_format"] = {"type": "json_object"}

    res = _session.post(
        f"{cfg['OPENROUTER_BASE']}/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": cfg["PUBLIC_URL"],
            "X-Title": "Curio",
        },
        json=body,
        timeout=timeout if timeout is not None else cfg["OPENROUTER_TIMEOUT"],
    )
    if res.status_code != 200:
        raise LLMError(f"HTTP {res.status_code}: {res.text[:200]}")

    data = res.json()
    if "error" in data and not data.get("choices"):
        raise LLMError(str(data["error"])[:200])
    try:
        message = data["choices"][0]["message"]
        content = message["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"unexpected response shape: {str(data)[:200]}")
    if not content.strip() and (message.get("reasoning") or message.get("reasoning_details")):
        # The model thought and never answered: name it, so model-status says
        # why instead of "empty response".
        raise LLMError("reasoning-only reply: the model spent its tokens thinking and returned no content")
    return content


def _post_stream(
    model: str, system: str, user: str, max_tokens: int,
    temperature: float | None, timeout: float | None = None,
):
    """Yield content deltas from one model's streaming response.

    Raises LLMError before the first yield when the model is unreachable or
    rejects the request; after the first yield an error propagates mid-stream
    (the caller decides what that means — see generate_stream).
    """
    cfg = current_app.config
    key = cfg["OPENROUTER_API_KEY"]
    if not key:
        raise LLMError("OPENROUTER_API_KEY is not set")

    body = _body(model, system, user, max_tokens, temperature)
    body["stream"] = True

    res = _session.post(
        f"{cfg['OPENROUTER_BASE']}/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": cfg["PUBLIC_URL"],
            "X-Title": "Curio",
        },
        json=body,
        stream=True,
        # The read timeout applies between chunks on a streaming response, so
        # this bounds stalls, not total duration — a stream that is actually
        # producing tokens is allowed to keep going.
        timeout=timeout if timeout is not None else cfg["OPENROUTER_TIMEOUT"],
    )
    if res.status_code != 200:
        detail = res.text[:200]
        res.close()
        raise LLMError(f"HTTP {res.status_code}: {detail}")

    # SSE bodies arrive without an explicit charset, and requests' fallback
    # guess for text/* is Latin-1 — which turns every UTF-8 curly quote into
    # "â€™" on screen. The stream is UTF-8; say so before decoding.
    res.encoding = "utf-8"

    try:
        for line in res.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data:"):
                continue
            payload = line[len("data:"):].strip()
            if payload == "[DONE]":
                return
            try:
                delta = json.loads(payload)["choices"][0].get("delta", {})
            except (ValueError, KeyError, IndexError, TypeError):
                continue  # keep-alives and malformed frames are not fatal
            chunk = delta.get("content")
            if chunk:
                yield chunk
    finally:
        res.close()


def generate_stream_events(system: str, user: str, intent: str, max_tokens: int = 1000):
    """Yield ("delta", chunk) prose events, walking the chain — but only
    UNTIL first content — plus ("status", {"attempt": n}) when the walk moves
    on to its nth model, so a caller can tell the reader the wait is a retry
    rather than a hang. The payload carries only the attempt number: which
    models are being tried is infrastructure, not something for the screen.

    The fallback chain and streaming are fundamentally at odds: once a byte
    has reached the client, silently switching to another model would splice
    two different answers mid-sentence. So the rule is: fall through freely
    while nothing has been yielded; after the first chunk, a failure raises
    and the caller surfaces it (the client falls back to the non-streaming
    endpoint, a fresh call).

    Stats record latency as time-to-first-token — not directly comparable to
    the full-response latencies bench-models reports.
    """
    chain = chain_for(intent)
    if not chain:
        raise LLMError("no models configured")

    temperature = _temperature_for(intent)
    # Same overall deadline as generate(): before this, the pre-first-token
    # walk could take a full OPENROUTER_TIMEOUT per model — longer than the
    # whole non-streaming path — while the client showed only a spinner. Only
    # NEW attempts check it; a stream already delivering tokens is never cut.
    deadline = time.monotonic() + current_app.config["GENERATION_BUDGET"]
    last_error = "no models attempted"
    for attempt, model in enumerate(chain, 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LLMError(f"generation budget exhausted; last: {last_error}")
        if attempt > 1:
            yield ("status", {"attempt": attempt})
        started = time.monotonic()
        yielded = False
        try:
            for chunk in _post_stream(
                model, system, user, max_tokens, temperature,
                timeout=min(current_app.config["OPENROUTER_TIMEOUT"], remaining),
            ):
                if not yielded:
                    yielded = True
                    _record(model, intent, True, int((time.monotonic() - started) * 1000), None)
                    _note_success(model)
                yield ("delta", chunk)
            if yielded:
                return
            # Stream closed without a single token: treat as this model failing.
            last_error = "stream produced no content"
            _record(model, intent, False, int((time.monotonic() - started) * 1000), last_error)
            _note_failure(model)
        except (LLMError, requests.RequestException) as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            last_error = f"{type(exc).__name__}: {exc}"
            if yielded:
                # Content already left the building; no silent model swap.
                _record(model, intent, False, elapsed, f"mid-stream: {last_error}")
                raise LLMError(f"stream died mid-answer: {last_error}")
            _record(model, intent, False, elapsed, last_error)
            _mark_dead_if_retired(model, last_error)
            _note_failure(model)
            log.warning("model %s failed before first token (%s) — falling through", model, last_error)

    raise LLMError(last_error)


def generate_stream(system: str, user: str, intent: str, max_tokens: int = 1000):
    """Chunks only — the events walk with the status markers dropped, for
    callers (more/ask) whose SSE protocol has no status frame."""
    for kind, payload in generate_stream_events(system, user, intent, max_tokens):
        if kind == "delta":
            yield payload


def generate(
    system: str,
    user: str,
    intent: str = "generic",
    max_tokens: int = 1000,
    models: list[str] | None = None,
    validate: Callable[[dict], object] | None = None,
) -> dict:
    """Run the chain until one model returns parseable JSON.

    `max_tokens` defaults to 1000 for the same reason the artifact used it: a
    low cap truncates the JSON and breaks parsing. Terseness is enforced by the
    prompt, not by starving the model of tokens.

    `validate` lets the caller say what "usable" means beyond parseable —
    e.g. a non-empty "answer" key. A parsed-but-unusable reply walks the
    chain exactly like unparseable JSON and is recorded as a model failure;
    without it, `{"answer": ""}` counted as a success and the endpoint 502'd
    with two perfectly good fallback models never consulted.
    """
    chain = models if models is not None else chain_for(intent)
    if not chain:
        raise LLMError("no models configured")

    temperature = _temperature_for(intent)
    # One deadline across the whole chain. Each attempt also gets its
    # per-request timeout clamped to what's left, so the worst case is
    # roughly the budget — not budget-plus-one-more-timeout.
    deadline = time.monotonic() + current_app.config["GENERATION_BUDGET"]
    last_error = "no models attempted"
    for model in chain:
        for attempt in range(PARSE_ATTEMPTS_PER_MODEL):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LLMError(f"generation budget exhausted; last: {last_error}")
            started = time.monotonic()
            try:
                raw = _post(
                    model, system, user, max_tokens,
                    json_mode=(attempt == 0), temperature=temperature,
                    timeout=min(current_app.config["OPENROUTER_TIMEOUT"], remaining),
                )
            except (LLMError, requests.RequestException) as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                last_error = f"{type(exc).__name__}: {exc}"
                _record(model, intent, False, elapsed, last_error)
                _mark_dead_if_retired(model, last_error)
                _note_failure(model)
                log.warning("model %s failed (%s) — falling through", model, last_error)
                break  # transport/quota problem: don't retry this model, move on

            elapsed = int((time.monotonic() - started) * 1000)
            try:
                parsed = parse_json_loose(raw)
            except ValueError as exc:
                last_error = f"unparseable: {exc}"
                _record(model, intent, False, elapsed, last_error)
                if attempt + 1 == PARSE_ATTEMPTS_PER_MODEL:
                    _note_failure(model)
                log.warning(
                    "model %s returned unparseable JSON (attempt %d/%d)",
                    model, attempt + 1, PARSE_ATTEMPTS_PER_MODEL,
                )
                continue  # give this model its second chance, without json_mode

            if validate is not None and not validate(parsed):
                last_error = "parsed but failed validation"
                _record(model, intent, False, elapsed, last_error)
                if attempt + 1 == PARSE_ATTEMPTS_PER_MODEL:
                    _note_failure(model)
                log.warning(
                    "model %s returned JSON without the goods (attempt %d/%d)",
                    model, attempt + 1, PARSE_ATTEMPTS_PER_MODEL,
                )
                continue

            _record(model, intent, True, elapsed, None)
            _note_success(model)
            return parsed

    raise LLMError(last_error)


def generate_raw(
    model: str, system: str, user: str, max_tokens: int = 1000, intent: str = "admin_test"
) -> dict:
    """Single-model call that reports what happened — powers the admin test button.

    `intent` is recorded against the call so a bulk benchmark doesn't masquerade
    as ordinary admin testing in the stats.
    """
    started = time.monotonic()
    try:
        raw = _post(
            model, system, user, max_tokens,
            json_mode=True, temperature=_temperature_for(intent),
        )
    except (LLMError, requests.RequestException) as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        _record(model, intent, False, elapsed, str(exc))
        return {"ok": False, "raw": None, "parsed": None, "latencyMs": elapsed, "error": str(exc)}

    elapsed = int((time.monotonic() - started) * 1000)
    try:
        parsed = parse_json_loose(raw)
    except ValueError as exc:
        _record(model, intent, False, elapsed, f"unparseable: {exc}")
        return {"ok": False, "raw": raw, "parsed": None, "latencyMs": elapsed, "error": str(exc)}

    _record(model, intent, True, elapsed, None)
    return {"ok": True, "raw": raw, "parsed": parsed, "latencyMs": elapsed, "error": None}


def list_free_models() -> list[dict]:
    """OpenRouter catalogue, filtered to the free variants."""
    cfg = current_app.config
    res = _session.get(f"{cfg['OPENROUTER_BASE']}/models", timeout=20)
    res.raise_for_status()
    models = []
    for m in res.json().get("data", []):
        mid = m.get("id", "")
        if not mid.endswith(":free"):
            continue
        models.append(
            {
                "id": mid,
                "name": m.get("name", mid),
                "contextLength": m.get("context_length"),
                "description": (m.get("description") or "")[:300],
            }
        )
    models.sort(key=lambda m: m["id"])
    return models


def stats_rollup(days: int = 7) -> dict:
    """Per-model success rate and latency over a recent window."""
    rows = query(
        "SELECT model, ok, latency_ms, error, created_at FROM model_stats "
        "WHERE created_at >= datetime('now', ?) ORDER BY created_at DESC",
        (f"-{int(days)} days",),
    )
    by_model: dict[str, dict] = {}
    for r in rows:
        s = by_model.setdefault(
            r["model"], {"model": r["model"], "calls": 0, "ok": 0, "latencies": [], "lastError": None}
        )
        s["calls"] += 1
        if r["ok"]:
            s["ok"] += 1
            if r["latency_ms"] is not None:
                s["latencies"].append(r["latency_ms"])
        elif s["lastError"] is None:
            s["lastError"] = r["error"]

    out = []
    for s in by_model.values():
        lat = sorted(s["latencies"])
        out.append(
            {
                "model": s["model"],
                "calls": s["calls"],
                "okRate": round(s["ok"] / s["calls"], 3) if s["calls"] else 0.0,
                "p50Ms": lat[len(lat) // 2] if lat else None,
                "p95Ms": lat[max(0, int(len(lat) * 0.95) - 1)] if lat else None,
                "lastError": s["lastError"],
            }
        )
    out.sort(key=lambda s: (-s["okRate"], s["model"]))
    return {"days": days, "models": out}
