"""Verified claims: chess facts computed by code from the verified lines and worded in Czech and English.

The model states captures, material, attacked and defended pieces, what a moved piece attacks, check and mate,
forced moves and pawn structure only by citing one of these claims as ``[T3]``; :func:`validate.check` puts the exact
wording in its place and drops the same kinds of statements written in the model's own words (LLM-3).
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis import motifs
from .notation import english_text, to_czech

NBSP = "\u00a0"
ROOT = ("v této pozici", "in this position")
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
ORDER = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)
# Czech: nominative, accusative singular, accusative plural for 2–4 and for 5+, gender.
CS = {
    chess.PAWN: ("pěšec", "pěšce", "pěšce", "pěšců", "m"),
    chess.KNIGHT: ("jezdec", "jezdce", "jezdce", "jezdců", "m"),
    chess.BISHOP: ("střelec", "střelce", "střelce", "střelců", "m"),
    chess.ROOK: ("věž", "věž", "věže", "věží", "f"),
    chess.QUEEN: ("dáma", "dámu", "dámy", "dam", "f"),
    chess.KING: ("král", "krále", "krále", "králů", "m"),
}
EN = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen",
      chess.KING: "king"}


@dataclass(frozen=True)
class Claim:
    id: str
    cs: str
    en: str


def label(board: chess.Board, move: chess.Move) -> str:
    """``11…\u00a0Jxh5``: the move with its number and real check sign, in Czech notation."""
    san = to_czech(board.san(move))
    n = board.fullmove_number
    return f"{n}.{NBSP}{san}" if board.turn == chess.WHITE else f"{n}…{NBSP}{san}"


def where_after(lbl: str) -> tuple[str, str]:
    return f"po {lbl}", f"after {english_text(lbl)}"


def _visited(board: chess.Board, square: int) -> set[int]:
    """Trace this piece backwards, not other pieces of its kind. A promotion starts a new identity."""
    past = board.copy()
    visited = set()
    while past.move_stack:
        move = past.pop()
        if move.to_square == square:
            if move.promotion:
                break
            square = move.from_square
        elif past.is_castling(move):
            rank = chess.square_rank(move.from_square)
            short = past.is_kingside_castling(move)
            if square != chess.square(5 if short else 3, rank):
                continue
            square = chess.square(7 if short else 0, rank)
        else:
            continue
        visited.add(square)
    return visited


def _centre_distance(square: int) -> int:
    return min(chess.square_distance(square, centre) for centre in chess.scan_forward(chess.BB_CENTER))


def motion_claims(board: chess.Board, move: chess.Move, you: chess.Color | None) -> list[tuple[str, str]]:
    """Describe one legal move. Never infer a return or a first development from a bare midgame FEN."""
    lbl = label(board, move)
    en = english_text(lbl)
    color = board.turn
    kind = board.piece_type_at(move.from_square)
    nom, _, _, _, gender = CS[kind]
    subject = f"{_owner_cs(color, you, 'nom', gender)} {nom}"
    actor = f"{_owner_en(color, you)} {EN[kind]}"
    start, end = chess.square_name(move.from_square), chess.square_name(move.to_square)
    home = "1" if color else "8"
    delta = (int(end[1]) - int(start[1])) * (1 if color else -1)
    cs, eng = ("dopředu", "forward") if delta > 0 else ("dozadu", "backward") if delta < 0 else ("do strany", "sideways")
    if board.is_castling(move):
        short = board.is_kingside_castling(move)
        cs, eng = ("malé", "kingside") if short else ("velké", "queenside")
        rook_from, rook_to = ("h", "f") if short else ("a", "d")
        return [(f"při {cs} rošádě {lbl} jde král z {start} na {end} a věž z {rook_from}{home} na {rook_to}{home}",
                 f"when castling {eng} with {en}, the king goes from {start} to {end} and the rook "
                 f"from {rook_from}{home} to {rook_to}{home}")]
    claims = [(f"tahem {lbl} jde {subject} z {start} na {end} {cs}",
               f"with {en}, {actor} moves {eng} from {start} to {end}")]
    if move.promotion:
        claims.append((f"při {lbl} se pěšec na {end} mění na {CS[move.promotion][1]}",
                       f"with {en}, the pawn promotes to a {EN[move.promotion]} on {end}"))
        return claims
    claims.append((f"po {lbl} stojí {subject} na {end}, na {end[1]}. řadě a sloupci {end[0]}",
                   f"after {en}, {actor} is on {end}, on rank {end[1]} and the {end[0]}-file"))
    visited = _visited(board, move.from_square)
    if move.to_square in visited:
        claims.append((f"tahem {lbl} se {subject} vrací na {end}", f"with {en}, {actor} returns to {end}"))
    if start[1] == end[1] == home:
        claims.append((f"při {lbl} zůstává {subject} na základní řadě",
                       f"with {en}, {actor} stays on the back rank"))
    elif start[1] == home:
        if kind in (chess.KNIGHT, chess.BISHOP) and not visited and board.root().fen() == chess.STARTING_FEN:
            claims.append((f"tahem {lbl} se {subject} poprvé zapojuje do hry",
                           f"{en} develops {actor} for the first time"))
        else:
            claims.append((f"tahem {lbl} opouští {subject} základní řadu",
                           f"with {en}, {actor} leaves the back rank"))
    elif end[1] == home and any(chess.square_name(s)[1] == home for s in visited):
        claims.append((f"tahem {lbl} se {subject} vrací na základní řadu",
                       f"with {en}, {actor} returns to the back rank"))
    if end in ("e4", "e5", "d4", "d5"):
        claims.append((f"tahem {lbl} obsazuje {subject} centrální pole {end}",
                       f"with {en}, {actor} occupies the central square {end}"))
    elif end[0] in "ah" or end[1] in "18":
        claims.append((f"po {lbl} stojí {subject} na okraji šachovnice na {end}",
                       f"after {en}, {actor} is on the edge of the board on {end}"))
    elif _centre_distance(move.to_square) < _centre_distance(move.from_square):
        claims.append((f"tahem {lbl} se {subject} přibližuje ke středu",
                       f"with {en}, {actor} moves closer to the centre"))
    return claims


def outlook(board: chess.Board, move: chess.Move, after: int, before: int | None = None) -> tuple[str, str]:
    """The mover's expected score, bound to the move and its side, never a free percentage."""
    lbl = label(board, move)
    side, side_en = ("bílého", "White") if board.turn else ("černého", "Black")
    if before is None:
        return (f"po {lbl} má podle enginu {'bílý' if board.turn else 'černý'} vyhlídky {after}{NBSP}%",
                f"after {english_text(lbl)}, the engine puts {side_en}'s outlook at {after}%")
    if before == after:
        return (f"po {lbl} zůstávají vyhlídky {side} na {after}{NBSP}%",
                f"after {english_text(lbl)}, {side_en}'s outlook stays at {after}%")
    return (f"po {lbl} se vyhlídky {side} mění z {before}{NBSP}% na {after}{NBSP}%",
            f"after {english_text(lbl)}, {side_en}'s outlook changes from {before}% to {after}%")


