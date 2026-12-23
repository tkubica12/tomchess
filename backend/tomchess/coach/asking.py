"""Open questions about a position in plain words ("co když udělám rošádu", "co mi hrozí", "je to oběť?").

The deterministic reader (:mod:`notation`, :mod:`questions`) answers precise questions that name moves. Every other
question takes three steps, orchestrated by :meth:`service.Coach.ask`:

1. read: the language model turns the question into a kind and the lines to check, as SAN copied from the legal moves
   it is given, from the position on the board or from the one before the last move; code replays every move and
   drops what is not legal;
2. compute: Stockfish evaluates those lines, the best move and the opponent's threat; this module turns the results
   into verified claims (what a line takes, material at its quiet end, the engine's grade of its first move, whether
   giving material is a sacrifice with compensation or simply lost material, the player's standing);
3. answer: the model explains those facts in its own words. :func:`validate.check` in open mode still verifies every
   move, what a named move does, grades and pieces on squares, and lets the text state a kind of chess fact (material,
   threat, check, mate, tactic…) only when a claim states one. A rejected text is written again; the last resort is
   an answer composed from the claims, never a bare "I can't".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import chess

from ..analysis import insight, motifs
from . import claims as C
from . import notation
from . import techniques as T
from .story import band
from .validate import Facts

KINDS = ("hypothetical", "why_not", "threat", "plan", "weakness", "capture", "best", "evaluation", "explain_played",
         "concept", "off_topic")
MAX_LINES = 3
MAX_MOVES = 6
# Plies of the engine's continuation shown after the moves the question names, extended to a quiet position.
SHOWN = 6
QUIET_MAX = 12
# The opponent's gain in expected score from a free move that makes it a threat worth naming.
THREAT = 0.08

READ_SCHEMA = {"name": "question_reading", "schema": {
    "type": "object", "additionalProperties": False, "required": ["kind", "polar", "lines", "focus"],
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "polar": {"type": "boolean"},
        "lines": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["start", "moves"],
            "properties": {"start": {"type": "string", "enum": ["current", "before"]},
                           "moves": {"type": "array", "items": {"type": "string"}}}}},
        "focus": {"type": "array", "items": {"type": "string"}},
    }}}

READ_SYSTEM = """You read a chess student's question about a chess position and decide what a chess engine must \
calculate to answer it. You never evaluate the position and you never answer the question.

The input JSON gives the question, the player's colour, the current position (pieces, side to move, legal moves) \
and, when there is one, the last move that led to it with the position before it ("before") and its legal moves.

Return:
- kind, one of:
  hypothetical: what happens after a move or line the player proposes ("what if I castle", "co když vezmu", "is that a sacrifice?");
  why_not: why a particular move is not good or was not played;
  threat: what the opponent threatens, what is in danger, what to watch out for;
  plan: how to continue, what the idea or plan is;
  weakness: weak points or problems in the player's position;
  capture: whether a piece can or should be taken;
  best: which move is best now;
  evaluation: who stands better, whether the position is good or lost;
  explain_played: why the last move was good or bad;
  concept: a general chess term or rule (fork, en passant, how a piece moves);
  off_topic: not about chess.
- polar: true for a yes/no question.
- lines: the moves the engine must check. Each line has "start" ("current" or "before") and "moves" in English SAN \
copied exactly from the legal move list of its start position; the following moves alternate sides and must be \
legal in sequence. Translate words into moves: castling or "rošáda" is O-O (long, queenside or "velká" is O-O-O); \
"his queen takes my knight" is the queen's capture on the square of that knight; "take the pawn" is that capture. \
Include the opponent's reply when the question names or describes it.
  Use "before" when the question asks what would have happened instead of the last move ("if I had castled"), or \
when the player speaks about making their own move although it is not their turn in the current position and the \
last move was theirs.
  No lines when the question neither names nor describes a move. At most 3 lines, at most 6 moves each.
- focus: the squares of the pieces or the squares the question is about (the square of "my knight" when the player \
has one knight), at most 4."""

PIECE_NAMES = {chess.KING: "king", chess.QUEEN: "queen", chess.ROOK: "rook", chess.BISHOP: "bishop",
               chess.KNIGHT: "knight", chess.PAWN: "pawn"}


@dataclass
class Line:
    start: chess.Board
    moves: list[chess.Move]
    # Starts in the position before the last move ("instead of it").
    before: bool


@dataclass
class Reading:
    kind: str
    polar: bool
    lines: list[Line] = field(default_factory=list)
    focus: list[int] = field(default_factory=list)
    source: str = "model"


def _side(color: chess.Color) -> str:
    return "white" if color == chess.WHITE else "black"


def _pieces(board: chess.Board) -> dict:
    return {_side(color): {PIECE_NAMES[kind] + "s": [chess.square_name(sq) for sq in sorted(board.pieces(kind, color))]
                           for kind in PIECE_NAMES if board.pieces(kind, color)}
            for color in (chess.WHITE, chess.BLACK)}


def _position(board: chess.Board) -> dict:
    return {"fen": board.fen(), "sideToMove": _side(board.turn), "moveNumber": board.fullmove_number,
            "pieces": _pieces(board), "legalMoves": [board.san(m) for m in board.legal_moves]}


def read_prompt(question: str, lang: str, board: chess.Board, before: chess.Board | None, you: chess.Color,
                named: list[str]) -> str:
    data: dict = {"question": question, "questionLanguage": lang, "playerColour": _side(you),
                  "current": _position(board)}
    if before is not None:
        last = board.peek()
        data["lastMove"] = {"move": notation_label(before, last), "playedBy": "player" if before.turn == you else "opponent",
                            "before": _position(before)}
    if named:
        data["movesWrittenInQuestion"] = named
    return json.dumps(data, ensure_ascii=False)


def notation_label(board: chess.Board, move: chess.Move) -> str:
    """``10... f6`` in English SAN, for the reading prompt."""
    return f"{board.fullmove_number}{'.' if board.turn == chess.WHITE else '...'} {board.san(move)}"


def _play(start: chess.Board, tokens: list[str]) -> list[chess.Move]:
    """The legal prefix of a line written in SAN (English, or Czech letters as a second guess)."""
    b = start.copy(stack=False)
    moves: list[chess.Move] = []
    for token in tokens[:MAX_MOVES]:
        token = re.sub(r"^\d+\s*(?:\.\.\.|…|\.)\s*", "", str(token).strip())
        try:
            move = b.parse_san(token.replace("0-0-0", "O-O-O").replace("0-0", "O-O"))
        except ValueError:
            move = notation.parse_token(b, token)
        if move is None or move not in b.legal_moves:
            break
        moves.append(move)
        b.push(move)
    return moves


def reading_from(raw: str, board: chess.Board, before: chess.Board | None) -> Reading | None:
    """The model's reading with only legal lines; a line whose first move is legal only at the other start moves
    there. None when the answer is not the expected JSON."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        return None
    reading = Reading(data["kind"], bool(data.get("polar")))
    for item in data.get("lines") or []:
        if len(reading.lines) >= MAX_LINES or not isinstance(item, dict):
            break
        tokens = [t for t in item.get("moves") or [] if isinstance(t, str)]
        starts = [(before, True), (board, False)] if item.get("start") == "before" else [(board, False), (before, True)]
        for start, is_before in starts:
            if start is None or not tokens:
                continue
            moves = _play(start, tokens)
            if moves:
                if not any(ln.start.fen() == start.fen() and ln.moves == moves for ln in reading.lines):
                    reading.lines.append(Line(start, moves, is_before))
                break
    for square in data.get("focus") or []:
        if isinstance(square, str) and re.fullmatch(r"[a-h][1-8]", square.strip().lower()):
            reading.focus.append(chess.parse_square(square.strip().lower()))
    reading.focus = reading.focus[:4]
    return reading


