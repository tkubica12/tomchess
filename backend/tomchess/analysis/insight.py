"""Positional facts and named techniques, computed by code from legal boards and engine lines.

Nothing here words a sentence. The teaching layer states only facts returned from these functions, so
a claim such as "the exchange left you with doubled pawns" or "the bishop pins the knight" is always
checked on the board first. Engine lines decide which of these facts matter.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import chess

from .motifs import VALUES, fork_targets, hanging

MINORS = (chess.KNIGHT, chess.BISHOP)
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)
PIECES = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
HOME = {
    chess.WHITE: {chess.B1: chess.KNIGHT, chess.G1: chess.KNIGHT, chess.C1: chess.BISHOP, chess.F1: chess.BISHOP},
    chess.BLACK: {chess.B8: chess.KNIGHT, chess.G8: chess.KNIGHT, chess.C8: chess.BISHOP, chess.F8: chess.BISHOP},
}
CENTRE = (chess.D4, chess.E4, chess.D5, chess.E5)
TACTICS = ("fork", "pawn_fork", "skewer", "pin", "discovered", "discovered_check", "double_check", "remove_defender")


def capture_square(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        return move.to_square + (-8 if board.turn == chess.WHITE else 8)
    return move.to_square


def value(piece: int | None) -> int:
    return VALUES.get(piece, 0) if piece is not None else 0


# ------------------------------------------------------------------ static features


def undeveloped(board: chess.Board, color: chess.Color) -> list[int]:
    """Knights and bishops still standing on their starting squares."""
    return sorted(sq for sq, kind in HOME[color].items() if board.piece_at(sq) == chess.Piece(kind, color))


def developed(board: chess.Board, color: chess.Color) -> int:
    """Knights and bishops away from their starting squares."""
    minors = len(board.pieces(chess.KNIGHT, color)) + len(board.pieces(chess.BISHOP, color))
    return minors - len(undeveloped(board, color))


def castled(board: chess.Board, color: chess.Color) -> bool:
    """A guess from one position: the king stands on a castled square and the rights are gone.

    It cannot tell castling from a king that walked there; use ``castling_history`` when the moves are known.
    """
    king = board.king(color)
    rank = 0 if color == chess.WHITE else 7
    return (king is not None and chess.square_rank(king) == rank and chess.square_file(king) in (1, 2, 6, 7)
            and not board.has_castling_rights(color))


def castling_history(start: chess.Board, moves: list[chess.Move]) -> dict[chess.Color, int]:
    """Index in ``moves`` of the castling move of each side that really castled (from the move history)."""
    board = start.copy(stack=False)
    out: dict[chess.Color, int] = {}
    for i, move in enumerate(moves):
        if move not in board.legal_moves:
            break
        if board.is_castling(move):
            out.setdefault(board.turn, i)
        board.push(move)
    return out


def bishop_pair(board: chess.Board, color: chess.Color) -> bool:
    return len({(chess.square_file(s) + chess.square_rank(s)) % 2 for s in board.pieces(chess.BISHOP, color)}) == 2


def doubled_files(board: chess.Board, color: chess.Color) -> set[int]:
    files = [chess.square_file(s) for s in board.pieces(chess.PAWN, color)]
    return {f for f in files if files.count(f) > 1}


def isolated_files(board: chess.Board, color: chess.Color) -> set[int]:
    files = {chess.square_file(s) for s in board.pieces(chess.PAWN, color)}
    return {f for f in files if not files & {f - 1, f + 1}}


def file_state(board: chess.Board, file: int, color: chess.Color) -> str | None:
    """``open`` (no pawns) or ``semi`` (no pawn of ``color``) for that side's rooks."""
    mask = chess.SquareSet(chess.BB_FILES[file])
    if board.pieces(chess.PAWN, color) & mask:
        return None
    return "semi" if board.pieces(chess.PAWN, not color) & mask else "open"


def rooks_on_files(board: chess.Board, color: chess.Color) -> dict[int, str]:
    """Rooks of ``color`` on open or half-open files, by square."""
    return {sq: state for sq in board.pieces(chess.ROOK, color)
            if (state := file_state(board, chess.square_file(sq), color))}


