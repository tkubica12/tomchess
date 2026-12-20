"""Endgame tablebase access (VYU-5): exact results for positions with few pieces.

The default backend is the public Lichess tablebase API (Syzygy up to 7 pieces, plus 8-piece tables with opposed
pawns). Only the FEN of a textbook position leaves the server. Answers are cached in memory; when the service is
unavailable the caller falls back to Stockfish and says so.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass

import chess
import httpx

log = logging.getLogger(__name__)

DEFAULT_URL = "https://tablebase.lichess.ovh/standard"
USER_AGENT = "TomChess (+https://github.com/tkubica12/tomchess)"
MAX_PIECES = 8

# Result for the side to move: 1 win, 0 draw (including wins spoiled by the 50-move rule), -1 loss.
CATEGORY = {"win": 1, "syzygy-win": 1, "maybe-win": 1, "cursed-win": 0, "draw": 0, "blessed-loss": 0,
            "maybe-loss": -1, "syzygy-loss": -1, "loss": -1}
# 8-piece op1 tables only bound the result; such a verdict steers the defender but never ends a lesson attempt.
UNCERTAIN = {"maybe-win", "maybe-loss"}


@dataclass(frozen=True)
class TBMove:
    uci: str
    san: str
    wdl: int  # result for the side that plays the move


@dataclass(frozen=True)
class Probe:
    wdl: int  # result for the side to move
    moves: tuple[TBMove, ...]  # best first for the side to move
    source: str = "tablebase"
    exact: bool = True


def cache_key(board: chess.Board) -> str:
    return " ".join(board.fen().split()[:5])


class LichessTablebase:
    def __init__(self, url: str = DEFAULT_URL, transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 5.0, cache_size: int = 4096):
        self.url = url
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport, headers={"User-Agent": USER_AGENT})
        self._cache: OrderedDict[str, Probe] = OrderedDict()
        self._cache_size = cache_size

    @staticmethod
    def covers(board: chess.Board) -> bool:
        return chess.popcount(board.occupied) <= MAX_PIECES and not board.castling_rights

    async def probe(self, board: chess.Board) -> Probe | None:
        """Exact result and moves for ``board``; None when not covered or the service does not answer."""
        if not self.covers(board) or board.is_game_over(claim_draw=False):
            return None
        key = cache_key(board)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        try:
            response = await self._client.get(self.url, params={"fen": board.fen()})
        except httpx.HTTPError as exc:
            log.warning("tablebase request failed: %s", type(exc).__name__)
            return None
        if response.status_code != 200:
            log.warning("tablebase answered %s", response.status_code)
            return None
        try:
            probe = parse(board, response.json())
        except (ValueError, KeyError, TypeError):
            log.warning("tablebase answer could not be read")
            return None
        if probe is not None:
            self._cache[key] = probe
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return probe

    async def close(self) -> None:
        await self._client.aclose()


def parse(board: chess.Board, data: dict) -> Probe | None:
    category = data.get("category")
    wdl = CATEGORY.get(category)
    if wdl is None:
        return None
    moves = []
    for m in data.get("moves", []):
        after = CATEGORY.get(m.get("category"))
        if after is None:
            return None
        move = chess.Move.from_uci(m["uci"])
        if move not in board.legal_moves:
            return None
        moves.append(TBMove(m["uci"], board.san(move), -after))
    if not moves:
        return None
    return Probe(wdl, tuple(moves), exact=category not in UNCERTAIN)


class FakeTablebase:
    """Deterministic stand-in for tests: checkmate, stalemate and material decide, ``overrides`` win by EPD and
    positions in ``uncertain`` answer like 8-piece op1 tables (a bound, not an exact result)."""

    VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

    def __init__(self, overrides: dict[str, int] | None = None, uncertain: set[str] | None = None):
        self.overrides = dict(overrides or {})
        self.uncertain = set(uncertain or ())
        self.down = False
        self.calls = 0

    def _wdl(self, board: chess.Board) -> int:
        key = board.epd()
        if key in self.overrides:
            return self.overrides[key]
        if board.is_checkmate():
            return -1
        if board.is_stalemate() or board.is_insufficient_material():
            return 0
        diff = sum(v * (len(board.pieces(p, board.turn)) - len(board.pieces(p, not board.turn)))
                   for p, v in self.VALUES.items())
        return 1 if diff >= 3 else -1 if diff <= -3 else 0

    async def probe(self, board: chess.Board) -> Probe | None:
        self.calls += 1
        if self.down or board.is_game_over(claim_draw=False):
            return None
        rows = []
        for move in board.legal_moves:
            san = board.san(move)
            board.push(move)
            mate = board.is_checkmate()
            rows.append((TBMove(move.uci(), san, -self._wdl(board)), mate))
            board.pop()
        rows.sort(key=lambda r: (-r[0].wdl, not r[1], r[0].uci))
        return Probe(self._wdl(board), tuple(r[0] for r in rows), exact=board.epd() not in self.uncertain)

    async def close(self) -> None:
        return None
