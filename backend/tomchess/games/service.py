"""Authoritative game service: rules, clocks, revisions, idempotency and bot turns."""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from typing import Awaitable, Callable

import chess

from ..engines import opponents
from ..storage import Conflict, NotFound, Repository
from . import clock as clk
from .rules import (
    BLACK,
    WHITE,
    automatic_result,
    build_board,
    claimable_draw,
    color_name,
    game_pgn,
    other,
    parse_move,
    result,
    timeout_result,
)

log = logging.getLogger(__name__)

TIME_CONTROLS: dict[str, tuple[int, int] | None] = {
    "10+5": (600_000, 5_000),
    "3+2": (180_000, 2_000),
    "5+3": (300_000, 3_000),
    "10+0": (600_000, 0),
    "15+10": (900_000, 10_000),
    "30+0": (1_800_000, 0),
    "untimed": None,
}
REQUEST_MEMORY = 64
BOT_TIMEOUT_S = 30


class GameError(Exception):
    def __init__(self, status: int, code: str, state: dict | None = None, detail: dict | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.state = state
        self.detail = detail or {}


def game_item_id(game_id: str) -> str:
    return f"game:{game_id}"


def time_control_label(tc: dict | None) -> str:
    if not tc:
        return "untimed"
    return f"{tc['initialMs'] // 60000}+{tc['incrementMs'] // 1000}"


class GameService:
    def __init__(
        self,
        repo: Repository,
        engines,
        settings,
        on_finished: Callable[[str, dict], Awaitable[None]] | None = None,
        now: Callable[[], int] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.repo = repo
        self.engines = engines
        self.settings = settings
        self.on_finished = on_finished
        self.now = now or (lambda: int(time.time() * 1000))
        self.sleep = sleep
        self._bot_tasks: dict[str, asyncio.Task] = {}
        self._bot_errors: dict[str, int] = {}
        self._move_receipts: dict[tuple[str, str, str, int, str], int] = {}

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def board(doc: dict) -> chess.Board:
        return build_board(doc.get("initialFen"), doc.get("setupMoves", []) + [m["uci"] for m in doc["moves"]])

    @staticmethod
    def start_board(doc: dict) -> chess.Board:
        return build_board(doc.get("initialFen"), doc.get("setupMoves", []))

    async def _load(self, user_id: str, game_id: str) -> tuple[dict, str]:
        loaded = await self.repo.get(user_id, game_item_id(game_id))
        if loaded is None or loaded[0].get("type") != "game":
            raise GameError(404, "not_found")
        return loaded

    async def _mutate(self, user_id: str, game_id: str, fn: Callable[[dict], bool],
                      attempts: int = 5) -> tuple[dict, bool]:
        """Read-modify-write with ETag; returns the document and whether this write ended the game."""
        for _ in range(attempts):
            doc, etag = await self._load(user_id, game_id)
            was_active = doc["status"] == "active"
            if not fn(doc):
                return doc, False
            doc["updatedAt"] = self.now()
            just_finished = was_active and doc["status"] == "finished"
            if just_finished:
                worth_analysis = doc["result"]["reason"] != "aborted" and any(m["by"] == "human" for m in doc["moves"])
                doc["analysis"] = ({"status": "queued", "requestedAt": doc["updatedAt"]} if worth_analysis
                                   else {"status": "skipped"})
            try:
                await self.repo.replace(doc, etag)
                return doc, just_finished
            except (Conflict, NotFound):
                continue
        raise GameError(409, "write_conflict")

    def _finish(self, doc: dict, res: dict, now: int) -> None:
        c = doc.get("clock")
        if c and c.get("turnStartedAt") is not None:
            board = self.board(doc)
            running = color_name(board.turn)
            c[f"{running}Ms"] = max(0, clk.side_remaining(c, running, running, now))
            c["turnStartedAt"] = None
        doc["status"] = "finished"
        doc["result"] = res
        doc["endedAt"] = now

    def _settle_timeout(self, doc: dict, board: chess.Board, now: int) -> bool:
        """Lazily end a timed game whose human clock ran out (no running server timer needed)."""
        if doc["status"] != "active" or not doc.get("clock"):
            return False
        side = color_name(board.turn)
        if side != doc["humanColor"] or not clk.is_flagged(doc["clock"], side, now):
            return False
        clk.flag(doc["clock"], side)
        doc["clock"]["turnStartedAt"] = None
        doc["status"] = "finished"
        doc["result"] = timeout_result(board, side, now)
        doc["endedAt"] = now
        doc["revision"] += 1
        return True

    def _apply(self, doc: dict, board: chess.Board, move: chess.Move, by: str, now: int,
               charge_ms: int | None = None) -> None:
        side = color_name(board.turn)
        clock_ms = spent_ms = None
        tc = doc.get("timeControl")
        if doc.get("clock"):
            cm = clk.apply_move(doc["clock"], side, now, tc["incrementMs"], charge_ms)
            if cm.flagged:
                doc["clock"]["turnStartedAt"] = None
                doc["status"] = "finished"
                doc["result"] = timeout_result(board, side, now)
                doc["endedAt"] = now
                doc["revision"] += 1
                return
            clock_ms, spent_ms = cm.remaining_ms, cm.spent_ms
        san = board.san(move)
        board.push(move)
        doc["moves"].append({"uci": move.uci(), "san": san, "by": by, "at": now, "clockMs": clock_ms, "spentMs": spent_ms})
        doc["revision"] += 1
        res = automatic_result(board, now)
        if res:
            self._finish(doc, res, now)

    @staticmethod
    def _remember(doc: dict, request_id: str) -> None:
        doc.setdefault("requests", []).append({"id": request_id, "revision": doc["revision"]})
        del doc["requests"][:-REQUEST_MEMORY]

    def _bot_status(self, doc: dict, board: chess.Board) -> str:
        if doc["status"] != "active" or color_name(board.turn) == doc["humanColor"]:
            return "idle"
        if doc["gameId"] in self._bot_errors:
            return "error"
        return "thinking"

    def public_state(self, doc: dict) -> dict:
        now = self.now()
        board = self.board(doc)
        start = self.start_board(doc)
        side = color_name(board.turn)
        active = doc["status"] == "active"
        human_moves = [m for m in doc["moves"] if m["by"] == "human"]
        bot_status = self._bot_status(doc, board)
        level = doc["opponent"]
        return {
            "id": doc["gameId"],
            "revision": doc["revision"],
            "status": doc["status"],
            "mode": doc["mode"],
            "humanColor": doc["humanColor"],
            "opponent": opponents.public_level(level),
            "timeControl": None if not doc.get("timeControl") else {
                **doc["timeControl"], "label": time_control_label(doc["timeControl"])},
            "startFen": start.fen(),
            "moves": [{k: m.get(k) for k in ("uci", "san", "by", "clockMs", "spentMs")} for m in doc["moves"]],
            "fen": board.fen(),
            "turn": side,
            "check": board.is_check(),
            "clock": clk.snapshot(doc.get("clock"), side, now, active),
            "result": doc.get("result"),
            "drawClaim": claimable_draw(board) if active and side == doc["humanColor"] else None,
            "paused": bool(doc.get("paused")),
            "bot": {"status": bot_status},
            "canAbort": active and (not human_moves or bot_status == "error"),
            "canTakeback": active and doc["mode"] == "training" and bool(human_moves),
            "coachComments": bool(doc.get("coachComments")),
            "createdAt": doc["createdAt"],
            "endedAt": doc.get("endedAt"),
            "source": doc.get("source"),
            "analysis": doc.get("analysis"),
        }

    def summary(self, doc: dict) -> dict:
        return {
            "id": doc["gameId"],
            "status": doc["status"],
            "mode": doc["mode"],
            "humanColor": doc["humanColor"],
            "opponent": opponents.public_level(doc["opponent"]),
            "timeControl": time_control_label(doc.get("timeControl")),
            "result": doc.get("result"),
            "moveCount": len(doc["moves"]),
            "createdAt": doc["createdAt"],
            "endedAt": doc.get("endedAt"),
            "analysis": doc.get("analysis"),
            "source": doc.get("source"),
        }

    # ------------------------------------------------------------------ create

    async def active_games(self, user_id: str) -> list[dict]:
        """Active games. One whose player's clock has run out is ended first, so the home screen, a new game and the
        no-advice rule see the same result as the game screen (a flag fall is settled lazily)."""
        active = []
        for doc in await self.repo.query(user_id, "game", {"status": "active"}):
            if self._flagged(doc):
                doc = await self._settle_flag_fall(user_id, doc)
            if doc["status"] == "active":
                active.append(doc)
        return active

    def _flagged(self, doc: dict, board: chess.Board | None = None) -> bool:
        if doc["status"] != "active" or not doc.get("clock"):
            return False
        side = color_name((board or self.board(doc)).turn)
        return side == doc["humanColor"] and clk.is_flagged(doc["clock"], side, self.now())

    async def _settle_flag_fall(self, user_id: str, doc: dict) -> dict:
        doc, just_finished = await self._mutate(
            user_id, doc["gameId"], lambda d: self._settle_timeout(d, self.board(d), self.now()))
        await self._after_change(user_id, doc, just_finished)
        return doc

    async def create_game(self, user_id: str, req: dict) -> dict:
        mode = req.get("mode", "rated")
        if mode not in ("rated", "training"):
            raise GameError(422, "invalid_mode")
        level = opponents.get_level(req.get("levelId"))
        if level is None:
            raise GameError(422, "invalid_level")
        tc_key = "untimed" if mode == "training" else req.get("timeControl", "10+5")
        if tc_key not in TIME_CONTROLS:
            raise GameError(422, "invalid_time_control")
        color = req.get("color", WHITE)
        if color == "random":
            color = random.choice([WHITE, BLACK])
        if color not in (WHITE, BLACK):
            raise GameError(422, "invalid_color")

        initial_fen = req.get("initialFen")
        setup_moves = list(req.get("setupMoves") or [])
        try:
            board = build_board(initial_fen, setup_moves)
        except (ValueError, AssertionError) as exc:
            raise GameError(422, "invalid_position") from exc
        if board.is_game_over() or not board.is_valid():
            raise GameError(422, "invalid_position")

        active = await self.active_games(user_id)
        if active:
            raise GameError(409, "active_game_exists", detail={"gameId": active[0]["gameId"]})

        if not await self.engines.ensure_ready():
            raise GameError(503, "engines_not_ready")

        now = self.now()
        game_id = uuid.uuid4().hex
        tc = TIME_CONTROLS[tc_key]
        doc = {
            "id": game_item_id(game_id),
            "type": "game",
            "userId": user_id,
            "gameId": game_id,
            "createdAt": now,
            "updatedAt": now,
            "mode": mode,
            "humanColor": color,
            "opponent": dict(level),
            "timeControl": None if tc is None else {"initialMs": tc[0], "incrementMs": tc[1]},
            "initialFen": initial_fen,
            "setupMoves": setup_moves,
            "moves": [],
            "clock": None if tc is None else {"whiteMs": tc[0], "blackMs": tc[0], "turnStartedAt": now},
            "status": "active",
            "result": None,
            "revision": 1,
            "requests": [],
            "paused": False,
            "coachComments": bool(req.get("coachComments", mode == "training")),
            "source": req.get("source"),
        }
        await self.repo.create(doc)
        if color_name(board.turn) != color:
            self.schedule_bot(user_id, game_id)
        return self.public_state(doc)

    # ------------------------------------------------------------------- moves

    async def submit_move(self, user_id: str, game_id: str, request_id: str, expected_revision: int, uci: str) -> dict:
        started = time.monotonic()
        # A retry can win the ETag race while the first request is still waiting for storage.
        key = (user_id, game_id, request_id, expected_revision, uci)
        first = key not in self._move_receipts
        received = self._move_receipts.setdefault(key, self.now())
        kind = "error"
        attempts = 0

        def fn(doc: dict) -> bool:
            nonlocal kind, attempts
            attempts += 1
            if any(r["id"] == request_id for r in doc.get("requests", [])):
                kind = "duplicate"
                return False
            board = self.board(doc)
            changed = self._settle_timeout(doc, board, received)
            if doc["status"] != "active":
                kind = "game_over"
                if changed:
                    self._remember(doc, request_id)
                return changed
            if expected_revision != doc["revision"]:
                kind = "stale_revision"
                return False
            if color_name(board.turn) != doc["humanColor"]:
                kind = "not_your_turn"
                return False
            move = parse_move(board, uci)
            if move is None:
                kind = "illegal_move"
                return False
            clock = doc.get("clock")
            charge = max(0, received - clock["turnStartedAt"]) if clock else None
            doc["paused"] = False
            self._apply(doc, board, move, "human", self.now(), charge)
            self._remember(doc, request_id)
            kind = "accepted"
            return True

        saved = None
        try:
            doc, just_finished = await self._mutate(user_id, game_id, fn)
            saved = time.monotonic()
            await self._after_change(user_id, doc, just_finished)
            state = self.public_state(doc)
        finally:
            if first:
                del self._move_receipts[key]
            end = time.monotonic()
            log.info("move outcome=%s attempts=%d mutation_ms=%.0f total_ms=%.0f",
                     kind if saved is not None else "error", attempts,
                     ((saved or end) - started) * 1000, (end - started) * 1000)
        if kind in ("accepted", "duplicate"):
            return state
        raise GameError(422 if kind == "illegal_move" else 409, kind, state=state)

    def _think_ms(self, doc: dict, board: chess.Board) -> int:
        lo, hi = self.settings.bot_min_think_ms, self.settings.bot_max_think_ms
        if hi <= 0:
            return 0
        ply = len(doc.get("setupMoves", [])) + len(doc["moves"])
        if ply < 8:
            hi = max(lo, hi // 2)
        target = random.uniform(lo, hi)
        c = doc.get("clock")
        if c:
            remaining = c[f"{color_name(board.turn)}Ms"]
            target = min(target, remaining / 40)
        return int(max(0, target))

    def schedule_bot(self, user_id: str, game_id: str) -> asyncio.Task:
        task = self._bot_tasks.get(game_id)
        if task is not None and not task.done():
            return task
        task = asyncio.create_task(self._bot_turn(user_id, game_id))
        self._bot_tasks[game_id] = task
        return task

    async def _bot_turn(self, user_id: str, game_id: str) -> None:
        begin = time.monotonic()
        engine_ms = None
        outcome = "error"
        try:
            doc, _ = await self._load(user_id, game_id)
            board = self.board(doc)
            if doc["status"] != "active" or color_name(board.turn) == doc["humanColor"]:
                outcome = "skipped"
                return
            revision = doc["revision"]
            started = self.now()
            engine_start = time.monotonic()
            try:
                move = await asyncio.wait_for(self.engines.choose_move(board, doc["opponent"]), BOT_TIMEOUT_S)
            finally:
                engine_ms = round((time.monotonic() - engine_start) * 1000)
            if move not in board.legal_moves:
                raise RuntimeError("engine proposed an illegal move")
            delay = self._think_ms(doc, board) - (self.now() - started)
            if delay > 0:
                await self.sleep(delay / 1000)

            def fn(d: dict) -> bool:
                nonlocal outcome
                b = self.board(d)
                if d["status"] != "active" or d["revision"] != revision or color_name(b.turn) == d["humanColor"]:
                    outcome = "superseded"
                    return False
                now = self.now()
                charge = None
                if d.get("clock"):
                    charge = min(now - d["clock"]["turnStartedAt"], now - started + 1000)
                self._apply(d, b, move, "bot", now, charge)
                return True

            doc, just_finished = await self._mutate(user_id, game_id, fn)
            if outcome != "superseded":
                outcome = "completed"
            self._bot_errors.pop(game_id, None)
            await self._after_change(user_id, doc, just_finished, schedule=False)
        except GameError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced to the client as bot error, never as a loss
            log.error("bot move failed: %s", type(exc).__name__)
            self._bot_errors[game_id] = self.now()
        finally:
            log.info("bot_turn outcome=%s engine_ms=%s total_ms=%.0f",
                     outcome, engine_ms, (time.monotonic() - begin) * 1000)

    async def _after_change(self, user_id: str, doc: dict, just_finished: bool, schedule: bool = True) -> None:
        queued = (doc.get("analysis") or {}).get("status") == "queued"
        if just_finished and queued and self.on_finished is not None:
            try:
                await self.on_finished(user_id, doc)
            except Exception:  # noqa: BLE001 - analysis can be requested again later
                log.exception("could not enqueue analysis")
        if schedule and doc["status"] == "active":
            board = self.board(doc)
            if color_name(board.turn) != doc["humanColor"]:
                self.schedule_bot(user_id, doc["gameId"])

    async def get_state(self, user_id: str, game_id: str, after_revision: int | None = None,
                        wait_s: float = 0.0) -> dict:
        doc, _ = await self._load(user_id, game_id)
        board = self.board(doc)
        if self._flagged(doc, board):
            return self.public_state(await self._settle_flag_fall(user_id, doc))
        if doc["status"] == "active" and color_name(board.turn) != doc["humanColor"]:
            task = self.schedule_bot(user_id, game_id)
            if after_revision is not None and doc["revision"] <= after_revision and wait_s > 0:
                try:
                    await asyncio.wait_for(asyncio.shield(task), wait_s)
                except asyncio.TimeoutError:
                    pass
                doc, _ = await self._load(user_id, game_id)
        return self.public_state(doc)

    # --------------------------------------------------------------- actions

    async def _finish_action(self, user_id: str, game_id: str, decide: Callable[[dict, chess.Board, int], dict | None],
                             request_id: str | None = None) -> dict:
        outcome: dict[str, str] = {}

        def fn(doc: dict) -> bool:
            if request_id and any(r["id"] == request_id for r in doc.get("requests", [])):
                outcome["kind"] = "duplicate"
                return False
            now = self.now()
            board = self.board(doc)
            changed = self._settle_timeout(doc, board, now)
            if doc["status"] != "active":
                outcome["kind"] = "game_over"
                return changed
            res = decide(doc, board, now)
            if res is None:
                outcome["kind"] = "not_allowed"
                return changed
            if res.get("reason") == "aborted":
                doc["status"] = "aborted"
                doc["result"] = res
                doc["endedAt"] = now
                if doc.get("clock"):
                    doc["clock"]["turnStartedAt"] = None
            else:
                self._finish(doc, res, now)
            doc["revision"] += 1
            if request_id:
                self._remember(doc, request_id)
            outcome["kind"] = "accepted"
            return True

        doc, just_finished = await self._mutate(user_id, game_id, fn)
        await self._after_change(user_id, doc, just_finished)
        state = self.public_state(doc)
        if outcome["kind"] in ("accepted", "duplicate"):
            return state
        raise GameError(409, outcome["kind"], state=state)

    async def resign(self, user_id: str, game_id: str, request_id: str | None = None) -> dict:
        return await self._finish_action(
            user_id, game_id, lambda d, b, now: result(other(d["humanColor"]), "resign", now), request_id)

    async def claim_draw(self, user_id: str, game_id: str) -> dict:
        def decide(d: dict, b: chess.Board, now: int) -> dict | None:
            if color_name(b.turn) != d["humanColor"]:
                return None
            reason = claimable_draw(b)
            return result(None, reason, now) if reason else None

        return await self._finish_action(user_id, game_id, decide)

    async def abort(self, user_id: str, game_id: str) -> dict:
        def decide(d: dict, b: chess.Board, now: int) -> dict | None:
            no_human_move = not any(m["by"] == "human" for m in d["moves"])
            if no_human_move or self._bot_status(d, b) == "error":
                return {"winner": None, "reason": "aborted", "score": "*", "at": now}
            return None

        return await self._finish_action(user_id, game_id, decide)

    async def takeback(self, user_id: str, game_id: str, expected_revision: int) -> dict:
        outcome: dict[str, str] = {}

        def fn(doc: dict) -> bool:
            if doc["status"] != "active" or doc["mode"] != "training":
                outcome["kind"] = "not_allowed"
                return False
            if doc["revision"] != expected_revision:
                outcome["kind"] = "stale_revision"
                return False
            if not any(m["by"] == "human" for m in doc["moves"]):
                outcome["kind"] = "not_allowed"
                return False
            while doc["moves"]:
                popped = doc["moves"].pop()
                if popped["by"] == "human":
                    break
            doc["revision"] += 1
            doc["takebacks"] = doc.get("takebacks", 0) + 1
            outcome["kind"] = "accepted"
            return True

        doc, _ = await self._mutate(user_id, game_id, fn)
        state = self.public_state(doc)
        if outcome["kind"] != "accepted":
            raise GameError(409, outcome["kind"], state=state)
        return state

    async def set_paused(self, user_id: str, game_id: str, paused: bool) -> dict:
        def fn(doc: dict) -> bool:
            if doc["status"] != "active" or doc.get("clock") or bool(doc.get("paused")) == paused:
                return False
            doc["paused"] = paused
            return True

        doc, _ = await self._mutate(user_id, game_id, fn)
        if not paused:
            await self._after_change(user_id, doc, False)
        return self.public_state(doc)

    async def set_coach_comments(self, user_id: str, game_id: str, enabled: bool) -> dict:
        def fn(doc: dict) -> bool:
            if doc["mode"] != "training" or bool(doc.get("coachComments")) == enabled:
                return False
            doc["coachComments"] = enabled
            return True

        doc, _ = await self._mutate(user_id, game_id, fn)
        return self.public_state(doc)

    async def heartbeat_game(self, user_id: str, game_id: str) -> bool:
        try:
            doc, _ = await self._load(user_id, game_id)
        except GameError:
            return False
        if doc["status"] != "active" or doc.get("paused"):
            return False
        board = self.board(doc)
        if doc.get("clock") and color_name(board.turn) == doc["humanColor"] and clk.is_flagged(doc["clock"], doc["humanColor"], self.now()):
            return False
        return True

    async def list_games(self, user_id: str, limit: int = 50) -> list[dict]:
        docs = await self.repo.query(user_id, "game")
        docs.sort(key=lambda d: d["createdAt"], reverse=True)
        return [self.summary(d) for d in docs[:limit]]

    async def pgn(self, user_id: str, game_id: str) -> str:
        doc, _ = await self._load(user_id, game_id)
        bot = f"TomChess bot ({doc['opponent']['label']})"
        white, black = ("Ty", bot) if doc["humanColor"] == WHITE else (bot, "Ty")
        pgn_doc = dict(doc)
        if doc.get("setupMoves"):
            pgn_doc["initialFen"] = self.start_board(doc).fen()
        return game_pgn(pgn_doc, white, black)