def file_target(board: chess.Board, square: int) -> int | None:
    """The first piece the rook on ``square`` meets looking down its file towards the enemy, if it is an enemy's."""
    color = board.color_at(square)
    if color is None:
        return None
    step = 8 if color == chess.WHITE else -8
    sq = square + step
    while 0 <= sq < 64:
        if board.piece_at(sq):
            return sq if board.color_at(sq) != color else None
        sq += step
    return None


def shelter(board: chess.Board, color: chess.Color) -> int:
    """Own pawns on the three files around a castled king, one or two ranks in front of it; -1 when not castled."""
    if not castled(board, color):
        return -1
    king = board.king(color)
    step = 1 if color == chess.WHITE else -1
    count = 0
    for df in (-1, 0, 1):
        f = chess.square_file(king) + df
        if not 0 <= f <= 7:
            continue
        for dr in (1, 2):
            r = chess.square_rank(king) + step * dr
            if 0 <= r <= 7 and board.piece_at(chess.square(f, r)) == chess.Piece(chess.PAWN, color):
                count += 1
                break
    return count


def centre_pawns(board: chess.Board, color: chess.Color) -> int:
    return sum(1 for s in CENTRE if board.piece_at(s) == chess.Piece(chess.PAWN, color))


def _real_attackers(board: chess.Board, color: chess.Color, square: int) -> list[int]:
    """Attackers that could legally take on ``square`` as far as absolute pins are concerned."""
    out = []
    for a in board.attackers(color, square):
        if board.is_pinned(color, a) and square not in board.pin(color, a):
            continue
        out.append(a)
    return out


def safe_square(board: chess.Board, square: int, color: chess.Color, unit: int) -> bool:
    """A piece of ``color`` worth ``unit`` standing on ``square`` cannot be taken with profit."""
    defended = bool(_real_attackers(board, color, square))
    attackers = [board.piece_type_at(a) for a in _real_attackers(board, not color, square)]
    if defended:
        attackers = [p for p in attackers if p != chess.KING]
    if not attackers:
        return True
    if not defended:
        return False
    return min(value(p) for p in attackers) >= value(unit)


def trapped(board: chess.Board, square: int) -> bool:
    """An attacked knight, bishop, rook or queen with no safe square, no profitable capture and no defender
    able to take the attacker."""
    piece = board.piece_at(square)
    if not piece or piece.piece_type not in PIECES:
        return False
    color = piece.color
    if safe_square(board, square, color, piece.piece_type):
        return False
    probe = board.copy(stack=False)
    if probe.turn != color:
        if probe.is_check():
            return False
        probe.push(chess.Move.null())
    if probe.is_check():
        return False
    for move in probe.generate_legal_moves(from_mask=chess.BB_SQUARES[square]):
        gain = value(probe.piece_type_at(capture_square(probe, move))) if probe.is_capture(move) else 0
        probe.push(move)
        ok = gain >= value(piece.piece_type) or safe_square(probe, move.to_square, color, piece.piece_type)
        probe.pop()
        if ok:
            return False
    for attacker in _real_attackers(board, not color, square):
        if set(_real_attackers(board, color, attacker)) - {square}:
            return False
    return True


# ------------------------------------------------------------------ techniques


@dataclass(frozen=True)
class Technique:
    kind: str
    piece: int
    targets: tuple[int, ...] = ()
    via: tuple[int, ...] = ()


def _beyond(board: chess.Board, origin: int, through: int) -> int | None:
    """First occupied square behind ``through`` on the straight line from ``origin``."""
    fo, ro, ft, rt = chess.square_file(origin), chess.square_rank(origin), chess.square_file(through), chess.square_rank(through)
    if not (fo == ft or ro == rt or abs(fo - ft) == abs(ro - rt)):
        return None
    df, dr = (ft > fo) - (ft < fo), (rt > ro) - (rt < ro)
    f, r = ft + df, rt + dr
    while 0 <= f <= 7 and 0 <= r <= 7:
        sq = chess.square(f, r)
        if board.piece_at(sq):
            return sq
        f, r = f + df, r + dr
    return None


