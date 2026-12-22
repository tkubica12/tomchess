"""Live grade and short comment after the player's move in a training game, without a language model.

The grade comes from :func:`classify.classify_move`, the review's own rules, on quick engine searches of the
positions before and after the move. The text is either verified prose from :func:`teaching.card` or a fixed
sentence below, and appears only at moments worth interrupting the game for. Missed chances and tactics the move
allows are not revealed at once: the player gets a question first, then a hint and a solution on request.
Alternatives are always examples ("for example"): a quick search and the deeper review can prefer other moves.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import chess

from ..analysis import motifs, openings
from ..analysis.classify import (BAD, BEST_EPS, BLUNDER, BOOK_MAX_PLY, CHANCE_MATE_MAX, EXCELLENT, INACCURACY,
                                 MISTAKE, classify_move, ep, mate_for, other)
from ..analysis.evaluate import _terminal, line_dict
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
# A loss this close to a grade boundary, or a search this shallow, makes the grade tentative.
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


async def evaluate_deep(engines, board: chess.Board, move: chess.Move, depth: int, max_time_s: float
                        ) -> tuple[dict, dict]:
    """The review's own search of both positions: same depth, time and number of lines, and no extra line for the
    played move. A grade confirmed with it does not change when the review comes."""
    async def at(b: chess.Board) -> dict:
        if b.is_game_over(claim_draw=False):
            return {"eval": _terminal(b), "lines": []}
        found = await engines.deep_eval(b, depth=depth, max_time_s=max_time_s,
                                        multipv=min(REVIEW_LINES, b.legal_moves.count()))
        lines = [line_dict(b, ln) for ln in found if ln.pv]
        if not lines:
            raise RuntimeError("no engine line")
        return {"eval": _score(lines[0]), "lines": lines}

    after = board.copy(stack=False)
    after.push(move)
    return await at(board), await at(after)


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


def _book_until(positions: list[dict], ply: int, items: dict) -> list[bool]:
    """``[i]``: the review would grade every move up to ``i`` as book (it needs an unbroken book line)."""
    standard = positions[0]["fen"] == chess.STARTING_FEN
    out, book = [], standard
    for i in range(ply):
        item = known(items, positions, i)
        book = (book and i < BOOK_MAX_PLY and openings.in_book(chess.Board(positions[i + 1]["fen"]))
                and (item is None or item.get("cls") == "book"))
        out.append(book)
    return out


def _opponent_loss(positions: list[dict], ply: int, items: dict) -> float:
    """What the opponent's last move cost, from the position before it saved with the player's previous move."""
    if ply < 2:
        return 0.0
    item = known(items, positions, ply - 2)
    if not item or item.get("afterFen") != positions[ply - 1]["fen"] or not item.get("afterEval"):
        return 0.0
    color = positions[ply - 1]["turn"]
    uci = positions[ply - 1]["played"]["uci"]
    same = next((ln for ln in item.get("afterLines") or [] if ln.get("uci") == uci), None)
    return round(max(0.0, ep(item["afterEval"], color) - ep(same or positions[ply]["eval"], color)), 4)


def _capture(position: dict) -> int | None:
    board = chess.Board(position["fen"])
    move = chess.Move.from_uci(position["played"]["uci"])
    return move.to_square if board.is_capture(move) else None


def grade(positions: list[dict], ply: int, items: dict) -> tuple[dict, list[dict]]:
    """The review's record of the move ``ply`` and minimal records of the moves before it."""
    book = _book_until(positions, ply, items)
    earlier: list[dict] = []
    for i in range(ply):
        pos = positions[i]
        item = known(items, positions, i)
        cls, loss = ("book" if book[i] else "best"), 0.0
        if i == ply - 1:
            loss = _opponent_loss(positions, ply, items)
            cls = "book" if book[i] and loss < MISTAKE else "best"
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


def tentative(record: dict, before: dict, after: dict) -> bool:
    """Close to a grade boundary, or searched too shallow to be sure. A move equal to the engine's first choice,
    a book move and a found technique stay firm."""
    if record["forced"] or record["cls"] in ("book", "brilliant", "great"):
        return False
    lines = before.get("lines") or []
    if lines and lines[0]["uci"] == record["uci"]:
        # The first choice by a hair: a deeper search may prefer the other move.
        color = record.get("color") or ""
        return len(lines) >= 2 and bool(color) and ep(lines[0], color) - ep(lines[1], color) < EXCELLENT
    depths = [ln.get("depth") or 0 for ln in lines[:1] + (after.get("lines") or [])[:1]]
    if any(0 < d < SHALLOW_DEPTH for d in depths):
        return True
    loss = record["loss"]
    bounds = [b for b in (BEST_EPS, EXCELLENT, INACCURACY, MISTAKE, BLUNDER) if not (record["cls"] == "miss" and b == BLUNDER)]
    # Half the boundary for the two small ones: a move that lost nothing is not "nearly excellent".
    return any(abs(loss - b) <= min(MARGIN, b / 2) for b in bounds)


