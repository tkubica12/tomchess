"""Review API: analysis results, analysis board, try-again, alternative games and the coach."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

import chess
from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .analysis.classify import BAD, refresh_review_grades
from .analysis.grade import grade_move
from .analysis.evaluate import ANALYSIS_VERSION, analysis_item_id, line_dict, position_key
from .analysis.opening_names import localized
from .analysis.recovery import requeue_if_lost
from .auth import SessionUser, require_user
from .coach import live
from .coach.notation import UCI_TOKEN
from .coach.service import Coach, CoachError
from .engines import opponents
from .games.rules import color_name
from .games.service import BOT_TIMEOUT_S, GameError, GameService
from .i18n import account_lang
from .training import hints

log = logging.getLogger(__name__)

INTERNAL_FIELDS = ("id", "type", "userId", "_etag", "_rid", "_self", "_attachments", "_ts", "ttl", "coachByLang",
                   "recentTips")
# Engine settings of the bot each level needs; a stored opponent without them (an older ladder) is looked up anew.
ENGINE_KEYS = {"maia": ("selfElo", "oppoElo"), "stockfish": ("skillLevel",)}
MAX_BRANCH_MOVES = 1000


class BranchIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    moves: list[Annotated[str, Field(min_length=4, max_length=5)]] = Field(default_factory=list, max_length=MAX_BRANCH_MOVES)


class TryIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    uci: str = Field(min_length=4, max_length=5)


class TryHintIn(BaseModel):
    ply: int = Field(ge=0, le=1000)
    level: int = Field(default=1, ge=1, le=hints.LEVELS)


class BranchCommentIn(BranchIn):
    """The player's move ``at`` (an index into ``moves``) of an alternative game."""
    at: int = Field(ge=0, lt=MAX_BRANCH_MOVES)
    comments: bool = True
    confirm: bool = False


class ExplainIn(BaseModel):
    ply: int = Field(ge=0, le=1000)


class AskIn(BranchIn):
    question: str = Field(min_length=1, max_length=400)


def branch_opponent(doc: dict) -> dict:
    """The bot of an alternative game played from the review: the game's own opponent at its level; for a game
    imported from chess.com, the Maia level nearest to the opponent's rating."""
    opponent = doc.get("opponent") or {}
    if doc.get("mode") == "imported":
        return opponents.nearest_maia(opponent.get("rating"))
    needs = ENGINE_KEYS.get(opponent.get("engine"))
    if needs and all(key in opponent for key in needs):
        return opponent
    return opponents.get_level(opponent.get("id")) or opponents.get_level(None)


