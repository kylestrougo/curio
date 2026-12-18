"""Configuration, read from the environment.

Nothing secret is ever hard-coded or committed; see .env.example for the shape.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> None:
    """Load .env, letting it beat anything already in the environment.

    override=True is deliberate. Without it an unrelated export in the operator's
    shell silently shadows the file they actually edited — and because systemd
    passes the same file in as EnvironmentFile, the result is a service that
    works while `flask ...` in a terminal fails against the same config, which is
    a genuinely baffling thing to debug. A key exported for some other tool is
    far more likely to be stale than the file deployed next to the app, so the
    file wins.
    """
    load_dotenv(path, override=True)


_load_env(BASE_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class Config:
    # ── Core ────────────────────────────────────────────────────────────
    SECRET_KEY = os.environ.get("CURIO_SECRET_KEY", "")
    DATABASE = os.environ.get("CURIO_DB", str(BASE_DIR / "curio.db"))
    # Where the built frontend lands. Flask serves it directly so the Pi
    # doesn't need a second web server in front.
    STATIC_DIR = os.environ.get("CURIO_STATIC_DIR", str(BASE_DIR.parent / "frontend" / "dist"))
    PUBLIC_URL = os.environ.get("CURIO_PUBLIC_URL", "http://localhost:5000").rstrip("/")

    # ── Sessions ────────────────────────────────────────────────────────
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("CURIO_COOKIE_SECURE", True)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 30  # 30 days

    # ── OpenRouter ──────────────────────────────────────────────────────
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
    OPENROUTER_BASE = os.environ.get(
        "OPENROUTER_BASE", "https://openrouter.ai/api/v1"
    ).rstrip("/")
    # Sent as HTTP-Referer/X-Title; OpenRouter uses these for attribution.
    OPENROUTER_TIMEOUT = _int("OPENROUTER_TIMEOUT", 45)
    # Reasoning models spend max_tokens on hidden thinking and hand back an
    # empty message: 2026-11-09, every model in the chain under 50% success,
    # the common failure "empty response". Off asks OpenRouter to skip the
    # thinking (reasoning: {enabled: false}); set 1 to let models think.
    OPENROUTER_REASONING = _bool("OPENROUTER_REASONING", False)
    # Hard ceiling on one generation across the WHOLE chain. Without it the
    # worst case was every model timing out in sequence — 6 attempts × 90s
    # with a user watching a spinner and a waitress thread (of 4) held the
    # entire time. A lone slow-but-working model that needed 80s now fails
    # instead; with free-model p95s in single-digit seconds, that trade is
    # right for this hardware.
    GENERATION_BUDGET = _int("CURIO_GENERATION_BUDGET", 60)

    # Fallback chain used until an admin saves one. Free models churn — these
    # are a starting point to be re-picked from the admin page, not gospel.
    DEFAULT_MODEL_CHAIN = [
        m.strip()
        for m in os.environ.get(
            "CURIO_MODEL_CHAIN",
            "meta-llama/llama-3.3-70b-instruct:free,"
            "google/gemma-2-9b-it:free,"
            "mistralai/mistral-7b-instruct:free",
        ).split(",")
        if m.strip()
    ]

    # ── Abuse guards ────────────────────────────────────────────────────
    # Open signup means the generate endpoints are public. These caps protect
    # the shared free-model daily quota.
    DAILY_CAP_USER = _int("CURIO_DAILY_CAP_USER", 300)
    DAILY_CAP_ANON_IP = _int("CURIO_DAILY_CAP_ANON_IP", 40)
    SIGNUP_CAP_IP = _int("CURIO_SIGNUP_CAP_IP", 5)

    # ── Door plates (free image API, separate from the OpenRouter quota) ─
    PLATES_ENABLED = _bool("CURIO_PLATES", True)
    # Global (not per-user) cap on new plate fetches per UTC day: the thing
    # being protected is the free image endpoint itself, not user fairness.
    PLATES_DAILY_CAP = _int("CURIO_PLATES_DAILY_CAP", 80)
    # Optional free registered Pollinations token (auth.pollinations.ai).
    # Without one, the anonymous tier load-sheds (402) on busy days.
    POLLINATIONS_TOKEN = os.environ.get("CURIO_POLLINATIONS_TOKEN", "")

    # ── Email (Gmail SMTP + app password, per handoff decision #2) ──────
    SMTP_HOST = os.environ.get("CURIO_SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = _int("CURIO_SMTP_PORT", 587)
    SMTP_USER = os.environ.get("CURIO_SMTP_USER", "")
    SMTP_PASSWORD = os.environ.get("CURIO_SMTP_PASSWORD", "")
    MAIL_FROM = os.environ.get("CURIO_MAIL_FROM", "") or os.environ.get("CURIO_SMTP_USER", "")
    MAIL_FROM_NAME = os.environ.get("CURIO_MAIL_FROM_NAME", "Curio")
    # Dry-run prints the email to the log instead of sending. Handy on first deploy.
    MAIL_DRY_RUN = _bool("CURIO_MAIL_DRY_RUN", False)
    # Fallback timezone for "send around": rows saved before timezones existed
    # (and browsers that won't say) carry '' and get this instead. Eastern by
    # default — the promise is "8pm EST unless changed", and a UTC fallback
    # would quietly deliver that 8pm in the afternoon. Override with
    # CURIO_DEFAULT_TZ where your users actually are.
    DEFAULT_TZ = os.environ.get("CURIO_DEFAULT_TZ", "America/New_York")

    # The single admin. First account created with this email is promoted.
    ADMIN_EMAIL = os.environ.get("CURIO_ADMIN_EMAIL", "")
