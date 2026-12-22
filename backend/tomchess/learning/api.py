"""Profile, rating, chess.com import and live training comments (stage 3a)."""

from __future__ import annotations

import logging

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from ..analysis.recovery import requeue_if_lost
from ..auth import SessionUser, require_user
from ..coach.service import Coach
from ..games.service import GameError, GameService
from ..i18n import account_lang
from . import rating as ratings
from . import stats
from .imports import MAX_ANALYSE, TIME_CLASSES, Importer

log = logging.getLogger(__name__)


class PreviewIn(BaseModel):
    source: str = Field(default="chesscom", pattern="^chesscom$")
    username: str | None = Field(default=None, max_length=50)
    months: int = Field(default=3, ge=1, le=12)


class ImportIn(PreviewIn):
    timeClasses: list[str] = Field(default_factory=lambda: ["rapid", "blitz"], max_length=4)
    analyse: int = Field(default=20, ge=0, le=MAX_ANALYSE)


class CommentIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    confirm: bool = False


def register_learning(app: FastAPI, repo, games: GameService, coach: Coach, importer: Importer, enqueue,
                      load_profile) -> None:
    @app.get("/api/profile")
    async def profile(user: SessionUser = Depends(require_user)):
        game_stats, finished = await stats.ensure_stats(repo, user.user_id)
        record, _ = await importer._record(user.user_id)
        return {
            "ratings": await ratings.load(repo, user.user_id),
            "external": importer.external(record),
            **stats.aggregate(game_stats, len(finished), games.now(), await account_lang(repo, user.user_id)),
        }

    @app.get("/api/imports")
    async def import_status(user: SessionUser = Depends(require_user)):
        return {"chesscom": await importer.status(user.user_id)}

    @app.post("/api/imports/preview")
    async def import_preview(body: PreviewIn, user: SessionUser = Depends(require_user)):
        profile_doc, _ = await load_profile(user)
        username = importer.resolve_username(body.username, profile_doc)
        return await importer.preview(user.user_id, username, body.months)

    @app.post("/api/imports")
    async def import_games(body: ImportIn, user: SessionUser = Depends(require_user)):
        classes = [c for c in body.timeClasses if c in TIME_CLASSES and c != "daily"]
        if not classes:
            raise GameError(422, "invalid_time_classes")
        profile_doc, _ = await load_profile(user)
        username = importer.resolve_username(body.username, profile_doc)
        return await importer.run(user.user_id, username, body.months, classes, body.analyse)

    @app.post("/api/games/{game_id}/analyse", status_code=202)
    async def analyse(game_id: str, user: SessionUser = Depends(require_user)):
        """Queue the review of a finished game that has none yet (imported games) or whose review failed."""
        doc, _ = await games._load(user.user_id, game_id)
        if doc["status"] != "finished":
            raise GameError(409, "game_in_progress")
        state = (doc.get("analysis") or {}).get("status")
        if state == "skipped":
            raise GameError(409, "analysis_skipped")
        if state in ("queued", "running"):
            doc = await requeue_if_lost(games, enqueue, user.user_id, doc)
            return {"status": doc["analysis"]}
        if state == "done":
            return {"status": doc["analysis"]}

        def fn(d: dict) -> bool:
            if (d.get("analysis") or {}).get("status") not in ("none", "error", None):
                return False
            d["analysis"] = {"status": "queued", "requestedAt": games.now()}
            return True

        doc, _ = await games._mutate(user.user_id, game_id, fn)
        await enqueue(user.user_id, doc)
        return {"status": doc["analysis"]}

    @app.post("/api/games/{game_id}/coach/comment")
    async def live_comment(game_id: str, body: CommentIn, user: SessionUser = Depends(require_user)):
        doc, _ = await games._load(user.user_id, game_id)
        return await coach.comment(user.user_id, doc, body.ply, await account_lang(repo, user.user_id), body.confirm)
