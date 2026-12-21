"""Small, verifiable tactical facts computed by code (never by the language model)."""

from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def material(board: chess.Board, color: chess.Color) -> int:
    """Material of ``color`` in pawn units."""
    return sum(VALUES[p.piece_type] for p in board.piece_map().values() if p.color == color)


def balance(board: chess.Board, color: chess.Color) -> int:
    return material(board, color) - material(board, not color)


def offers_piece(board: chess.Board, move: chess.Move, lines: list[dict]) -> bool:
    """The first engine reply accepts the moved piece, not an unrelated loss later in the PV."""
    unit = board.piece_type_at(move.from_square)
    if unit not in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) or not lines:
        return False
    take = chess.Move.from_uci(lines[0]["uci"])
    if take.to_square != move.to_square:
        return False
    taken = board.copy(stack=False)
    taken.push(move)
    if not taken.is_legal(take) or not taken.is_capture(take):
        return False
    taken.push(take)
    before = balance(board, board.turn)
    if before - balance(taken, board.turn) < 2:
        return False
    for reply in taken.generate_legal_captures(to_mask=1 << take.to_square):
        taken.push(reply)
        loss = before - balance(taken, board.turn)
        taken.pop()
        if loss < 2:
            return False
    return True


def settled_change(board: chess.Board, pv: list[str], color: chess.Color, plies: int = 4, extend: int = 4) -> int:
    """Material change for ``color`` after about ``plies`` moves of a line, once the exchanges settle.

    A running exchange is followed to its end (up to ``extend`` more plies), so ``…Sxf3 Dxf3`` counts as an
    even trade, not as a lost knight. A line cut off right after a capture is read before that capture.
    """
    start = balance(board, color)
    b = board.copy(stack=False)
    seq: list[int] = []
    captures: list[bool] = []
    for uci in pv[:plies + extend]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        captures.append(b.is_capture(move))
        b.push(move)
        seq.append(balance(b, color))
    if not seq:
        return 0
    idx = min(plies, len(seq)) - 1
    while idx + 1 < len(seq) and captures[idx + 1]:
        idx += 1
    if captures[idx] and idx + 1 == len(seq) and idx > 0:
        idx -= 1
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
    """Targets of a fork created by a move in a candidate line."""
    if not board.piece_at(move.from_square):
        return []
    after = board.copy(stack=False)
    after.push(move)
    return fork_targets(after, move.to_square)


def is_fork_target(board: chess.Board, attacker: chess.Square, square: chess.Square) -> bool:
    """Of the attacked squares, count only the king and pieces that could be taken profitably."""
    piece, target = board.piece_at(attacker), board.piece_at(square)
    if not piece or not target or target.color == piece.color or target.piece_type == chess.PAWN:
        return False
    own = VALUES[piece.piece_type] if piece.piece_type != chess.KING else 100
    return (target.piece_type == chess.KING or VALUES[target.piece_type] > own
            or not board.is_attacked_by(target.color, square))


def fork_targets(after: chess.Board, attacker: chess.Square) -> list[chess.Square]:
    """Targets of the last move, before the defender replies."""
    if after.color_at(attacker) == after.turn:
        return []
    targets = [sq for sq in after.attacks(attacker) if is_fork_target(after, attacker, sq)]
    if len(targets) < 2:
        return []
    # A recapture on the same square can remove both threats before either becomes real.
    for reply in after.generate_legal_captures():
        captured = reply.to_square
        if after.is_en_passant(reply):
            captured += -8 if after.turn else 8
        if captured == attacker:
            return []
    return targets