def where_line_end(first: str, last: str) -> tuple[str, str]:
    """The end of a line, named with its first move so it is not taken for the game or another line."""
    return (f"na konci varianty {first} … {last}",
            f"at the end of the line {english_text(first)} … {english_text(last)}")


def in_line(lbl: str, first: str | None) -> tuple[str, str]:
    """A move deeper in a line names the line it belongs to: "3… exd4 (ve variantě po 1. e4)"."""
    if not first:
        return lbl, english_text(lbl)
    return f"{lbl} (ve variantě po {first})", f"{english_text(lbl)} (in the line after {english_text(first)})"


def _owner_cs(color: chess.Color, you: chess.Color | None, case: str, gender: str) -> str:
    if you is None:
        forms = ({"nom": ("bílý", "bílá"), "acc": ("bílého", "bílou")} if color == chess.WHITE else
                 {"nom": ("černý", "černá"), "acc": ("černého", "černou")})
    elif color == you:
        forms = {"nom": ("tvůj", "tvoje"), "acc": ("tvého", "tvou")}
    else:
        forms = {"nom": ("soupeřův", "soupeřova"), "acc": ("soupeřova", "soupeřovu")}
    return forms[case][0 if gender == "m" else 1]


def _owner_en(color: chess.Color, you: chess.Color | None) -> str:
    if you is None:
        return "White's" if color == chess.WHITE else "Black's"
    return "your" if color == you else "the opponent's"


