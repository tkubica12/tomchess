"""Engine processes and in-process models behind one readiness-aware facade."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field

import chess
import chess.engine

log = logging.getLogger(__name__)

PIECE_VALUES = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}


@dataclass
class EvalLine:
    """One engine line; scores are always from White's point of view."""

    pv: list[str]
    cp: int | None
    mate: int | None
    wdl: tuple[int, int, int]
    depth: int = 0
    nodes: int = 0

    def expected(self, color: chess.Color) -> float:
        w, d, l = self.wdl
        return (w + d / 2) / 1000 if color == chess.WHITE else (l + d / 2) / 1000

    def to_dict(self) -> dict:
        return {"pv": self.pv, "cp": self.cp, "mate": self.mate, "wdl": list(self.wdl), "depth": self.depth}


def _line_from_info(info: dict) -> EvalLine:
    pov = info.get("score")
    score = pov.white() if pov is not None else chess.engine.Cp(0)
    wdl_info = info.get("wdl")
    if wdl_info is not None:
        w = wdl_info.white()
        wdl = (w.wins, w.draws, w.losses)
    else:
        w = score.wdl(model="sf", ply=30)
        wdl = (w.wins, w.draws, w.losses)
    return EvalLine(
        pv=[m.uci() for m in info.get("pv", [])],
        cp=score.score(),
        mate=score.mate(),
        wdl=wdl,
        depth=info.get("depth", 0),
        nodes=info.get("nodes", 0),
    )


class Stockfish:
    """A single Stockfish process speaking UCI, restarted after a crash."""

    def __init__(self, path: str, threads: int = 1, hash_mb: int = 64):
        self.path = path
        self.threads = threads
        self.hash_mb = hash_mb
        self._engine: chess.engine.UciProtocol | None = None
        self._lock = asyncio.Lock()
        self.version = ""

    async def _ensure(self) -> chess.engine.UciProtocol:
        if self._engine is not None and not self._engine.returncode.done():
            return self._engine
        _transport, engine = await chess.engine.popen_uci(self.path)
        await engine.configure({"Threads": self.threads, "Hash": self.hash_mb, "UCI_ShowWDL": True})
        self.version = engine.id.get("name", "Stockfish")
        self._engine = engine
        return engine

    async def start(self) -> None:
        async with self._lock:
            await self._ensure()

    async def analyse(self, board: chess.Board, limit: chess.engine.Limit, multipv: int = 1,
                      root_moves: list[chess.Move] | None = None) -> list[EvalLine]:
        async with self._lock:
            for attempt in range(2):
                engine = await self._ensure()
                try:
                    infos = await engine.analyse(board, limit, multipv=multipv, root_moves=root_moves, game=object())
                    break
                except chess.engine.EngineTerminatedError:
                    self._engine = None
                    if attempt:
                        raise
            if isinstance(infos, dict):
                infos = [infos]
            return [_line_from_info(info) for info in infos if info.get("pv")]

    async def play(self, board: chess.Board, limit: chess.engine.Limit, options: dict | None = None) -> chess.Move:
        async with self._lock:
            engine = await self._ensure()
            res = await engine.play(board, limit, options=options or {}, game=object())
            if res.move is None:
                raise RuntimeError("engine returned no move")
            return res.move

    async def close(self) -> None:
        if self._engine is not None:
            try:
                await asyncio.wait_for(self._engine.quit(), 5)
            except Exception:  # noqa: BLE001 - best effort shutdown
                pass
            self._engine = None


class FakeEngines:
    """Deterministic stand-in used by tests (``ENGINE_MODE=fake``)."""

    version = "fake-1"

    def __init__(self) -> None:
        self.scripted: list[str] = []
        self.fail_count = 0
        self.delay_s = 0.0

    def _material(self, board: chess.Board) -> int:
        total = 0
        for piece in board.piece_map().values():
            v = PIECE_VALUES[piece.piece_type]
            total += v if piece.color == chess.WHITE else -v
        return total

    def _static(self, board: chess.Board) -> EvalLine:
        if board.is_checkmate():
            return EvalLine(pv=[], cp=None, mate=0, wdl=(0, 0, 1000) if board.turn == chess.WHITE else (1000, 0, 0))
        if board.is_game_over():
            return EvalLine(pv=[], cp=0, mate=None, wdl=(0, 1000, 0))
        cp = self._material(board)
        wdl = chess.engine.Cp(cp).wdl(model="sf", ply=30)
        return EvalLine(pv=[], cp=cp, mate=None, wdl=(wdl.wins, wdl.draws, wdl.losses))

    def ranked(self, board: chess.Board) -> list[tuple[chess.Move, EvalLine]]:
        sign = 1 if board.turn == chess.WHITE else -1
        out = []
        for move in board.legal_moves:
            board.push(move)
            line = self._static(board)
            if line.mate == 0:
                line = EvalLine(pv=[], cp=None, mate=sign, wdl=(1000, 0, 0) if sign > 0 else (0, 0, 1000))
            board.pop()
            out.append((move, line))

        def key(item):
            move, line = item
            value = (100000 if line.mate is not None else line.cp) * sign
            return (-value, move.uci())

        out.sort(key=key)
        return out

    async def choose(self, board: chess.Board, level: dict) -> chess.Move:
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.fail_count > 0:
            self.fail_count -= 1
            raise RuntimeError("fake engine failure")
        if self.scripted:
            uci = self.scripted.pop(0)
            move = chess.Move.from_uci(uci)
            if move in board.legal_moves:
                return move
        return self.ranked(board)[0][0]

    async def analyse(self, board: chess.Board, multipv: int = 1, root_moves: list[chess.Move] | None = None,
                      **_kwargs) -> list[EvalLine]:
        ranked = [r for r in self.ranked(board) if root_moves is None or r[0] in root_moves]
        lines = []
        for move, line in ranked[:multipv]:
            pv = [move.uci()]
            board.push(move)
            if not board.is_game_over():
                reply = self.ranked(board)[0][0]
                pv.append(reply.uci())
            board.pop()
            lines.append(EvalLine(pv=pv, cp=line.cp, mate=line.mate, wdl=line.wdl, depth=1))
        if not lines:
            static = self._static(board)
            lines.append(static)
        return lines

    async def human_moves(self, board: chess.Board, elo: int, k: int = 3) -> list[tuple[chess.Move, float]]:
        ranked = self.ranked(board)
        return [(m, 1.0 / (i + 1)) for i, (m, _) in enumerate(ranked[:k])]


