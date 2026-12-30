"""FastAPI application: auth, game API, readiness and heartbeat."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from .auth import (
    LOGIN_COOKIE,
    SESSION_COOKIE,
    AuthError,
    GoogleKeys,
    Sessions,
    SessionUser,
    email_binding_partition,
    login_page,
    message_page,
    parse_form,
    public_api_base,
    require_user,
    safe_next,
    verify_id_token,
)
from .coach.llm import LLM
from .coach.service import Coach
from .config import Settings
from .engines import opponents
from .engines.core import EngineManager
from .games.service import TIME_CONTROLS, GameError, GameService
from .games.settle import settle_game
from .jobqueue import LocalQueue
from .learning.api import register_learning
from .learning.imports import ChessCom, Importer
from .platform import Platform
from .review import register_review
from .i18n import DEFAULT_LANG, PROFILE_ID
from .storage import Conflict
from .lessons.api import register_lessons
from .lessons.tablebase import LichessTablebase
from .training.api import register_training
from .training.position_api import register_position
from .training.progress import ProgressStore
from .worker import AnalysisWorker

log = logging.getLogger("tomchess")


class MoveIn(BaseModel):
    requestId: str = Field(min_length=8, max_length=64)
    expectedRevision: int
    uci: str = Field(min_length=4, max_length=5)


class RequestIn(BaseModel):
    requestId: str | None = Field(default=None, min_length=8, max_length=64)


class RevisionIn(BaseModel):
    expectedRevision: int


class ToggleIn(BaseModel):
    enabled: bool


class NewGameIn(BaseModel):
    mode: str = "rated"
    color: str = "white"
    levelId: str | None = None
    timeControl: str = "10+5"
    coachComments: bool | None = None
    initialFen: str | None = None
    setupMoves: list[str] | None = None
    source: dict | None = None


class HeartbeatIn(BaseModel):
    kind: str = Field(pattern="^(game|analysis|lesson|training)$")
    id: str = Field(min_length=1, max_length=64)


class SettingsIn(BaseModel):
    lastSetup: dict | None = None
    coachComments: bool | None = None
    chesscomUsername: str | None = Field(default=None, max_length=50)
    theme: str | None = Field(default=None, pattern="^(system|light|dark)$")
    language: str | None = Field(default=None, pattern="^(cs|en)$")




def default_profile(user_id: str, now: int) -> dict:
    return {
        "id": PROFILE_ID,
        "type": "profile",
        "userId": user_id,
        "createdAt": now,
        "settings": {"lastSetup": None, "coachComments": True, "chesscomUsername": None, "theme": "system",
                     "language": DEFAULT_LANG},
    }


def create_app(
    settings: Settings | None = None,
    repo=None,
    engines: EngineManager | None = None,
    queue=None,
    llm=None,
    google_keys: GoogleKeys | None = None,
    chesscom: ChessCom | None = None,
    tablebase=None,
    now=None,
    sleep=None,
    *,
    local_user: SessionUser | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if local_user is None:
        settings.validate_for_api()
    elif (settings.frontend_origin != "http://localhost:8080" or not settings.local_data_file
          or settings.cosmos_endpoint or settings.storage_account_url or repo is not None or queue is not None):
        raise RuntimeError("Standalone play requires localhost and local file storage only")
    platform = Platform(settings)
    if repo is None:
        repo = platform.repository()
    if queue is None:
        queue = platform.queue()
    engines = engines or EngineManager(settings)

    async def enqueue_analysis(user_id: str, doc: dict) -> None:
        await queue.send({"kind": "analysis", "userId": user_id, "gameId": doc["gameId"], "revision": doc["revision"]})

    async def game_finished(user_id: str, doc: dict) -> None:
        # Rating, XP and the analysis message are independent: one failing never skips the others.
        await settle_game(repo, progress_store, user_id, doc)
        try:
            await enqueue_analysis(user_id, doc)
        except Exception:  # noqa: BLE001 - stays queued; reopening the review re-enqueues it
            log.exception("could not enqueue analysis")

    service_kwargs = {"now": now} if now else {}
    if sleep:
        service_kwargs["sleep"] = sleep
    games = GameService(repo, engines, settings, on_finished=game_finished, **service_kwargs)
    progress_store = ProgressStore(repo, games.now)
    if llm is None and settings.llm_enabled:
        llm = LLM(settings, credential=platform.credential())
    coach = Coach(repo, llm, engines, settings, **({"now": now} if now else {}))
    chesscom = chesscom or ChessCom()
    tablebase = tablebase or LichessTablebase(settings.tablebase_url)
    importer = Importer(repo, chesscom, enqueue_analysis, games.now)
    local_worker = (AnalysisWorker(repo, engines, settings, coach=coach, **({"now": now} if now else {}))
                    if isinstance(queue, LocalQueue) else None)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if local_user is not None:
            uid = local_user.user_id
            if await repo.get(uid, PROFILE_ID) is None:
                await repo.create(default_profile(uid, games.now()))
            # Rebuild the in-process queue if a container stopped during a review.
            for game in await repo.query(uid, "game", {"status": "finished"}):
                if (game.get("analysis") or {}).get("status") in {"queued", "running"}:
                    await enqueue_analysis(uid, game)
        engines.start()
        drain = asyncio.create_task(local_worker.drain_forever(queue)) if local_worker else None
        yield
        if drain is not None:
            drain.cancel()
        position_of_day = getattr(app.state, "position_of_day", None)
        if position_of_day is not None:
            await position_of_day.close()
        await engines.close()
        await chesscom.close()
        await tablebase.close()
        if llm is not None and getattr(llm, "_credential", None) is platform._credential:
            llm._credential = None  # owned by the platform
        if llm is not None:
            await llm.close()
        await queue.close()
        await repo.close()
        await platform.close()

    app = FastAPI(title="TomChess API", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.settings = settings
    app.state.local_user = local_user
    app.state.sessions = Sessions(settings)
    app.state.google_keys = google_keys or GoogleKeys()
    app.state.repo = repo
    app.state.queue = queue
    app.state.engines = engines
    app.state.games = games
    app.state.coach = coach

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
        max_age=600,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(GameError)
    async def game_error(_request: Request, exc: GameError):
        body = {"error": exc.code, **exc.detail}
        if exc.state is not None:
            body["state"] = exc.state
        return JSONResponse(status_code=exc.status, content=body)

    # ------------------------------------------------------------- platform

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "version": __version__}

    @app.get("/api/ready")
    async def ready(wait: float = 20.0):
        engines.start()
        if not engines.ready and wait > 0:
            await engines.ensure_ready(timeout=min(wait, 25.0))
        return engines.public_status()

    # ----------------------------------------------------------------- auth

    auth = APIRouter()

    def _cookie_kwargs(**extra) -> dict:
        return {"httponly": True, "secure": settings.secure_cookies, "path": "/", **extra}

    @auth.get("/auth/login")
    async def login(request: Request, next: str | None = None):
        nonce = secrets.token_urlsafe(24)
        login_uri = public_api_base(request, settings) + "/auth/google/callback"
        response = HTMLResponse(login_page(settings.google_client_id, login_uri, nonce))
        response.headers["Cache-Control"] = "no-store"
        # SameSite=None so the cookie returns on Google's cross-site form POST to the callback.
        response.set_cookie(LOGIN_COOKIE, app.state.sessions.login_state(nonce, safe_next(next)),
                            max_age=900, httponly=True, secure=True, samesite="none", path="/auth")
        return response

    def _auth_failure(status: int, title: str, text: str) -> HTMLResponse:
        response = HTMLResponse(message_page(title, text, "/auth/login", "Zkusit znovu"), status_code=status)
        response.delete_cookie(LOGIN_COOKIE, path="/auth")
        return response

    @auth.post("/auth/google/callback")
    async def google_callback(request: Request):
        form = parse_form(await request.body())
        body_csrf = form.get("g_csrf_token", "")
        cookie_csrf = request.cookies.get("g_csrf_token", "")
        if not body_csrf or not cookie_csrf or not secrets.compare_digest(body_csrf, cookie_csrf):
            log.warning("login rejected: csrf")
            return _auth_failure(400, "Přihlášení se nepodařilo", "Ověření požadavku selhalo. Zkus to prosím znovu.")
        state = app.state.sessions.read_login_state(request.cookies.get(LOGIN_COOKIE))
        if state is None:
            log.warning("login rejected: missing state")
            return _auth_failure(400, "Přihlášení vypršelo", "Otevři přihlášení znovu a dokonči ho do několika minut.")
        try:
            claims = await verify_id_token(form.get("credential", ""), settings.google_client_id,
                                           app.state.google_keys, state["nonce"])
        except AuthError as exc:
            log.warning("login rejected: %s", exc.code)
            return _auth_failure(400, "Přihlášení se nepodařilo", "Google nepotvrdil tvou identitu. Zkus to prosím znovu.")

        email = claims["email"].lower()
        sub = claims["sub"]
        if email not in settings.allowed_emails:
            log.info("login rejected: not invited")
            return _auth_failure(403, "Bez pozvánky", "Tento Google účet nemá do TomChess přístup. Požádej o pozvánku.")

        binding_pk = email_binding_partition(email)
        current = await repo.get(binding_pk, "binding")
        if current is None:
            try:
                await repo.create({"id": "binding", "type": "binding", "userId": binding_pk, "sub": sub,
                                   "createdAt": int(time.time() * 1000)})
            except Conflict:
                current = await repo.get(binding_pk, "binding")
        if current is not None and current[0]["sub"] != sub:
            log.warning("login rejected: invitation bound to another identity")
            return _auth_failure(403, "Pozvánka je už použitá",
                                 "Tato adresa je spárovaná s jiným Google účtem. Kontaktuj správce.")

        now_ms = int(time.time() * 1000)
        profile = await repo.get(sub, PROFILE_ID)
        if profile is None:
            doc = default_profile(sub, now_ms)
            doc["settings"]["chesscomUsername"] = settings.chesscom_links.get(email)
            doc["displayName"] = claims.get("given_name") or claims.get("name") or ""
            doc["lastLoginAt"] = now_ms
            try:
                await repo.create(doc)
            except Conflict:
                pass
        else:
            doc, etag = profile
            doc["lastLoginAt"] = now_ms
            doc["displayName"] = claims.get("given_name") or doc.get("displayName", "")
            try:
                await repo.replace(doc, etag)
            except Conflict:
                pass

        target = settings.frontend_origin + safe_next(state.get("next"))
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(SESSION_COOKIE, app.state.sessions.issue(sub, email), max_age=settings.session_max_age_s,
                            **_cookie_kwargs(samesite="lax"))
        response.delete_cookie(LOGIN_COOKIE, path="/auth")
        return response

    @auth.post("/auth/logout")
    async def logout(user: SessionUser = Depends(require_user)):
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/", secure=settings.secure_cookies, httponly=True, samesite="lax")
        return response

    if local_user is None:
        app.include_router(auth)

    # ------------------------------------------------------------- profile

    async def load_profile(user: SessionUser) -> tuple[dict, str | None]:
        found = await repo.get(user.user_id, PROFILE_ID)
        if found is None:
            return default_profile(user.user_id, int(time.time() * 1000)), None
        return found

    @app.get("/api/me")
    async def me(user: SessionUser = Depends(require_user)):
        profile, _ = await load_profile(user)
        return {
            "user": {"name": profile.get("displayName", ""), "csrfToken": app.state.sessions.csrf_token(user),
                     "local": local_user is not None},
            "settings": profile.get("settings", {}),
            "source": {"url": settings.public_source_url, "version": __version__, "revision": settings.source_revision},
        }

    @app.put("/api/me/settings")
    async def update_settings(body: SettingsIn, user: SessionUser = Depends(require_user)):
        for _ in range(3):
            profile, etag = await load_profile(user)
            current = profile.setdefault("settings", {})
            for key, value in body.model_dump(exclude_unset=True).items():
                if key == "lastSetup" and value is not None:
                    value = {k: value.get(k) for k in ("mode", "color", "levelId", "timeControl")}
                if key == "chesscomUsername" and value is not None:
                    value = value.strip() or None
                current[key] = value
            try:
                if etag is None:
                    await repo.create(profile)
                else:
                    await repo.replace(profile, etag)
                return {"settings": current}
            except Conflict:
                continue
        raise HTTPException(status_code=409, detail="write_conflict")

    @app.get("/api/config")
    async def config(user: SessionUser = Depends(require_user)):
        return {
            "levels": [opponents.public_level(level) for level in opponents.enabled_levels()],
            "defaultLevel": opponents.ladder()["default"],
            "ladderVersion": opponents.ladder()["version"],
            "replacedLevels": opponents.replaced_levels(),
            "timeControls": list(TIME_CONTROLS.keys()),
            "defaultTimeControl": "10+5",
        }

    # ---------------------------------------------------------------- games

    @app.get("/api/games")
    async def list_games(user: SessionUser = Depends(require_user)):
        return {"games": await games.list_games(user.user_id)}

    @app.get("/api/games/active")
    async def active_game(user: SessionUser = Depends(require_user)):
        active = await games.active_games(user.user_id)
        if not active:
            return {"game": None}
        return {"game": await games.get_state(user.user_id, active[0]["gameId"])}

    @app.post("/api/games", status_code=201)
    async def new_game(body: NewGameIn, user: SessionUser = Depends(require_user)):
        return await games.create_game(user.user_id, body.model_dump(exclude_none=True))

    @app.get("/api/games/{game_id}")
    async def get_game(game_id: str, after: int | None = None, wait: float = 0.0,
                       user: SessionUser = Depends(require_user)):
        return await games.get_state(user.user_id, game_id, after_revision=after, wait_s=min(max(wait, 0.0), 25.0))

    @app.post("/api/games/{game_id}/moves")
    async def move(game_id: str, body: MoveIn, user: SessionUser = Depends(require_user)):
        return await games.submit_move(user.user_id, game_id, body.requestId, body.expectedRevision, body.uci)

    @app.post("/api/games/{game_id}/resign")
    async def resign(game_id: str, body: RequestIn, user: SessionUser = Depends(require_user)):
        return await games.resign(user.user_id, game_id, body.requestId)

    @app.post("/api/games/{game_id}/draw")
    async def draw(game_id: str, user: SessionUser = Depends(require_user)):
        return await games.claim_draw(user.user_id, game_id)

    @app.post("/api/games/{game_id}/abort")
    async def abort(game_id: str, user: SessionUser = Depends(require_user)):
        return await games.abort(user.user_id, game_id)

    @app.post("/api/games/{game_id}/takeback")
    async def takeback(game_id: str, body: RevisionIn, user: SessionUser = Depends(require_user)):
        return await games.takeback(user.user_id, game_id, body.expectedRevision)

    @app.post("/api/games/{game_id}/pause")
    async def pause(game_id: str, user: SessionUser = Depends(require_user)):
        return await games.set_paused(user.user_id, game_id, True)

    @app.post("/api/games/{game_id}/resume")
    async def resume(game_id: str, user: SessionUser = Depends(require_user)):
        return await games.set_paused(user.user_id, game_id, False)

    @app.post("/api/games/{game_id}/coach")
    async def coach_toggle(game_id: str, body: ToggleIn, user: SessionUser = Depends(require_user)):
        return await games.set_coach_comments(user.user_id, game_id, body.enabled)

    @app.get("/api/games/{game_id}/pgn")
    async def pgn(game_id: str, user: SessionUser = Depends(require_user)):
        return PlainTextResponse(await games.pgn(user.user_id, game_id), media_type="application/x-chess-pgn")

    # ------------------------------------------------------------ activity

    @app.post("/api/heartbeat")
    async def heartbeat(body: HeartbeatIn, user: SessionUser = Depends(require_user)):
        if body.kind == "game":
            return {"continue": await games.heartbeat_game(user.user_id, body.id)}
        if body.kind == "analysis":
            found = await repo.get(user.user_id, f"game:{body.id}")
            return {"continue": found is not None and found[0].get("status") != "active"}
        if body.kind == "training":
            return {"continue": True}
        found = await repo.get(user.user_id, f"{body.kind}:{body.id}")
        return {"continue": found is not None}

    register_review(app, repo, engines, games, coach, enqueue_analysis, progress_store)
    training = register_training(app, repo, engines, progress_store, games.now, coach=coach)
    register_position(app, repo, engines, progress_store, games, coach, training)
    app.state.position_of_day = training.position
    register_lessons(app, repo, engines, progress_store, games.now, training, tablebase)
    register_learning(app, repo, games, coach, importer, enqueue_analysis, load_profile)

    @app.get("/")
    async def root():
        return Response(status_code=204)

    return app