def reading_from_parse(parsed: notation.Question, board: chess.Board, before: chess.Board | None = None,
                       you: chess.Color | None = None, question: str = "") -> Reading:
    """Without the model: the moves the question names, and a kind guessed from its words. Castling named only in
    words ("co když udělám rošádu") is the player's castling, on the board or instead of the move just played."""
    topics = set().union(*(s.topics for s in parsed.subjects)) if parsed.subjects else set()
    lines = [Line(board, [parsed.asked], False)] if parsed.asked else []
    if not lines and you is not None and CASTLING.search(question):
        for start, is_before in ((board, False), (before, True)):
            if start is not None and start.turn == you and (move := castle_move(start, question)) is not None:
                lines.append(Line(start, [move], is_before))
                break
    if "best" in topics:
        kind = "best"
    elif "capture" in topics:
        kind = "capture"
    elif "why" in topics:
        kind = "why_not" if lines else "explain_played"
    elif lines:
        kind = "hypothetical"
    else:
        kind = "evaluation"
    squares = [sq for s in parsed.subjects for sq in s.squares]
    return Reading(kind, any(s.polar for s in parsed.subjects), lines, squares[:4], "parse")


# ------------------------------------------------------------------ claims

STANDING = {
    "won": ("máš vyhráno", "you are winning"),
    "big": ("máš velkou výhodu", "you have a big advantage"),
    "better": ("máš výhodu", "you have the advantage"),
    "slight": ("stojíš o něco lépe", "you are slightly better"),
    "level": ("je hra zhruba vyrovnaná", "the game is roughly level"),
    "slightly_worse": ("stojíš o něco hůř", "you are slightly worse"),
    "worse": ("má soupeř výhodu", "your opponent has the advantage"),
    "lost": ("má soupeř rozhodující výhodu", "your opponent is winning"),
}


def standing(where: tuple[str, str], score: float) -> tuple[str, str]:
    """The player's standing in words ("po 11. Dxe5 má soupeř rozhodující výhodu"), never a number."""
    cs, en = STANDING[band(score)]
    return f"{where[0]} podle enginu {cs}", f"{where[1]}, according to the engine {en}"


def captured(start: chess.Board, moves: list[chess.Move]) -> dict[chess.Color, list[int]]:
    """Piece types each side loses along a line."""
    b = start.copy(stack=False)
    lost: dict[chess.Color, list[int]] = {chess.WHITE: [], chess.BLACK: []}
    for move in moves:
        if b.is_capture(move):
            square = C.capture_square(b, move)
            lost[not b.turn].append(b.piece_type_at(square))
        b.push(move)
    return lost


def _points(kinds: list[int]) -> int:
    return sum(C.VALUES[k] for k in kinds)


def _list_cs(kinds: list[int]) -> str:
    counts = {k: kinds.count(k) for k in C.ORDER if k in kinds}
    return C._join([C._count_cs(k, n) for k, n in counts.items()], "a")


def _list_en(kinds: list[int]) -> str:
    counts = {k: kinds.count(k) for k in C.ORDER if k in kinds}
    return C._join([f"a {C.EN[k]}" if n == 1 else f"{n} {C.EN[k]}s" for k, n in counts.items()], "and")


def winning_capture(board: chess.Board) -> chess.Move | None:
    """A capture the side to move would not leave on the board: a more valuable piece for a cheaper one (a rook taking
    a pinned queen) or a loose piece of a knight's worth or more. A line that ends with one available is not over,
    however quiet its last move looks (a short principal variation, or a longer one cut before the capture)."""
    for move in board.legal_moves:
        if not board.is_capture(move) or board.is_en_passant(move):
            continue
        victim = C.VALUES[board.piece_type_at(move.to_square)]
        actor = board.piece_type_at(move.from_square)
        cheaper = actor != chess.KING and victim > C.VALUES[actor]
        if cheaper or (victim >= 3 and not board.is_attacked_by(not board.turn, move.to_square)):
            return move
    return None


def unsettled(start: chess.Board, moves: list[chess.Move]) -> bool:
    """The line ends inside an exchange, on a check, or with a winning capture left for the side to move (the engine's
    principal variation can stop there)."""
    if not moves:
        return False
    board = start.copy(stack=False)
    for move in moves[:-1]:
        board.push(move)
    capture = board.is_capture(moves[-1])
    board.push(moves[-1])
    return not board.is_game_over() and (capture or board.is_check() or winning_capture(board) is not None)


