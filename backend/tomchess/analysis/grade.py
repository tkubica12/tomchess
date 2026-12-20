"""Grading a single tried move against the engine lines of a known position.

Used by "Zkusit znovu" in the review and by the repetition of the player's own mistakes, so both judge a move
the same way: loss of expected points against the best line, the move's own line computed when it is not
among the stored ones.
"""

from __future__ import annotations

import chess

from ..coach.notation import UCI_TOKEN
from ..games.service import GameError
from .classify import BEST_EPS, BLUNDER, EXCELLENT, INACCURACY, MISTAKE, ep, variant
from .evaluate import line_dict


def verdict(loss: float, same_as_best: bool) -> str:
    if same_as_best or loss <= BEST_EPS:
        return "best"
    if loss < EXCELLENT:
        return "excellent"
    if loss < INACCURACY:
        return "good"
    if loss < MISTAKE:
        return "inaccuracy"
    if loss < BLUNDER:
        return "mistake"
    return "blunder"


async def grade_move(engines, fen: str, score: dict, lines: list[dict], uci: str, vid: str) -> dict:
    """``accepted`` when the move loses less than an inaccuracy; ``line`` continues after the tried move."""
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci) if UCI_TOKEN.fullmatch(uci) else None
    if move is None or move not in board.legal_moves:
        raise GameError(422, "illegal_move")
    if not lines:
        raise GameError(503, "engines_not_ready")
    mover = "white" if board.turn == chess.WHITE else "black"
    best = lines[0]
    line = next((ln for ln in lines if ln["uci"] == move.uci()), None)
    if line is None:
        if not await engines.ensure_ready(timeout=30):
            raise GameError(503, "engines_not_ready")
        found = await engines.deep_eval(board, depth=16, max_time_s=1.2, multipv=1, root_moves=[move])
        if not found or not found[0].pv:
            raise GameError(503, "engines_not_ready")
        line = line_dict(board, found[0])
    loss = max(0.0, ep(score, mover) - ep(line, mover))
    return {
        "accepted": loss < INACCURACY,
        "cls": verdict(loss, line["uci"] == best["uci"]),
        "loss": round(loss, 4),
        "san": board.san(move),
        "best": {"uci": best["uci"], "san": best["san"]},
        "line": variant(vid, "Po tvém tahu", fen, line["pv"], line["pvSan"]),
        "bestLine": variant(f"{vid}-best", "Nejlepší pokračování", fen, best["pv"], best["pvSan"]),
    }
