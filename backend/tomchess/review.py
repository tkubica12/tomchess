"""Review API: analysis results, analysis board, try-again, play-on-from-here and the coach."""

from __future__ import annotations

import logging

import chess
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .analysis.classify import BAD
from .analysis.grade import grade_move
from .analysis.evaluate import ANALYSIS_VERSION, analysis_item_id, line_dict
from .analysis.opening_names import localized
from .analysis.recovery import requeue_if_lost
from .auth import SessionUser, require_user
from .coach.notation import UCI_TOKEN
from .coach.service import Coach, CoachError
from .engines import opponents
from .games.service import GameError, GameService
from .i18n import account_lang
from .storage import Conflict, NotFound

log = logging.getLogger(__name__)

# A review still "pending" this long after the analysis finished was lost with its worker; it may be retried.
COACH_PENDING_STALE_MS = 5 * 60 * 1000
INTERNAL_FIELDS = ("id", "type", "userId", "_etag", "_rid", "_self", "_attachments", "_ts", "ttl", "coachByLang")


def coach_in(analysis: dict, lang: str) -> dict:
    """The coach's game summary in ``lang``.

    The first summary is written in the account language of its time. Until it is done its state (pending, error,
    disabled) holds for every language; a finished summary in another language is stored under ``coachByLang`` and
    ``missing`` tells the client to ask for it once, so old games are never translated in bulk.
    """
    primary = analysis.get("coach") or {}
    if primary.get("status") != "done" or primary.get("lang", "cs") == lang:
        return primary
    return (analysis.get("coachByLang") or {}).get(lang) or {"status": "missing"}


class BranchIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    moves: list[str] = Field(default_factory=list, max_length=200)


class TryIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    uci: str = Field(min_length=4, max_length=5)


class ContinueIn(BranchIn):
    color: str | None = Field(default=None, pattern="^(white|black)$")


class ExplainIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    more: bool = False


class AskIn(BranchIn):
    question: str = Field(min_length=1, max_length=300)


