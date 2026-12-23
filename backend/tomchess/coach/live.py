"""Live grade and short comment after the player's move in a training game, without a language model.

The grade comes from :func:`classify.classify_move`, the review's own rules. A quick search gives an estimate at
once; it shows its word only when its sign (good or bad) is clear (:func:`estimate`), otherwise a neutral mark.
The client then asks for the confirmation: the review's own search (:func:`confirm_values`, the worker's depth,
time and lines) of the positions around the move. Those values are saved with the game's comments and the worker
reuses them (:func:`analysis.evaluate.evaluate_positions` ``known``), so every position has one value and the
confirmed live grade is the review's grade. The text is either verified prose from :func:`teaching.card` or a
fixed sentence below, and appears only at moments worth interrupting the game for. Missed chances and tactics the
move allows are not revealed at once: the player gets a question first, then a hint and a solution on request.
Everything a question or a hint names stands on the board it is about (:func:`names_fit`). Alternatives are
examples ("for example"): another search can prefer other moves.
"""

from __future__ import annotations

import copy
import logging
import re
from dataclasses import dataclass

import chess

from ..analysis import motifs, openings
from ..analysis.classify import (BAD, BOOK_MAX_PLY, CHANCE_MATE_MAX, EXCELLENT, MISTAKE, avoidable_mate,
                                 classify_move, ep, mate_for, other)
from ..analysis.evaluate import (_terminal, line_dict, position_key, reusable, search_params, search_position,
                                 stored_searches)
from ..games.rules import build_board
from . import claims as C
from . import notation, teaching

log = logging.getLogger(__name__)

# Quick searches: the grade must be on screen within about a second.
BEFORE_LINES, BEFORE_TIME_S = 3, 0.45
AFTER_LINES, AFTER_TIME_S = 2, 0.35
OWN_TIME_S = 0.2
# Then the review's own search confirms the grade (the worker's ``evaluate_positions`` uses as many lines).
REVIEW_LINES = 3
# A quick grade shows its word at once only when its sign is clear: a mistake by this much more than the boundary,
# from a search at least this deep.
MARGIN = 0.015
SHALLOW_DEPTH = 10
# Own moves between two light comments, and within which the same situation is not described again.
LIGHT_EVERY = 3
REPEAT_WINDOW = 3
SOLUTION_PLIES = 4
SENTENCE = re.compile(r"[.!?]\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])")
TACTICS = ("hanging_piece", "allowed_fork", "lost_material")
MAJOR = ("blunder", "mistake", "miss", "more")
INSTRUMENTAL = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
                chess.QUEEN: "dámou", chess.KING: "králem"}

ALLOWED = {
    "allowed_mate": ("Tímhle tahem jsi soupeři dovolil mat.", "This move allows your opponent to force mate."),
    "hanging_piece": ("Pozor, tímhle tahem jsi nechal figuru bez krytí.", "Careful, this move leaves a piece unprotected."),
    "allowed_fork": ("Tímhle tahem jsi soupeři dovolil vidličku.", "This move allows your opponent a fork."),
    "lost_material": ("Tímhle tahem jsi soupeři dovolil získat materiál.", "This move lets your opponent win material."),
}
HANGING_PAWN = ("Pozor, tímhle tahem jsi nechal pěšce bez krytí.", "Careful, this move leaves a pawn unprotected.")
CHEAPER = ("Pozor, po tomhle tahu může levnější soupeřova figura vzít tvou figuru a krytí to nevyváží.",
           "Careful, after this move a cheaper enemy piece can take one of yours, and protecting it doesn't make up for that.")
IGNORED_THREAT = ("Soupeř už něco hrozil a tenhle tah to neřeší.",
                  "Your opponent was already threatening something and this move doesn't deal with it.")
MISSED = {
    "more": ("Pořád vyhráváš, ale šlo to rychleji.", "This still wins, but there was a faster way."),
    "fine": ("Není to chyba, ale šlo to líp.", "Not a mistake, but there was something better."),
}
# The bot often replies before the comment arrives, so prompts name the position they are about. Each is one
# sentence: with the note above it the player reads at most two.
FIND_REPLY = ("Najdeš, co mohl soupeř udělat po tvém tahu?", "Can you find what your opponent could do after your move?")
FIND_MATERIAL = ("Vidíš, jak šlo před tvým tahem získat materiál?",
                 "Can you see how you could have won material before your move?")
AFTER_YOURS = ("Po tvém tahu: ", "After your move: ")
EXAMPLE = ("Například: ", "For example: ")
# Honest praise: "great" is the engine's clear first choice, "brilliant" a sound piece offer.
PRAISE = {"great": ("Dobře nalezeno.", "Well found."), "brilliant": ("Výborně, odvážná oběť.", "Excellent, a bold sacrifice.")}


@dataclass(frozen=True)
class Spoken:
    own: int
    kind: str
    theme: str


def _en(lang: str) -> int:
    return 1 if lang == "en" else 0


def color_name(color: chess.Color) -> str:
    return "white" if color == chess.WHITE else "black"


# ------------------------------------------------------------------ positions and engine facts


