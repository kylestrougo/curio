"""The daily email — "doors for today".

Product constraint, from the brief, that governs every line here: this is an
**invitation, not a hook**. Concretely that means:

* Emails are on by default (8pm Eastern). A user with no saved topics gets
  curated wildcard doors, never an LLM guess about who they are.
* No open tracking pixels, no click tracking, no "we miss you" copy, no
  streaks, no escalating frequency.
* One-click unsubscribe, no login required, honoured instantly.

Delivery is Gmail SMTP with an app password (handoff decision #2), reusing the
pattern already working on this Pi.
"""
from __future__ import annotations

import html
import json
import logging
import secrets
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, jsonify, redirect, request
from flask_login import current_user, login_required

from . import prompts, seedpool
from .db import execute, query
from .llm import LLMError, generate

log = logging.getLogger(__name__)
bp = Blueprint("email", __name__)

FREQUENCIES = {"daily", "weekdays", "weekly"}

# Every email holds six doors. When the reader has saved interests, two of the
# six are generated from them and the rest are curated wildcards; with no
# interests (or a failed generation) the pool supplies all six.
TOTAL_DOORS = 6
INTEREST_DOORS = 2

# One small pointer at a corner of the app, rotating with the calendar. Each
# `view` must be a value the frontend's ?view= deep link accepts.
TIPS = [
    {
        "tip": "The Atlas draws a map of every realm you've wandered — islands grow as you read.",
        "label": "Open your atlas",
        "view": "atlas",
    },
    {
        "tip": "Inside the Atlas, the Explore toggle turns the map into one big world you can drag around.",
        "label": "Go roaming",
        "view": "atlas",
    },
    {
        "tip": "The Trail keeps tonight's path — retrace any step without losing your place.",
        "label": "See your trail",
        "view": "map",
    },
    {
        "tip": "Save a page and it keeps the exact text you read, ready to reopen any evening.",
        "label": "Visit your shelf",
        "view": "saved",
    },
    {
        "tip": "End a wander with Save & close and Curio writes you a small recap of where you went.",
        "label": "Read your recaps",
        "view": "recap",
    },
    {
        "tip": "Themes live in settings — Lamplight is made for reading after dark.",
        "label": "Pick a theme",
        "view": "settings",
    },
    {
        "tip": "On any page, the lenses recast what you're reading — simpler, stranger, or from another angle.",
        "label": "Open a door and try one",
        "view": "home",
    },
    {
        "tip": "Pages can read themselves aloud — look for the speaker button at the top of any page.",
        "label": "Start a wander",
        "view": "home",
    },
]


def _tip_of_the_day(local_now: datetime) -> dict:
    """The same tip for everyone on a given date, moving on with the calendar."""
    return TIPS[local_now.timetuple().tm_yday % len(TIPS)]


# ── time, on the user's clock ───────────────────────────────────────────
#
# "Send around 11pm" has to mean the user's 11pm. The scheduling gate used to
# compare send_hour against the UTC clock, which delivered a New York user's
# 11pm email at 7pm all summer. The browser now reports an IANA zone on
# settings save; everything schedule-shaped below runs on that clock — the
# hour, the weekday, AND the date written to last_sent_on. The date matters
# as much as the hour: 23:00 in New York is 03:00 *tomorrow* in UTC, so a
# UTC-dated guard would mark the wrong day sent and allow a duplicate.


def _valid_tz(name) -> str:
    """The IANA name if the zone database knows it, else ''."""
    if not isinstance(name, str) or not name or len(name) > 64:
        return ""
    try:
        ZoneInfo(name)
    except Exception:
        return ""
    return name


def _user_tz(prefs) -> ZoneInfo:
    """The user's zone, then the configured default, then UTC.

    The double fallback is deliberate: a typo in CURIO_DEFAULT_TZ must degrade
    to UTC scheduling, not kill the entire hourly cron run for every user.
    """
    for name in (prefs["timezone"], current_app.config["DEFAULT_TZ"]):
        if _valid_tz(name):
            return ZoneInfo(name)
    return ZoneInfo("UTC")


