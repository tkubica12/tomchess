"""Routes of the position of the day: the position itself, its lesson after the attempt, the opponent's replies when
the player tries another way and the coach's answers about it. Rating and XP stay with the ordinary puzzle routes
(mode ``daily``); nothing here touches games, ratings or statistics."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

import chess
from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from ..analysis.grade import move_line
from ..auth import SessionUser, require_user
from ..coach.study import CoachError
from ..engines import opponents
from ..games.rules import color_name
from ..games.service import BOT_TIMEOUT_S, GameError
from ..i18n import account_lang
from . import explain, potd
from .progress import puzzle_motif
from .puzzles import view

MAX_MOVES = 300
RANK_NOW_S = 12.0
READY_NOW_S = 3.0
ATTEMPT_WAIT_S = 5.0

log = logging.getLogger(__name__)

Uci = Annotated[str, Field(min_length=4, max_length=5)]


class PositionMovesIn(BaseModel):
    moves: list[Uci] = Field(default_factory=list, max_length=MAX_MOVES)


class PositionAskIn(PositionMovesIn):
    question: str = Field(min_length=1, max_length=400)


def register_position(app: FastAPI, repo, engines, store, games, coach, training) -> None:
    bank = training.bank
    service: potd.PositionOfDay = training.position

    async def no_live_rated_game(user_id: str) -> None:
        """No evaluation or advice while a rated game is being played (requirement LLM-8)."""
        if games is not None and any(g.get("mode") == "rated" for g in await games.active_games(user_id)):
            raise GameError(409, "rated_game_in_progress")

    async def today(user_id: str) -> tuple[dict, dict, dict]:
        doc = await training.today_plan(user_id)
        plan = doc.get("daily") or {}
        position = plan.get("position")
        if not position or bank.get(position["id"]) is None:
            raise GameError(404, "no_position")
        return doc, plan, position

    async def played(user_id: str) -> tuple[dict, dict, dict]:
        """Today's position once the player has tried it (the lesson, other tries and the coach come after)."""
        doc, plan, position = await today(user_id)
        if not plan.get("dailyPuzzleDone"):
            raise GameError(409, "not_attempted")
        return doc, plan, position

    def prefix_of(position: dict, p) -> list[str]:
        """The correct moves (the player's and the opponent's replies) played before the attempt ended: a wrong move
        or a revealed solution after a good start; empty when the first move already decided."""
        moves = list(position.get("prefix") or [])
        own = list(p.moves[1:])
        return moves if len(moves) < len(own) and moves == own[:len(moves)] else []

    def public(plan: dict, position: dict, lang: str) -> dict:
        p = bank.get(position["id"])
        done = bool(plan.get("dailyPuzzleDone"))
        return {"day": plan["day"], "puzzle": view(p, "daily"), "prompt": potd.prompt(p, lang), "done": done,
                "result": position.get("result") if done else None,
                "attempt": position.get("attempt") if done else None,
                "prefix": prefix_of(position, p) if done else [],
                "category": potd.shown_category(position, p) if done else None,
                "weakness": puzzle_motif(position.get("weakness")) if done else None}

    @app.get("/api/training/position")
    async def get_position(user: SessionUser = Depends(require_user)):
        """Today's position; opening it fixes it (the background preparation may still swap it before)."""
        _doc, plan, position = await today(user.user_id)
        if not position.get("opened") and not plan.get("dailyPuzzleDone"):
            doc = await service.open(user.user_id, plan["day"])
            plan = doc["daily"]
            position = plan["position"]
        return public(plan, position, await account_lang(repo, user.user_id))

    # ------------------------------------------------------------ the lesson

    async def lines_for(user_id: str, position: dict, p) -> tuple[list[dict], dict | None] | None:
        """Stockfish's lines with the solution first and Maia's tempting move: prepared, or ranked now; None when the
        engines cannot confirm them (the lesson then tells the puzzle's own solution without any verdict)."""
        if position.get("lines"):
            return position["lines"], position.get("tempting")
        try:
            if await engines.ensure_ready(timeout=READY_NOW_S):
                doc = await store.load(user_id)
                ranked = await asyncio.wait_for(potd.rank(engines, p, potd.maia_elo(doc["puzzle"]["rating"]),
                                                          position["category"]), RANK_NOW_S)
                if ranked:
                    await keep(user_id, position["id"], {"lines": ranked["lines"], "tempting": ranked["tempting"],
                                                         "reason": {**ranked["reason"], "score": ranked["score"],
                                                                    "poisoned": ranked["poisoned"]}})
                    return ranked["lines"], ranked["tempting"]
        except Exception:  # noqa: BLE001 - the lesson still comes from the puzzle's own solution
            log.warning("position of the day: ranking at lesson time failed", exc_info=True)
        return None

    async def keep(user_id: str, puzzle_id: str, fields: dict) -> None:
        def fn(doc: dict):
            plan = doc.get("daily") or {}
            position = plan.get("position")
            if not position or position["id"] != puzzle_id:
                return False, None
            if "texts" in fields:
                texts = {**position.get("texts", {}), **fields["texts"]}
                position["texts"] = dict(list(texts.items())[-potd.TEXTS_KEPT:])
            position.update({k: v for k, v in fields.items() if k != "texts"})
            return True, None

        try:
            await store.update(user_id, fn)
        except Exception:  # noqa: BLE001 - only a cache
            log.warning("position of the day: saving failed", exc_info=True)

    async def polished(user_id: str, comparison, out: dict, lang: str) -> dict:
        if coach is None or not coach.enabled:
            return out
        try:
            await coach._spend(user_id)
        except CoachError:
            return out
        try:
            return await explain.polish(coach.llm, comparison, out, lang)
        except Exception:  # noqa: BLE001 - the plain text is always correct
            log.warning("position of the day: polishing failed", exc_info=True)
            return out

    def lesson_meta(position: dict, p) -> dict:
        tempting = position.get("tempting")
        return {"category": potd.shown_category(position, p), "weakness": puzzle_motif(position.get("weakness")),
                "result": position.get("result"), "attempt": position.get("attempt"),
                "prefix": prefix_of(position, p),
                "tempting": {"uci": tempting["uci"], "san": tempting["san"]} if tempting else None}

    async def attempt_line(board: chess.Board, lines: list[dict], attempt: str | None) -> dict | None:
        if not attempt:
            return None
        try:
            move = chess.Move.from_uci(attempt)
            if move in board.legal_moves:
                return await move_line(engines, board, lines, move, wait=ATTEMPT_WAIT_S)
        except Exception:  # noqa: BLE001 - the lesson goes on without the player's own try
            log.warning("position of the day: the attempt's line failed", exc_info=True)
        return None

    @app.post("/api/training/position/explain")
    async def explain_position(user: SessionUser = Depends(require_user)):
        """Why the solution works, why the tempting move (and the player's own wrong move) does not, and a tip.

        A wrong move (or a revealed solution) after a good start is explained where it happened: the solution and the
        wrong move from that position, the tempting move from the start. Without Stockfish the lesson tells only the
        puzzle's own solution with board facts, never a verdict, and is not kept (the next visit tries again)."""
        await no_live_rated_game(user.user_id)
        _doc, _plan, position = await played(user.user_id)
        lang = await account_lang(repo, user.user_id)
        p = bank.get(position["id"])
        attempt = position.get("attempt")
        prefix = prefix_of(position, p)
        key = f"{lang}:{'.'.join(prefix) or '-'}:{attempt or '-'}"
        cached = (position.get("texts") or {}).get(key)
        if cached and cached.get("v") == explain.VERSION:
            return {**cached, **lesson_meta(position, p)}
        board = potd.start_board(p)
        own = list(p.moves[1:])
        at = board.copy(stack=False)
        for uci in prefix:
            at.push_uci(uci)
        rest = own[len(prefix):]
        found = await lines_for(user.user_id, position, p)
        late = None
        if found is not None and prefix:
            try:
                late = await asyncio.wait_for(potd.verified_lines(engines, at, rest), RANK_NOW_S)
            except Exception:  # noqa: BLE001 - told from the database below
                log.warning("position of the day: lines after a good start failed", exc_info=True)
        if found is None or (prefix and late is None):
            out = explain.plain(at.fen(), rest, lang, attempt=attempt, vid="potd")
            if prefix:
                out["headline"] = explain.good_start(len(prefix), lang) + " " + out["headline"]
            return {**out, **lesson_meta(position, p)}
        lines, tempting = found
        position = {**position, "lines": lines, "tempting": tempting}
        if prefix:
            main = await explain.compare(engines, board.fen(), lines, tempting=(tempting or {}).get("line"),
                                         budget_s=explain.EXTEND_BUDGET_S, keep=len(own))
            tried = await attempt_line(at, late, attempt)
            comparison = await explain.compare(engines, at.fen(), late, attempt=tried, keep=len(rest))
            out = explain.render(comparison, lang, vid="potd")
            out["headline"] = explain.late_headline(comparison, out, len(prefix), lang)
            out["branches"] += [b for b in explain.render(main, lang, vid="potd")["branches"]
                                if "tempting" in b["roles"] and "best" not in b["roles"]]
        else:
            tried = await attempt_line(board, lines, attempt)
            comparison = await explain.compare(engines, board.fen(), lines, attempt=tried,
                                               tempting=(tempting or {}).get("line"), keep=len(own))
            out = explain.render(comparison, lang, vid="potd")
        out = await polished(user.user_id, comparison, out, lang)
        if not attempt or tried is not None:
            # Without the line of the player's own move the lesson is incomplete: the next visit tries again.
            await keep(user.user_id, position["id"], {"texts": {key: out}})
        return {**out, **lesson_meta(position, p)}

    # ------------------------------------------------------------ try differently

    def board_with(p, moves: list[str]) -> chess.Board:
        board = potd.start_board(p)
        for uci in moves:
            try:
                move = chess.Move.from_uci(uci)
                ok = move in board.legal_moves
            except ValueError:
                ok = False
            if not ok:
                raise GameError(422, "illegal_move")
            board.push(move)
        return board

    def verified_reply(position: dict, p, moves: list[str]) -> str | None:
        """Stockfish's own answer when the line so far follows one of the stored lines (the solution, the tempting
        move, the other good moves), so trying the tempting move meets its real refutation."""
        known = [line.get("pv") or [] for line in position.get("lines") or []]
        if position.get("tempting"):
            known.append(position["tempting"]["line"].get("pv") or [])
        known.append(list(p.moves[1:]))
        for pv in known:
            if len(pv) > len(moves) and pv[:len(moves)] == moves:
                return pv[len(moves)]
        return None

    @app.post("/api/training/position/reply")
    async def reply(body: PositionMovesIn, user: SessionUser = Depends(require_user)):
        """The opponent's answer when the player tries another way from today's position (the line is the client's;
        nothing is stored, no rating, no statistics)."""
        await no_live_rated_game(user.user_id)
        doc, _plan, position = await played(user.user_id)
        p = bank.get(position["id"])
        board = board_with(p, body.moves)
        outcome = board.outcome(claim_draw=False)
        if outcome is not None:
            raise GameError(422, "game_over_position", detail={"gameOver": outcome.termination.name.lower()})
        if color_name(board.turn) == p.color:
            raise GameError(409, "not_bot_turn")
        move = None
        known = verified_reply(position, p, body.moves)
        if known:
            candidate = chess.Move.from_uci(known)
            move = candidate if candidate in board.legal_moves else None
        if move is None:
            # Maia a little stronger than the player, so a mistake is usually punished as in a real game.
            level = opponents.nearest_maia(max(doc["puzzle"]["rating"], p.rating))
            if not await engines.ensure_ready(timeout=30):
                raise GameError(503, "engines_not_ready")
            try:
                move = await asyncio.wait_for(engines.choose_move(board, level), BOT_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001 - the client offers to ask again
                log.warning("position reply failed: %s", type(exc).__name__)
                raise GameError(503, "bot_error") from exc
            if move not in board.legal_moves:
                raise GameError(503, "bot_error")
        san = board.san(move)
        board.push(move)
        outcome = board.outcome(claim_draw=False)
        return {"uci": move.uci(), "san": san, "fen": board.fen(),
                "gameOver": outcome.termination.name.lower() if outcome else None}

    # ------------------------------------------------------------ ask the coach

    async def coach_context(user_id: str, position: dict, p) -> tuple[dict, dict]:
        """The position as a one-position "game" for the coach: the bank's position before the opponent's set-up
        move, that move, and the position the player solved with Stockfish's own lines (never without them)."""
        board = potd.start_board(p)
        found = await lines_for(user_id, position, p)
        if found is None:
            raise CoachError(503, "engines_not_ready")
        lines = found[0]
        top = lines[0]
        game = {"gameId": f"potd-{p.id}", "userId": user_id, "humanColor": p.color, "initialFen": p.fen,
                "setupMoves": [p.moves[0]], "moves": [], "mode": "training", "status": "finished"}
        analysis = {"positions": [{"ply": 0, "fen": board.fen(), "turn": color_name(board.turn),
                                   "eval": {"cp": top.get("cp"), "mate": top.get("mate"), "wdl": top.get("wdl")},
                                   "lines": lines}],
                    "moves": []}
        return game, analysis

    @app.post("/api/training/position/ask")
    async def ask(body: PositionAskIn, user: SessionUser = Depends(require_user)):
        await no_live_rated_game(user.user_id)
        if coach is None:
            raise CoachError(503, "coach_unavailable")
        _doc, _plan, position = await played(user.user_id)
        p = bank.get(position["id"])
        board_with(p, body.moves)
        game, analysis = await coach_context(user.user_id, position, p)
        return await coach.ask(user.user_id, game, analysis, 0, list(body.moves), body.question.strip(),
                               await account_lang(repo, user.user_id))