def replay(game: dict, ply: int) -> list[dict]:
    """Positions 0..ply+1 of the game in the review's format; every one up to ``ply`` has its played move."""
    board = build_board(game.get("initialFen"), list(game.get("setupMoves") or []))
    positions = []
    for i, m in enumerate(game["moves"][:ply + 1]):
        move = chess.Move.from_uci(m["uci"])
        positions.append({"ply": i, "fen": board.fen(), "turn": color_name(board.turn),
                          "played": {"uci": m["uci"], "san": board.san(move), "by": m["by"]}})
        board.push(move)
    positions.append({"ply": ply + 1, "fen": board.fen(), "turn": color_name(board.turn)})
    return positions


def _score(line: dict) -> dict:
    return {"cp": line["cp"], "mate": line["mate"], "wdl": list(line["wdl"])}


async def evaluate(engines, board: chess.Board, move: chess.Move) -> tuple[dict, dict]:
    """``eval`` and ``lines`` of the positions before and after ``move``. The played move always has its own
    line before the move, so the loss is measured within one search like in the review."""
    count = min(BEFORE_LINES, board.legal_moves.count())
    lines = [line_dict(board, ln) for ln in await engines.quick_eval(board, multipv=count, time_s=BEFORE_TIME_S)
             if ln.pv]
    if not lines:
        raise RuntimeError("no engine line before the move")
    if all(ln["uci"] != move.uci() for ln in lines):
        own = [ln for ln in await engines.quick_eval(board, multipv=1, time_s=OWN_TIME_S, root_moves=[move]) if ln.pv]
        if own and own[0].pv[0] == move.uci():
            lines.append(line_dict(board, own[0]))
    before = {"eval": _score(lines[0]), "lines": lines}
    after = board.copy(stack=False)
    after.push(move)
    if after.is_game_over(claim_draw=False):
        return before, {"eval": _terminal(after), "lines": []}
    count = min(AFTER_LINES, after.legal_moves.count())
    replies = [line_dict(after, ln) for ln in await engines.quick_eval(after, multipv=count, time_s=AFTER_TIME_S)
               if ln.pv]
    if not replies:
        raise RuntimeError("no engine line after the move")
    return before, {"eval": _score(replies[0]), "lines": replies}


async def confirm_values(engines, positions: list[dict], ply: int, stored: dict[str, dict], params: dict
                         ) -> tuple[dict[str, dict], set[str]]:
    """The review's own values (same depth, time and lines as the worker's ``evaluate_positions``) of the positions
    the grade of move ``ply`` depends on: before the opponent's last move (what it cost, whether it was book), before
    and after the player's move. A position already saved with the same parameters keeps that value, so each
    position has exactly one value in the live grades and in the review. Returns the values by position key and
    the keys searched now."""
    values: dict[str, dict] = {}
    searched: set[str] = set()
    for i in confirm_plies(ply):
        pos = positions[i]
        key = position_key(i, pos["fen"])
        hit = saved(stored, pos, params)
        if hit:
            values[key] = {"eval": copy.deepcopy(hit["eval"]), "lines": copy.deepcopy(hit["lines"])}
            continue
        values[key] = await search_position(engines, chess.Board(pos["fen"]), params["depth"], params["maxTime"],
                                            params["multipv"])
        searched.add(key)
    return values, searched


def comments_item_id(game_id: str) -> str:
    return f"comments:{game_id}"


def branch_comments_item_id(game_id: str) -> str:
    """Grades of the alternative games played from a finished game's review: apart from the game's own, which the
    review reads."""
    return f"branchcomments:{game_id}"


def review_params(settings) -> dict:
    return search_params(settings.analysis_depth, settings.analysis_max_time_s, REVIEW_LINES)


def deep_blocks(items: dict) -> list[dict]:
    """The confirmations' saved searches, earliest move first (the order :func:`stored_searches` keeps)."""
    def order(key) -> int:
        try:
            return int(key)
        except (TypeError, ValueError):
            return 1 << 30
    return [items[k]["deep"] for k in sorted(items, key=order)
            if isinstance(items[k], dict) and isinstance(items[k].get("deep"), dict)]


def shared(items: dict) -> dict[str, dict]:
    """Every position a confirmation searched in this game, one value each (the worker reads the same)."""
    return stored_searches(deep_blocks(items))


def saved(known: dict[str, dict], position: dict, params: dict) -> dict | None:
    return reusable(known, position["ply"], position["fen"], params["depth"], params["maxTime"], params["multipv"])


def confirm_plies(ply: int) -> range:
    return range(max(0, ply - 1), ply + 2)


def fill(positions: list[dict], values: dict[str, dict]) -> None:
    for pos in positions:
        value = values.get(position_key(pos["ply"], pos["fen"]))
        if value:
            pos["eval"], pos["lines"] = copy.deepcopy(value["eval"]), copy.deepcopy(value["lines"])


def fill_earlier(positions: list[dict], ply: int, values: dict[str, dict], params: dict, items: dict) -> None:
    """Values of the positions before the player's move from earlier confirmations, so the opponent's last move and
    the book line are judged like in the review. The quick grade falls back to the previous grade's own search of
    the position before the opponent's move."""
    for pos in positions[:ply]:
        hit = saved(values, pos, params)
        if hit:
            pos["eval"], pos["lines"] = copy.deepcopy(hit["eval"]), copy.deepcopy(hit["lines"])
    if ply >= 2 and "eval" not in positions[ply - 1]:
        item = known(items, positions, ply - 2)
        if item and item.get("afterFen") == positions[ply - 1]["fen"] and item.get("afterEval"):
            # Trimmed lines (no moves): kept apart from the full lines that the wording reads.
            positions[ply - 1]["quick"] = {"eval": item["afterEval"], "lines": item.get("afterLines") or []}