def _side_cs(color: chess.Color, you: chess.Color | None) -> tuple[str, str]:
    """(verb first, subject first): ("máš", "máš"), ("má soupeř", "soupeř má"), ("má bílý", "bílý má")."""
    if you is None:
        name = "bílý" if color == chess.WHITE else "černý"
        return f"má {name}", f"{name} má"
    return ("máš", "máš") if color == you else ("má soupeř", "soupeř má")


def _side_en(color: chess.Color, you: chess.Color | None) -> tuple[str, str]:
    """(subject, verb "have" agreeing with it)."""
    if you is None:
        return ("White" if color == chess.WHITE else "Black"), "has"
    return ("you", "have") if color == you else ("the opponent", "has")


def _join(items: list[str], conj: str) -> str:
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {conj} " + items[-1]


def _count_cs(piece: int, n: int) -> str:
    _nom, acc, few, many, _g = CS[piece]
    return acc if n == 1 else f"{n} {few if n < 5 else many}"


def _count_en(piece: int, n: int) -> str:
    return f"an extra {EN[piece]}" if n == 1 else f"{n} extra {EN[piece]}s"


def material(board: chess.Board, you: chess.Color | None, where: tuple[str, str]) -> tuple[str, str]:
    me = chess.WHITE if you is None else you
    plus, minus = [], []
    for piece in ORDER:
        d = len(board.pieces(piece, me)) - len(board.pieces(piece, not me))
        if d > 0:
            plus.append((piece, d))
        elif d < 0:
            minus.append((piece, -d))
    if not plus and not minus:
        return f"{where[0]} je materiál vyrovnaný", f"{where[1]} material is level"
    me_cs, opp_cs = _side_cs(me, you), _side_cs(not me, you)
    me_en, opp_en = _side_en(me, you), _side_en(not me, you)
    a_cs = _join([_count_cs(p, n) for p, n in plus], "a")
    b_cs = _join([_count_cs(p, n) for p, n in minus], "a")
    a_en = _join([_count_en(p, n) for p, n in plus], "and")
    b_en = _join([_count_en(p, n) for p, n in minus], "and")
    if plus and minus:
        return (f"{where[0]} {me_cs[0]} navíc {a_cs} a {opp_cs[1]} navíc {b_cs}",
                f"{where[1]} {me_en[0]} {me_en[1]} {a_en} and {opp_en[0]} {opp_en[1]} {b_en}")
    if plus:
        return f"{where[0]} {me_cs[0]} navíc {a_cs}", f"{where[1]} {me_en[0]} {me_en[1]} {a_en}"
    return f"{where[0]} {opp_cs[0]} navíc {b_cs}", f"{where[1]} {opp_en[0]} {opp_en[1]} {b_en}"