def review_values(analysis: dict, ply: int, params: dict) -> dict[str, dict]:
    """The review's own searches of the game's positions up to the branch point, in the live coach's format, so an
    alternative move is graded on the values the review showed (only when the review searched as deep)."""
    if (analysis.get("engine") or {}).get("depth") != params["depth"]:
        return {}
    return {position_key(pos["ply"], pos["fen"]): {"eval": pos["eval"], "lines": pos["lines"], **params}
            for pos in analysis["positions"][:ply + 1] if "eval" in pos and "lines" in pos}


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
        refresh_review_grades(analysis, doc["humanColor"])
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

    def branch_game(doc: dict, ply: int, moves: list[str], comments: bool) -> dict:
        """An alternative game as the live coach reads a training game: the game's moves up to ``ply``, then the
        branch, each move by the player's colour counted as the player's. Never stored."""
        board = board_at(doc, ply, [])
        played = [{"uci": m["uci"], "san": m["san"], "by": m["by"]} for m in doc["moves"][:ply]]
        for uci in moves:
            move = chess.Move.from_uci(uci)
            by = "human" if color_name(board.turn) == doc["humanColor"] else "bot"
            played.append({"uci": uci, "san": board.san(move), "by": by})
            board.push(move)
        return {"gameId": doc["gameId"], "mode": "training", "status": "active", "humanColor": doc["humanColor"],
                "initialFen": doc.get("initialFen"), "setupMoves": list(doc.get("setupMoves") or []),
                "moves": played, "coachComments": comments}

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
            await no_live_rated_game(user.user_id)
            lang = await account_lang(repo, user.user_id)
            body["opening"] = localized(body.get("opening"), lang)
            body["coach"] = await coach.study(user.user_id, doc, analysis, lang).state()
        xp = None
        if analysis is not None and progress is not None:
            xp = await progress.award(user.user_id, f"review:{game_id}", "review", counters={"reviews": 1})
        return {"status": (doc.get("analysis") or {}).get("status"), "game": games.public_state(doc),
                "analysis": body, "xp": xp,
                "branchOpponent": None if doc["status"] == "active" else opponents.public_level(branch_opponent(doc))}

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
        key = f"fix:{game_id}:{body.ply}"
        hinted = progress is not None and progress.hint_level(await progress.load(user.user_id), key) > 0
        result["hinted"] = hinted and result["accepted"]
        if progress is not None and result["accepted"] and assessed["by"] == "human" and assessed["cls"] in BAD:
            result["xp"] = await progress.award(user.user_id, key, "fix_hint" if hinted else "fix",
                                                counters={"fixesHinted" if hinted else "fixes": 1})
        return result

    @app.post("/api/games/{game_id}/hint")
    async def try_hint(game_id: str, body: TryHintIn, user: SessionUser = Depends(require_user)):
        """A nudge for "Procvičit tah", derived from the review's own best line; a fix after it earns less XP."""
        await no_live_rated_game(user.user_id)
        _doc, analysis = await ready_analysis(user.user_id, game_id)
        positions = analysis["positions"]
        if body.ply >= len(positions) - 1:
            raise GameError(422, "invalid_ply")
        pos = positions[body.ply]
        if not pos.get("lines"):
            raise GameError(503, "engines_not_ready")
        out = hints.hint(chess.Board(pos["fen"]), pos["lines"][0]["pv"], body.level,
                         await account_lang(repo, user.user_id))
        if progress is not None:
            key = f"fix:{game_id}:{body.ply}"
            await progress.update(user.user_id, lambda doc: (progress.note_hint(doc, key, body.level), None))
        return out

    @app.post("/api/games/{game_id}/branch/reply")
    async def branch_reply(game_id: str, body: BranchIn, user: SessionUser = Depends(require_user)):
        """The bot's answer in an alternative game played from the review (the line is the client's; nothing is
        stored). Same bot and level as the game; no clock, no rating, no statistics."""
        await no_live_rated_game(user.user_id)
        doc = await finished_game(user.user_id, game_id)
        board = board_at(doc, body.ply, body.moves)
        outcome = board.outcome(claim_draw=False)
        if outcome is not None:
            raise GameError(422, "game_over_position", detail={"gameOver": outcome.termination.name.lower()})
        if color_name(board.turn) == doc["humanColor"]:
            raise GameError(409, "not_bot_turn")
        if len(body.moves) >= MAX_BRANCH_MOVES:
            raise GameError(409, "branch_too_long")
        level = branch_opponent(doc)
        if not await engines.ensure_ready(timeout=30):
            raise GameError(503, "engines_not_ready")
        try:
            move = await asyncio.wait_for(engines.choose_move(board, level), BOT_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - the client offers to ask again
            log.warning("branch reply failed: %s", type(exc).__name__)
            raise GameError(503, "bot_error") from exc
        if move not in board.legal_moves:
            raise GameError(503, "bot_error")
        san = board.san(move)
        board.push(move)
        outcome = board.outcome(claim_draw=False)
        return {"uci": move.uci(), "san": san, "fen": board.fen(),
                "gameOver": outcome.termination.name.lower() if outcome else None}

    @app.post("/api/games/{game_id}/branch/comment")
    async def branch_comment(game_id: str, body: BranchCommentIn, user: SessionUser = Depends(require_user)):
        """The live coach's grade of the player's move ``at`` in an alternative game, as in a training game."""
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        board_at(doc, body.ply, body.moves)
        if body.at >= len(body.moves):
            raise GameError(422, "invalid_ply")
        game = branch_game(doc, body.ply, body.moves, body.comments)
        known = review_values(analysis, body.ply, live.review_params(coach.settings))
        result = await coach.comment(user.user_id, game, body.ply + body.at, await account_lang(repo, user.user_id),
                                     body.confirm, item_id=live.branch_comments_item_id(game_id), known=known)
        return {**result, "ply": body.at}

    @app.post("/api/games/{game_id}/coach/explain")
    async def explain(game_id: str, body: ExplainIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        return await coach.explain(user.user_id, doc, analysis, body.ply, await account_lang(repo, user.user_id))

    @app.post("/api/games/{game_id}/coach/ask")
    async def ask(game_id: str, body: AskIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        return await coach.ask(user.user_id, doc, analysis, body.ply, body.moves, body.question.strip(),
                               await account_lang(repo, user.user_id))

    @app.post("/api/games/{game_id}/coach/review")
    async def retry_review(game_id: str, background: BackgroundTasks, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        doc, analysis = await ready_analysis(user.user_id, game_id)
        if not coach.enabled:
            raise CoachError(503, "coach_unavailable")
        study = coach.study(user.user_id, doc, analysis, await account_lang(repo, user.user_id))
        state, acquired = await study.reserve()
        if acquired:
            background.add_task(study.prepare)
        return state