def quiet_end(start: chess.Board, pv: list[chess.Move], named: int) -> int:
    """How many plies to show: the named moves and a few of the engine's, never ending right after a capture, on a
    check that is not mate or with a winning capture left (so material at the end is not counted inside an
    exchange)."""
    n = min(len(pv), max(SHOWN, named + 2))
    while n < min(len(pv), QUIET_MAX):
        b = start.copy(stack=False)
        for move in pv[:n - 1]:
            b.push(move)
        capture = b.is_capture(pv[n - 1])
        b.push(pv[n - 1])
        if b.is_checkmate() or not (capture or b.is_check() or winning_capture(b) is not None):
            break
        n += 1
    return n


def material_claims(start: chess.Board, moves: list[chess.Move], you: chess.Color, line_text: str,
                    first_label: str, grade: str, sacrifice_words: bool) -> list[tuple[str, str]]:
    """What the player gives and gets along a line, and whether giving material is a sacrifice: the engine's grade of
    the first move decides (still good: a sacrifice with compensation; a mistake: simply lost material)."""
    lost = captured(start, moves)
    mine, theirs = lost[you], lost[not you]
    balance = _points(theirs) - _points(mine)
    en_line, en_first = notation.english_text(line_text), notation.english_text(first_label)
    if unsettled(start, moves):
        # Still inside an exchange (or a piece left hanging) at the end of the line: no count and no verdict.
        return [(f"po {line_text} ještě není výměna dohraná, takže z této varianty konečný materiál neplyne",
                 f"after {en_line} the exchange isn't finished yet, so this line doesn't show the final material")]
    out: list[tuple[str, str]] = []
    if balance <= -2:
        cs = f"po {line_text} přijdeš o {_list_cs(mine)}"
        en = f"after {en_line} you lose {_list_en(mine)}"
        if theirs:
            cs += f" a získáš jen {_list_cs(theirs)}"
            en += f" and win only {_list_en(theirs)}"
        out.append((cs, en))
        if start.turn == you:
            if grade in ("mistake", "blunder", "miss"):
                out.append((f"{first_label} proto není oběť, ale ztráta materiálu bez náhrady",
                            f"so {en_first} is not a sacrifice but material lost for nothing"))
            elif grade == "inaccuracy":
                out.append((f"za materiál dává {first_label} jen částečnou náhradu",
                            f"{en_first} gives only partial compensation for the material"))
            elif sacrifice_words or grade in ("best", "excellent", "great", "brilliant", "good"):
                out.append((f"{first_label} je oběť, která se vyplatí", f"{en_first} is a sacrifice that pays off"))
    elif balance >= 2:
        cs = f"po {line_text} získáš {_list_cs(theirs)}"
        en = f"after {en_line} you win {_list_en(theirs)}"
        if mine:
            cs += f" a přijdeš jen o {_list_cs(mine)}"
            en += f" and lose only {_list_en(mine)}"
        out.append((cs, en))
    else:
        if mine and theirs and max(_points(mine), _points(theirs)) >= 3 and sorted(mine) != sorted(theirs):
            out.append((f"po {line_text} přijdeš o {_list_cs(mine)}, ale získáš {_list_cs(theirs)}",
                        f"after {en_line} you lose {_list_en(mine)} but win {_list_en(theirs)}"))
            minors = sum(k in (chess.KNIGHT, chess.BISHOP) for k in mine)
            if minors >= 2 and chess.ROOK in theirs and chess.QUEEN not in theirs + mine:
                pawn = chess.PAWN in theirs
                out.append(("podle bodů je materiál zhruba stejný, ale dvě lehké figury bývají ve střední hře cennější "
                            f"než věž{' a pěšec' if pawn else ''}",
                            "in points the material is about level, but two minor pieces are usually worth more than "
                            f"a rook{' and a pawn' if pawn else ''} in the middlegame"))
        if sacrifice_words and start.turn == you:
            out.append((f"po {line_text} na materiálu neztrácíš, takže {first_label} není oběť",
                        f"after {en_line} you are not behind in material, so {en_first} is not a sacrifice"))
    return out


def technique_claims(start: chess.Board, moves: list[chess.Move], limit: int = 2, plies: int = 6) -> list[tuple[str, str]]:
    """Pins, skewers, forks and discovered attacks along a computed line, each only when the rest of the line shows it
    winning material or mating (the reason a line works, in words)."""
    out: list[tuple[str, str]] = []
    b = start.copy(stack=False)
    for i, move in enumerate(moves[:plies]):
        rest = [m.uci() for m in moves[i + 1:]]
        after = b.copy(stack=False)
        after.push(move)
        if not after.is_game_over() and T._confirmed(b, move, rest):
            lbl = C.label(b, move)
            where = (f"ve variantě po {lbl}", f"in the line, after {notation.english_text(lbl)},")
            for tech in insight.move_facts(b, move).techniques:
                if tech.kind in ("fork", "pawn_fork"):
                    a, z = tech.targets[:2]
                    cs = (f"{T._name(after, tech.piece, False)} by {T._past(after, tech.piece, 'napadal')} vidličkou "
                          f"{T._name(after, a, False, True)} i {T._name(after, z, False, True)}")
                    en = f"{T._name(after, tech.piece, True)} would fork {T._name(after, a, True)} and {T._name(after, z, True)}"
                elif tech.kind in T.LABELS and T._holds(b, move, tech, rest):
                    cs, en = T.technique(after, tech, False, "would"), T.technique(after, tech, True, "would")
                else:
                    continue
                if cs and en:
                    out.append((f"{where[0]} {cs.rstrip('.')}", f"{where[1]} {en.rstrip('.')}"))
                    break
        if len(out) >= limit:
            break
        b.push(move)
    return out


def parry_claim(null: chess.Board, threat: chess.Move, start: chess.Board, first: chess.Move) -> tuple[str, str] | None:
    """"Tah 9. exd5 odstraní hrozbu 9… dxc4": after the player's move the threatened move is illegal, no longer takes
    anything or no longer mates."""
    after = start.copy(stack=False)
    after.push(first)
    if after.is_game_over():
        return None
    if threat in after.legal_moves:
        mated = null.copy(stack=False)
        mated.push(threat)
        still = after.copy(stack=False)
        still.push(threat)
        if not ((null.is_capture(threat) and not after.is_capture(threat))
                or (mated.is_checkmate() and not still.is_checkmate())):
            return None
    lbl, threat_lbl = C.label(start, first), C.label(null, threat)
    return (f"tah {lbl} odstraní hrozbu {threat_lbl}",
            f"{notation.english_text(lbl)} stops the threat {notation.english_text(threat_lbl)}")