def structure(board: chess.Board, color: chess.Color) -> dict[str, list[str]]:
    """Doubled files, isolated and passed pawns of ``color``."""
    own = board.pieces(chess.PAWN, color)
    theirs = board.pieces(chess.PAWN, not color)
    files = [chess.square_file(sq) for sq in own]
    doubled = sorted({chess.FILE_NAMES[f] for f in files if files.count(f) > 1})
    isolated, passed = [], []
    for sq in sorted(own):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        if not any(abs(g - f) == 1 for g in files):
            isolated.append(chess.square_name(sq))
        ahead = [t for t in theirs if abs(chess.square_file(t) - f) <= 1
                 and (chess.square_rank(t) > r if color == chess.WHITE else chess.square_rank(t) < r)]
        if not ahead:
            passed.append(chess.square_name(sq))
    return {"doubled": doubled, "isolated": isolated, "passed": passed}


def structure_claims(board: chess.Board, you: chess.Color | None, where: tuple[str, str],
                     since: chess.Board | None = None) -> list[tuple[str, str]]:
    """Pawn-structure features; with ``since`` only those that were not there before."""
    out = []
    first = chess.WHITE if you is None else you
    for color in (first, not first):
        now = structure(board, color)
        old = structure(since, color) if since is not None else {"doubled": [], "isolated": [], "passed": []}
        side_cs, side_en = _side_cs(color, you)[0], _side_en(color, you)
        for kind in ("doubled", "isolated", "passed"):
            items = [x for x in now[kind] if x not in old[kind]]
            if not items:
                continue
            if kind == "doubled":
                cs = f"zdvojené pěšce na sloupci {items[0]}" if len(items) == 1 else \
                    f"zdvojené pěšce na sloupcích {_join(items, 'a')}"
                en = f"doubled pawns on the {items[0]}-file" if len(items) == 1 else \
                    "doubled pawns on the " + _join([f"{x}-file" for x in items], "and")
            else:
                word_cs = {"isolated": ("izolovaného pěšce", "izolované pěšce"),
                           "passed": ("volného pěšce", "volné pěšce")}[kind]
                word_en = {"isolated": ("an isolated pawn", "isolated pawns"),
                           "passed": ("a passed pawn", "passed pawns")}[kind]
                many = len(items) > 1
                cs = f"{word_cs[many]} na {_join(items, 'a')}"
                en = f"{word_en[many]} on {_join(items, 'and')}"
            out.append((f"{where[0]} {side_cs} {cs}", f"{where[1]} {side_en[0]} {side_en[1]} {en}"))
    return out


def attacked_claims(board: chess.Board, you: chess.Color | None, where: tuple[str, str]) -> list[tuple[str, str]]:
    """Every attacked piece (not the king): undefended, attacked by a cheaper piece, or attacked but defended."""
    out = []
    for square, piece in sorted(board.piece_map().items()):
        if piece.piece_type == chess.KING:
            continue
        attackers = board.attackers(not piece.color, square)
        if not attackers:
            continue
        defended = bool(board.attackers(piece.color, square))
        cheapest = min(VALUES[board.piece_type_at(a)] or 100 for a in attackers)
        nom, _acc, _few, _many, gender = CS[piece.piece_type]
        f = gender == "f"
        hit = "napadená" if f else "napadený"
        if not defended:
            state_cs, state_en = f"{hit} a {'nekrytá' if f else 'nekrytý'}", "attacked and undefended"
        elif cheapest < VALUES[piece.piece_type]:
            state_cs, state_en = f"{hit} levnější figurou", "attacked by a cheaper piece"
        else:
            state_cs, state_en = f"{hit}, ale {'krytá' if f else 'krytý'}", "attacked but defended"
        name = chess.square_name(square)
        out.append((f"{where[0]} je {_owner_cs(piece.color, you, 'nom', gender)} {nom} na {name} {state_cs}",
                    f"{where[1]} {_owner_en(piece.color, you)} {EN[piece.piece_type]} on {name} is {state_en}"))
    return out