def _local_now(prefs, now: datetime) -> datetime:
    return now.astimezone(_user_tz(prefs))


def user_zone(user_id: int) -> ZoneInfo:
    """The zone a user's calendar day runs on, by user id.

    The quiz borrows the email system's timezone capture: its deck must turn
    at the user's own midnight, not UTC's — a New York evening is already
    tomorrow in UTC. Users who never saved email settings have no prefs row
    and fall to CURIO_DEFAULT_TZ, same as the email schedule does.
    """
    row = query(
        "SELECT timezone FROM email_prefs WHERE user_id = ?", (user_id,), one=True
    )
    return _user_tz(row if row is not None else {"timezone": ""})


def remember_timezone(user_id: int, name) -> None:
    """Keep a browser-reported IANA zone as the user's own.

    The quiz sends the device's zone with every open: the deck must turn at
    the midnight the user is watching, and the stored zone — which the
    deal-quizzes cron and the email schedule also run on — follows the device
    they actually hold, exactly as the settings save does. An invalid or
    absent name changes nothing.
    """
    tz = _valid_tz(name)
    if not tz:
        return
    ensure_prefs_row(user_id)
    execute(
        "UPDATE email_prefs SET timezone = ? WHERE user_id = ? AND timezone <> ?",
        (tz, user_id, tz),
    )


# ── preferences ─────────────────────────────────────────────────────────


def ensure_prefs_row(user_id: int) -> None:
    """Seed the default prefs row — on, 8pm, Eastern — if the user has none.

    The single definition of the default. Signup calls it, the settings
    endpoints call it, and the cron calls it for every user it finds without
    a row — so "emails are on by default" holds for every account however it
    came to exist, while OR IGNORE means a user who unsubscribed (their row
    stays, enabled = 0) is never resurrected.
    """
    execute(
        "INSERT OR IGNORE INTO email_prefs (user_id, enabled, send_hour, timezone, unsub_token) "
        "VALUES (?, 1, 20, 'America/New_York', ?)",
        (user_id, secrets.token_urlsafe(24)),
    )


def _ensure_prefs_for_all_users() -> None:
    """Give every row-less user the default prefs before the due-check runs.

    Accounts from before signup seeded prefs — whose owners never opened
    settings — had no row at all, and a cron that only reads email_prefs
    mailed them nothing, forever. Healing here (hourly, normally a no-op)
    rather than in a one-time migration means any future way of creating a
    user is covered the same evening, not at the next deploy.
    """
    missing = query(
        "SELECT u.id FROM users u LEFT JOIN email_prefs p ON p.user_id = u.id "
        "WHERE p.user_id IS NULL"
    )
    for row in missing:
        ensure_prefs_row(row["id"])


def _prefs_row(user_id: int):
    ensure_prefs_row(user_id)
    return query("SELECT * FROM email_prefs WHERE user_id = ?", (user_id,), one=True)


def _prefs_json(row) -> dict:
    try:
        topics = json.loads(row["topics_json"])
    except (ValueError, TypeError):
        topics = []
    return {
        "enabled": bool(row["enabled"]),
        "topics": topics,
        "wildcard": bool(row["wildcard"]),
        "sendHour": row["send_hour"],
        "frequency": row["frequency"],
        "timezone": row["timezone"],
        "lastSentOn": row["last_sent_on"],
    }


@bp.get("/api/email-prefs")
@login_required
def get_prefs():
    return jsonify(_prefs_json(_prefs_row(current_user.id)))