def final(record: dict, after: dict) -> bool:
    """No deeper search can change this grade: a forced move or a game over. Any other quick grade is confirmed by
    the review's own search, even a deep quick one: another depth, line count or hash can still move a boundary."""
    return bool(record["forced"] or not after.get("lines"))


def known(items: dict, positions: list[dict], ply: int) -> dict | None:
    """The cached item for ``ply`` when it still belongs to this game (a takeback can change both)."""
    item = items.get(str(ply))
    played = positions[ply].get("played") or {}
    if item and item.get("uci") == played.get("uci") and item.get("fen") == positions[ply]["fen"]:
        return item
    return None


def _values(position: dict) -> dict | None:
    if position.get("eval"):
        return position
    return position.get("quick")


def _loss(positions: list[dict], i: int) -> float | None:
    """:func:`classify_move`'s loss of move ``i`` when both positions have values."""
    before, after = _values(positions[i]), positions[i + 1]
    if not before or not after.get("eval"):
        return None
    color = positions[i]["turn"]
    same = next((ln for ln in before.get("lines") or [] if ln.get("uci") == positions[i]["played"]["uci"]), None)
    end = after["eval"] if after["eval"].get("mate") == 0 or same is None else same
    return round(max(0.0, ep(before["eval"], color) - ep(end, color)), 4)


def _keeps_book(positions: list[dict], i: int) -> bool:
    """The review's other conditions for a book move: not forced, no short mate allowed, less than a mistake."""
    loss = _loss(positions, i)
    if loss is None:
        return True
    before = positions[i]
    if chess.Board(before["fen"]).legal_moves.count() == 1:
        return False
    lines = (_values(before) or {}).get("lines") or []
    if avoidable_mate(positions[i + 1]["eval"], lines[0] if lines else None, before["turn"], before["played"]["uci"]):
        return False
    return loss < MISTAKE


def _book_until(positions: list[dict], ply: int, items: dict) -> list[bool]:
    """``[i]``: the review would grade every move up to ``i`` as book (it needs an unbroken book line). The player's
    moves keep their own grades; the opponent's moves are judged on the saved values where there are any."""
    standard = positions[0]["fen"] == chess.STARTING_FEN
    out, book = [], standard
    for i in range(ply):
        book = book and i < BOOK_MAX_PLY and openings.in_book(chess.Board(positions[i + 1]["fen"]))
        if book:
            item = known(items, positions, i)
            book = item.get("cls") == "book" if item is not None else _keeps_book(positions, i)
        out.append(book)
    return out


def _capture(position: dict) -> int | None:
    board = chess.Board(position["fen"])
    move = chess.Move.from_uci(position["played"]["uci"])
    return move.to_square if board.is_capture(move) else None


def grade(positions: list[dict], ply: int, items: dict) -> tuple[dict, list[dict]]:
    """The review's record of the move ``ply`` and minimal records of the moves before it. With the same values of
    the positions ``ply - 1`` to ``ply + 1`` and the same book line it is the review's grade of the move."""
    book = _book_until(positions, ply, items)
    earlier: list[dict] = []
    for i in range(ply):
        pos = positions[i]
        item = known(items, positions, i)
        cls, loss = ("book" if book[i] else "best"), 0.0
        if i == ply - 1:
            loss = _loss(positions, i) or 0.0
        elif item and item.get("cls"):
            cls, loss = item["cls"], item.get("loss") or 0.0
        board = chess.Board(pos["fen"])
        earlier.append({"ply": i, "uci": pos["played"]["uci"], "san": pos["played"]["san"], "by": pos["played"]["by"],
                        "color": pos["turn"], "cls": cls, "captureSquare": _capture(pos), "loss": loss,
                        "forced": board.legal_moves.count() == 1, "missedMate": None, "reasons": []})
    prev = None
    if earlier:
        last = earlier[-1]
        prev = {"color": last["color"], "cls": last["cls"], "loss": last["loss"], "captureSquare": last["captureSquare"]}
    record = classify_move(positions, ply, prev, positions[0]["fen"] == chess.STARTING_FEN)
    return record, earlier


def robust(record: dict, before: dict, after: dict) -> bool:
    """A quick grade whose sign (good or bad) the review's search will not turn: a book move, the engine's first
    choice by a clear margin, a move that still mates, or a clear mistake, each from a search deep enough. Around
    "best" (a first choice by a hair, a move as good as it) and near the inaccuracy boundary the grade waits."""
    if record["cls"] == "book":
        return True
    lines = before.get("lines") or []
    tops = lines[:1] + (after.get("lines") or [])[:1]
    if not tops or any(0 < (ln.get("depth") or 0) < SHALLOW_DEPTH for ln in tops):
        return False
    color = record["color"]
    if lines and lines[0]["uci"] == record["uci"]:
        return len(lines) < 2 or ep(lines[0], color) - ep(lines[1], color) >= EXCELLENT
    if record["cls"] == "more":
        return bool(mate_for(after.get("eval"), color))
    return record["loss"] >= MISTAKE + MARGIN


