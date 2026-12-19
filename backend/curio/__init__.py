"""Curio — application factory.

Flask serves both the JSON API and the built frontend, so the Pi doesn't need
a second web server sitting in front of it. Cloudflare Tunnel points straight
here.
"""
from __future__ import annotations

import gzip
import logging
import os
import secrets
from pathlib import Path

from flask import Flask, current_app, jsonify, request, send_from_directory

from .config import Config


def create_app(config_object=Config) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_object)

    _configure_secret_key(app)
    logging.basicConfig(
        level=os.environ.get("CURIO_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    from . import admin, api, auth, cli, db, email_, share

    db.init_app(app)
    cli.init_app(app)
    auth.init_app(app)
    app.register_blueprint(api.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(email_.bp)
    app.register_blueprint(share.bp)

    _register_frontend(app)

    # JSON rides compressed when the client can take it. The atlas response —
    # every page a reader owns, full text included — is the heavy one, and on
    # the Pi the bytes on the wire are most of its wait; gzip cuts that JSON
    # roughly 5–10×. Static files are left alone: the hashed bundle is cached
    # forever after one load, and index.html is tiny.
    GZIP_MIN = 500  # below this the gzip header outweighs the saving

    @app.after_request
    def _gzip_json(response):
        if response.mimetype != "application/json" or response.direct_passthrough:
            return response
        # API answers are live state — the quiz's "today", auth, the trail.
        # Nothing between the Pi and the phone (Cloudflare, the browser, an
        # iOS wake-from-sleep cache) may ever serve yesterday's copy.
        response.headers.setdefault("Cache-Control", "no-store")
        response.vary.add("Accept-Encoding")
        if (
            response.status_code == 200
            and "gzip" in request.headers.get("Accept-Encoding", "").lower()
            and "Content-Encoding" not in response.headers
        ):
            body = response.get_data()
            if len(body) >= GZIP_MIN:
                # Level 5: on the Pi's CPU the last two levels cost more time
                # than their few extra percent of shrink ever gives back.
                packed = gzip.compress(body, compresslevel=5)
                if len(packed) < len(body):
                    response.set_data(packed)
                    response.headers["Content-Encoding"] = "gzip"
        return response

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    @app.errorhandler(404)
    def _not_found(_e):
        return jsonify({"error": "not_found", "message": "No such endpoint."}), 404

    @app.errorhandler(500)
    def _server_error(_e):
        app.logger.exception("unhandled error")
        return jsonify({"error": "server_error", "message": "Something broke on our end."}), 500

    # Create tables on boot so a fresh Pi deploy is one command.
    with app.app_context():
        db.init_db()

    return app


def _configure_secret_key(app: Flask) -> None:
    """A stable secret key, without ever committing one.

    If CURIO_SECRET_KEY isn't set we generate one and persist it next to the
    database — otherwise every restart would silently log everyone out.
    """
    if app.config.get("SECRET_KEY"):
        return
    key_path = Path(app.config["DATABASE"]).with_suffix(".secret")
    if key_path.exists():
        app.config["SECRET_KEY"] = key_path.read_text().strip()
        return
    key = secrets.token_urlsafe(48)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(key)
    key_path.chmod(0o600)
    app.config["SECRET_KEY"] = key
    app.logger.warning("Generated a new SECRET_KEY at %s — set CURIO_SECRET_KEY to pin it.", key_path)


def _register_frontend(app: Flask) -> None:
    """Serve the Vite build, with SPA fallback for client-side views."""

    # Vite content-hashes everything under assets/, so those files can be
    # cached forever — a new build is new filenames. Without this, every app
    # open revalidated ~250KB against the Pi, and Cloudflare (which honours
    # origin Cache-Control) never edge-cached the bundle. index.html keeps
    # Flask's max_age=None default — Cache-Control: no-cache plus an ETag —
    # so a deploy is picked up on the very next load via a cheap 304 dance.
    ASSET_MAX_AGE = 31536000
    ROOT_FILE_MAX_AGE = 86400  # favicon/manifest/icons: stable but not hashed

    def _immutable(response):
        response.cache_control.public = True
        response.cache_control.immutable = True
        return response

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def spa(path: str):
        # Read the config per request rather than closing over it at startup,
        # so the build directory can be repointed without rebuilding the app.
        static_dir = Path(current_app.config["STATIC_DIR"])
        if path.startswith("api/"):
            return jsonify({"error": "not_found", "message": "No such endpoint."}), 404
        if not static_dir.exists():
            return (
                "<!doctype html><meta charset='utf-8'><title>Curio</title>"
                "<p style=\"font-family:Georgia,serif;padding:40px\">"
                "The frontend hasn't been built yet. Run <code>npm run build</code> in "
                "<code>frontend/</code>, or use <code>npm run dev</code> for local work.</p>",
                200,
            )
        # Resolve and confirm the target is genuinely inside the build directory.
        # send_from_directory already blocks traversal, but relying on that alone
        # makes the guarantee depend on URL-normalisation subtleties; this is
        # explicit and cheap. Anything else falls through to the SPA.
        if path:
            root = static_dir.resolve()
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                rel = candidate.relative_to(root)
                if rel.parts and rel.parts[0] == "assets":
                    return _immutable(
                        send_from_directory(root, rel, max_age=ASSET_MAX_AGE)
                    )
                return send_from_directory(root, rel, max_age=ROOT_FILE_MAX_AGE)
        return send_from_directory(static_dir, "index.html")