def register_review(app: FastAPI, repo, engines, games: GameService, coach: Coach, enqueue, progress=None) -> None:
    @app.exception_handler(CoachError)
    async def coach_error(_request, exc: CoachError):
        return JSONResponse(status_code=exc.status, content={"error": exc.code})

    async def no_live_rated_game(user_id: str) -> None:
        """No evaluation or advice while a rated game is being played (requirement LLM-8, architecture 4.4)."""
        if any(g.get("mode") == "rated" for g in await games.active_games(user_id)):
            raise GameError(409, "rated_game_in_progress")

    async def finished_game(user_id: str, game_id: str) -> dict:
        doc, _ = await games._load(user_id, game_id)
        if doc["status"] == "active":
            raise GameError(409, "game_in_progress")
        return doc

    async def current_analysis(user_id: str, doc: dict) -> dict | None:
        found = await repo.get(user_id, analysis_item_id(doc["gameId"]))
        if found is None:
            return None
        analysis = found[0]
        if analysis.get("version") != ANALYSIS_VERSION or analysis.get("gameRevision") != doc["revision"]:
            return None
        return analysis

    async def requeue_if_stale(user_id: str, doc: dict) -> dict:
        """A finished game analysed by an older version is analysed again (once per request burst)."""
        state = doc.get("analysis") or {}
        if state.get("status") != "done":
            return doc

        def fn(d: dict) -> bool:
            if (d.get("analysis") or {}).get("status") != "done":
                return False
            d["analysis"] = {"status": "queued", "requestedAt": games.now(), "reason": "upgrade"}
            return True

        doc, _ = await games._mutate(user_id, doc["gameId"], fn)
        if (doc.get("analysis") or {}).get("reason") == "upgrade":
            await enqueue(user_id, doc)
        return doc

    async def ready_analysis(user_id: str, game_id: str) -> tuple[dict, dict]:
        doc = await finished_game(user_id, game_id)
        analysis = await current_analysis(user_id, doc)
        if analysis is None:
            raise GameError(404, "analysis_not_ready")
        return doc, analysis

    def board_at(doc: dict, ply: int, moves: list[str]) -> chess.Board:
        if ply > len(doc["moves"]):
            raise GameError(422, "invalid_ply")
        board = games.start_board(doc)
        for record in doc["moves"][:ply]:
            board.push(chess.Move.from_uci(record["uci"]))
        for uci in moves:
            move = chess.Move.from_uci(uci) if UCI_TOKEN.fullmatch(uci) else None
            if move is None or move not in board.legal_moves:
                raise GameError(422, "invalid_branch")
            board.push(move)
        return board

    @app.get("/api/games/{game_id}/analysis")
    async def get_analysis(game_id: str, user: SessionUser = Depends(require_user)):
        doc, _ = await games._load(user.user_id, game_id)
        analysis = None
        if doc["status"] != "active":
            analysis = await current_analysis(user.user_id, doc)
            if analysis is None and doc["status"] == "finished":
                doc = await requeue_if_stale(user.user_id, doc)
                doc = await requeue_if_lost(games, enqueue, user.user_id, doc)
        body = None if analysis is None else {k: v for k, v in analysis.items() if k not in INTERNAL_FIELDS}
        if body is not None:
            lang = await account_lang(repo, user.user_id)
            body["opening"] = localized(body.get("opening"), lang)
            body["coach"] = coach_in(analysis, lang)
        xp = None
        if analysis is not None and progress is not None:
            xp = await progress.award(user.user_id, f"review:{game_id}", "review", counters={"reviews": 1})
        return {"status": (doc.get("analysis") or {}).get("status"), "game": games.public_state(doc),
                "analysis": body, "xp": xp}

    @app.post("/api/games/{game_id}/evaluate")
    async def evaluate(game_id: str, body: BranchIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc = await finished_game(user.user_id, game_id)
        board = board_at(doc, body.ply, body.moves)
        outcome = board.outcome(claim_draw=False)
        if outcome is not None:
            wdl = [1000, 0, 0] if outcome.winner == chess.WHITE else [0, 0, 1000] if outcome.winner == chess.BLACK else [0, 1000, 0]
            return {"fen": board.fen(), "turn": "white" if board.turn else "black",
                    "eval": {"cp": None if outcome.winner is not None else 0,
                             "mate": 0 if outcome.winner is not None else None, "wdl": wdl},
                    "lines": [], "gameOver": outcome.termination.name.lower()}
        if not await engines.ensure_ready(timeout=30):
            raise GameError(503, "engines_not_ready")
        lines = await engines.quick_eval(board, multipv=min(3, board.legal_moves.count()), time_s=0.6)
        if not lines:
            raise GameError(503, "engines_not_ready")
        out = [line_dict(board, line) for line in lines if line.pv]
        best = lines[0]
        return {"fen": board.fen(), "turn": "white" if board.turn else "black",
                "eval": {"cp": best.cp, "mate": best.mate, "wdl": list(best.wdl)}, "lines": out, "gameOver": None}

    @app.post("/api/games/{game_id}/try")
    async def try_move(game_id: str, body: TryIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        _doc, analysis = await ready_analysis(user.user_id, game_id)
        positions = analysis["positions"]
        if body.ply >= len(positions) - 1:
            raise GameError(422, "invalid_ply")
        pos = positions[body.ply]
        result = await grade_move(engines, pos["fen"], pos["eval"], pos["lines"], body.uci, f"try-{body.ply}")
        result.pop("bestLine")
        result["xp"] = None
        assessed = analysis["moves"][body.ply]
        if progress is not None and result["accepted"] and assessed["by"] == "human" and assessed["cls"] in BAD:
            result["xp"] = await progress.award(user.user_id, f"fix:{game_id}:{body.ply}", "fix", counters={"fixes": 1})
        return result

    @app.post("/api/games/{game_id}/continue", status_code=201)
    async def continue_from(game_id: str, body: ContinueIn, user: SessionUser = Depends(require_user)):
        doc = await finished_game(user.user_id, game_id)
        board = board_at(doc, body.ply, body.moves)
        if board.is_game_over(claim_draw=False):
            raise GameError(422, "game_over_position")
        level = opponents.get_level(doc["opponent"]["id"]) or opponents.get_level(None)
        setup = list(doc.get("setupMoves") or []) + [m["uci"] for m in doc["moves"][:body.ply]] + list(body.moves)
        color = body.color or ("white" if board.turn == chess.WHITE else "black")
        return await games.create_game(user.user_id, {
            "mode": "training", "levelId": level["id"], "color": color, "initialFen": doc.get("initialFen"),
            "setupMoves": setup, "source": {"kind": "continue", "gameId": game_id, "ply": body.ply,
                                            "moves": list(body.moves)},
        })

    @app.post("/api/games/{game_id}/coach/explain")
    async def explain(game_id: str, body: ExplainIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        return await coach.explain(user.user_id, doc, analysis, body.ply, body.more,
                                   await account_lang(repo, user.user_id))

    @app.post("/api/games/{game_id}/coach/ask")
    async def ask(game_id: str, body: AskIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        return await coach.ask(user.user_id, doc, analysis, body.ply, body.moves, body.question.strip(),
                               await account_lang(repo, user.user_id))

    @app.post("/api/games/{game_id}/coach/review")
    async def retry_review(game_id: str, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, _analysis = await ready_analysis(user.user_id, game_id)
        if not coach.enabled:
            raise CoachError(503, "coach_unavailable")
        lang = await account_lang(repo, user.user_id)
        for _ in range(3):
            found = await repo.get(user.user_id, analysis_item_id(game_id))
            if found is None:
                raise GameError(404, "analysis_not_ready")
            analysis, etag = found
            state = coach_in(analysis, lang)
            stuck = state.get("status") == "pending" and \
                games.now() - (analysis.get("completedAt") or 0) >= COACH_PENDING_STALE_MS
            if state.get("status") == "done" or (state.get("status") == "pending" and not stuck):
                return state
            review = await coach.review(doc, analysis, lang)
            primary = analysis.get("coach") or {}
            if primary.get("status") == "done" and primary.get("lang", "cs") != lang:
                analysis.setdefault("coachByLang", {})[lang] = review
            else:
                analysis["coach"] = review
            try:
                await repo.replace(analysis, etag)
                return review
            except (Conflict, NotFound):
                continue
        raise GameError(409, "write_conflict")

