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
    piece = after.piece_at(move.to_square)
    nom, _acc, _few, _many, gender = CS[piece.piece_type]
    owner_cs = _owner_cs(piece.color, you, "nom", gender)
    owner_en = _owner_en(piece.color, you)
    name = chess.square_name(move.to_square)
    targets = [(sq, after.piece_at(sq)) for sq in sorted(after.attacks(move.to_square))
               if after.piece_at(sq) is not None and after.piece_at(sq).color != piece.color]
    head_cs = f"po {lbl} napadá {owner_cs} {nom} na {name}"
    head_en = f"after {lbl_en} {owner_en} {EN[piece.piece_type]} on {name} attacks"
    if targets:
        cs = _join([f"{_owner_cs(t.color, you, 'acc', CS[t.piece_type][4])} {CS[t.piece_type][1]} na "
                    f"{chess.square_name(sq)}" for sq, t in targets], "a")
        en = _join([f"{_owner_en(t.color, you)} {EN[t.piece_type]} on {chess.square_name(sq)}" for sq, t in targets],
                   "and")
        fork = len(motifs.forks(board, move)) >= 2
        return f"{head_cs} {cs}" + (" (vidlička)" if fork else ""), f"{head_en} {en}" + (" (a fork)" if fork else "")
    squares = [chess.square_name(sq) for sq in sorted(after.attacks(move.to_square))]
    if not squares:
        return (f"po {lbl} nenapadá {owner_cs} {nom} na {name} žádné pole",
                f"after {lbl_en} {owner_en} {EN[piece.piece_type]} on {name} attacks no square")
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
                  first: str | None = None) -> tuple[str, str] | None:
    if not board.is_capture(move):
        return None
    lbl, lbl_en = in_line(label(board, move), first)
    if board.is_en_passant(move):
        square = move.to_square + (-8 if board.turn == chess.WHITE else 8)
    else:
        square = move.to_square
    taken = board.piece_at(square)
    nom, acc, _few, _many, gender = CS[taken.piece_type]
    name = chess.square_name(square)
    return (f"{lbl} bere {_owner_cs(taken.color, you, 'acc', gender)} {acc} na {name}",
            f"{lbl_en} takes {_owner_en(taken.color, you)} {EN[taken.piece_type]} on {name}")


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