def estimate(record: dict, before: dict, after: dict) -> str:
    """How a quick grade is shown: "final" (nothing can change it), "preliminary" (its word, marked as an estimate,
    until the confirmation) or "pending" (a neutral mark and no words until the confirmation)."""
    if final(record, after):
        return "final"
    return "preliminary" if robust(record, before, after) else "pending"


@dataclass
class Confirmations:
    """How often the review's search changes a quick grade, and how often it turns good into bad or back."""
    confirmed: int = 0
    changed: int = 0
    flipped: int = 0
    shown_flips: int = 0

    def add(self, guess: str | None, shown: bool, cls: str | None) -> tuple[bool, bool]:
        changed = guess is not None and cls is not None and guess != cls
        flipped = changed and (guess in BAD) != (cls in BAD)
        self.confirmed += 1
        self.changed += changed
        self.flipped += flipped
        self.shown_flips += flipped and shown
        return changed, flipped


# ------------------------------------------------------------------ wording


def sentences(text: str, limit: int = 2) -> str:
    """The first ``limit`` sentences; move numbers such as ``3. Jxd5`` and checks such as ``Jxf7+.`` stay whole."""
    text = text.strip()
    parts, start = [], 0
    for end in SENTENCE.finditer(text):
        head = text[start:end.start()].split()
        if head and head[-1].rstrip(".").isdigit():
            continue
        parts.append(text[start:end.start() + 1].strip())
        start = end.end()
    parts.append(text[start:].strip())
    return " ".join(p for p in parts[:limit] if p)


def _line_boards(board: chess.Board, ucis: list[str]) -> list[chess.Board]:
    """The board before every move of the line and after its last one."""
    b = board.copy(stack=False)
    out = [b.copy(stack=False)]
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        b.push(move)
        out.append(b.copy(stack=False))
    return out


def _piece_words() -> dict[str, chess.PieceType]:
    words = {name: piece for piece, name in C.EN.items()}
    for piece, forms in C.CS.items():
        words.update({forms[0]: piece, forms[1]: piece})
    return words


PIECE_WORDS = _piece_words()
NAMED = re.compile(r"\b(" + "|".join(sorted(map(re.escape, PIECE_WORDS), key=len, reverse=True))
                   + r")\s+(?:na|z|on|from)\s+([a-h][1-8])\b", re.IGNORECASE)


def names_fit(text: str, boards: list[chess.Board]) -> bool:
    """Every piece the text names on a square ("jezdce na g4", "the knight from g1") stands there on one of
    ``boards``: the prompt's own board for a question or a hint, the boards along the line for a solution."""
    for word, square in NAMED.findall(text or ""):
        piece, at = PIECE_WORDS[word.lower()], chess.parse_square(square)
        if not any(b.piece_type_at(at) == piece for b in boards):
            return False
    return True


def _origin(board: chess.Board, ucis: list[str], square: int) -> int | None:
    """Where the piece standing on ``square`` after ``ucis`` stands on ``board`` (None for a promoted one)."""
    b = board.copy(stack=False)
    played = []
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        played.append((move, b.is_kingside_castling(move), b.is_queenside_castling(move)))
        b.push(move)
    for move, king_side, queen_side in reversed(played):
        rank = chess.square_rank(move.from_square)
        if (king_side or queen_side) and square == chess.square(5 if king_side else 3, rank):
            square = chess.square(7 if king_side else 0, rank)
        elif square == move.to_square:
            if move.promotion:
                return None
            square = move.from_square
    return square


def _clause(b: chess.Board, move: chess.Move, you: chess.Color, moved: set[int], last: int | None,
            lang: str) -> tuple[str, bool]:
    """One move in words, pieces named by where they stand; and whether it is forcing (a capture or a check)."""
    en = lang == "en"
    mine = b.turn == you
    forcing = b.is_capture(move) or b.gives_check(move)
    if b.is_castling(move):
        text = (("you castle" if mine else "your opponent castles") if en else
                ("uděláš rošádu" if mine else "soupeř udělá rošádu"))
    else:
        piece = b.piece_type_at(move.from_square)
        # Where it comes from only when it could be another piece of the same kind.
        origin = (chess.square_name(move.from_square)
                  if len(b.pieces(piece, b.turn)) > 1 and move.from_square not in moved else "")
        if en:
            owner = "your" if mine else "your opponent's"
            subject = f"{owner} {C.EN[piece]}" + (f" from {origin}" if origin else "")
        else:
            owner = "" if mine else ("soupeřův " if C.CS[piece][4] == "m" else "soupeřova ")
            subject = owner + C.CS[piece][0] + (f" z {origin}" if origin else "")
        if b.is_capture(move):
            square = C.capture_square(b, move)
            victim = b.piece_type_at(square)
            field = chess.square_name(square)
            if square == last:
                text = f"{subject} takes it" if en else f"{subject} {'ho' if C.CS[victim][4] == 'm' else 'ji'} vezme"
            elif en:
                text = f"{subject} takes {'the' if mine else 'your'} {C.EN[victim]} on {field}"
            else:
                theirs = "" if mine else ("tvého " if C.CS[victim][4] == "m" else "tvou ")
                text = f"{subject} vezme {theirs}{C.CS[victim][1]} na {field}"
        else:
            field = chess.square_name(move.to_square)
            text = f"{subject} goes to {field}" if en else f"{subject} jde na {field}"
        if move.promotion:
            text += f" and becomes a {C.EN[move.promotion]}" if en else f" a promění se v {C.CS[move.promotion][1]}"
    after = b.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        text += " and it's mate" if en else " a je to mat"
    elif after.is_check():
        text += " with check" if en else " se šachem"
    return text, forcing