@bp.put("/api/email-prefs")
@login_required
def put_prefs():
    _prefs_row(current_user.id)  # ensure it exists
    data = request.get_json(silent=True) or {}

    topics = []
    if isinstance(data.get("topics"), list):
        for t in data["topics"][:15]:
            if isinstance(t, str) and t.strip():
                topics.append(t.strip()[:80])

    hour = data.get("sendHour", 20)
    hour = hour if isinstance(hour, int) and 0 <= hour <= 23 else 20

    frequency = data.get("frequency", "daily")
    frequency = frequency if frequency in FREQUENCIES else "daily"

    # Clamp-don't-reject, like sendHour: an unknown zone stores '' and the
    # server default applies. The browser sends this automatically on save.
    tz = _valid_tz(data.get("timezone"))

    execute(
        "UPDATE email_prefs SET enabled = ?, topics_json = ?, wildcard = ?, "
        "send_hour = ?, frequency = ?, timezone = ? WHERE user_id = ?",
        (
            1 if data.get("enabled") else 0,
            json.dumps(topics),
            1 if data.get("wildcard", True) else 0,
            hour,
            frequency,
            tz,
            current_user.id,
        ),
    )
    return jsonify(_prefs_json(_prefs_row(current_user.id)))


# ── unsubscribe + deep links ────────────────────────────────────────────


@bp.get("/unsub/<token>")
def unsubscribe(token: str):
    """One click, no login, instant. Never a 'are you sure?' interstitial."""
    row = query("SELECT user_id FROM email_prefs WHERE unsub_token = ?", (token,), one=True)
    if row:
        execute("UPDATE email_prefs SET enabled = 0 WHERE user_id = ?", (row["user_id"],))
    # Same page either way — an invalid token shouldn't confirm or deny an account.
    return (
        "<!doctype html><meta charset='utf-8'>"
        "<title>Unsubscribed — Curio</title>"
        "<style>body{font-family:Georgia,serif;background:#F4F2EB;color:#1C2B3A;"
        "display:grid;place-items:center;height:100vh;margin:0;text-align:center;padding:24px}"
        "a{color:#A9781F}</style>"
        "<div><h1>Unsubscribed.</h1>"
        "<p>No more daily doors. You can turn them back on any time in settings.</p>"
        f"<p><a href='{html.escape(current_app.config['PUBLIC_URL'])}'>Back to Curio</a></p></div>"
    )


@bp.get("/api/door/<token>")
def resolve_door(token: str):
    """Exchange an emailed deep-link token for the door it points at."""
    row = query("SELECT label, kind FROM door_tokens WHERE token = ?", (token,), one=True)
    if not row:
        return jsonify({"error": "not_found", "message": "That door has closed."}), 404
    return jsonify({"label": row["label"], "type": row["kind"]})


@bp.get("/d/<token>")
def deep_link(token: str):
    """Email link → the app, already opening that door."""
    return redirect(f"{current_app.config['PUBLIC_URL']}/?door={token}", code=302)


# ── sending ─────────────────────────────────────────────────────────────


def _make_door_token(user_id: int, label: str, kind: str) -> str:
    token = secrets.token_urlsafe(12)
    execute(
        "INSERT INTO door_tokens (token, user_id, label, kind) VALUES (?, ?, ?, ?)",
        (token, user_id, label, kind),
    )
    return token