def pins(board: chess.Board, square: int) -> list[Technique]:
    """Enemy pieces the slider on ``square`` pins to their king or to a more valuable piece behind them."""
    piece = board.piece_at(square)
    if not piece or piece.piece_type not in SLIDERS:
        return []
    out = []
    for target in board.attacks(square):
        victim = board.piece_at(target)
        if not victim or victim.color == piece.color or victim.piece_type in (chess.KING, chess.PAWN):
            continue
        behind = _beyond(board, square, target)
        if behind is None or board.color_at(behind) != victim.color:
            continue
        rear = board.piece_type_at(behind)
        if (target in board.attackers(victim.color, square) and board.is_legal(chess.Move(target, square))
                and (not board.attackers(piece.color, square) or value(victim.piece_type) <= value(piece.piece_type))):
            continue  # the pinned piece can simply take the pinner
        if rear == chess.KING or (rear != chess.PAWN and value(rear) > value(victim.piece_type)
                                  and (value(rear) > value(piece.piece_type) or not board.attackers(victim.color, behind))):
            out.append(Technique("pin", square, (target, behind)))
    return out


def skewers(board: chess.Board, square: int) -> list[Technique]:
    """The slider attacks the king or a more valuable piece; the piece behind it is lost once it moves away."""
    piece = board.piece_at(square)
    if not piece or piece.piece_type not in SLIDERS:
        return []
    out = []
    for front in board.attacks(square):
        first = board.piece_at(front)
        if not first or first.color == piece.color:
            continue
        if first.piece_type != chess.KING and value(first.piece_type) <= value(piece.piece_type):
            continue
        behind = _beyond(board, square, front)
        if behind is None or board.color_at(behind) != first.color:
            continue
        rear = board.piece_type_at(behind)
        if rear in (chess.KING, chess.PAWN) or (first.piece_type != chess.KING and value(rear) >= value(first.piece_type)):
            continue
        if front in board.attackers(first.color, square) and not board.attackers(piece.color, square):
            continue  # the front piece can simply take the undefended attacker
        if value(rear) > value(piece.piece_type) or not set(board.attackers(first.color, behind)) - {front}:
            out.append(Technique("skewer", square, (front, behind)))
    return out


def _pin_keys(board: chess.Board, color: chess.Color) -> set[tuple[int, int]]:
    keys = set()
    for kind in SLIDERS:
        for sq in board.pieces(kind, color):
            keys |= {p.targets for p in pins(board, sq)}
    return keys


def discovered(board: chess.Board, move: chess.Move) -> list[Technique]:
    """A friendly slider behind the moved piece now reaches the king or a valuable or unguarded piece.

    The uncovered slider must stand safely, so the attacked piece cannot simply take it with profit. A king
    stepping out of check is escaping, not attacking, and does not count.
    """
    if board.is_check() and board.piece_type_at(move.from_square) == chess.KING:
        return []
    after = board.copy(stack=False)
    after.push(move)
    color = board.turn
    out = []
    for kind in SLIDERS:
        for sq in board.pieces(kind, color):
            if sq == move.from_square or after.piece_at(sq) != board.piece_at(sq) or move.from_square not in board.attacks(sq):
                continue
            targets = []
            for t in after.attacks(sq) - board.attacks(sq):
                victim = after.piece_at(t)
                if not victim or victim.color == color or victim.piece_type == chess.PAWN:
                    continue
                if (victim.piece_type == chess.KING or value(victim.piece_type) > value(kind)
                        or not after.attackers(victim.color, t)):
                    targets.append(t)
            if not targets:
                continue
            check = any(after.piece_type_at(t) == chess.KING for t in targets)
            if not check and not safe_square(after, sq, color, kind):
                continue
            out.append(Technique("discovered_check" if check else "discovered", sq, tuple(targets), (move.to_square,)))
    return out


def threats(board: chess.Board, square: int) -> list[int]:
    """Enemy pieces the piece on ``square`` attacks and could win: the king, unguarded or more valuable pieces."""
    piece = board.piece_at(square)
    if not piece:
        return []
    out = []
    for t in board.attacks(square):
        victim = board.piece_at(t)
        if not victim or victim.color == piece.color or victim.piece_type == chess.PAWN:
            continue
        if (victim.piece_type == chess.KING or value(victim.piece_type) > value(piece.piece_type)
                or not board.attackers(victim.color, t)):
            out.append(t)
    return sorted(out, key=lambda s: (board.piece_type_at(s) == chess.KING, value(board.piece_type_at(s))), reverse=True)


