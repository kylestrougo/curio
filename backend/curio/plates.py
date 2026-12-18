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


def plate_url(title: str) -> str:
    prompt = PLATE_STYLE.format(title=" ".join(str(title or "").split()))
    seed = int(plate_key(title)[:8], 16)  # stable per title: refetches match
    return (
        "https://image.pollinations.ai/prompt/"
        + quote(prompt, safe="")
        + f"?width={WIDTH}&height={HEIGHT}&seed={seed}&nologo=true"
    )


def fetch_plate(title: str):
    """Fetch the engraving for a title: bytes, None (failed), or BUSY.

    BUSY, not blocking, when another fetch holds the line: a queue of plate
    requests each sleeping toward its 15-second slot would eat the Pi's few
    worker threads and slow the whole app for an ornament. The client asks
    again in a little while instead. Real failures are logged — quiet for
    the reader, visible in journalctl.
    """
    global _last_fetch
    if not _fetch_lock.acquire(blocking=False):
        return BUSY
    try:
        wait = MIN_SPACING - (time.monotonic() - _last_fetch)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = requests.get(plate_url(title), timeout=FETCH_TIMEOUT)
        except requests.RequestException as e:
            log.info("plate fetch for %r failed: %s", title, e.__class__.__name__)
            return None
        finally:
            _last_fetch = time.monotonic()
    finally:
        _fetch_lock.release()
    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code != 200 or not ctype.startswith("image/") or len(resp.content) < MIN_BYTES:
        log.info(
            "plate fetch for %r rejected: status=%s ctype=%s bytes=%s",
            title, resp.status_code, ctype, len(resp.content),
        )
        return None
    return resp.content


def valid_key(key) -> bool:
    return isinstance(key, str) and bool(re.fullmatch(r"[0-9a-f]{40}", key))