def gains(board: chess.Board, move: chess.Move, rest: list[str]) -> bool:
    """The move followed by the engine's line wins material for its side or mates."""
    return T._confirmed(board, move, rest)


def bait_captures(board: chess.Board, you: chess.Color) -> list[chess.Move]:
    """The opponent's captures of the player's most valuable loose piece: the piece a question fears losing."""
    if board.turn == you:
        return []
    loose = motifs.hanging(board, you)
    if not loose:
        return []
    square = max(loose, key=lambda s: C.VALUES[board.piece_type_at(s)])
    return [m for m in board.generate_legal_captures() if C.capture_square(board, m) == square]


def bait_claim(board: chess.Board, capture: chess.Move, grade: tuple[str, str]) -> tuple[str, str]:
    """"kdyby soupeř vzal tvého jezdce na e5 tahem 11. Dxe5, byla by to pro něj hrubá chyba": a loose piece the engine
    does not take, because taking it loses."""
    square = C.capture_square(board, capture)
    piece = board.piece_type_at(square)
    _nom, acc, _few, _many, gender = C.CS[piece]
    lbl = C.label(board, capture)
    return (f"kdyby soupeř vzal {'tvou' if gender == 'f' else 'tvého'} {acc} na {chess.square_name(square)} tahem {lbl}, "
            f"byla by to pro něj {grade[0]}",
            f"if your opponent took your {C.EN[piece]} on {chess.square_name(square)} with "
            f"{notation.english_text(lbl)}, it would be {grade[1]} for them")


def defends_claim(before: chess.Board, played: chess.Move, after: chess.Board, square: int,
                  you: chess.Color) -> tuple[str, str] | None:
    """"10… f6 kryje tvého jezdce na e5": the played move covers a piece the other line loses."""
    piece = after.piece_at(square)
    if piece is None or piece.color != you or played.to_square not in after.attackers(you, square):
        return None
    lbl = C.label(before, played)
    nom, acc, _few, _many, gender = C.CS[piece.piece_type]
    return (f"tah {lbl} kryje {'tvou' if gender == 'f' else 'tvého'} {acc} na {chess.square_name(square)}",
            f"{notation.english_text(lbl)} defends your {C.EN[piece.piece_type]} on {chess.square_name(square)}")


def threat_claim(null: chess.Board, move: chess.Move, you: chess.Color) -> tuple[str, str]:
    """What the opponent would play if it were their move again (a free move after a null move)."""
    lbl = C.label(null, move)
    cs, en = f"soupeř hrozí tahem {lbl}", f"the opponent threatens {notation.english_text(lbl)}"
    if null.is_capture(move):
        square = C.capture_square(null, move)
        taken = null.piece_at(square)
        _nom, acc, _few, _many, gender = C.CS[taken.piece_type]
        cs += f" vzít {'tvou' if gender == 'f' else 'tvého'} {acc} na {chess.square_name(square)}"
        en += f" to take your {C.EN[taken.piece_type]} on {chess.square_name(square)}"
    return cs, en


NO_THREAT = ("soupeř teď nemá žádnou přímou hrozbu", "the opponent has no direct threat right now")


