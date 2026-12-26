"""Grading a single tried move against the engine lines of a known position.

Used by "Procvičit tah" in the review and by the repetition of the player's own mistakes, so both judge a move
the same way: loss of expected points against the best line, the move's own line computed when it is not
among the stored ones.
"""

from __future__ import annotations

from collections.abc import Callable

import chess

from ..coach.notation import UCI_TOKEN
from ..games.service import GameError
from .classify import BAD, VARIANT_PLIES, ep, variant, verdict
from .evaluate import line_dict


def parse_move(fen: str, uci: str) -> tuple[chess.Board, chess.Move]:
    """The position and the tried move; 422 when the move is not legal there."""
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci) if UCI_TOKEN.fullmatch(uci) else None
    if move is None or move not in board.legal_moves:
        raise GameError(422, "illegal_move")
    return board, move


async def move_line(engines, board: chess.Board, lines: list[dict], move: chess.Move, wait: float = 30) -> dict:
    """The stored line starting with ``move``, else one computed by Stockfish for that move only."""
    line = next((ln for ln in lines if ln["uci"] == move.uci()), None)
    if line is not None:
        return line
    if not await engines.ensure_ready(timeout=wait):
        raise GameError(503, "engines_not_ready")
    found = await engines.deep_eval(board, depth=16, max_time_s=1.2, multipv=1, root_moves=[move])
    if not found or not found[0].pv:
        raise GameError(503, "engines_not_ready")
    return line_dict(board, found[0])


async def grade_move(engines, fen: str, score: dict, lines: list[dict], uci: str, vid: str,
                     cut: Callable[[chess.Board, list[str]], int] | None = None) -> dict:
    """``accepted`` when the move loses less than an inaccuracy; ``line`` continues after the tried move.

    Both lines show ``VARIANT_PLIES`` plies unless ``cut`` says how many plies of a line to show (the drills cut
    their lines by teaching value).
    """
    board, move = parse_move(fen, uci)
    if not lines:
        raise GameError(503, "engines_not_ready")
    mover = "white" if board.turn == chess.WHITE else "black"
    best = lines[0]
    line = await move_line(engines, board, lines, move)
    loss = max(0.0, ep(score, mover) - ep(line, mover))
    cls = verdict(loss, line, best, mover)
    shown = (lambda pv: cut(board, pv)) if cut else (lambda pv: VARIANT_PLIES)
    return {
        "accepted": cls not in BAD,
        "cls": cls,
        "loss": round(loss, 4),
        "san": board.san(move),
        "best": {"uci": best["uci"], "san": best["san"]},
        "line": variant(vid, "Po tvém tahu", fen, line["pv"], line["pvSan"], limit=shown(line["pv"])),
        "bestLine": variant(f"{vid}-best", "Nejlepší pokračování", fen, best["pv"], best["pvSan"],
                            limit=shown(best["pv"])),
    }