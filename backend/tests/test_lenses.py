"""The lenses: "tell me more", turned — same wire shape, different angle.

The contract worth pinning: every lens keeps the exact more/more_prose
shape (a single "more" field, [[term]] markers, streamable prose), so the
client can treat a lens paragraph and a "tell me more" paragraph as the
same thing everywhere — display, persistence, sharing.
"""
import json

from curio import llm, prompts


class TestLensPrompts:
    def test_the_three_lenses_exist_by_name(self):
        # These ids are the API contract the frontend buttons are built on.
        assert set(prompts.LENSES) == {"argument", "person", "zoom"}

    def test_every_lens_builds_both_prompt_shapes(self):
        for lens_id in prompts.LENSES:
            prose_system, prose_user = prompts.lens_prose("T", "s", lens_id)
            assert "ONLY the prose" in prose_system
            assert "[[" in prose_system  # the term-marker contract travels along
            json_system, json_user = prompts.lens("T", "s", lens_id)
            assert '"more"' in json_system
            assert prose_user == json_user  # one context, two wrappers

    def test_each_lens_actually_differs(self):
        systems = {prompts.lens_prose("T", "s", l)[0] for l in prompts.LENSES}
        assert len(systems) == len(prompts.LENSES)


class TestLensEndpoint:
    def test_unknown_lens_is_a_400(self, client):
        r = client.post("/api/lens", json={"title": "T", "said": "s", "lens": "sideways"})
        assert r.status_code == 400

    def test_missing_lens_is_a_400(self, client):
        assert client.post("/api/lens", json={"title": "T", "said": "s"}).status_code == 400

    def test_missing_title_is_a_400(self, client):
        assert client.post("/api/lens", json={"said": "s", "lens": "zoom"}).status_code == 400

    def test_returns_the_more_shape_with_markers_untouched(self, client, monkeypatch):
        marked = "It was [[Fritz Haber]] they argued over."
        monkeypatch.setattr(llm, "_post", lambda *a, **k: json.dumps({"more": marked}))
        body = client.post(
            "/api/lens", json={"title": "T", "said": "s", "lens": "argument"}
        ).get_json()
        assert body["more"] == marked


class TestLensStream:
    def _stub(self, monkeypatch, chunks):
        def fake(model, system, user, max_tokens, temperature, timeout=None):
            yield from chunks
        monkeypatch.setattr(llm, "_post_stream", fake)

    def test_stream_emits_chunks_then_done(self, client, app, monkeypatch):
        self._stub(monkeypatch, ["Zoom", "ed out."])
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["m"])
        r = client.post("/api/lens/stream", json={"title": "T", "said": "s", "lens": "zoom"})
        assert r.status_code == 200
        assert r.mimetype == "text/event-stream"
        frames = []
        for frame in r.get_data(as_text=True).split("\n\n"):
            if not frame.strip():
                continue
            event, data = "message", ""
            for line in frame.split("\n"):
                if line.startswith("event:"):
                    event = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data += line[len("data:"):].strip()
            frames.append((event, data))
        assert "".join(json.loads(d) for e, d in frames if e == "message") == "Zoomed out."
        assert frames[-1][0] == "done"

    def test_stream_rejects_an_unknown_lens_before_spending_anything(
        self, client, app, monkeypatch
    ):
        self._stub(monkeypatch, ["never touched"])
        with app.app_context():
            llm.set_config_json(llm.CONFIG_KEY_CHAIN, ["m"])
        r = client.post("/api/lens/stream", json={"title": "T", "said": "s", "lens": "x"})
        assert r.status_code == 400
        # Validation runs before the quota gate: the bad request cost nothing.
        with app.app_context():
            from curio.db import query

            assert query("SELECT COUNT(*) AS n FROM usage_counters", (), one=True)["n"] == 0