def _render(
    email: str,
    doors: list[dict],
    unsub_token: str,
    settings_note: bool = False,
    tip: dict | None = None,
) -> tuple[str, str]:
    base = current_app.config["PUBLIC_URL"]
    unsub_url = f"{base}/unsub/{unsub_token}"
    settings_url = f"{base}/?view=settings"

    lines = ["Doors for today", "", ]
    for d in doors:
        lines.append(f"  {d['label']}")
        lines.append(f"  {base}/d/{d['token']}")
        lines.append("")
    if tip:
        lines += [
            f"Tip of the day: {tip['tip']}",
            f"  {tip['label']}: {base}/?view={tip['view']}",
            "",
        ]
    if settings_note:
        lines += [
            "These are wildcards — save what you're curious about in settings "
            f"to steer them: {settings_url}",
            "",
        ]
    lines += ["—", "Turn these off any time: " + unsub_url]
    text = "\n".join(lines)

    items = "".join(
        f"<li style='margin:0 0 18px'>"
        f"<a href='{base}/d/{html.escape(d['token'])}' "
        f"style='color:#1C2B3A;font-size:19px;text-decoration:none;"
        f"border-bottom:2px solid #A9781F;padding-bottom:2px'>"
        f"{html.escape(d['label'])}</a></li>"
        for d in doors
    )
    html_body = (
        "<div style='background:#F4F2EB;padding:32px 20px;font-family:Georgia,serif;color:#1C2B3A'>"
        "<div style='max-width:520px;margin:0 auto'>"
        "<p style='font-family:Helvetica,Arial,sans-serif;font-size:11px;letter-spacing:2px;"
        "text-transform:uppercase;color:#A9781F;font-weight:600;margin:0 0 18px'>Curio — doors for today</p>"
        f"<ul style='list-style:none;padding:0;margin:0 0 28px;line-height:1.4'>{items}</ul>"
        "<p style='font-size:14px;color:#4A5A68;line-height:1.6;margin:0 0 24px'>"
        "Follow one, or none. They'll keep just as well tomorrow.</p>"
        + (
            "<p style='font-size:14px;color:#4A5A68;line-height:1.6;margin:0 0 24px'>"
            "<span style='font-family:Helvetica,Arial,sans-serif;font-size:11px;"
            "letter-spacing:2px;text-transform:uppercase;color:#A9781F;font-weight:600'>"
            "Tip of the day</span><br>"
            f"{html.escape(tip['tip'])} "
            f"<a href='{html.escape(base)}/?view={html.escape(tip['view'])}' "
            f"style='color:#A9781F'>{html.escape(tip['label'])}</a></p>"
            if tip
            else ""
        )
        + (
            "<p style='font-size:14px;color:#4A5A68;line-height:1.6;margin:0 0 24px'>"
            "These are wildcards — <a href='" + html.escape(settings_url) + "' "
            "style='color:#A9781F'>save what you're curious about in settings</a> "
            "to steer them.</p>"
            if settings_note
            else ""
        )
        + "<p style='font-family:Helvetica,Arial,sans-serif;font-size:11px;color:#4A5A68'>"
        f"<a href='{html.escape(unsub_url)}' style='color:#4A5A68'>Stop these emails</a></p>"
        "</div></div>"
    )
    return text, html_body


def _send(to_email: str, subject: str, text: str, html_body: str) -> bool:
    cfg = current_app.config
    if cfg["MAIL_DRY_RUN"]:
        log.info("[DRY RUN] would email %s: %s\n%s", to_email, subject, text)
        return True
    if not cfg["SMTP_USER"] or not cfg["SMTP_PASSWORD"]:
        log.error("SMTP not configured; skipping email to %s", to_email)
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg["MAIL_FROM_NAME"], cfg["MAIL_FROM"]))
    msg["To"] = to_email
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")

    try:
        _deliver(cfg["SMTP_HOST"], int(cfg["SMTP_PORT"]), cfg["SMTP_USER"], cfg["SMTP_PASSWORD"], msg)
        return True
    except (smtplib.SMTPException, OSError) as exc:
        log.error("failed to send to %s: %s", to_email, exc)
        return False


def _deliver(host: str, port: int, user: str, password: str, msg) -> None:
    """Send over whichever transport the port implies.

    Gmail offers both, and they are not interchangeable: 465 expects TLS from
    the first byte, while 587 opens in clear text and upgrades via STARTTLS.
    Calling starttls() on 465 hangs until the timeout; connecting plain to 587
    and skipping the upgrade would send the app password in the clear. Choosing
    off the port means a config that works elsewhere works here unchanged.
    """
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
        return
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)


def _is_due(prefs, local_now: datetime) -> bool:
    """Frequency + hour gate, plus a send-once-per-day guard.

    Takes the *already localized* time — every check here (date, hour,
    weekday) must read the same clock, so localization happens once in the
    caller rather than piecemeal here.

    The hour gate is >= on purpose: the cron is hourly, and "at or after"
    means a missed run delays the email an hour instead of dropping the day.
    That same catch-up covers DST's missing spring-forward hour — a 2am
    send_hour on the day 2am doesn't exist goes out at 3. The repeated
    fall-back hour can't double-send; last_sent_on already guards it.
    """
    today = local_now.strftime("%Y-%m-%d")
    if prefs["last_sent_on"] == today:
        return False
    if local_now.hour < prefs["send_hour"]:
        return False

    freq = prefs["frequency"]
    weekday = local_now.weekday()  # Mon=0
    if freq == "weekdays" and weekday > 4:
        return False
    if freq == "weekly" and weekday != 0:
        return False
    return True