def reach_claim(board: chess.Board, move: chess.Move, you: chess.Color | None,
                first: str | None = None) -> tuple[str, str]:
    """What the moved piece attacks right after ``move``: enemy pieces, or the squares when there are none."""
    lbl, lbl_en = in_line(label(board, move), first)
    after = board.copy(stack=False)
    after.push(move)
    return piece_reach(after, move.to_square, you, (f"po {lbl}", f"after {lbl_en}"),
                       fork=len(motifs.forks(board, move)) >= 2)


def piece_reach(after: chess.Board, square: int, you: chess.Color | None, where: tuple[str, str],
                fork: bool = False) -> tuple[str, str]:
    piece = after.piece_at(square)
    nom, _acc, _few, _many, gender = CS[piece.piece_type]
    owner_cs = _owner_cs(piece.color, you, "nom", gender)
    owner_en = _owner_en(piece.color, you)
    name = chess.square_name(square)
    targets = [(sq, after.piece_at(sq)) for sq in sorted(after.attacks(square))
               if after.piece_at(sq) is not None and after.piece_at(sq).color != piece.color]
    head_cs = f"{where[0]} napadá {owner_cs} {nom} na {name}"
    head_en = f"{where[1]} {owner_en} {EN[piece.piece_type]} on {name} attacks"
    if targets:
        cs = _join([f"{_owner_cs(t.color, you, 'acc', CS[t.piece_type][4])} {CS[t.piece_type][1]} na "
                    f"{chess.square_name(sq)}" for sq, t in targets], "a")
        en = _join([f"{_owner_en(t.color, you)} {EN[t.piece_type]} on {chess.square_name(sq)}" for sq, t in targets],
                   "and")
        return f"{head_cs} {cs}" + (" (vidlička)" if fork else ""), f"{head_en} {en}" + (" (a fork)" if fork else "")
    squares = [chess.square_name(sq) for sq in sorted(after.attacks(square))]
    if not squares:
        return (f"{where[0]} nenapadá {owner_cs} {nom} na {name} žádné pole",
                f"{where[1]} {owner_en} {EN[piece.piece_type]} on {name} attacks no square")
    return (f"{head_cs} pole {_join(squares, 'a')}, ale žádnou figuru soupeře",
            f"{head_en} {_join(squares, 'and')}, but no enemy piece")


def pinned_claims(board: chess.Board, you: chess.Color | None, where: tuple[str, str]) -> list[tuple[str, str]]:
    """Pieces pinned to their own king."""
    out = []
    for square, piece in sorted(board.piece_map().items()):
        if piece.piece_type == chess.KING or not board.is_pinned(piece.color, square):
            continue
        nom, _acc, _few, _many, gender = CS[piece.piece_type]
        name = chess.square_name(square)
        out.append((f"{where[0]} je {_owner_cs(piece.color, you, 'nom', gender)} {nom} na {name} "
                    f"{'vázaná' if gender == 'f' else 'vázaný'} ke králi",
                    f"{where[1]} {_owner_en(piece.color, you)} {EN[piece.piece_type]} on {name} is pinned to the king"))
    return out


def check_claim(board: chess.Board, move: chess.Move, first: str | None = None) -> tuple[str, str]:
    lbl, en = in_line(label(board, move), first)
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return f"{lbl} dává mat", f"{en} is checkmate"
    if after.is_check():
        return f"{lbl} dává šach", f"{en} gives check"
    return f"{lbl} nedává šach", f"{en} is not check"


def capture_claim(board: chess.Board, move: chess.Move, you: chess.Color | None,
                  first: str | None = None, *, include_origin: bool = False) -> tuple[str, str] | None:
    if not board.is_capture(move):
        return None
    lbl, lbl_en = in_line(label(board, move), first)
    square = capture_square(board, move)
    taken = board.piece_at(square)
    _nom, acc, _few, _many, gender = CS[taken.piece_type]
    name = chess.square_name(square)
    if include_origin:
        kind = board.piece_type_at(move.from_square)
        origin = chess.square_name(move.from_square)
        return (f"tahem {lbl} bere {_owner_cs(board.turn, None, 'nom', CS[kind][4])} {CS[kind][0]} z {origin} "
                f"{_owner_cs(taken.color, None, 'acc', gender)} {acc} na {name}",
                f"with {lbl_en}, {_owner_en(board.turn, None)} {EN[kind]} from {origin} takes "
                f"{_owner_en(taken.color, None)} {EN[taken.piece_type]} on {name}")
    return (f"{lbl} bere {_owner_cs(taken.color, you, 'acc', gender)} {acc} na {name}",
            f"{lbl_en} takes {_owner_en(taken.color, you)} {EN[taken.piece_type]} on {name}")


