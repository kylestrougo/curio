"""Door plates: one engraving-style illustration per door title.

The image comes from Pollinations' keyless endpoint — a budget entirely
separate from the OpenRouter text quota, so a plate never costs a door. The
fetch happens here, server-side, for two reasons: the browser hotlinking the
generator would leak every topic a user wanders to a third party from their
own IP, and the cache has to outlive the tab. A plate is fetched once per
title *ever* (shared across users — the same door deserves the same plate)
and kept on disk; the row in `plates` is only bookkeeping, the file is truth.

Images are decoration, never information: a wrong or ugly plate misleads
nobody, so there is no validation beyond "is actually an image".
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import requests
from flask import current_app

log = logging.getLogger(__name__)

# Sentinel: another request holds the fetch line right now. Not a failure —
# it must never cost the title a strike — just "ask again in a moment".
BUSY = object()

# Sentinel: the image service itself is overloaded or unreachable (402/429/
# 5xx/timeouts — Pollinations load-sheds its anonymous tier under pressure).
# Nothing wrong with the title, so no strike: the plate arrives on a calmer
# day. Only a content-level rejection (400/403/404) costs an attempt.
TRANSIENT = object()

# Runtime switch, flipped from the admin page (stored in app_config like the
# model chain — no restart). The CURIO_PLATES env flag remains a hard kill
# switch that the admin toggle cannot override.
CONFIG_KEY_PLATES = "plates_enabled"


def plates_on() -> bool:
    if not current_app.config.get("PLATES_ENABLED", True):
        return False
    from .llm import _config_json  # the one shared runtime-config store

    return bool(_config_json(CONFIG_KEY_PLATES, True))


# The locked house style. One template for every plate is what turns a pile
# of AI images into something that reads as a single Victorian encyclopedia.
PLATE_STYLE = (
    "antique scientific engraving of {title}, sepia ink on aged parchment, "
    "fine crosshatching, no text, no lettering, no border"
)

WIDTH, HEIGHT = 640, 448
FETCH_TIMEOUT = 75  # the free tier can take a minute to paint on a slow day
MIN_SPACING = 15.0  # anonymous tier is ~1 request / 15 s; be a good guest
MIN_BYTES = 2048    # anything smaller is an error page, not an engraving

# One fetch at a time, process-wide, with the spacing enforced inside the
# lock — concurrent doors queue up rather than hammering the free endpoint.
_fetch_lock = threading.Lock()
_last_fetch = 0.0


def plate_key(title: str) -> str:
    """Stable key for a title: case- and whitespace-insensitive."""
    norm = " ".join(str(title or "").casefold().split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()


def plate_dir() -> Path:
    d = Path(current_app.instance_path) / "plates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def plate_path(key: str) -> Path:
    return plate_dir() / f"{key}.jpg"


def plate_url(title: str, token: str = "") -> str:
    prompt = PLATE_STYLE.format(title=" ".join(str(title or "").split()))
    seed = int(plate_key(title)[:8], 16)  # stable per title: refetches match
    url = (
        "https://image.pollinations.ai/prompt/"
        + quote(prompt, safe="")
        + f"?width={WIDTH}&height={HEIGHT}&seed={seed}&nologo=true"
    )
    # A (free) registered token, when the operator saves one in .env, lifts
    # the anonymous tier's load-shedding 402s almost entirely.
    if token:
        url += "&token=" + quote(token, safe="")
    return url


def fetch_plate(title: str):
    """Fetch the engraving for a title: bytes, None (failed), or BUSY.

    BUSY, not blocking, when another fetch holds the line: a queue of plate
    requests each sleeping toward its 15-second slot would eat the Pi's few
    worker threads and slow the whole app for an ornament. The client asks
    again in a little while instead. Real failures are logged — quiet for
    the reader, visible in journalctl.
    """
    global _last_fetch
    token = ""
    try:
        token = current_app.config.get("POLLINATIONS_TOKEN", "")
    except RuntimeError:  # no app context (shouldn't happen in requests)
        pass
    if not _fetch_lock.acquire(blocking=False):
        return BUSY
    try:
        wait = MIN_SPACING - (time.monotonic() - _last_fetch)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = requests.get(plate_url(title, token), timeout=FETCH_TIMEOUT)
        except requests.RequestException as e:
            log.info("plate fetch for %r failed: %s", title, e.__class__.__name__)
            return TRANSIENT
        finally:
            _last_fetch = time.monotonic()
    finally:
        _fetch_lock.release()
    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code == 200 and ctype.startswith("image/") and len(resp.content) >= MIN_BYTES:
        return resp.content
    # Non-image responses carry a JSON reason — log it, don't guess at it.
    body = "" if ctype.startswith("image/") else resp.text[:200].replace("\n", " ")
    log.info(
        "plate fetch for %r rejected: status=%s ctype=%s bytes=%s body=%s",
        title, resp.status_code, ctype, len(resp.content), body,
    )
    if resp.status_code in (402, 408, 425, 429) or resp.status_code >= 500:
        return TRANSIENT
    return None


def valid_key(key) -> bool:
    return isinstance(key, str) and bool(re.fullmatch(r"[0-9a-f]{40}", key))
