"""The Wikipedia footnote: lookup shaping, caching (positive and negative),
transport-failure behaviour, and the /api/wiki endpoint."""
import json

import pytest
import requests

from curio import wiki
from curio.db import query


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class FakeSession:
    """Answers wiki's two GETs in order; records how many were made."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def search_hits(*titles):
    return FakeResponse(payload={"query": {"search": [{"title": t} for t in titles]}})


SEARCH_HIT = search_hits("Venus")
SEARCH_MISS = search_hits()
# The real-world miss that motivated the relevance guard: a poetic page title
# whose words appear in an unrelated article's body text.
DOLORES = FakeResponse(
    payload={
        "title": "Dolores Cannon",
        "description": "American author and hypnotherapist",
        "extract": "Dolores Eilene Taylor Cannon was an American author, self-trained "
        "hypnotherapist, and publisher.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Dolores_Cannon"}},
    }
)
FOSSIL = FakeResponse(
    payload={
        "title": "Fossil Mountain",
        "extract": "Fossil Mountain is a limestone peak whose strata hold marine fossils.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Fossil_Mountain"}},
    }
)
SUMMARY = FakeResponse(
    payload={
        "title": "Venus",
        "extract": "Venus is the second planet from the Sun.",
        "thumbnail": {"source": "https://upload.wikimedia.org/venus.jpg"},
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Venus"}},
    }
)


def _patch(monkeypatch, responses):
    session = FakeSession(responses)
    monkeypatch.setattr(wiki, "_session", session)
    return session


def test_lookup_hit_is_shaped_and_cached(app, monkeypatch):
    session = _patch(monkeypatch, [SEARCH_HIT, SUMMARY])
    with app.app_context():
        out = wiki.lookup("Why Venus spins backwards")
        assert out == {
            "found": True,
            "title": "Venus",
            "extract": "Venus is the second planet from the Sun.",
            "url": "https://en.wikipedia.org/wiki/Venus",
            "thumb": "https://upload.wikimedia.org/venus.jpg",
        }
        assert len(session.calls) == 2
        # Second ask: straight from the cache, no HTTP at all.
        again = wiki.lookup("  why venus SPINS backwards ")
        assert again == out
        assert len(session.calls) == 2


def test_no_article_is_negative_cached(app, monkeypatch):
    session = _patch(monkeypatch, [SEARCH_MISS])
    with app.app_context():
        assert wiki.lookup("qqqq zzzz") == {"found": False}
        row = query("SELECT found FROM wiki_cache WHERE topic_key = ?", ("qqqq zzzz",), one=True)
        assert row is not None and row["found"] == 0
        assert wiki.lookup("qqqq zzzz") == {"found": False}
        assert len(session.calls) == 1


def test_summary_404_is_negative_cached(app, monkeypatch):
    _patch(monkeypatch, [SEARCH_HIT, FakeResponse(status_code=404)])
    with app.app_context():
        assert wiki.lookup("venus") == {"found": False}
        row = query("SELECT found FROM wiki_cache WHERE topic_key = ?", ("venus",), one=True)
        assert row is not None and row["found"] == 0


def test_transport_error_not_cached(app, monkeypatch):
    session = _patch(
        monkeypatch,
        [requests.ConnectionError("down"), SEARCH_HIT, SUMMARY],
    )
    with app.app_context():
        assert wiki.lookup("venus") == {"found": False}
        assert query("SELECT 1 FROM wiki_cache WHERE topic_key = ?", ("venus",), one=True) is None
        # The blip over, the next ask succeeds and caches.
        assert wiki.lookup("venus")["found"] is True
        assert len(session.calls) == 3


def test_search_5xx_not_cached(app, monkeypatch):
    _patch(monkeypatch, [FakeResponse(status_code=503)])
    with app.app_context():
        assert wiki.lookup("venus") == {"found": False}
        assert query("SELECT 1 FROM wiki_cache WHERE topic_key = ?", ("venus",), one=True) is None


def test_unrelated_article_rejected_and_negative_cached(app, monkeypatch):
    session = _patch(monkeypatch, [search_hits("Dolores Cannon"), DOLORES])
    with app.app_context():
        assert wiki.lookup("The Mountain That Remembers the Sea") == {"found": False}
        row = query(
            "SELECT found FROM wiki_cache WHERE topic_key = ?",
            ("the mountain that remembers the sea",),
            one=True,
        )
        assert row is not None and row["found"] == 0
        assert len(session.calls) == 2


def test_second_candidate_wins_when_first_is_unrelated(app, monkeypatch):
    session = _patch(
        monkeypatch,
        [search_hits("Dolores Cannon", "Fossil Mountain"), DOLORES, FOSSIL],
    )
    with app.app_context():
        out = wiki.lookup("The Mountain That Remembers the Sea")
        assert out["found"] is True
        assert out["title"] == "Fossil Mountain"
        assert "description" not in out
        assert len(session.calls) == 3


def test_single_extract_word_is_not_enough(app, monkeypatch):
    """High threshold: one topic word buried in an unrelated article's extract
    no longer counts as a match."""
    one_word = FakeResponse(
        payload={
            "title": "Hypnotic Regression",
            "description": "Therapeutic technique",
            "extract": "Hypnotic regression is a technique; one session recalled a mountain.",
            "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Hypnotic_regression"}},
        }
    )
    _patch(monkeypatch, [search_hits("Hypnotic Regression"), one_word])
    with app.app_context():
        assert wiki.lookup("The Mountain That Remembers the Sea") == {"found": False}
        row = query(
            "SELECT found FROM wiki_cache WHERE topic_key = ?",
            ("the mountain that remembers the sea",),
            one=True,
        )
        assert row is not None and row["found"] == 0


def test_two_extract_words_pass(app, monkeypatch):
    """Two distinct topic words in the body is still a match, even when the
    article's title shares nothing with the topic."""
    two_words = FakeResponse(
        payload={
            "title": "Marine Orogeny",
            "description": "Geological process",
            "extract": "How a mountain forms from a seabed: the rock remembers its marine origin.",
            "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Orogeny"}},
        }
    )
    _patch(monkeypatch, [search_hits("Marine Orogeny"), two_words])
    with app.app_context():
        out = wiki.lookup("The Mountain That Remembers the Sea")
        assert out["found"] is True
        assert out["title"] == "Marine Orogeny"


