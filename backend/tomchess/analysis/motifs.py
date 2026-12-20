"""Small, verifiable tactical facts computed by code (never by the language model)."""

from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def material(board: chess.Board, color: chess.Color) -> int:
    """Material of ``color`` in pawn units."""
    return sum(VALUES[p.piece_type] for p in board.piece_map().values() if p.color == color)


def balance(board: chess.Board, color: chess.Color) -> int:
    return material(board, color) - material(board, not color)


def balance_along(board: chess.Board, pv: list[str], color: chess.Color, plies: int) -> list[int]:
    """Material balance for ``color`` after each of the first ``plies`` moves of a line (legal prefix only)."""
    b = board.copy(stack=False)
    out = []
    for uci in pv[:plies]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        b.push(move)
        out.append(balance(b, color))
    return out


def settled_change(board: chess.Board, pv: list[str], color: chess.Color, plies: int = 4) -> int:
    """Material change for ``color`` once the exchanges of a line settle (end of an even prefix)."""
    start = balance(board, color)
    seq = balance_along(board, pv, color, plies)
    if not seq:
        return 0
    # Read at an even ply so a capture and its recapture are counted together.
    idx = len(seq) - 1 if len(seq) % 2 == 0 else max(0, len(seq) - 2)
    return seq[idx] - start


def hanging(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    """Pieces of ``color`` (not pawns or king) attacked and either undefended or attacked by a cheaper piece."""
    out = []
    for square, piece in board.piece_map().items():
        if piece.color != color or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        attackers = board.attackers(not color, square)
        if not attackers:
            continue
        cheapest = min(VALUES[board.piece_type_at(a)] for a in attackers)
        if not board.attackers(color, square) or cheapest < VALUES[piece.piece_type]:
            out.append(square)
    return out


def forks(board: chess.Board, move: chess.Move) -> list[chess.Square]:
    """Valuable enemy pieces the moved piece attacks after ``move`` when it attacks two or more."""
    b = board.copy(stack=False)
    mover = b.turn
    piece = b.piece_at(move.from_square)
    if piece is None:
        return []
    b.push(move)
    own = VALUES[piece.piece_type] if piece.piece_type != chess.KING else 100
    targets = []
    for sq in b.attacks(move.to_square):
        target = b.piece_at(sq)
        if target is None or target.color == mover:
            continue
        if target.piece_type == chess.KING or (
            VALUES[target.piece_type] >= 3 and (VALUES[target.piece_type] > own or not b.attackers(not mover, sq))
        ):
            targets.append(sq)
    return targets if len(targets) >= 2 else []