MATE_ENDS = ("a je to mat", "and it's mate")


def _words(board: chess.Board, ucis: list[str], you: chess.Color, lang: str, mate: bool = False) -> str:
    """The line in words, with as little notation as possible. A mate in one is said as it is; anything longer is
    an example. A long mate names only its first move, a material line drops a quiet last move of the defender."""
    en = _en(lang)
    b = board.copy(stack=False)
    clauses: list[tuple[str, bool]] = []
    moved: set[int] = set()
    last = None
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        clauses.append(_clause(b, move, you, moved, last, lang))
        moved.add(move.to_square)
        last = move.to_square
        b.push(move)
    if not clauses:
        return ""
    if mate and len(clauses) > 3:
        ours = board.turn == you
        tail = ((", and your opponent can't stop the mate any more" if ours else ", and you can't stop the mate any more")
                if en else (" a soupeř se už matu neubrání" if ours else " a mat už neodvrátíš"))
        texts = [clauses[0][0] + tail]
    else:
        if not mate and len(clauses) > 1 and len(clauses) % 2 == 0 and not clauses[-1][1]:
            clauses = clauses[:-1]
        texts = [c[0] for c in clauses]
    body = texts[-1]
    if len(texts) > 1:
        joiner = ", " if texts[-1].endswith(MATE_ENDS) else (" and " if en else " a ")
        body = ", ".join(texts[:-1]) + joiner + body
    if mate and len(clauses) == 1:
        return body[0].upper() + body[1:] + "."
    return EXAMPLE[en] + body + "."


def _numbered(board: chess.Board, ucis: list[str], lang: str) -> tuple[str, list[str]]:
    b = board.copy(stack=False)
    out, sans = [], []
    for i, uci in enumerate(ucis):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        san = b.san(move)
        shown = san if lang == "en" else notation.to_czech(san)
        if b.turn == chess.WHITE:
            out.append(f"{b.fullmove_number}. {shown}")
        else:
            out.append(f"{b.fullmove_number}… {shown}" if i == 0 else shown)
        sans.append(san)
        b.push(move)
    return " ".join(out), sans


def _solution(board: chess.Board, ucis: list[str], lang: str, you: chess.Color | None = None, mate: bool = False,
              words: str = "") -> dict:
    """The solution in words (``text``) with its notation beside it (``line``). Words that name a piece where it
    does not stand fall back to the notation alone."""
    line, sans = _numbered(board, ucis, lang)
    moves = list(ucis[:len(sans)])
    text = words or _words(board, moves, board.turn if you is None else you, lang, mate)
    if not text or not names_fit(text, _line_boards(board, moves)):
        return {"text": EXAMPLE[_en(lang)] + line, "moves": moves, "san": sans, "fen": board.fen()}
    return {"text": text, "line": line, "moves": moves, "san": sans, "fen": board.fen()}


def _prompt(question: str, hint: str, generic: str, squares: list[int], board: chess.Board,
            solution: dict) -> dict | None:
    """A question about ``board`` with a hint and the solution. Everything a question or a hint names stands on
    the board the player is shown for it; a hint that names anything else becomes ``generic`` (no highlight)."""
    if not names_fit(question, [board]):
        return None
    if not names_fit(hint, [board]):
        hint, squares = generic, []
    shown = [chess.square_name(sq) for sq in dict.fromkeys(squares) if board.piece_at(sq) is not None]
    return {"question": question, "hint": hint, "hintSquares": shown, "solution": solution}


def _until_mate(board: chess.Board, pv: list[str], plies: int) -> list[str]:
    b = board.copy(stack=False)
    out = []
    for uci in pv[:plies]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        b.push(move)
        out.append(uci)
        if b.is_checkmate():
            break
    return out


def _until_gain(board: chess.Board, pv: list[str]) -> list[str]:
    """Up to the first capture of the side to move and the reply to it: two to four plies."""
    b = board.copy(stack=False)
    end = min(len(pv), SOLUTION_PLIES)
    for i, uci in enumerate(pv[:SOLUTION_PLIES]):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            end = i
            break
        if i % 2 == 0 and b.is_capture(move):
            end = min(len(pv), max(2, i + 2))
            break
        b.push(move)
    return list(pv[:end])


def _first_capture(board: chess.Board, pv: list[str]) -> tuple[int, int, chess.Board] | None:
    """The first piece the side to move takes in ``pv``: the move's index, the piece's square and the board just
    before the capture."""
    b = board.copy(stack=False)
    for i, uci in enumerate(pv[:SOLUTION_PLIES]):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            return None
        if i % 2 == 0 and b.is_capture(move):
            return i, C.capture_square(b, move), b
        b.push(move)
    return None


def _victim_at_start(board: chess.Board, line: list[str], capture: tuple[int, int, chess.Board] | None) -> int | None:
    """The square on the prompt's own board of the piece the line takes, when it already stands there: a hint
    names it there, not where it is taken."""
    if capture is None:
        return None
    i, square, before = capture
    origin = _origin(board, line[:i], square)
    if origin is None or board.piece_at(origin) != before.piece_at(square):
        return None
    return origin