def delayed_win(board: chess.Board, pv: list[chess.Move], you: chess.Color, plies: int = 4
                ) -> tuple[chess.Board, chess.Move] | None:
    """The opponent's line wins one of the player's pieces a move or two later ("11. f4 … 12. fxe5"): the first such
    capture (with the board before it) when the whole exchange nets the opponent at least two points."""
    b = board.copy(stack=False)
    for i, move in enumerate(pv[:plies]):
        if b.turn != you and b.is_capture(move) and b.piece_type_at(C.capture_square(b, move)) in (
                chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            at = b.copy(stack=False)
            end = i + 1
            b.push(move)
            while end < len(pv) and b.is_capture(pv[end]):
                b.push(pv[end])
                end += 1
            lost = captured(board, pv[:end])
            return (at, move) if _points(lost[you]) - _points(lost[not you]) >= 2 else None
        b.push(move)
    return None


def delayed_threat_claim(board: chess.Board, first: chess.Move, at: chess.Board, capture: chess.Move,
                         you: chess.Color) -> tuple[str, str]:
    """"soupeř hrozí tahem 11. f4 a ve variantě pak tahem 12. fxe5 vezme tvého jezdce na e5"."""
    square = C.capture_square(at, capture)
    piece = at.piece_type_at(square)
    _nom, acc, _few, _many, gender = C.CS[piece]
    lbl, take = C.label(board, first), C.label(at, capture)
    return (f"soupeř hrozí tahem {lbl} a ve variantě pak tahem {take} vezme {'tvou' if gender == 'f' else 'tvého'} "
            f"{acc} na {chess.square_name(square)}",
            f"the opponent threatens {notation.english_text(lbl)} and in the line then takes your {C.EN[piece]} on "
            f"{chess.square_name(square)} with {notation.english_text(take)}")

CASTLING = re.compile(r"rošád|castl|\bO-O\b|\b0-0\b", re.IGNORECASE)
LONG_CASTLING = re.compile(r"velk\w*\s+rošád|dlouh\w*\s+rošád|queen\W?side|long\s+castl|O-O-O|0-0-0", re.IGNORECASE)
SHORT_CASTLING = re.compile(r"mal\w*\s+rošád|krátk\w*\s+rošád|king\W?side|short\s+castl", re.IGNORECASE)


def castle_move(board: chess.Board, question: str) -> chess.Move | None:
    """The legal castling of the side to move that the words name (kingside unless queenside is named)."""
    wanted = ["O-O-O"] if LONG_CASTLING.search(question) else ["O-O"] if SHORT_CASTLING.search(question) \
        else ["O-O", "O-O-O"]
    for san in wanted:
        try:
            return board.parse_san(san)
        except ValueError:
            continue
    return None
WINGS = ((chess.G1, (chess.F1, chess.G1), (chess.F1, chess.G1), "krátkou", "kingside"),
         (chess.C1, (chess.B1, chess.C1, chess.D1), (chess.D1, chess.C1), "dlouhou", "queenside"))


def castling_claims(board: chess.Board, you: chess.Color, instead_of: str | None = None) -> list[tuple[str, str]]:
    """Whether the player may castle here and, if not, why: the king or rook has moved, check, a piece in the way or
    a square the king crosses under attack. With ``instead_of`` (the label of the move just played from this
    position) the claims say what the player could have done instead of it, never "now" while the opponent is to
    move."""
    if not board.has_castling_rights(you):
        if board.king(you) != (chess.E1 if you == chess.WHITE else chess.E8):
            return [("tvůj král už se pohnul z výchozího pole, takže rošádu už v této partii udělat nemůžeš",
                     "your king has already left its starting square, so you can no longer castle in this game")]
        return [("tvůj král nebo obě věže už táhly, takže rošádu už v této partii udělat nemůžeš",
                 "your king or both rooks have already moved, so you can no longer castle in this game")]
    turn = board.copy(stack=False)
    turn.turn = you
    turn.ep_square = None
    flip = (lambda sq: sq) if you == chess.WHITE else chess.square_mirror
    past = instead_of is not None
    lbl, lbl_en = (instead_of, notation.english_text(instead_of)) if past else ("", "")

    def cannot(cs_wing: str, en_wing: str, cs_reason: str, en_reason: str) -> tuple[str, str]:
        if past:
            return (f"místo {lbl} jsi {cs_wing} rošádu udělat nemohl, protože {cs_reason[1]}",
                    f"instead of {lbl_en} you couldn't castle {en_wing}, because {en_reason[1]}")
        return (f"{cs_wing} rošádu teď udělat nemůžeš, protože {cs_reason[0]}",
                f"you cannot castle {en_wing} now, because {en_reason[0]}")

    out: list[tuple[str, str]] = []
    for target, between, crossed, cs_wing, en_wing in WINGS:
        right = (board.has_kingside_castling_rights(you) if target == chess.G1
                 else board.has_queenside_castling_rights(you))
        if not right:
            out.append((f"na {cs_wing} rošádu už nemáš právo, protože ta věž už táhla",
                        f"you can no longer castle {en_wing}, because that rook has already moved"))
            continue
        king = turn.king(you)
        if turn.is_legal(chess.Move(king, flip(target))):
            out.append((f"místo {lbl} jsi mohl udělat {cs_wing} rošádu", f"instead of {lbl_en} you could have castled "
                        f"{en_wing}") if past else
                       (f"{cs_wing} rošádu teď udělat můžeš", f"you can castle {en_wing} now"))
            continue
        if turn.is_attacked_by(not you, king):
            out.append(cannot(cs_wing, en_wing, ("jsi v šachu", "jsi byl v šachu"),
                              ("you are in check", "you were in check")))
            continue
        blockers = [flip(sq) for sq in between if turn.piece_at(flip(sq))]
        if blockers:
            cs = C._join([f"{C.CS[turn.piece_type_at(sq)][0]} na {chess.square_name(sq)}" for sq in blockers], "a")
            en = C._join([f"the {C.EN[turn.piece_type_at(sq)]} on {chess.square_name(sq)}" for sq in blockers], "and")
            one = len(blockers) == 1
            out.append(cannot(cs_wing, en_wing,
                              (f"mezi králem a věží stojí {cs}", f"mezi králem a věží {'stál' if one else 'stály'} {cs}"),
                              (f"{en} {'stands' if one else 'stand'} between the king and the rook",
                               f"{en} {'stood' if one else 'stood'} between the king and the rook")))
            continue
        hit = [flip(sq) for sq in crossed if turn.is_attacked_by(not you, flip(sq))]
        if hit:
            names = C._join([chess.square_name(sq) for sq in hit], "a")
            names_en = C._join([chess.square_name(sq) for sq in hit], "and")
            out.append(cannot(cs_wing, en_wing, (f"král by šel přes napadené pole {names}",) * 2,
                              (f"the king would cross the attacked square {names_en}",
                               f"the king would have crossed the attacked square {names_en}")))
    return out


SAN_SHAPE = re.compile(r"^(?P<piece>[KQRBN])?(?P<file>[a-h])?(?P<rank>[1-8])?(?P<x>x)?(?P<to>[a-h][1-8])"
                       r"(?:=?(?P<promo>[QRBN]))?[+#!?]*$")
# Czech instrumental case ("vázaný střelcem z b5").
INSTRUMENTAL = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
                chess.QUEEN: "dámou", chess.KING: "králem"}


def _shaped(board: chess.Board, token: str) -> list[chess.Move]:
    """Pseudo-legal moves of the side to move that the typed token describes, ignoring the king's safety."""
    for candidate in dict.fromkeys([notation.to_english(token, True), notation.to_english(token, False)]):
        shape = SAN_SHAPE.match(notation.bare(candidate) if not candidate.startswith("O-O") else "")
        if shape is None:
            continue
        kind = chess.Piece.from_symbol(shape["piece"]).piece_type if shape["piece"] else chess.PAWN
        to = chess.parse_square(shape["to"])
        found = []
        for move in board.generate_pseudo_legal_moves():
            if move.to_square != to or board.piece_type_at(move.from_square) != kind:
                continue
            if shape["file"] and chess.square_file(move.from_square) != "abcdefgh".index(shape["file"]):
                continue
            if shape["rank"] and chess.square_rank(move.from_square) != int(shape["rank"]) - 1:
                continue
            if kind == chess.PAWN and not shape["file"] and chess.square_file(move.from_square) != chess.square_file(to):
                continue
            if shape["promo"] and move.promotion != chess.Piece.from_symbol(shape["promo"]).piece_type:
                continue
            found.append(move)
        if found:
            return found
    return []


