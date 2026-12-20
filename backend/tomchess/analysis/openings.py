"""Opening book from the Lichess chess-openings dataset (CC0), used for the "book" class and names."""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

import chess

DATA = Path(__file__).resolve().parent.parent / "data" / "openings.tsv"


@dataclass(frozen=True)
class Opening:
    eco: str
    name: str


def _key(board: chess.Board) -> str:
    # EPD without move counters: transpositions into a book position still count as theory.
    return board.epd()


@functools.lru_cache(maxsize=1)
def book() -> tuple[dict[str, Opening], frozenset[str]]:
    """Named positions (end of each line) and every position on any book line."""
    named: dict[str, Opening] = {}
    seen: set[str] = set()
    for raw in DATA.read_text(encoding="utf-8").splitlines():
        if not raw or raw.startswith("#") or raw.startswith("eco\t"):
            continue
        eco, name, pgn = raw.split("\t")
        board = chess.Board()
        for token in pgn.split():
            if token.endswith("."):
                continue
            board.push_san(token)
            seen.add(_key(board))
        named.setdefault(_key(board), Opening(eco, name))
    return named, frozenset(seen)


def in_book(board: chess.Board) -> bool:
    return _key(board) in book()[1]


def name_of(board: chess.Board) -> Opening | None:
    return book()[0].get(_key(board))
