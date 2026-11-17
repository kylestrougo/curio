"""The Wikipedia footnote: match a page's topic to an article, cached.

Two free, keyless Wikimedia calls, made server-side from the Pi:

1. Full-text search (`action=query&list=search`) maps a stylized page title
   like "Why Venus spins backwards" to the closest article. Full-text search
   handles question-shaped titles far better than title-prefix search.
2. The REST summary endpoint returns a clean 1-3 sentence extract, a
   thumbnail, and the canonical article URL.

Results land in `wiki_cache`, **including negative results** — "no article
for this" is an answer worth remembering. Transport errors are never cached,
so a Wikipedia blip doesn't blank a topic for a month. The one LLM call per
tap law is untouched: this spends none of the model budget.
"""
from __future__ import annotations

import logging
import urllib.parse

import requests

from .db import execute, query

log = logging.getLogger(__name__)

SEARCH_URL = "https://en.wikipedia.org/w/api.php"
SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"

# Wikimedia asks automated clients to identify themselves. Generic on
# purpose: the app's name, never anything about its users.
USER_AGENT = "Curio/1.0 (self-hosted curiosity engine)"

TIMEOUT_S = 4
TTL_DAYS = 30

# One pooled session — same reasoning as llm.py: a bare request pays a fresh
# TCP+TLS handshake on the Pi's A53 every time; the pool keeps it.
_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


class WikiUnavailable(RuntimeError):
    """Wikipedia couldn't be asked right now (transport trouble, 5xx).

    Distinct from "asked, no article": only the latter is cacheable.
    """


def _topic_key(topic: str) -> str:
    return topic.strip().lower()


def _search_title(topic: str) -> str | None:
    """The closest article title for a topic, or None when search finds none."""
    res = _session.get(
        SEARCH_URL,
        params={
            "action": "query",
            "list": "search",
            "srsearch": topic,
            "srlimit": 1,
            "srprop": "",
            "format": "json",
        },
        timeout=TIMEOUT_S,
    )
    if res.status_code != 200:
        raise WikiUnavailable(f"search HTTP {res.status_code}")
    hits = (((res.json() or {}).get("query") or {}).get("search")) or []
    if not hits or not hits[0].get("title"):
        return None
    return hits[0]["title"]


def _summary(title: str) -> dict | None:
    """The REST summary for an article title, or None when there isn't one."""
    res = _session.get(
        SUMMARY_URL + urllib.parse.quote(title.replace(" ", "_"), safe=""),
        params={"redirect": "true"},
        timeout=TIMEOUT_S,
    )
    if res.status_code == 404:
        return None
    if res.status_code != 200:
        raise WikiUnavailable(f"summary HTTP {res.status_code}")
    data = res.json() or {}
    # Disambiguation pages carry no useful extract; treat them as no match
    # rather than hand the reader a list of links dressed as a summary.
    if data.get("type") == "disambiguation":
        return None
    extract = (data.get("extract") or "").strip()
    if not extract:
        return None
    return {
        "title": data.get("title") or title,
        "extract": extract[:1200],
        "url": ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
        or f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
        "thumb": (data.get("thumbnail") or {}).get("source"),
    }


def _lookup_live(topic: str) -> dict | None:
    try:
        title = _search_title(topic)
        if title is None:
            return None
        return _summary(title)
    except (requests.RequestException, ValueError) as exc:
        raise WikiUnavailable(f"{type(exc).__name__}: {exc}") from exc


def _cached(topic_key: str) -> dict | None:
    row = query(
        "SELECT found, title, extract, url, thumb_url FROM wiki_cache WHERE topic_key = ?",
        (topic_key,),
        one=True,
    )
    if not row:
        return None
    if not row["found"]:
        return {"found": False}
    return {
        "found": True,
        "title": row["title"],
        "extract": row["extract"],
        "url": row["url"],
        "thumb": row["thumb_url"],
    }


def _store(topic_key: str, result: dict | None) -> None:
    execute(
        "INSERT INTO wiki_cache (topic_key, found, title, extract, url, thumb_url) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(topic_key) DO UPDATE SET "
        "found = excluded.found, title = excluded.title, extract = excluded.extract, "
        "url = excluded.url, thumb_url = excluded.thumb_url, created_at = datetime('now')",
        (
            topic_key,
            1 if result else 0,
            result["title"] if result else None,
            result["extract"] if result else None,
            result["url"] if result else None,
            result["thumb"] if result else None,
        ),
    )


def lookup(topic: str) -> dict:
    """The wire-shaped answer for a topic: `{"found": false}` or
    `{"found": true, title, extract, url, thumb}`. Cache first; a genuine
    no-article answer is cached too; an unreachable Wikipedia returns
    `{"found": false}` uncached so the next ask tries again."""
    topic_key = _topic_key(topic)
    cached = _cached(topic_key)
    if cached is not None:
        return cached

    try:
        result = _lookup_live(topic)
    except WikiUnavailable as exc:
        log.warning("wikipedia unavailable for %r: %s", topic, exc)
        return {"found": False}

    _store(topic_key, result)
    if result is None:
        return {"found": False}
    return {"found": True, **result}


def prune(days: int = TTL_DAYS) -> int:
    """Drop entries older than `days`. Returns how many went."""
    before = query("SELECT COUNT(*) AS n FROM wiki_cache", (), one=True)["n"]
    execute(
        "DELETE FROM wiki_cache WHERE created_at < datetime('now', ?)",
        (f"-{int(days)} days",),
    )
    after = query("SELECT COUNT(*) AS n FROM wiki_cache", (), one=True)["n"]
    return before - after
