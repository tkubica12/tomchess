"""Chess rules helpers on top of python-chess: endings, timeouts, PGN."""

from __future__ import annotations

import io
from datetime import datetime, timezone

import chess
import chess.pgn

WHITE = "white"
BLACK = "black"

_REASONS = {
    chess.Termination.CHECKMATE: "checkmate",
    chess.Termination.STALEMATE: "stalemate",
    chess.Termination.INSUFFICIENT_MATERIAL: "insufficient_material",
    chess.Termination.SEVENTYFIVE_MOVES: "seventyfive_moves",
    chess.Termination.FIVEFOLD_REPETITION: "fivefold_repetition",
    chess.Termination.THREEFOLD_REPETITION: "threefold_repetition",
    chess.Termination.FIFTY_MOVES: "fifty_moves",
}


def color_name(color: chess.Color) -> str:
    return WHITE if color == chess.WHITE else BLACK


def color_value(name: str) -> chess.Color:
    return chess.WHITE if name == WHITE else chess.BLACK


def other(name: str) -> str:
    return BLACK if name == WHITE else WHITE


def build_board(initial_fen: str | None, moves: list[str]) -> chess.Board:
    board = chess.Board(initial_fen) if initial_fen else chess.Board()
    for uci in moves:
        board.push(chess.Move.from_uci(uci))
    return board


def result(winner: str | None, reason: str, at_ms: int) -> dict:
    score = "1/2-1/2" if winner is None else ("1-0" if winner == WHITE else "0-1")
    return {"winner": winner, "reason": reason, "score": score, "at": at_ms}


def automatic_result(board: chess.Board, at_ms: int) -> dict | None:
    """Result of a position reached by a move, without draw claims."""
    outcome = board.outcome(claim_draw=False)
    if outcome is None:
        return None
    winner = None if outcome.winner is None else color_name(outcome.winner)
    return result(winner, _REASONS[outcome.termination], at_ms)


# Budget for proving a dead position on flag fall; a position that is not proven dead within it counts as winnable.
DEAD_DEPTH, DEAD_NODES = 6, 400


class _Undecided(Exception):
    pass


def _mate_reachable(board: chess.Board, winner: chess.Color, depth: int, budget: list[int]) -> bool:
    if board.is_checkmate():
        return board.turn != winner
    if board.is_stalemate() or board.has_insufficient_material(winner):
        return False
    budget[0] -= 1
    if depth == 0 or budget[0] < 0:
        raise _Undecided
    for move in list(board.legal_moves):
        board.push(move)
        try:
            if _mate_reachable(board, winner, depth - 1, budget):
                return True
        finally:
            board.pop()
    return False


def can_ever_mate(board: chess.Board, winner: chess.Color) -> bool:
    """False only when no legal sequence lets ``winner`` mate, e.g. the only legal reply captures their last piece."""
    if board.has_insufficient_material(winner):
        return False
    try:
        return _mate_reachable(board.copy(stack=False), winner, DEAD_DEPTH, [DEAD_NODES])
    except _Undecided:
        return True


def timeout_result(board: chess.Board, flagged: str, at_ms: int) -> dict:
    """Flag fall: the opponent wins unless they cannot mate by any legal sequence."""
    opponent = other(flagged)
    if not can_ever_mate(board, color_value(opponent)):
        return result(None, "timeout_insufficient", at_ms)
    return result(opponent, "timeout", at_ms)


def claimable_draw(board: chess.Board) -> str | None:
    if board.can_claim_fifty_moves():
        return "fifty_moves"
    if board.can_claim_threefold_repetition():
        return "threefold_repetition"
    return None


def parse_move(board: chess.Board, uci: str) -> chess.Move | None:
    try:
        move = chess.Move.from_uci(uci)
    except (ValueError, chess.InvalidMoveError):
        return None
    if move not in board.legal_moves:
        return None
    return move


def game_pgn(game: dict, white_name: str, black_name: str) -> str:
    """PGN with the remaining clock after each move (``[%clk]``) for time-trouble analysis."""
    board = chess.Board(game["initialFen"]) if game.get("initialFen") else chess.Board()
    pgn = chess.pgn.Game()
    pgn.setup(board)
    created = datetime.fromtimestamp(game["createdAt"] / 1000, tz=timezone.utc)
    pgn.headers["Event"] = "TomChess"
    pgn.headers["Site"] = "TomChess"
    pgn.headers["Date"] = created.strftime("%Y.%m.%d")
    pgn.headers["White"] = white_name
    pgn.headers["Black"] = black_name
    tc = game.get("timeControl")
    pgn.headers["TimeControl"] = f"{tc['initialMs'] // 1000}+{tc['incrementMs'] // 1000}" if tc else "-"
    res = game.get("result")
    pgn.headers["Result"] = res["score"] if res else "*"
    if res:
        pgn.headers["Termination"] = res["reason"]
    node = pgn
    for move in game["moves"]:
        node = node.add_variation(chess.Move.from_uci(move["uci"]))
        if move.get("clockMs") is not None:
            node.set_clock(max(0, move["clockMs"]) // 1000)
    out = io.StringIO()
    pgn.accept(chess.pgn.FileExporter(out, headers=True, comments=True, variations=False))
    return out.getvalue().strip() + "\n"