def castling_guard(board: chess.Board, move: chess.Move) -> dict[str, list[int]]:
    """Transit squares the move newly attacks on a side whose castling path is already clear.

    This only stops castling for now: the right itself stays, and castling is possible again once the
    square is no longer attacked.
    """
    after = board.copy(stack=False)
    after.push(move)
    them = after.turn
    if not after.has_castling_rights(them):
        return {}
    rank = 0 if them == chess.WHITE else 7
    king = after.king(them)
    out: dict[str, list[int]] = {}
    for side, rook_file, transit_files in (("king", 7, (5, 6)), ("queen", 0, (3, 2))):
        rook = chess.square(rook_file, rank)
        if not after.castling_rights & chess.BB_SQUARES[rook]:
            continue
        if chess.SquareSet(chess.between(king, rook)) & chess.SquareSet(after.occupied):
            continue
        transit = [chess.square(f, rank) for f in transit_files]
        if any(board.is_attacked_by(not them, s) for s in transit):
            continue
        attacked = [s for s in transit if after.is_attacked_by(not them, s)]
        if attacked:
            out[side] = attacked
    return out


def castling_blocked(board: chess.Board, move: chess.Move) -> list[str]:
    """Castling the opponent cannot play after this move.

    ``["all"]`` is lasting: a check that only a king move answers costs the castling rights. ``"king"`` or
    ``"queen"`` is temporary: a transit square is attacked right now (see ``castling_guard``).
    """
    after = board.copy(stack=False)
    after.push(move)
    if not after.has_castling_rights(after.turn):
        return []
    if after.is_check() and forced_king_move(after):
        return ["all"]
    return list(castling_guard(board, move))


def forced_king_move(board: chess.Board) -> bool:
    """Every legal reply moves the king."""
    moves = list(board.legal_moves)
    return bool(moves) and all(board.piece_type_at(m.from_square) == chess.KING for m in moves)


def must_move(board: chess.Board, square: int) -> bool:
    """The piece on ``square`` (side to move) is lost to a cheaper attacker unless it moves.

    A check or a capture elsewhere could change the count, so any such reply cancels the claim.
    """
    piece = board.piece_at(square)
    if not piece or piece.color != board.turn or piece.piece_type not in PIECES:
        return False

    def lost(b: chess.Board) -> bool:
        attackers = _real_attackers(b, not piece.color, square)
        if not attackers:
            return False
        if not _real_attackers(b, piece.color, square):
            return True
        return min(value(b.piece_type_at(a)) or 100 for a in attackers) < value(piece.piece_type)

    if not lost(board):
        return False
    for reply in board.legal_moves:
        if reply.from_square == square:
            continue
        if board.gives_check(reply) or board.is_capture(reply):
            return False
        board.push(reply)
        still = lost(board)
        board.pop()
        if not still:
            return False
    return True


def only_reply(board: chess.Board) -> chess.Move | None:
    moves = list(board.legal_moves)
    return moves[0] if len(moves) == 1 else None


def removes_defender(board: chess.Board, move: chess.Move) -> list[int]:
    """Capturing a defender leaves a piece it guarded attacked and no longer safe.

    When that piece can simply take the capturer back, it only counts if the piece is lost there as well.
    """
    if not board.is_capture(move):
        return []
    color = board.turn
    taken = capture_square(board, move)
    after = board.copy(stack=False)
    after.push(move)
    before = set(hanging(board, not color))
    out = []
    for sq in hanging(after, not color):
        if sq in before or sq == move.to_square or taken not in board.attackers(not color, sq):
            continue
        back = next((m for m in after.legal_moves if m.from_square == sq and m.to_square == move.to_square), None)
        if back is not None:
            after.push(back)
            lost = move.to_square in hanging(after, not color)
            after.pop()
            if not lost:
                continue
        out.append(sq)
    return out


def abandoned(board: chess.Board, move: chess.Move) -> list[int]:
    """Own pieces the moved piece was guarding and that the move leaves hanging.

    Only pieces that were safe before and are hanging afterwards count; whether the opponent really takes one
    is for an engine line to confirm.
    """
    color = board.turn
    piece = board.piece_at(move.from_square)
    if piece is None or board.is_castling(move):
        return []
    after = board.copy(stack=False)
    after.push(move)
    before = set(hanging(board, color))
    guarded = board.attacks(move.from_square)
    still = after.attacks(move.to_square)
    return sorted(sq for sq in hanging(after, color)
                  if sq in guarded and sq not in still and sq not in before and sq != move.to_square
                  and after.piece_at(sq) == board.piece_at(sq))


