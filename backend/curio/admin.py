"""Admin surface: which free model is actually behaving this week.

Free models churn constantly, so the point of this page is fast vetting —
see the catalogue, see our own success stats, reorder the chain, and test a
model's JSON discipline before trusting it. Changes take effect immediately;
no restart.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import wraps
from zoneinfo import ZoneInfo

import requests
from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user

from . import plates, prompts
from .db import query
from .llm import (
    CONFIG_KEY_CHAIN,
    CONFIG_KEY_OVERRIDES,
    generate_raw,
    get_chain,
    get_overrides,
    list_free_models,
    set_config_json,
    stats_rollup,
)

bp = Blueprint("admin", __name__, url_prefix="/api/admin")

# Intents the admin test button can exercise, mapped to a representative prompt.
TEST_INTENTS = {
    "page": lambda: prompts.page("Why do we dream?", "question", [], False, []),
    "seeds": lambda: prompts.seeds(4, []),
    "more": lambda: prompts.more("Why do we dream?", "Dreams occur mostly in REM sleep."),
    "ask": lambda: prompts.ask(
        "Why do we dream?", "Dreams occur mostly in REM sleep.", "Do animals dream too?"
    ),
    "recap": lambda: prompts.recap(["Sleep", "REM", "Lucid dreaming"]),
    # email was missing here, which had a sneaky side effect: this dict doubles
    # as the allow-list for per-intent overrides, so an email override saved
    # from /admin was silently dropped while the UI appeared to accept it.
    "email": lambda: prompts.email_doors(["astronomy", "old maps"], True, None),
    "topical_seeds": lambda: prompts.topical_seeds(["deep sea biology", "old maps"], []),
}


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({"error": "unauthorized", "message": "Sign in to do that."}), 401
        if getattr(current_user, "role", "user") != "admin":
            return jsonify({"error": "forbidden", "message": "Admins only."}), 403
        return fn(*args, **kwargs)

    return wrapper


@bp.get("/models")
@admin_required
def models():
    """The OpenRouter free catalogue, joined with our own recent stats."""
    try:
        catalogue = list_free_models()
    except requests.RequestException as exc:
        return jsonify({
            "error": "openrouter_unreachable",
            "message": f"Couldn't reach OpenRouter: {exc}",
        }), 502

    stats = {s["model"]: s for s in stats_rollup(days=7)["models"]}
    for m in catalogue:
        m["stats"] = stats.get(m["id"])
    return jsonify({"models": catalogue, "chain": get_chain()})


@bp.get("/config")
@admin_required
def get_config():
    return jsonify({"chain": get_chain(), "overrides": get_overrides(), "plates": plates.plates_on()})


@bp.put("/config")
@admin_required
def put_config():
    data = request.get_json(silent=True) or {}

    if "chain" in data:
        chain = data["chain"]
        if not isinstance(chain, list) or not chain:
            return jsonify({
                "error": "bad_request",
                "message": "The chain needs at least one model.",
            }), 400
        cleaned = []
        for m in chain[:8]:
            if isinstance(m, str) and m.strip() and m.strip() not in cleaned:
                cleaned.append(m.strip())
        if not cleaned:
            return jsonify({"error": "bad_request", "message": "No valid model ids."}), 400
        set_config_json(CONFIG_KEY_CHAIN, cleaned)

    if "overrides" in data:
        overrides = data["overrides"]
        if not isinstance(overrides, dict):
            return jsonify({"error": "bad_request", "message": "Overrides must be an object."}), 400
        cleaned_ov = {
            k: v.strip()
            for k, v in overrides.items()
            if k in TEST_INTENTS and isinstance(v, str) and v.strip()
        }
        set_config_json(CONFIG_KEY_OVERRIDES, cleaned_ov)

    if "plates" in data:
        # The door-plates switch. Off must cost nothing elsewhere: the
        # endpoints 404, the client learns via /auth/me and reserves no
        # slot, and every other feature runs exactly as before.
        set_config_json(plates.CONFIG_KEY_PLATES, bool(data["plates"]))

    return jsonify({"chain": get_chain(), "overrides": get_overrides(), "plates": plates.plates_on()})


@bp.post("/test")
@admin_required
def test():
    """Run one real generation and show raw + parsed — the fastest way to vet a model."""
    data = request.get_json(silent=True) or {}
    model = (data.get("model") or "").strip()
    intent = data.get("intent") or "page"
    if not model:
        return jsonify({"error": "bad_request", "message": "Pick a model to test."}), 400
    if intent not in TEST_INTENTS:
        return jsonify({
            "error": "bad_request",
            "message": f"Unknown intent. One of: {', '.join(TEST_INTENTS)}",
        }), 400

    system, user = TEST_INTENTS[intent]()
    result = generate_raw(model, system, user)
    result["model"] = model
    result["intent"] = intent
    return jsonify(result)


@bp.get("/stats")
@admin_required
def stats():
    days = request.args.get("days", type=int) or 7
    return jsonify(stats_rollup(days=max(1, min(days, 90))))


def _server_tz() -> ZoneInfo:
    try:
        return ZoneInfo(current_app.config.get("DEFAULT_TZ") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


@bp.get("/usage")
@admin_required
def usage():
    """Doors opened per signed-in user: today / last 7 days / last 30 days.

    Every registered account is listed — a quiet month shows as zeros with a
    lastDoor date, never as a missing row (a vanished name reads as a deleted
    user, which once caused a real scare). One pages row is one door opened
    (the upsert never bumps created_at). Day boundaries are the server's
    DEFAULT_TZ, so an 11pm door doesn't count as tomorrow. Anonymous opens
    are never persisted, so they can't appear here.
    """
    tz = _server_tz()

    def local_dt(stamp):
        try:  # created_at is SQLite's UTC 'YYYY-MM-DD HH:MM:SS'
            return (
                datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
                .replace(tzinfo=timezone.utc)
                .astimezone(tz)
            )
        except (ValueError, TypeError):
            return None

    per: dict[str, dict] = {
        r["email"]: {"email": r["email"], "today": 0, "week": 0, "month": 0, "lastDoor": None}
        for r in query("SELECT email FROM users")
    }

    for r in query(
        "SELECT u.email, MAX(p.created_at) AS last FROM users u "
        "JOIN wanders w ON w.user_id = u.id "
        "JOIN pages p ON p.wander_id = w.id GROUP BY u.id"
    ):
        last = local_dt(r["last"])
        if last and r["email"] in per:
            per[r["email"]]["lastDoor"] = last.date().isoformat()

    today = datetime.now(timezone.utc).astimezone(tz).date()
    for r in query(
        "SELECT u.email, p.created_at FROM pages p "
        "JOIN wanders w ON w.id = p.wander_id "
        "JOIN users u ON u.id = w.user_id "
        "WHERE p.created_at >= datetime('now', '-31 days')"
    ):
        opened = local_dt(r["created_at"])
        s = per.get(r["email"])
        if opened is None or s is None:
            continue
        # 31 days of rows, then the exact 30-local-day cut here, so a UTC
        # timestamp that localizes backwards across midnight still counts.
        age = (today - opened.date()).days
        if age < 0 or age > 29:
            continue
        s["month"] += 1
        if age < 7:
            s["week"] += 1
        if age == 0:
            s["today"] += 1

    users = sorted(per.values(), key=lambda s: (-s["week"], -s["month"], s["email"]))
    return jsonify({"users": users, "timezone": str(tz)})