def illegal_reason(board: chess.Board, token: str, you: chess.Color) -> tuple[str, str] | None:
    """Why a move a piece could otherwise make is illegal here: a pin to its own king, a check it does not parry, the
    king walking into an attack, or castling (moved king or rook, check, a piece in the way, an attacked square).
    None when no piece can make that move at all: the plain "cannot be played" says it then."""
    mover = board.turn
    if notation.to_english(token).startswith("O-O"):
        if mover != you:
            return None
        wing = "dlouhou" if notation.to_english(token).startswith("O-O-O") else "krátkou"
        found = [claim for claim in castling_claims(board, you) if wing in claim[0] or
                 (wing == "krátkou" and "obě věže" in claim[0]) or "král už se pohnul" in claim[0]]
        return (found[0][0][0].upper() + found[0][0][1:] + ".", found[0][1][0].upper() + found[0][1][1:] + ".") \
            if found else None
    moves = _shaped(board, token)
    if not moves:
        return None
    move = moves[0]
    kind = board.piece_type_at(move.from_square)
    nom, _acc, _few, _many, gender = C.CS[kind]
    owner_cs = C._owner_cs(mover, you, "nom", gender)
    owner_en = C._owner_en(mover, you)
    origin = chess.square_name(move.from_square)
    king = board.king(mover)
    if kind == chess.KING:
        target = chess.square_name(move.to_square)
        return (f"{owner_cs[0].upper() + owner_cs[1:]} král by na {target} stál v šachu.",
                f"{owner_en[0].upper() + owner_en[1:]} king would be in check on {target}.")
    if king is not None and board.is_pinned(mover, move.from_square):
        ray = chess.SquareSet(board.pin(mover, move.from_square))
        pinners = [sq for sq in ray if board.color_at(sq) == (not mover)
                   and board.piece_type_at(sq) in (chess.BISHOP, chess.ROOK, chess.QUEEN)]
        if pinners:
            pinner = pinners[0]
            pinner_kind = board.piece_type_at(pinner)
            pinner_gender = C.CS[pinner_kind][4]
            by_cs = ("soupeřovou" if pinner_gender == "f" else "soupeřovým") if mover == you else \
                ("tvou" if pinner_gender == "f" else "tvým")
            by_en = "the opponent's" if mover == you else "your"
            square = chess.square_name(pinner)
            king_name = chess.square_name(king)
            return (f"{owner_cs[0].upper() + owner_cs[1:]} {nom} na {origin} je {'vázaná' if gender == 'f' else 'vázaný'} "
                    f"{by_cs} {INSTRUMENTAL[pinner_kind]} z {square} ke králi na {king_name}: tím tahem by "
                    f"{'odkryla' if gender == 'f' else 'odkryl'} krále a ten by stál v šachu.",
                    f"{owner_en[0].upper() + owner_en[1:]} {C.EN[kind]} on {origin} is pinned by {by_en} "
                    f"{C.EN[pinner_kind]} on {square} to the king on {king_name}: moving it would expose the king "
                    "to check.")
    if board.is_check():
        checker = next(iter(board.checkers()))
        checker_kind = board.piece_type_at(checker)
        square = chess.square_name(checker)
        if mover == you:
            return (f"Teď jsi v šachu ({C.CS[checker_kind][0]} na {square}) a tenhle tah ho neodvrací.",
                    f"You are in check from the {C.EN[checker_kind]} on {square}, and this move doesn't deal with it.")
        return (f"Soupeř je v šachu ({C.CS[checker_kind][0]} na {square}) a tenhle tah ho neodvrací.",
                f"The opponent is in check from the {C.EN[checker_kind]} on {square}, and this move doesn't deal with it.")
    return (f"Po tom tahu by {C._owner_cs(mover, you, 'nom', 'm')} král stál v šachu.",
            f"After that move {owner_en} king would be in check.")


def not_forced_claim(board: chess.Board, asked: chess.Move, engine: chess.Move, you: chess.Color) -> tuple[str, str]:
    """The move a question assumes ("když bílý vezme 11. Dxe5") is a choice: the engine plays another one there."""
    a, e = C.label(board, asked), C.label(board, engine)
    a_en, e_en = notation.english_text(a), notation.english_text(e)
    if board.is_capture(asked):
        # Both pieces by name: the taken one in the accusative, the taking one in the instrumental, so "soupeř nemusí
        # brát tvého jezdce dámou" is never read as the opponent taking with a knight.
        square = C.capture_square(board, asked)
        victim, taker = board.piece_type_at(square), board.piece_type_at(asked.from_square)
        acc, gender = C.CS[victim][1], C.CS[victim][4]
        on = chess.square_name(square)
        if board.turn == you:
            whose = "soupeřovu" if gender == "f" else "soupeřova"
            return (f"{whose} {acc} na {on} {INSTRUMENTAL[taker]} brát nemusíš ({a}), engine za tebe volí {e}",
                    f"you don't have to take your opponent's {C.EN[victim]} on {on} with your {C.EN[taker]} "
                    f"({a_en}); the engine chooses {e_en} for you")
        whose = "tvou" if gender == "f" else "tvého"
        return (f"soupeř nemusí brát {whose} {acc} na {on} svou {INSTRUMENTAL[taker]} ({a}), engine za něj volí {e}"
                if taker in (chess.QUEEN, chess.ROOK) else
                f"soupeř nemusí brát {whose} {acc} na {on} svým {INSTRUMENTAL[taker]} ({a}), engine za něj volí {e}",
                f"your opponent doesn't have to take your {C.EN[victim]} on {on} with their {C.EN[taker]} "
                f"({a_en}); the engine chooses {e_en} for them")
    if board.turn == you:
        return (f"tah {a} tam hrát nemusíš, engine za tebe volí {e}",
                f"you don't have to play {a_en} there; the engine chooses {e_en} for you")
    return (f"soupeř tam tah {a} hrát nemusí, engine za něj volí {e}",
            f"the opponent doesn't have to play {a_en} there; the engine chooses {e_en} for them")


def pin_mobility_claims(board: chess.Board, you: chess.Color) -> list[tuple[str, str]]:
    """What a piece pinned to its king may still do: nothing at all (a pinned knight), or move only along the line
    of the pin (a pawn or a slider on that line), so "it can't move" is never said of a piece that can."""
    out = []
    for square, piece in sorted(board.piece_map().items()):
        if piece.piece_type == chess.KING or not board.is_pinned(piece.color, square):
            continue
        turned = board.copy(stack=False)
        turned.turn = piece.color
        turned.ep_square = None
        targets = sorted({m.to_square for m in turned.legal_moves if m.from_square == square})
        nom, _acc, _few, _many, gender = C.CS[piece.piece_type]
        owner_cs = C._owner_cs(piece.color, you, "nom", gender)
        owner_en = C._owner_en(piece.color, you)
        name = chess.square_name(square)
        if not targets:
            out.append((f"{owner_cs} {nom} na {name} se kvůli vazbě ke králi nemůže vůbec pohnout",
                        f"{owner_en} {C.EN[piece.piece_type]} on {name} cannot move at all because of the pin to "
                        "the king"))
        else:
            where = C._join([chess.square_name(sq) for sq in targets[:3]], "nebo")
            where_en = C._join([chess.square_name(sq) for sq in targets[:3]], "or")
            out.append((f"{owner_cs} {nom} na {name} je {'vázaná' if gender == 'f' else 'vázaný'} ke králi, ale táhnout "
                        f"může po linii vazby: na {where}",
                        f"{owner_en} {C.EN[piece.piece_type]} on {name} is pinned to the king but can still move along "
                        f"the line of the pin: to {where_en}"))
    return out


