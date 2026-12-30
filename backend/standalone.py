"""Single-player ASGI factory. Only the standalone image contains this entry point."""

import os
import secrets
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from tomchess.app import create_app
from tomchess.auth import UNSAFE_METHODS, SessionUser
from tomchess.config import Settings
from tomchess.engines.checkpoint import ensure_checkpoint


def create_local_app() -> FastAPI:
    settings = Settings.from_env()
    if (os.getenv("CONTAINER_APP_NAME") or os.getenv("CONTAINER_APP_JOB_NAME") or settings.google_client_id
            or settings.allowed_emails or settings.chesscom_links or settings.session_secret or settings.public_api_url):
        raise RuntimeError("Cannot start standalone play with hosted app configuration")
    settings = replace(settings, session_secret=secrets.token_urlsafe(48))
    player = SessionUser(sub="local", email="", nonce=secrets.token_urlsafe(12))
    app = create_app(settings, local_user=player)
    if settings.engine_mode == "real":
        if not settings.maia_checkpoint:
            raise RuntimeError("Standalone play requires a persistent MAIA_CHECKPOINT path")
        ensure_checkpoint(Path(settings.maia_checkpoint))

    @app.middleware("http")
    async def localhost_only(request: Request, call_next):
        headers = request.headers
        if headers.getlist("host") != ["localhost:8080"]:
            return JSONResponse({"error": "bad_host"}, status_code=403)
        origins = headers.getlist("origin")
        if ((origins or request.method in UNSAFE_METHODS) and origins != [settings.frontend_origin]
                or headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}):
            return JSONResponse({"error": "bad_origin"}, status_code=403)
        return await call_next(request)

    return app