def diagonal_rays(board: chess.Board, square: int) -> list[tuple[int, ...]]:
    """Diagonal rays of the bishop or queen on ``square``, each up to and including the first occupied square."""
    if board.piece_type_at(square) not in (chess.BISHOP, chess.QUEEN):
        return []
    out = []
    for df, dr in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        f, r = chess.square_file(square) + df, chess.square_rank(square) + dr
        ray: list[int] = []
        while 0 <= f <= 7 and 0 <= r <= 7:
            sq = chess.square(f, r)
            ray.append(sq)
            if board.piece_at(sq):
                break
            f, r = f + df, r + dr
        if ray and board.piece_at(ray[-1]):
            out.append(tuple(ray))
    return out


def king_diagonals(board: chess.Board, move: chess.Move, length: int = 3) -> list[Technique]:
    """Long diagonals this move opens or occupies that run, unblocked, to a piece next to the enemy king.

    ``targets`` holds that first piece and the king, ``via`` the squares of the ray. Checks are left out: a check
    is reported as a check.
    """
    color = board.turn
    after = board.copy(stack=False)
    after.push(move)
    king = after.king(not color)
    if king is None or after.is_check():
        return []
    zone = chess.SquareSet(chess.BB_KING_ATTACKS[king])
    out = []
    for kind in (chess.BISHOP, chess.QUEEN):
        for sq in after.pieces(kind, color):
            old = set(diagonal_rays(board, sq)) if board.piece_at(sq) == after.piece_at(sq) else set()
            for ray in diagonal_rays(after, sq):
                target = ray[-1]
                if len(ray) < length or after.color_at(target) == color or target not in zone or ray in old:
                    continue
                out.append(Technique("diagonal", sq, (target, king), ray))
    return out


# ------------------------------------------------------------------ moves and lines


@dataclass
class MoveFacts:
    techniques: list[Technique]
    benefits: list[str]
    castling: list[str]
    trapped: list[int]
    # Transit squares the move attacks right now, by side ("king"/"queen"); castling is only paused there.
    guard: dict[str, list[int]] = field(default_factory=dict)


def pawn_fork(board: chess.Board, square: int) -> list[int]:
    """A pawn that attacks two pieces (or a piece and the king) and cannot be taken without losing material."""
    pawn = board.piece_at(square)
    if not pawn or pawn.piece_type != chess.PAWN or pawn.color == board.turn:
        return []
    targets = [t for t in board.attacks(square)
               if board.color_at(t) == board.turn and board.piece_type_at(t) != chess.PAWN]
    if len(targets) < 2:
        return []
    for reply in board.generate_legal_captures():
        if capture_square(board, reply) != square:
            continue
        kind = board.piece_type_at(reply.from_square)
        board.push(reply)
        safe = safe_square(board, square, not board.turn, kind)
        board.pop()
        if safe:
            return []
    return sorted(targets)


def move_facts(board: chess.Board, move: chess.Move) -> MoveFacts:
    """Named techniques and concrete benefits of one legal move."""
    after = board.copy(stack=False)
    after.push(move)
    color = board.turn
    sq = move.to_square
    techniques: list[Technique] = []
    fork = fork_targets(after, sq)
    if fork:
        techniques.append(Technique("pawn_fork" if after.piece_type_at(sq) == chess.PAWN else "fork", sq, tuple(fork)))
    elif split := pawn_fork(after, sq):
        techniques.append(Technique("pawn_fork", sq, tuple(split)))
    if len(after.checkers()) == 2:
        techniques.append(Technique("double_check", sq, tuple(after.checkers())))
    techniques += skewers(after, sq)
    known = _pin_keys(board, color)
    techniques += [p for p in pins(after, sq) if p.targets not in known]
    techniques += [d for d in discovered(board, move) if not (d.kind == "discovered_check" and len(after.checkers()) == 2)]
    techniques += [Technique("remove_defender", sq, (s,), (capture_square(board, move),))
                   for s in removes_defender(board, move)]
    blocked = castling_blocked(board, move)
    lasting = [s for s in blocked if s == "all"]
    guard = castling_guard(board, move) if blocked and not lasting else {}
    caught = [s for s, p in after.piece_map().items()
              if p.color != color and trapped(after, s) and not trapped(board, s)]
    benefits = []
    if after.is_check():
        benefits.append("check")
    if techniques:
        benefits.append("tactic")
    elif threats(after, sq) and not after.is_check():
        benefits.append("threat")
    if board.piece_type_at(move.from_square) in MINORS and move.from_square in HOME[color]:
        benefits.append("develops")
    if lasting:
        benefits.append("castling")
    if board.is_castling(move):
        benefits.append("castles")
    if [s for s in hanging(board, color) if s != move.from_square and s not in hanging(after, color)
            and after.piece_at(s) == board.piece_at(s)]:
        benefits.append("defends")
    if caught:
        benefits.append("traps")
    return MoveFacts(techniques, benefits, lasting, caught, guard)