def development_claims(board: chess.Board, you: chess.Color) -> list[tuple[str, str]]:
    """Minor pieces still at home and a king that has not castled yet."""
    out = []
    home = insight.undeveloped(board, you)
    if home:
        parts_cs = [f"{C.CS[board.piece_type_at(sq)][0]} na {chess.square_name(sq)}" for sq in home]
        parts_en = [f"{C.EN[board.piece_type_at(sq)]} on {chess.square_name(sq)}" for sq in home]
        one = len(home) == 1
        out.append((f"tvůj {C._join(parts_cs, 'a')} ještě stojí na {'výchozím poli' if one else 'výchozích polích'}",
                    f"your {C._join(parts_en, 'and')} {'is' if one else 'are'} still on "
                    f"{'its starting square' if one else 'their starting squares'}"))
    king = board.king(you)
    start = chess.E1 if you == chess.WHITE else chess.E8
    if king == start and board.has_castling_rights(you):
        out.append(("ještě nemáš rošádu", "you have not castled yet"))
    return out


# ------------------------------------------------------------------ answer

ANSWER_SYSTEM_CS = """Jsi šachový trenér v aplikaci TomChess. Hráč má zhruba 400–800 bodů (chess.com rapid) a ptá se \
tě na pozici z rozboru své partie.
Pravidla:
- Piš česky, tykej a mluv z pohledu hráče („tvůj jezdec“, „soupeř“). Přirozeně a srozumitelně, jako trenér u \
šachovnice, ve 2–5 krátkých větách.
- Nejdřív přímo odpověz na otázku; na otázku typu ano/ne začni „Ano“ nebo „Ne“, ale jen když to fakta \
rozhodují (jinak rovnou řekni, co fakta ukazují). Pak krátce vysvětli proč a případně co je lepší.
- Šachy sám nepočítáš. Vycházej jen z faktů v JSON, které spočítal engine. Nic nedomýšlej: žádné tahy, hrozby, \
taktiky, maty ani zisky či ztráty materiálu, které ve faktech nejsou.
- Tahy piš jen ty, které jsou ve faktech, přesně jako tam: česká notace s číslem tahu, např. „10… O-O“ nebo \
„11. Dxe5“ (K král, D dáma, V věž, S střelec, J jezdec, pěšec bez písmene). Víc tahů za sebou piš jako souvislou \
variantu z faktů.
- Žádná procenta ani jiná čísla kromě čísel tahů; hodnocení řekni slovy.
- Fakt můžeš převzít i citací [T4] jako samostatnou větu; kód za ni dosadí přesné znění.
- Nemluv o „faktech“, JSON ani o tom, co v datech chybí. Když fakta něco z otázky nerozhodují, řekni jen to, co víš.
- Neříkej „ověřená varianta“ ani „ve variantě“; piš „když soupeř zahraje…“, „po 11. f4…“ nebo „engine ukazuje…“.
- U braní rozlišuj figuru, která bere (7. pád: „dámou“), od figury, která je braná (4. pád: „jezdce“), a čí \
která je: „soupeř nemusí brát tvého jezdce dámou“, nikdy „soupeř nemusí brát jezdcem“.
- Když varianta obsahuje vazbu, vidličku nebo jinou taktiku, vysvětli ji: právě ta ukazuje, proč se materiál vrátí \
nebo ztratí. Neříkej, že tah nedává šach, pokud se na šach hráč neptá.
- Neoslovuj hráče jménem. Prostý text bez Markdownu."""

ANSWER_SYSTEM_EN = """You are a chess coach in the TomChess app. The player is rated roughly 400–800 (chess.com \
rapid) and asks you about a position from the review of their game.
Rules:
- Write in English, address the player as "you" and speak from their side ("your knight", "your opponent"). \
Natural and clear, like a coach next to the board, in 2–5 short sentences.
- Answer the question directly first; start a yes/no answer with "Yes" or "No", but only when the facts decide it \
(otherwise say straight away what the facts show). Then briefly explain why and, where useful, what is better.
- You do not calculate chess yourself. Use only the facts in the JSON, which the engine computed. Invent nothing: no \
moves, threats, tactics, mates or material won or lost that the facts do not state.
- Write only moves that are in the facts, exactly as there: English notation with the move number, such as \
"10… O-O" or "11. Qxe5" (K king, Q queen, R rook, B bishop, N knight, pawns without a letter). Write several moves \
in a row only as a continuous line from the facts.
- No percentages or numbers other than move numbers; say evaluations in words.
- You may also use a fact by citing it as [T4] in its own sentence; code puts its exact wording in its place.
- Never mention "facts", JSON or what the data lacks. When the facts do not settle part of the question, say only \
what you know.
- Don't say "the checked line" or "in the line"; write "if your opponent plays…", "after 11. f4…" or "the engine \
shows…".
- In a capture, keep apart the piece that takes and the piece that is taken, and whose each one is: "your \
opponent doesn't have to take your knight with the queen", never "doesn't have to take with the knight".
- When a line contains a pin, a fork or another tactic, explain it: it shows why the material comes back or is lost. \
Don't say that a move is not check unless the player asks about check.
- Never address the player by name. Plain text without Markdown."""

ANSWER_TASK = {
    "cs": "Odpověz na otázku hráče z těchto faktů. Nejdůležitější jsou ověřené varianty (checkedLines).",
    "en": "Answer the player's question from these facts. The checked lines (checkedLines) matter most.",
}

OFF_TOPIC = {
    "cs": ("Na tohle ti neporadím, jsem šachový trenér. Zeptej se mě na tuhle pozici, třeba co ti hrozí, jaký je "
           "plán nebo co by se stalo po jiném tahu."),
    "en": ("I can't help with that, I'm your chess coach. Ask me about this position, for example what you need to "
           "watch out for, what the plan is or what would happen after another move."),
}