def test_all_candidates_unrelated_means_no_card(app, monkeypatch):
    _patch(
        monkeypatch,
        [search_hits("Dolores Cannon", "Dolores Cannon", "Dolores Cannon"), DOLORES, DOLORES, DOLORES],
    )
    with app.app_context():
        assert wiki.lookup("The Mountain That Remembers the Sea") == {"found": False}


def test_disambiguation_and_empty_extract_are_no_match(app, monkeypatch):
    _patch(
        monkeypatch,
        [SEARCH_HIT, FakeResponse(payload={"title": "Venus", "type": "disambiguation", "extract": "Venus may refer to:"})],
    )
    with app.app_context():
        assert wiki.lookup("venus") == {"found": False}


def test_endpoint_requires_login(client):
    res = client.get("/api/wiki?topic=venus")
    assert res.status_code == 401


def test_endpoint_rejects_empty_topic(signed_in):
    res = signed_in.get("/api/wiki?topic=")
    assert res.status_code == 400


def test_endpoint_serves_lookup(signed_in, monkeypatch):
    _patch(monkeypatch, [SEARCH_HIT, SUMMARY])
    res = signed_in.get("/api/wiki?topic=Why%20Venus%20spins%20backwards")
    assert res.status_code == 200
    data = res.get_json()
    assert data["found"] is True
    assert data["title"] == "Venus"
    assert data["url"].startswith("https://en.wikipedia.org/")


def test_prune_drops_old_rows(app, monkeypatch):
    _patch(monkeypatch, [SEARCH_HIT, SUMMARY])
    with app.app_context():
        wiki.lookup("venus")
        from curio.db import execute

        execute("UPDATE wiki_cache SET created_at = datetime('now', '-40 days')")
        assert wiki.prune(days=30) == 1
        assert query("SELECT COUNT(*) AS n FROM wiki_cache", (), one=True)["n"] == 0