def _piece_on(board: chess.Board, square: int, lang: str, mine: bool) -> str:
    piece = board.piece_type_at(square)
    field = chess.square_name(square)
    if lang == "en":
        return f"{'your' if mine else 'the'} {C.EN[piece]} on {field}"
    owner = ("svého " if C.CS[piece][4] == "m" else "svou ") if mine else ""
    return f"{owner}{C.CS[piece][1]} na {field}"


def _move_hint(board: chess.Board, move: chess.Move, lang: str, opponent: bool) -> str:
    piece = board.piece_type_at(move.from_square)
    check = board.gives_check(move)
    if lang == "en":
        kind = f"{C.EN[piece]} {'check' if check else 'move'}"
        return f"Look for your opponent's {kind}." if opponent else f"Start with a {kind}."
    kind = f"{'šachem' if check else 'tahem'} {INSTRUMENTAL[piece]}"
    return f"Soupeř mohl začít {kind}." if opponent else f"Začni {kind}."


def _missed_frame(cls: str, lang: str) -> str:
    """A note above a chance's question; a bad grade says enough by itself."""
    if cls in BAD:
        return ""
    return MISSED["more" if cls == "more" else "fine"][_en(lang)]


def _mate_prompt(record: dict, before: dict, lang: str) -> dict | None:
    board = chess.Board(before["fen"])
    n = record["missedMate"]
    line = _until_mate(board, before["lines"][0]["pv"], 2 * n - 1)
    if not line:
        return None
    first = chess.Move.from_uci(line[0])
    if lang == "en":
        question = f"Can you see the mate in {'one' if n == 1 else n} you had before your move?"
    else:
        question = f"Vidíš, jak šlo před tvým tahem dát mat {'jedním tahem' if n == 1 else f'do {n} tahů'}?"
    hint = _move_hint(board, first, lang, False)
    return _prompt(question, hint, hint, [first.from_square], board, _solution(board, line, lang, mate=True))


def _material_prompt(before: dict, lang: str) -> tuple[dict, str] | None:
    board = chess.Board(before["fen"])
    pv = before["lines"][0]["pv"]
    line = _until_gain(board, pv)
    if not line:
        return None
    first = chess.Move.from_uci(line[0])
    capture = _first_capture(board, line)
    target = capture[1] if capture else None
    origin = _victim_at_start(board, line, capture)
    generic = ("Podívej se, která soupeřova figura není krytá.",
               "Check which of your opponent's pieces is unprotected.")[_en(lang)]
    squares: list[int] = []
    if not board.is_capture(first) and motifs.forks(board, first):
        hint = ("Hledej tah, který napadne dvě figury najednou.", "Look for a move that attacks two pieces at once.")
        hint = hint[_en(lang)]
        squares = list(motifs.forks(board, first))[:2]
    elif origin is not None:
        where = _piece_on(board, origin, lang, False)
        hint = f"Look at {where}." if lang == "en" else f"Podívej se na {where}."
        squares = [origin]
    else:
        hint = generic
    theme = f"missed_material:{chess.square_name(target) if target is not None else line[0]}"
    prompt = _prompt(FIND_MATERIAL[_en(lang)], hint, generic, squares, board, _solution(board, line, lang))
    return (prompt, theme) if prompt else None


def _taken_cheaply(board: chess.Board, first: chess.Move, reply: str | None, lang: str
                   ) -> tuple[list[str], str] | None:
    """The game's own reply took the player's piece with a cheaper one where the engine's first move takes it, and
    a piece of the player could take back: the capture and the cheapest recapture, and what happened in words."""
    if not reply or not board.is_capture(first):
        return None
    take = chess.Move.from_uci(reply)
    if take not in board.legal_moves or not board.is_capture(take):
        return None
    square = C.capture_square(board, take)
    victim, taker = board.piece_type_at(square), board.piece_type_at(take.from_square)
    if (square != C.capture_square(board, first) or taker == chess.KING or victim is None
            or motifs.VALUES[taker] >= motifs.VALUES[victim]):
        return None
    taken = board.copy(stack=False)
    taken.push(take)
    backs = [m for m in taken.generate_legal_captures() if m.to_square == take.to_square]
    if not backs:
        return None
    back = min(backs, key=lambda m: motifs.VALUES[taken.piece_type_at(m.from_square)] or 100)
    defender = taken.piece_type_at(back.from_square)
    origin = chess.square_name(take.from_square)
    if lang == "en":
        text = (f"The {C.EN[taker]} from {origin} took your {C.EN[victim]}. Your {C.EN[defender]} did protect it, "
                f"but taking back would only win a {C.EN[taker]} for the {C.EN[victim]}.")
    else:
        took = "vzala" if C.CS[taker][4] == "f" else "vzal"
        kept = "kryla" if C.CS[defender][4] == "f" else "kryl"
        it = "ji" if C.CS[victim][4] == "f" else "ho"
        text = (f"{C.CS[taker][0].capitalize()} z {origin} {took} {C.CS[victim][1]}. "
                f"{C.CS[defender][0].capitalize()} {it} sice {kept}, ale po dobrání bys dostal za {C.CS[victim][1]} "
                f"jen {C.CS[taker][1]}.")
    return [take.uci(), back.uci()], text