def unsure_sign(record: dict, before: dict, after: dict) -> bool:
    """A tentative grade that the review's search could turn from good to bad or back: a shallow search, or a loss
    near the inaccuracy boundary. Its words wait for the confirmation; a sure sign may speak at once."""
    if not tentative(record, before, after):
        return False
    lines = (before.get("lines") or [])[:1] + (after.get("lines") or [])[:1]
    if any(0 < (ln.get("depth") or 0) < SHALLOW_DEPTH for ln in lines):
        return True
    return abs(record["loss"] - INACCURACY) <= MARGIN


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


def _solution(board: chess.Board, ucis: list[str], lang: str) -> dict:
    text, sans = _numbered(board, ucis, lang)
    return {"text": EXAMPLE[_en(lang)] + text, "moves": list(ucis[:len(sans)]), "san": sans, "fen": board.fen()}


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


def _first_capture(board: chess.Board, pv: list[str]) -> tuple[int, chess.Board] | None:
    """The first piece the side to move takes in ``pv``: its square and the board just before the capture."""
    b = board.copy(stack=False)
    for i, uci in enumerate(pv[:SOLUTION_PLIES]):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            return None
        if i % 2 == 0 and b.is_capture(move):
            return C.capture_square(b, move), b
        b.push(move)
    return None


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
    return {"question": question, "hint": _move_hint(board, first, lang, False), "solution": _solution(board, line, lang)}


def _material_prompt(before: dict, lang: str) -> tuple[dict, str] | None:
    board = chess.Board(before["fen"])
    pv = before["lines"][0]["pv"]
    line = _until_gain(board, pv)
    if not line:
        return None
    first = chess.Move.from_uci(line[0])
    capture = _first_capture(board, line)
    target = capture[0] if capture else None
    if not board.is_capture(first) and motifs.forks(board, first):
        hint = ("Hledej tah, který napadne dvě figury najednou.", "Look for a move that attacks two pieces at once.")
        hint = hint[_en(lang)]
    elif capture:
        where = _piece_on(capture[1], target, lang, False)
        hint = f"Look at {where}." if lang == "en" else f"Podívej se na {where}."
    else:
        hint = ("Podívej se, která soupeřova figura není krytá.",
                "Check which of your opponent's pieces is unprotected.")[_en(lang)]
    theme = f"missed_material:{chess.square_name(target) if target is not None else line[0]}"
    return {"question": FIND_MATERIAL[_en(lang)], "hint": hint, "solution": _solution(board, line, lang)}, theme


def _reply_prompt(kind: str, after: dict, lang: str) -> tuple[dict, str] | None:
    """What the move allows, from the opponent's best reply in the position after it."""
    lines = after.get("lines") or []
    if not lines:
        return None
    board = chess.Board(after["fen"])
    pv = lines[0]["pv"]
    first = chess.Move.from_uci(pv[0])
    theme = kind
    if kind == "allowed_mate":
        n = mate_for(after["eval"], color_name(board.turn)) or 3
        line = _until_mate(board, pv, 2 * n - 1)
        hint = _move_hint(board, first, lang, True)
    else:
        line = _until_gain(board, pv)
        if kind == "allowed_fork":
            squares = list(motifs.forks(board, first))[:2]
            b = board.copy(stack=False)
            b.push(first)
            names = [_piece_on(b, sq, lang, True) for sq in squares]
        else:
            capture = (C.capture_square(board, first), board) if kind == "hanging_piece" and board.is_capture(first) \
                else _first_capture(board, line)
            squares = [capture[0]] if capture else []
            names = [_piece_on(capture[1], capture[0], lang, True)] if capture else []
        if names:
            joined = (" and " if lang == "en" else " a ").join(names)
            hint = f"look at {joined}." if lang == "en" else f"podívej se na {joined}."
        else:
            hint = ("zkontroluj, které tvé figury nejsou kryté.", "check which of your pieces are unprotected.")[_en(lang)]
        hint = AFTER_YOURS[_en(lang)] + hint
        theme = f"{kind}:{','.join(chess.square_name(sq) for sq in squares)}"
    if not line:
        return None
    return {"question": FIND_REPLY[_en(lang)], "hint": hint, "solution": _solution(board, line, lang)}, theme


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
    Said without "now": the bot may or may not have taken it yet."""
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
        return f"On top of that, this move loses your {C.EN[piece]} on {field}."
    return f"Navíc tímhle tahem přicházíš o {C.CS[piece][1]} na {field}."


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


def moment(record: dict, positions: list[dict], earlier: list[dict], lang: str) -> Moment:
    """Whether this move deserves words at all, and which: a question for chances and tactics, otherwise the
    verified point of the move card, cut to two sentences."""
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
        built = _reply_prompt(tactic, after, lang)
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
