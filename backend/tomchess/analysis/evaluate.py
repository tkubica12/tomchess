"""Engine evaluation of a finished game, position by position.

This is the factual base for the review: every number shown to the player and every
line the coach may cite comes from here, never from the language model.
"""

from __future__ import annotations

import chess

from ..games.rules import build_board

ANALYSIS_VERSION = 1


def analysis_item_id(game_id: str) -> str:
    return f"analysis:{game_id}"


def _terminal(board: chess.Board) -> dict:
    if board.is_checkmate():
        white_won = board.turn == chess.BLACK
        return {"cp": None, "mate": 0, "wdl": [1000, 0, 0] if white_won else [0, 0, 1000]}
    return {"cp": 0, "mate": None, "wdl": [0, 1000, 0]}


def _san_line(board: chess.Board, pv: list[str], limit: int = 10) -> list[str]:
    out = []
    b = board.copy(stack=False)
    for uci in pv[:limit]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        out.append(b.san(move))
        b.push(move)
    return out


async def evaluate_positions(engines, doc: dict, depth: int, max_time_s: float, multipv: int = 3) -> list[dict]:
    """Evaluate the start position and the position after every move (scores from White's view)."""
    board = build_board(doc.get("initialFen"), doc.get("setupMoves", []))
    moves = [m["uci"] for m in doc["moves"]]
    positions: list[dict] = []
    for ply in range(len(moves) + 1):
        entry: dict = {"ply": ply, "fen": board.fen(), "turn": "white" if board.turn == chess.WHITE else "black"}
        if board.is_game_over(claim_draw=False):
            entry["eval"] = _terminal(board)
            entry["lines"] = []
        else:
            count = min(multipv, board.legal_moves.count())
            lines = await engines.deep_eval(board, depth=depth, max_time_s=max_time_s, multipv=count)
            if not lines:
                raise RuntimeError(f"engine returned no line at ply {ply}")
            best = lines[0]
            entry["eval"] = {"cp": best.cp, "mate": best.mate, "wdl": list(best.wdl)}
            entry["lines"] = [
                {
                    "uci": line.pv[0],
                    "san": board.san(chess.Move.from_uci(line.pv[0])),
                    "pv": line.pv[:10],
                    "pvSan": _san_line(board, line.pv),
                    "cp": line.cp,
                    "mate": line.mate,
                    "wdl": list(line.wdl),
                    "depth": line.depth,
                }
                for line in lines
                if line.pv
            ]
        if ply < len(moves):
            move = chess.Move.from_uci(moves[ply])
            entry["played"] = {"uci": move.uci(), "san": board.san(move), "by": doc["moves"][ply]["by"]}
            board.push(move)
        positions.append(entry)
    return positions
