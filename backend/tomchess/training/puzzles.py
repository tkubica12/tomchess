"""Tactical puzzles from the Lichess puzzle database (CC0), bundled as a small rating-sorted subset (VYU-2).

The puzzle FEN is the position before the opponent's setup move ``moves[0]``; the player answers at odd indices.
Like on Lichess, a different move than the stored one is accepted only when it mates on the spot.
"""

from __future__ import annotations

import bisect
import gzip
import random
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import chess

from ..coach.notation import UCI_TOKEN
from ..games.service import GameError

DATA = Path(__file__).resolve().parent.parent / "data" / "puzzles.tsv.gz"


@dataclass(frozen=True)
class Puzzle:
    id: str
    fen: str
    moves: tuple[str, ...]
    rating: int
    rd: int
    themes: frozenset[str]

    @property
    def color(self) -> str:
        """The solver plays the side that is NOT to move in the stored FEN."""
        return "black" if " w " in self.fen else "white"

    @property
    def plies(self) -> int:
        return len(self.moves) // 2


class PuzzleBank:
    def __init__(self, path: Path = DATA):
        self.path = path

    @cached_property
    def _data(self) -> tuple[list[Puzzle], dict[str, Puzzle]]:
        rows: list[Puzzle] = []
        with gzip.open(self.path, "rt", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#") or line.startswith("id\t"):
                    continue
                pid, fen, moves, rating, rd, themes = line.rstrip("\n").split("\t")
                rows.append(Puzzle(pid, fen, tuple(moves.split()), int(rating), int(rd), frozenset(themes.split())))
        rows.sort(key=lambda p: p.rating)
        return rows, {p.id: p for p in rows}

    @property
    def all(self) -> list[Puzzle]:
        return self._data[0]

    def get(self, puzzle_id: str) -> Puzzle | None:
        return self._data[1].get(puzzle_id)

    def pick(self, rating: float, *, themes=None, exclude=(), seed=None, count: int = 1,
             spread: int = 150) -> list[Puzzle]:
        """``count`` distinct puzzles near ``rating`` with any of ``themes``, widening the window when needed."""
        rows = self.all
        pool = rows if not themes else [p for p in rows if p.themes.intersection(themes)]
        if not pool:
            pool = rows
        excluded = set(exclude)
        rng = random.Random(seed)
        ratings = [p.rating for p in pool]
        width = spread
        while True:
            lo = bisect.bisect_left(ratings, rating - width)
            hi = bisect.bisect_right(ratings, rating + width)
            fresh = [p for p in pool[lo:hi] if p.id not in excluded]
            if len(fresh) >= count or width >= 3000:
                break
            width *= 2
        if len(fresh) < count:
            fresh = fresh + [p for p in pool if p not in fresh]
        return rng.sample(fresh, min(count, len(fresh)))


def board_after(puzzle: Puzzle, moves: list[str]) -> chess.Board:
    """Position after the setup move and ``moves`` (alternating player and reply moves from the solution)."""
    if len(moves) % 2 or len(moves) + 1 >= len(puzzle.moves) or list(puzzle.moves[1:1 + len(moves)]) != moves:
        raise GameError(422, "invalid_sequence")
    board = chess.Board(puzzle.fen)
    for uci in puzzle.moves[:1 + len(moves)]:
        board.push_uci(uci)
    return board


def check_move(puzzle: Puzzle, moves: list[str], uci: str) -> dict:
    board = board_after(puzzle, moves)
    move = chess.Move.from_uci(uci) if UCI_TOKEN.fullmatch(uci) else None
    if move is None or move not in board.legal_moves:
        raise GameError(422, "illegal_move")
    index = 1 + len(moves)
    expected = puzzle.moves[index]
    board.push(move)
    mate = board.is_checkmate()
    if move.uci() == expected or mate:
        done = mate or index + 1 >= len(puzzle.moves)
        return {"correct": True, "done": done, "reply": None if done else puzzle.moves[index + 1],
                "solution": None}
    return {"correct": False, "done": True, "reply": None, "solution": list(puzzle.moves[index:])}


def view(puzzle: Puzzle, mode: str, motif: str | None = None, rush_id: str | None = None,
         reveal: bool = False) -> dict:
    out = {"id": puzzle.id, "fen": puzzle.fen, "setup": puzzle.moves[0], "color": puzzle.color,
           "plies": puzzle.plies, "mode": mode, "motif": motif,
           "rating": puzzle.rating if reveal else None, "themes": sorted(puzzle.themes) if reveal else None}
    if rush_id:
        out["rushId"] = rush_id
    return out