OPEN_FEEDBACK = {
    "move": ("tah nebo pořadí tahů, které ve faktech nejsou", "a move or an order of moves that is not in the facts"),
    "number": ("číslo nebo procento, které ve faktech není; řekni to slovy",
               "a number or percentage that is not in the facts; say it in words"),
    "wording": ("pole, které ve faktech není", "a square that is not in the facts"),
    "verdict": ("hodnocení tahu, které engine nedal", "a verdict on a move that the engine did not give"),
    "cause": ("tvrzení, že tah něčemu zabrání nebo něco dovolí, které fakta nepotvrzují",
              "a claim that a move prevents or allows something that the facts do not confirm"),
    "deed": ("tvrzení, co tah bere, napadá nebo zda dává šach, které na desce neplatí",
             "a claim about what a move takes or attacks, or whether it gives check, that is false on the board"),
    "piece_on": ("figura na poli, kde v té pozici nestojí", "a piece on a square where it does not stand"),
    "material": ("zisk nebo ztráta materiálu, kterou fakta neuvádějí", "material won or lost that the facts do not state"),
    "threat": ("hrozba, kterou fakta neuvádějí", "a threat that the facts do not state"),
    "tactic": ("vazba, vidlička nebo past, kterou fakta neuvádějí", "a pin, fork or trap that the facts do not state"),
    "check": ("šach, který fakta neuvádějí", "a check that the facts do not state"),
    "mate": ("mat, který fakta neuvádějí", "a mate that the facts do not state"),
    "defence": ("krytí figur, které fakta neuvádějí", "defended or undefended pieces that the facts do not state"),
    "structure": ("struktura pěšců, kterou fakta neuvádějí", "a pawn structure that the facts do not state"),
    "forcing": ("vynucený tah, který fakta neuvádějí", "a forced move that the facts do not state"),
    "relevance": ("odpověď vynechává ověřenou variantu, na kterou se hráč ptá; zmiň její tahy",
                  "the answer leaves out the checked line the player asks about; mention its moves"),
    "tactic_missing": ("odpověď nevysvětluje taktiku z varianty (vazbu, vidličku), která rozhoduje, jestli jde o oběť; "
                       "vysvětli ji", "the answer doesn't explain the tactic in the line (a pin, a fork) that decides "
                       "whether it is a sacrifice; explain it"),
    "empty": ("prázdná nebo neúplná odpověď", "an empty or incomplete answer"),
}


def retry_note(raw: str, rejected: list[tuple[str, str]], lang: str) -> str:
    english = lang == "en"
    fallback = ("tvrzení, které fakta nepotvrzují", "a claim the facts do not support")
    reasons = "\n".join(
        (f'- "{fragment[:160]}": ' if english else f"- „{fragment[:160]}“: ")
        + OPEN_FEEDBACK.get(code, fallback)[1 if english else 0] for fragment, code in rejected[:8])
    if english:
        return (f"\n\nYour previous answer failed the fact check:\n{raw.strip()}\n\nRejected parts:\n{reasons}\n\n"
                "Write the whole answer again, naturally. Fix or leave out the rejected parts; state only what the "
                "facts say.")
    return (f"\n\nTvoje předchozí odpověď neprošla kontrolou faktů:\n{raw.strip()}\n\nZamítnuté části:\n{reasons}\n\n"
            "Napiš celou odpověď znovu, přirozeně. Zamítnuté části oprav nebo vynech; uváděj jen to, co říkají fakta.")


def allowed_tokens(question: str, focus: list[int]) -> set[str]:
    """Squares the player wrote or the reading focused on may be named in the answer."""
    found = {t.lower() for t in re.findall(r"(?<!\w)[a-hA-H][1-8](?!\w)", question)}
    return found | {chess.square_name(sq) for sq in focus}


SACRIFICE = re.compile(r"\b(?:obět\w*|oběť\w*|obětov\w*|sacrific\w*|gambit\w*)", re.IGNORECASE)


def mentions_sacrifice(question: str) -> bool:
    return bool(SACRIFICE.search(question))


GRADE = re.compile(r"^(\d+(?:\.|…)\u00a0\S+): (.+)$")


def _sentence(words: str, lang: str) -> str:
    """A claim as a sentence; a bare grade ("10… O-O: nejlepší") gets words around it."""
    graded = GRADE.match(words)
    if graded:
        label, verdict = graded.groups()
        return (f"Engine verdict on {label}: {verdict}." if lang == "en" else
                f"Engine hodnotí tah {label} jako {verdict}.")
    return words[:1].upper() + words[1:] + "."


def _shared_line(previous: list[str], words: str) -> str:
    """Drop the "po 10… O-O 11. Dxe5 …" a previous sentence already named, so the same line is not read twice."""
    tokens = words.split(" ")
    if tokens[0].lower() not in ("po", "after") or len(tokens) < 4:
        return words
    for earlier in previous:
        before = re.sub(r"^(?:Ne|No|Ano|Yes), ", "", earlier)
        before = before[:1].lower() + before[1:]
        common = 0
        for a, b in zip(before.split(" "), tokens):
            # Only the line itself is shared: "after … d6 you lose" and "after … d6 you are" keep their "you".
            if a != b or not (common == 0 or re.search(r"\d|O-O", b)):
                break
            common += 1
        if common >= 3 and common < len(tokens):
            return " ".join(tokens[common:])
    return words


def fallback_text(facts: Facts, ids: list[str], lang: str, yes_no: str | None = None, limit: int = 4) -> str:
    """The answer from the verified claims alone, most relevant first; ``yes_no`` ("ne"/"ano") leads it."""
    out: list[str] = []
    for cid in ids:
        claim = facts.lookup(cid)
        if claim is None:
            continue
        words = _shared_line(out, claim.en if lang == "en" else claim.cs)
        if yes_no and not out:
            lead = {"ne": ("Ne", "No"), "ano": ("Ano", "Yes")}[yes_no][lang == "en"]
            sentence = f"{lead}, {words}."
        else:
            sentence = _sentence(words, lang)
        if sentence not in out:
            out.append(sentence)
        if len(out) >= limit:
            break
    return C.points_once(" ".join(out))
