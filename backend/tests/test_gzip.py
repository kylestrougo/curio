"""The JSON gzip ride: big bodies shrink for clients that accept it, small
ones and non-consenting clients get plain bytes, and caches are told the
answer varies by Accept-Encoding either way."""
import gzip
import json


def test_atlas_json_is_gzipped_for_accepting_clients(signed_in):
    r = signed_in.get("/api/atlas", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("Content-Encoding") == "gzip"
    assert "Accept-Encoding" in r.headers.get("Vary", "")
    body = json.loads(gzip.decompress(r.data))
    assert "realms" in body and len(body["realms"]) == 8


def test_plain_json_without_accept_encoding(signed_in):
    r = signed_in.get("/api/atlas", headers={"Accept-Encoding": "identity"})
    assert r.status_code == 200
    assert r.headers.get("Content-Encoding") is None
    assert "realms" in r.get_json()
    # Caches still need to know this URL answers differently per encoding.
    assert "Accept-Encoding" in r.headers.get("Vary", "")


def test_tiny_json_stays_plain(client):
    r = client.get("/healthz", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("Content-Encoding") is None
    assert r.get_json() == {"ok": True}