def _last_thread(user_id: int) -> str | None:
    """The 'thread to carry' from the user's last closed wander — nice continuity."""
    row = query(
        "SELECT recap_json FROM wanders WHERE user_id = ? AND recap_json IS NOT NULL "
        "ORDER BY closed_at DESC LIMIT 1",
        (user_id,),
        one=True,
    )
    if not row:
        return None
    try:
        return (json.loads(row["recap_json"]) or {}).get("thread") or None
    except (ValueError, TypeError, AttributeError):
        return None


def send_due_emails(force_user_id: int | None = None) -> dict:
    """Called by cron via `flask send-due-emails`. One generation call per user."""
    now = datetime.now(timezone.utc)
    _ensure_prefs_for_all_users()
    rows = query(
        "SELECT p.*, u.email FROM email_prefs p JOIN users u ON u.id = p.user_id "
        "WHERE p.enabled = 1" + (" AND p.user_id = ?" if force_user_id else ""),
        (force_user_id,) if force_user_id else (),
    )

    sent = skipped = failed = 0
    for prefs in rows:
        local_now = _local_now(prefs, now)
        if force_user_id is None and not _is_due(prefs, local_now):
            skipped += 1
            continue

        try:
            topics = json.loads(prefs["topics_json"])
        except (ValueError, TypeError):
            topics = []

        raw_seeds = []
        if topics:
            # Two doors come from the reader's own interests — unless they
            # turned wildcards off, in which case interests carry all six.
            want = INTEREST_DOORS if prefs["wildcard"] else TOTAL_DOORS
            system, user = prompts.email_doors(
                topics, False, _last_thread(prefs["user_id"]), count=want
            )
            try:
                parsed = generate(system, user, intent="email")
            except LLMError as exc:
                # The pool below still fills the email: a quiet LLM is no
                # reason the evening's doors don't arrive.
                log.error("door generation failed for user %s; using the pool: %s",
                          prefs["user_id"], exc)
                parsed = {}
            from .api import spread_interests

            # Interleaved across interests, so trimming to `want` keeps the
            # spread instead of whatever the model led with. Not strict: the
            # pool below tops up a thin hand, so a latched model still mails.
            raw_seeds = spread_interests(parsed.get("seeds"), topics, [])[:want]

        if len(raw_seeds) < TOTAL_DOORS:
            # Top up with curated wildcards from the pool (the whole email,
            # when there are no saved interests).
            taken = {s["label"].strip().lower() for s in raw_seeds}
            for s in seedpool.sample_doors(TOTAL_DOORS):
                if len(raw_seeds) >= TOTAL_DOORS:
                    break
                if s["label"].strip().lower() in taken:
                    continue
                raw_seeds.append(s)

        doors = []
        for seed in raw_seeds[:TOTAL_DOORS]:
            if not isinstance(seed, dict):
                continue
            label = (seed.get("label") or "").strip()[:160]
            if not label:
                continue
            kind = seed.get("type")
            kind = kind if kind in {"fact", "question", "topic"} else "topic"
            doors.append(
                {"label": label, "kind": kind, "token": _make_door_token(prefs["user_id"], label, kind)}
            )
        if not doors:
            failed += 1
            continue

        text, html_body = _render(
            prefs["email"],
            doors,
            prefs["unsub_token"],
            settings_note=not topics,
            tip=_tip_of_the_day(local_now),
        )
        if _send(prefs["email"], "Doors for today", text, html_body):
            # The user's date, not UTC's — see the block comment up top.
            execute(
                "UPDATE email_prefs SET last_sent_on = ? WHERE user_id = ?",
                (local_now.strftime("%Y-%m-%d"), prefs["user_id"]),
            )
            sent += 1
        else:
            failed += 1

    return {"sent": sent, "skipped": skipped, "failed": failed}