@dataclass
class EngineStatus:
    state: str = "idle"
    error: str = ""
    started_at: float = 0.0
    ready_at: float = 0.0
    details: dict = field(default_factory=dict)


class EngineManager:
    """Owns Maia-3 (in-process) and Stockfish (UCI) for the opponent and quick evaluations."""

    def __init__(self, settings, fake: FakeEngines | None = None, stockfish_threads: int = 1, stockfish_hash_mb: int = 64):
        self.settings = settings
        self.fake = fake if fake is not None else (FakeEngines() if settings.engine_mode == "fake" else None)
        self.status = EngineStatus()
        self._task: asyncio.Task | None = None
        self._maia = None
        self._maia_lock = asyncio.Lock()
        self.stockfish = None if self.fake else Stockfish(settings.stockfish_path, threads=stockfish_threads,
                                                           hash_mb=stockfish_hash_mb)

    @property
    def ready(self) -> bool:
        return self.status.state == "ready"

    def start(self) -> asyncio.Task:
        if self._task is None or (self._task.done() and self.status.state == "error"):
            self.status = EngineStatus(state="loading", started_at=time.time())
            self._task = asyncio.create_task(self._load())
        return self._task

    async def _load(self) -> None:
        try:
            if self.fake is None:
                from .opponents import ladder

                model = ladder()["maiaModel"]
                self._maia = await asyncio.to_thread(self._load_maia, model)
                await self.stockfish.start()
                self.status.details = {"maia": model, "stockfish": self.stockfish.version}
            else:
                self.status.details = {"maia": "fake", "stockfish": "fake"}
            self.status.state = "ready"
            self.status.ready_at = time.time()
            log.info("engines ready in %.1f s", self.status.ready_at - self.status.started_at)
        except Exception as exc:  # noqa: BLE001 - reported through /api/ready
            log.exception("engine startup failed")
            self.status.state = "error"
            self.status.error = type(exc).__name__

    def _load_maia(self, model: str):
        from pathlib import Path

        from .maia_model import Maia3, download_checkpoint

        path = Path(self.settings.maia_checkpoint) if self.settings.maia_checkpoint else download_checkpoint(model)
        threads = int(os.environ.get("MAIA_THREADS", "1"))
        return Maia3(model, path, threads=threads)

    async def ensure_ready(self, timeout: float = 90.0) -> bool:
        task = self.start()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout)
        except asyncio.TimeoutError:
            return False
        return self.ready

    def public_status(self) -> dict:
        s = self.status
        out = {"ready": self.ready, "state": s.state}
        if s.state == "loading":
            out["elapsedS"] = round(time.time() - s.started_at, 1)
        if s.state == "error":
            out["error"] = "engines_unavailable"
        return out

    async def choose_move(self, board: chess.Board, level: dict) -> chess.Move:
        if not await self.ensure_ready():
            raise RuntimeError("engines not ready")
        if self.fake is not None:
            return await self.fake.choose(board, level)
        if level["engine"] == "maia":
            import numpy as np

            from .opponents import sampling

            temperature, top_p = sampling(level, board.ply())
            async with self._maia_lock:
                return await asyncio.to_thread(
                    self._maia.choose, board.copy(), int(level["selfElo"]), int(level["oppoElo"]), temperature, top_p,
                    np.random.default_rng(int.from_bytes(os.urandom(8), "little")),
                )
        limit = chess.engine.Limit(nodes=int(level.get("nodes", 500)), time=2.0)
        return await self.stockfish.play(board, limit, {"Skill Level": int(level.get("skillLevel", 0))})

    async def human_moves(self, board: chess.Board, elo: int, k: int = 3) -> list[tuple[chess.Move, float]]:
        if not await self.ensure_ready():
            raise RuntimeError("engines not ready")
        if self.fake is not None:
            return await self.fake.human_moves(board, elo, k)
        async with self._maia_lock:
            return await asyncio.to_thread(self._maia.top_moves, board.copy(), elo, elo, k)

    async def quick_eval(self, board: chess.Board, multipv: int = 2, time_s: float = 0.25,
                         root_moves: list[chess.Move] | None = None) -> list[EvalLine]:
        if self.fake is not None:
            return await self.fake.analyse(board, multipv=multipv, root_moves=root_moves)
        return await self.stockfish.analyse(board, chess.engine.Limit(time=time_s), multipv=multipv, root_moves=root_moves)

    async def deep_eval(self, board: chess.Board, depth: int, max_time_s: float, multipv: int = 1,
                        root_moves: list[chess.Move] | None = None) -> list[EvalLine]:
        """Depth-limited Stockfish analysis with a wall-clock cap (used by the analysis worker)."""
        if self.fake is not None:
            return await self.fake.analyse(board, multipv=multipv, root_moves=root_moves)
        limit = chess.engine.Limit(depth=depth, time=max_time_s)
        return await self.stockfish.analyse(board, limit, multipv=multipv, root_moves=root_moves)

    async def close(self) -> None:
        if self.stockfish is not None:
            await self.stockfish.close()