def _reply_prompt(kind: str, after: dict, lang: str, reply: str | None = None) -> tuple[dict, str] | None:
    """What the move allows, from the opponent's best reply in the position after it. When the game's reply
    already took a piece cheaply, the solution tells what happened."""
    lines = after.get("lines") or []
    if not lines:
        return None
    board = chess.Board(after["fen"])
    you = not board.turn
    pv = lines[0]["pv"]
    first = chess.Move.from_uci(pv[0])
    theme = kind
    if kind == "allowed_mate":
        n = mate_for(after["eval"], color_name(board.turn)) or 3
        line = _until_mate(board, pv, 2 * n - 1)
        if not line:
            return None
        hint = generic = _move_hint(board, first, lang, True)
        squares = [first.from_square]
        solution = _solution(board, line, lang, you, mate=True)
    else:
        line = _until_gain(board, pv)
        if not line:
            return None
        if kind == "allowed_fork":
            marked = list(motifs.forks(board, first))[:2]
            # The forked pieces are the player's: the fork does not move them.
            squares = [sq for sq in marked if board.color_at(sq) == you]
        else:
            capture = (0, C.capture_square(board, first), board) if kind == "hanging_piece" and board.is_capture(first) \
                else _first_capture(board, line)
            marked = [capture[1]] if capture else []
            origin = _victim_at_start(board, line, capture)
            squares = [origin] if origin is not None else []
        names = [_piece_on(board, sq, lang, True) for sq in squares]
        generic = AFTER_YOURS[_en(lang)] + ("zkontroluj, které tvé figury nejsou kryté.",
                                            "check which of your pieces are unprotected.")[_en(lang)]
        if names:
            joined = (" and " if lang == "en" else " a ").join(names)
            hint = AFTER_YOURS[_en(lang)] + (f"look at {joined}." if lang == "en" else f"podívej se na {joined}.")
        else:
            hint = generic
        theme = f"{kind}:{','.join(chess.square_name(sq) for sq in marked)}"
        taken = _taken_cheaply(board, first, reply, lang) if kind in ("hanging_piece", "lost_material") else None
        solution = (_solution(board, taken[0], lang, you, words=taken[1]) if taken else
                    _solution(board, line, lang, you))
    prompt = _prompt(FIND_REPLY[_en(lang)], hint, generic, squares, board, solution)
    return (prompt, theme) if prompt else None


def _en_prise(board: chess.Board, square: chess.Square) -> bool:
    """A piece or pawn that is attacked and either undefended or attacked by something cheaper."""
    piece = board.piece_at(square)
    if piece is None or piece.piece_type == chess.KING:
        return False
    attackers = board.attackers(not piece.color, square)
    if not attackers:
        return False
    cheapest = min(motifs.VALUES[board.piece_type_at(a)] for a in attackers)
    return not board.attackers(piece.color, square) or cheapest < motifs.VALUES[piece.piece_type]


def _reply_captures(after: dict) -> bool:
    lines = after.get("lines") or []
    if not lines or not lines[0]["pv"]:
        return False
    return chess.Board(after["fen"]).is_capture(chess.Move.from_uci(lines[0]["pv"][0]))


def _exposure(board: chess.Board, take: chess.Move) -> str:
    """How the reply wins the piece: "unguarded" when nothing can take back, "cheaper" when a cheaper piece takes
    it and taking back still leaves a loss, "" otherwise."""
    square = C.capture_square(board, take)
    piece, taker = board.piece_type_at(square), board.piece_type_at(take.from_square)
    taken = board.copy(stack=False)
    taken.push(take)
    if not any(C.capture_square(taken, m) == square for m in taken.generate_legal_captures()):
        return "unguarded"
    return "cheaper" if motifs.VALUES[taker] < motifs.VALUES[piece] else ""


def _allowed_text(kind: str, before: dict, after: dict, lang: str) -> str:
    """The one sentence about what the move allows; it never names the reply. "Unprotected" is said only when
    nothing can take back, a piece that a cheaper one can take is told apart."""
    en = _en(lang)
    if kind in ("hanging_piece", "lost_material") and _reply_captures(after):
        board = chess.Board(after["fen"])
        take = chess.Move.from_uci(after["lines"][0]["pv"][0])
        square = C.capture_square(board, take)
        prior = chess.Board(before["fen"])
        if prior.piece_at(square) == board.piece_at(square) and _en_prise(prior, square):
            return IGNORED_THREAT[en]
        exposure = _exposure(board, take)
        if exposure == "unguarded":
            return (HANGING_PAWN if board.piece_type_at(square) == chess.PAWN else ALLOWED["hanging_piece"])[en]
        if exposure == "cheaper":
            return CHEAPER[en]
    return ALLOWED["lost_material" if kind == "hanging_piece" else kind][en]


def _lost_too(after: dict, change: dict, lang: str) -> str:
    """Beside a missed mate: the piece the move also loses, when the reply takes it and the material stays lost.
    Said without "now": the bot may or may not have taken it yet. It stands alone above the question."""
    if change.get("played", 0) > -2 or not _reply_captures(after):
        return ""
    board = chess.Board(after["fen"])
    take = chess.Move.from_uci(after["lines"][0]["pv"][0])
    square = C.capture_square(board, take)
    piece = board.piece_type_at(square)
    if piece is None or motifs.VALUES[piece] < 3:
        return ""
    field = chess.square_name(square)
    if lang == "en":
        return f"This move loses your {C.EN[piece]} on {field}."
    return f"Tímhle tahem přicházíš o {C.CS[piece][1]} na {field}."