def settle(board: chess.Board, pv: list[str], plies: int = 4, extend: int = 6) -> tuple[chess.Board, list[chess.Move]]:
    """Play about ``plies`` moves of a line and keep going while captures continue.

    A line cut right after a capture is read before that capture, so positional facts are compared
    only after an exchange has really finished.
    """
    b = board.copy(stack=False)
    played: list[chess.Move] = []
    ended = False
    for uci in pv[:plies + extend]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        if len(played) >= plies and not b.is_capture(move):
            ended = True
            break
        b.push(move)
        played.append(move)
    if (not ended and played and _was_capture(b)
            and any(capture_square(b, m) == played[-1].to_square for m in b.generate_legal_captures())):
        b.pop()
        played.pop()
    return b, played


def _was_capture(b: chess.Board) -> bool:
    if not b.move_stack:
        return False
    move = b.pop()
    capture = b.is_capture(move)
    b.push(move)
    return capture


@dataclass(frozen=True)
class Effect:
    kind: str
    side: chess.Color
    squares: tuple[int, ...] = ()
    files: tuple[int, ...] = ()
    # For ``file``: "open" (no pawns at all) or "semi" (only enemy pawns); ``squares`` then holds the rook and,
    # when there is one, the first enemy piece it meets down the file, whose type is ``piece``.
    state: str = ""
    piece: int | None = None


def effects(start: chess.Board, end: chess.Board) -> list[Effect]:
    """Positional differences between two boards that a beginner can see on the board.

    ``side`` is the side that profits. Only differences that the second board actually shows are listed.
    """
    out: list[Effect] = []
    for color in (chess.WHITE, chess.BLACK):
        doubled = doubled_files(end, color) - doubled_files(start, color)
        if doubled:
            out.append(Effect("doubled", not color, files=tuple(sorted(doubled))))
        isolated = isolated_files(end, color) - isolated_files(start, color) - doubled
        if isolated:
            out.append(Effect("isolated", not color, files=tuple(sorted(isolated))))
        if bishop_pair(start, color) and not bishop_pair(end, color) and bishop_pair(end, not color):
            out.append(Effect("bishop_pair", not color))
        cover_before, cover_after = shelter(start, color), shelter(end, color)
        if cover_before >= 2 and 0 <= cover_after < cover_before:
            out.append(Effect("shelter", not color, squares=(end.king(color),)))
        if (start.has_castling_rights(color) and not end.has_castling_rights(color) and not castled(end, color)
                and end.king(color) != start.king(color)):
            out.append(Effect("castling_lost", not color, squares=(end.king(color),)))
        for sq, state in rooks_on_files(end, color).items():
            if file_state(start, chess.square_file(sq), color) is None:
                target = file_target(end, sq)
                out.append(Effect("file", color, squares=(sq,) if target is None else (sq, target),
                                  files=(chess.square_file(sq),), state=state,
                                  piece=None if target is None else end.piece_type_at(target)))
        if centre_pawns(end, color) > centre_pawns(start, color) and centre_pawns(end, not color) <= centre_pawns(start, not color):
            out.append(Effect("centre", color, squares=tuple(s for s in CENTRE if end.piece_at(s) == chess.Piece(chess.PAWN, color))))
    if undeveloped(end, chess.WHITE) or undeveloped(end, chess.BLACK):
        lead_before = developed(start, chess.WHITE) - developed(start, chess.BLACK)
        lead_after = developed(end, chess.WHITE) - developed(end, chess.BLACK)
        if lead_after != lead_before:
            out.append(Effect("development", chess.WHITE if lead_after > lead_before else chess.BLACK))
    # A check has to be answered first. An attacked piece is not enough: the side to move may have a check or
    # a stronger answer of its own, which these two boards cannot show.
    if end.is_check():
        out.append(Effect("tempo", not end.turn))
    return out