def capture_square(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        return move.to_square + (-8 if board.turn == chess.WHITE else 8)
    return move.to_square


def square_attack(board: chess.Board, square: int, target: int, where: tuple[str, str],
                  you: chess.Color | None) -> tuple[str, str]:
    piece = board.piece_at(square)
    name, dest = chess.square_name(square), chess.square_name(target)
    hits = target in board.attacks(square)
    kind = piece.piece_type
    return (f"{where[0]} {'napadá' if hits else 'nenapadá'} {_owner_cs(piece.color, you, 'nom', CS[kind][4])} "
            f"{CS[kind][0]} na {name} pole {dest}",
            f"{where[1]} {_owner_en(piece.color, you)} {EN[kind]} on {name} "
            f"{'attacks' if hits else 'does not attack'} {dest}")


def square_control(board: chess.Board, square: int, where: tuple[str, str], defence: bool) -> tuple[str, str]:
    """Name the actual attackers or defenders, not all the moves a side could legally make."""
    name = chess.square_name(square)
    occupant = board.color_at(square)
    sides = [chess.WHITE, chess.BLACK] if occupant is None else [occupant if defence else not occupant]
    origins = [(color, sq, board.piece_type_at(sq)) for color in sides for sq in board.attackers(color, square)]
    verb, verb_en = ("kryje", "defended") if defence else ("napadá", "attacked")
    if not origins:
        return f"{where[0]} pole {name} ne{verb} žádná figura", f"{where[1]} {name} is not {verb_en}"
    cs = _join([f"{_owner_cs(c, None, 'nom', CS[k][4])} {CS[k][0]} z {chess.square_name(s)}"
                for c, s, k in origins], "a")
    en = _join([f"{_owner_en(c, None)} {EN[k]} from {chess.square_name(s)}" for c, s, k in origins], "and")
    return f"{where[0]} pole {name} {verb} {cs}", f"{where[1]} {name} is {verb_en} by {en}"


def only_legal_claim(board: chess.Board, move: chess.Move, first: str | None = None) -> tuple[str, str] | None:
    if board.legal_moves.count() != 1:
        return None
    lbl, lbl_en = in_line(label(board, move), first)
    return f"{lbl} je jediný možný tah", f"{lbl_en} is the only legal move"


def only_good_claim(board: chess.Board, move: chess.Move) -> tuple[str, str]:
    lbl = label(board, move)
    return (f"{lbl} je jediný dobrý tah; ostatní tahy engine hodnotí výrazně hůř",
            f"{english_text(lbl)} is the only good move; the engine rates every other move clearly worse")


def mate_claim(board: chess.Board, move: chess.Move, mating: chess.Color, you: chess.Color | None) -> tuple[str, str]:
    """The engine scores the line starting with ``move`` as a forced mate for ``mating``."""
    lbl = label(board, move)
    side_cs = ("ty máš" if mating == you else "soupeř má") if you is not None else \
        ("bílý má" if mating == chess.WHITE else "černý má")
    side_en = _side_en(mating, you)
    return (f"po {lbl} {side_cs} podle enginu vynucený mat",
            f"after {english_text(lbl)} {side_en[0]} {side_en[1]} a forced mate according to the engine")


NO_MATE = ("ověřené varianty neukazují vynucený mat", "the verified lines show no forced mate")