# ------------------------------------------------------------------ what to say


@dataclass
class Moment:
    kind: str = ""  # "major", "light" or "" (grade only)
    urgent: bool = False
    text: str = ""
    prompt: dict | None = None
    theme: str = ""


def _lesson(analysis: dict, ply: int, lang: str) -> teaching.Lesson | None:
    try:
        return teaching.card(analysis, ply, lang)
    except Exception:  # noqa: BLE001 - the grade stands without a sentence
        log.warning("live lesson failed at ply %d", ply, exc_info=True)
        return None


def moment(record: dict, positions: list[dict], earlier: list[dict], lang: str, reply: str | None = None) -> Moment:
    """Whether this move deserves words at all, and which: a question for chances and tactics, otherwise the
    verified point of the move card, cut to two sentences. ``reply`` is the opponent's answer when the game
    already has it: a solution may then tell what really happened."""
    ply = record["ply"]
    before, after = positions[ply], positions[ply + 1]
    cls, reasons = record["cls"], record["reasons"]
    change = record.get("materialChange") or {"played": 0, "best": 0}
    en = _en(lang)
    missed_mate = record["missedMate"] if record["missedMate"] and record["missedMate"] <= CHANCE_MATE_MAX else None
    allowed_mate = "allowed_mate" in reasons and mate_for(after["eval"], other(record["color"]))
    tactic = next((t for t in TACTICS if t in reasons), None) if cls in ("inaccuracy", "mistake", "blunder") else None
    if tactic is None and not reasons and cls in ("mistake", "blunder") and change["played"] < 0 \
            and _reply_captures(after):
        # The review names no motif for a lost pawn, but the card would give the capture away.
        tactic = "lost_material"
    material = record["best"] is not None and before.get("lines") and (
        "missed_material" in reasons or ("material" in record.get("chances", []) and change["best"] - change["played"] >= 2))
    heavy = cls == "blunder" or change["played"] <= -3

    if allowed_mate:
        built = _reply_prompt("allowed_mate", after, lang)
        if built:
            return Moment("major", True, ALLOWED["allowed_mate"][en], built[0], built[1])
    if missed_mate and before.get("lines"):
        prompt = _mate_prompt(record, before, lang)
        if prompt:
            return Moment("major", missed_mate == 1 or heavy, _lost_too(after, change, lang) or _missed_frame(cls, lang),
                          prompt, "missed_mate")
    if tactic:
        built = _reply_prompt(tactic, after, lang, reply)
        if built:
            kind = "light" if cls == "inaccuracy" else "major"
            return Moment(kind, kind == "major", _allowed_text(tactic, before, after, lang), built[0], built[1])
    if material:
        built = _material_prompt(before, lang)
        if built:
            return Moment("major", heavy, _missed_frame(cls, lang), built[0], built[1])

    weight = ""
    if cls in MAJOR or missed_mate or allowed_mate:
        weight = "major"
    elif cls in ("great", "brilliant") or (cls == "inaccuracy" and reasons):
        weight = "light"
    if not weight and cls != "inaccuracy":
        return Moment()
    card = _lesson({"positions": positions, "moves": earlier + [record]}, ply, lang)
    if card is None:
        return Moment()
    if not weight:
        if not card.theme:
            return Moment()
        weight = "light"
    text = sentences(card.point)
    if cls in PRAISE:
        text = f"{PRAISE[cls][en]} {sentences(card.point, 1)}".strip()
    if not text:
        return Moment()
    return Moment(weight, weight == "major" and heavy, text, None, card.theme or (cls if weight == "light" else ""))


def history(positions: list[dict], ply: int, items: dict) -> list[Spoken]:
    """Comments already spoken on the player's earlier moves of this game, oldest first."""
    out = []
    own = 0
    for i in range(ply):
        if positions[i]["played"]["by"] != "human":
            continue
        item = known(items, positions, i)
        if item and item.get("kind") in ("major", "light"):
            out.append(Spoken(own, item["kind"], item.get("theme") or ""))
        own += 1
    return out


def speaks(m: Moment, own: int, spoken: list[Spoken]) -> bool:
    """Major moments speak; light ones at most once per three own moves. The same situation is not described
    twice in a row unless it is urgent (a mate or a heavy loss)."""
    if not m.kind or not (m.text or m.prompt):
        return False
    if m.urgent:
        return True
    last = spoken[-1] if spoken else None
    if last and m.theme and last.theme == m.theme and own - last.own <= REPEAT_WINDOW:
        return False
    if m.kind == "light":
        light = next((s for s in reversed(spoken) if s.kind == "light"), None)
        if light and own - light.own < LIGHT_EVERY:
            return False
    return True


def own_index(positions: list[dict], ply: int) -> int:
    return sum(1 for p in positions[:ply] if p["played"]["by"] == "human")


def trimmed_lines(lines: list[dict]) -> list[dict]:
    return [{"uci": ln["uci"], "cp": ln["cp"], "mate": ln["mate"], "wdl": list(ln["wdl"])} for ln in lines]
