"""Named techniques for move cards, each verified on the board (and by an engine line where it says so).

``extras`` returns at most two short sentences that a card does not already say: the technique of the
played move, the technique the opponent's best reply would use, the technique and forced reply behind the
better move, a defender the move walked away from, a move doing two jobs at once, and an attack that was not
prepared.

Every sentence is written for one board: the real one after the played move (present tense, "teď"/"now"
allowed), the real one after a reply that was played (past tense) or a line that was not played (conditional,
"by"/"would"). Nothing is said about a position after a move that ended the game.
"""

from __future__ import annotations

import re

import chess

from ..analysis import insight, motifs
from ..analysis.classify import BAD
from . import claims as C
from .notation import to_czech

FAMILIES = {
    "pin": re.compile(r"vazb|váže|\bpin", re.I),
    "skewer": re.compile(r"napíchn|skewer", re.I),
    "discovered": re.compile(r"odtažn|discovered", re.I),
    "discovered_check": re.compile(r"odtažn|discovered", re.I),
    "double_check": re.compile(r"dvojit\w* šach|double check", re.I),
    "remove_defender": re.compile(r"obránce|defender", re.I),
    "castling": re.compile(r"rošád|castl", re.I),
    "trapped": re.compile(r"chycen|trapped|nemá kam", re.I),
    "fork": re.compile(r"vidlič|fork|dvojí útok|double attack", re.I),
    "pawn_fork": re.compile(r"vidlič|fork|dvojí útok|double attack", re.I),
    "forced": re.compile(r"jinou možnost|no other|no choice|musel|must", re.I),
    "two": re.compile(r"dvě výhody|two jobs", re.I),
    "abandoned": re.compile(r"\bkryl[ao]?\b|přestal\w* krýt|\bguarded\b|was guarding|stopped guarding|no longer guard",
                            re.I),
    "diagonal": re.compile(r"diagonál|diagonal", re.I),
    "unprepared": re.compile(r"vyloženě chyb|předčasn|not exactly a mistake|premature", re.I),
}
# Techniques that only count when the engine's line shows them winning something (or mating).
NEEDS_LINE = ("pin", "skewer", "discovered", "remove_defender")
# How far a line is followed to see a technique pay off.
LINE_PLIES = 8


def _name(board: chess.Board, square: int, en: bool, obj: bool = False) -> str:
    piece = board.piece_type_at(square)
    noun = C.EN[piece] if en else C.CS[piece][int(obj)]
    return f"the {noun} on {chess.square_name(square)}" if en else f"{noun} na {chess.square_name(square)}"


def _male(board: chess.Board, square: int) -> bool:
    return C.CS[board.piece_type_at(square)][4] == "m"


def _past(board: chess.Board, square: int, stem: str) -> str:
    """A Czech past participle agreeing with the piece on ``square`` ("vázal" / "vázala", "přišel" / "přišla")."""
    if _male(board, square):
        return stem
    return stem[:-2] + "la" if stem.endswith("šel") else stem + "a"


def _san(board: chess.Board, move: chess.Move, en: bool) -> str:
    san = board.san(move)
    return san if en else to_czech(san)


def _owner(board: chess.Board, square: int, mine: bool, en: bool, obj: bool = False) -> str:
    """"Tvůj střelec na b2" / "soupeřovu dámu na h5" / "your opponent’s bishop on b2"."""
    piece = board.piece_type_at(square)
    where = chess.square_name(square)
    if en:
        return f"{'your' if mine else 'your opponent’s'} {C.EN[piece]} on {where}"
    male = C.CS[piece][4] == "m"
    if obj:
        owner = ("tvého" if male else "tvou") if mine else ("soupeřova" if male else "soupeřovu")
    else:
        owner = ("tvůj" if male else "tvoje") if mine else ("soupeřův" if male else "soupeřova")
    return f"{owner} {C.CS[piece][int(obj)]} na {where}"


LABELS = {
    "pin": ("pin", "vazba", "vazbu"),
    "skewer": ("skewer", "napíchnutí", "napíchnutí"),
    "discovered": ("discovered attack", "odtažný útok", "odtažný útok"),
    "discovered_check": ("discovered check", "odtažný šach", "odtažný šach"),
    "double_check": ("double check", "dvojitý šach", "dvojitý šach"),
    "remove_defender": ("removal of the defender", "odstranění obránce", "odstranění obránce"),
}


def _axis(pinner: int, king: int, en: bool) -> str:
    """The line a pinned piece may still move along, as the object of "leave"."""
    if chess.square_file(pinner) == chess.square_file(king):
        f = chess.FILE_NAMES[chess.square_file(king)]
        return f"the {f}-file" if en else f"sloupec {f}"
    if chess.square_rank(pinner) == chess.square_rank(king):
        r = chess.square_rank(king) + 1
        return f"rank {r}" if en else f"{r}. řadu"
    return "the diagonal" if en else "diagonálu"


def _slides_along(piece: int, pinner: int, king: int) -> bool:
    straight = chess.square_file(pinner) == chess.square_file(king) or chess.square_rank(pinner) == chess.square_rank(king)
    return piece == chess.QUEEN or piece == (chess.ROOK if straight else chess.BISHOP)


def technique(after: chess.Board, tech: insight.Technique, en: bool, tense: str = "present") -> str:
    """What ``tech`` does on the board after the move that created it (no label).

    ``tense`` is ``present`` for the real position, ``past`` for a reply that was played and ``would`` for a
    line that was not played.
    """
    kind, sq = tech.kind, tech.piece
    past, would = tense == "past", tense == "would"
    if kind == "pin":
        pinned, behind = tech.targets
        pinner, victim = _name(after, sq, en), _name(after, pinned, en)
        if after.piece_type_at(behind) == chess.KING:
            king = chess.square_name(behind)
            if _slides_along(after.piece_type_at(pinned), sq, behind):
                axis = _axis(sq, behind, en)
                if en:
                    verb = "pinned" if past else "would pin" if would else "pins"
                    can = "could not" if past or would else "cannot"
                    return f"{pinner} {verb} {victim} to the king on {king}, so it {can} leave {axis} without exposing the king."
                verb = _past(after, sq, "vázal") if past else "by " + _past(after, sq, "vázal") if would else "váže"
                rest = ("ta figura nesměla" if past else "by ta figura nesměla" if would else "ta figura nesmí")
                return (f"{pinner} {verb} {_name(after, pinned, en, True)} ke králi na {king}, takže {rest} opustit {axis}, "
                        "jinak by odkryla krále.")
            if en:
                verb = "pinned" if past else "would pin" if would else "pins"
                can = "could not" if past or would else "cannot"
                return f"{pinner} {verb} {victim} to the king on {king}, so it {can} move at all without exposing the king."
            verb = _past(after, sq, "vázal") if past else "by " + _past(after, sq, "vázal") if would else "váže"
            rest = ("se ta figura nemohla" if past else "by se ta figura nemohla" if would else "se ta figura nemůže")
            return (f"{pinner} {verb} {_name(after, pinned, en, True)} ke králi na {king}, takže {rest} vůbec pohnout, "
                    "jinak by odkryla krále.")
        noun = C.CS[after.piece_type_at(sq)][0]
        could = "mohl" if _male(after, sq) else "mohla"
        if en:
            verb = "pinned" if past else "would pin" if would else "pins"
            return f"{pinner} {verb} {victim}; if it moved away, {_name(after, behind, en)} could be taken."
        verb = _past(after, sq, "vázal") if past else "by " + _past(after, sq, "vázal") if would else "váže"
        return (f"{pinner} {verb} {_name(after, pinned, en, True)}. Kdyby ta figura uhnula, {noun} by {could} vzít "
                f"{_name(after, behind, en, True)}.")
    if kind == "skewer":
        front, behind = tech.targets
        rear = _name(after, behind, en)
        came = _past(after, behind, "přišel")
        if after.piece_type_at(front) == chess.KING:
            if en:
                if past:
                    return f"{_name(after, sq, en)} gave check, and once the king moved, {rear} behind it could be taken."
                if would:
                    return f"{_name(after, sq, en)} would give check, and once the king moved, {rear} behind it could be taken."
                return f"{_name(after, sq, en)} gives check, and once the king moves, {rear} behind it can be taken."
            if past:
                return f"{_name(after, sq, en)} {_past(after, sq, 'dával')} šach, a když král uhnul, {came} na řadu {rear} za ním."
            if would:
                return (f"{_name(after, sq, en)} by {_past(after, sq, 'dával')} šach, a až by král uhnul, {came} by na řadu "
                        f"{rear} za ním.")
            return f"{_name(after, sq, en)} dává šach, a až král uhne, přijde na řadu {rear} za ním."
        if en:
            if past:
                return f"{_name(after, sq, en)} attacked {_name(after, front, en)}; once it moved away, {rear} behind it could be taken."
            if would:
                return f"{_name(after, sq, en)} would attack {_name(after, front, en)}; if it moved away, {rear} behind it could be taken."
            return f"{_name(after, sq, en)} attacks {_name(after, front, en)}; if it moves away, {rear} behind it can be taken."
        target = _name(after, front, en, True)
        if past:
            return f"{_name(after, sq, en)} {_past(after, sq, 'napadal')} {target}, a když ta figura uhnula, {came} na řadu {rear} za ní."
        if would:
            return (f"{_name(after, sq, en)} by {_past(after, sq, 'napadal')} {target}, a kdyby ta figura uhnula, {came} by na "
                    f"řadu {rear} za ní.")
        return f"{_name(after, sq, en)} napadá {target}, a když ta figura uhne, přijde na řadu {rear} za ní."
    if kind in ("discovered", "discovered_check"):
        rel = "který" if _male(after, sq) else "která"
        if kind == "discovered_check":
            if en:
                return {"past": f"the move uncovered {_name(after, sq, en)}, which gave check.",
                        "would": f"the move would uncover {_name(after, sq, en)}, which would give check."}.get(
                    tense, f"the move uncovers {_name(after, sq, en)}, which gives check.")
            return {"past": f"tah odkryl {_name(after, sq, en, True)}, {rel} {_past(after, sq, 'dával')} šach.",
                    "would": f"tah by odkryl {_name(after, sq, en, True)}, {rel} by {_past(after, sq, 'dával')} šach."}.get(
                tense, f"tah odkrývá {_name(after, sq, en, True)}, {rel} dává šach.")
        targets = (" and " if en else " i ").join(_name(after, t, en, True) for t in tech.targets[:2])
        if en:
            return {"past": f"the move uncovered {_name(after, sq, en)}, which attacked {targets}.",
                    "would": f"the move would uncover {_name(after, sq, en)}, which would attack {targets}."}.get(
                tense, f"the move uncovers {_name(after, sq, en)}, which attacks {targets}.")
        return {"past": f"tah odkryl {_name(after, sq, en, True)}, {rel} {_past(after, sq, 'napadal')} {targets}.",
                "would": f"tah by odkryl {_name(after, sq, en, True)}, {rel} by {_past(after, sq, 'napadal')} {targets}."}.get(
            tense, f"tah odkrývá {_name(after, sq, en, True)}, {rel} napadá {targets}.")
    if kind == "double_check":
        if en:
            return {"past": "the king had to move, because two attackers could not be blocked or taken at once.",
                    "would": "the king would have to move, because two attackers could not be blocked or taken at once."}.get(
                tense, "the king has to move, because two attackers cannot be blocked or taken at once.")
        return {"past": "král musel uhnout, protože dva útočníky nešlo najednou zakrýt ani vzít.",
                "would": "král by musel uhnout, protože dva útočníky by nešlo najednou zakrýt ani vzít."}.get(
            tense, "král musí uhnout, protože dva útočníky nejde najednou zakrýt ani vzít.")
    if kind == "remove_defender":
        target = tech.targets[0]
        bare = not after.attackers(after.color_at(target), target)
        rel = "který" if _male(after, target) else "která"
        if en:
            state = "unprotected" if bare else "short of protection"
            return {"past": f"the captured piece was guarding {_name(after, target, en)}, which was then left {state}.",
                    "would": f"the captured piece was guarding {_name(after, target, en)}, which would then be {state}."}.get(
                tense, f"the captured piece was guarding {_name(after, target, en)}, which is now {state}.")
        obj = _name(after, target, en, True)
        if tense == "present":
            return (f"sebraná figura kryla {obj}. Teď je {_name(after, target, en)} bez ochrany." if bare else
                    f"sebraná figura kryla {obj}. Teď {_name(after, target, en)} nemá dost ochrany.")
        if past:
            return (f"sebraná figura kryla {obj}, {rel} tím {_past(after, target, 'zůstal')} bez ochrany." if bare else
                    f"sebraná figura kryla {obj}, {rel} tím {_past(after, target, 'ztratil')} dostatečnou ochranu.")
        return (f"sebraná figura kryla {obj}, {rel} by pak {_past(after, target, 'zůstal')} bez ochrany." if bare else
                f"sebraná figura kryla {obj}, {rel} by pak {_past(after, target, 'neměl')} dost ochrany.")
    return ""


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _line_end(board: chess.Board, pv: list[str] | None, plies: int = LINE_PLIES) -> chess.Board:
    b = board.copy(stack=False)
    for uci in (pv or [])[:plies]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        b.push(move)
        if b.is_game_over():
            break
    return b


def _mates(board: chess.Board, pv: list[str] | None, mover: chess.Color, plies: int = LINE_PLIES) -> bool:
    end = _line_end(board, pv, plies)
    return end.is_checkmate() and end.turn != mover


def _confirmed(board: chess.Board, move: chess.Move, pv: list[str] | None, need: int = 2) -> bool:
    """The move followed by the engine's line wins material for the mover (counted from before the move,
    so a capture that is simply taken back gains nothing) or mates."""
    if not pv:
        return False
    after = board.copy(stack=False)
    after.push(move)
    line = [move.uci(), *pv]
    return motifs.settled_change(board, line, board.turn, plies=5) >= need or _mates(after, pv, board.turn)


def _wins_piece(after: chess.Board, pv: list[str] | None, mover: chess.Color, square: int,
                plies: int = LINE_PLIES) -> bool:
    """``mover`` captures the piece now standing on ``square`` (followed if it moves) in the line."""
    b = after.copy(stack=False)
    for uci in (pv or [])[:plies]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            return False
        if b.turn == mover and b.is_capture(move) and insight.capture_square(b, move) == square:
            return True
        if b.turn != mover and move.from_square == square:
            square = move.to_square
        b.push(move)
    return False


def _holds(board: chess.Board, move: chess.Move, tech: insight.Technique, pv: list[str] | None) -> bool:
    """A technique that promises a gain is only named when the engine's line shows that gain."""
    if tech.kind not in NEEDS_LINE:
        return True
    if not _confirmed(board, move, pv):
        return False
    after = board.copy(stack=False)
    after.push(move)
    mover = board.turn
    if tech.kind == "skewer":
        front, behind = tech.targets
        if after.piece_type_at(front) == chess.KING and not insight.forced_king_move(after):
            return False
        return _wins_piece(after, pv, mover, behind)
    if tech.kind == "remove_defender":
        return _wins_piece(after, pv, mover, tech.targets[0])
    if tech.kind == "pin":
        pinned, behind = tech.targets
        return _wins_piece(after, pv, mover, pinned) or (
            after.piece_type_at(behind) != chess.KING and _wins_piece(after, pv, mover, behind))
    if tech.kind == "discovered":
        return any(_wins_piece(after, pv, mover, t) for t in tech.targets)
    return True


def _castling(blocked: list[str], mover_human: bool, en: bool, would: bool = False, past: bool = False) -> str:
    """A lost castling right (``["all"]``: a check only a king move answers). Temporary blocks are worded by
    ``_paused``."""
    if blocked != ["all"]:
        return ""
    if en:
        who = "your opponent" if mover_human else "you"
        if past:
            return f"{_cap(who)} had to answer the check with a king move and lost the right to castle."
        verb = "would have" if would else ("has" if mover_human else "have")
        lose = "lose" if would else ("loses" if mover_human else "lose")
        return f"{_cap(who)} {verb} to answer the check with a king move and {'would ' if would else ''}{lose} the right to castle."
    if past:
        return ("Soupeř musel na šach odpovědět tahem krále, a tím přišel o rošádu." if mover_human else
                "Na šach jsi musel odpovědět tahem krále, a tím jsi přišel o rošádu.")
    if would:
        return ("soupeř by musel na šach odpovědět tahem krále a přišel by o rošádu." if mover_human else
                "na šach bys musel odpovědět tahem krále a přišel bys o rošádu.")
    return ("Soupeř musí na šach odpovědět tahem krále, a tím přijde o rošádu." if mover_human else
            "Na šach musíš odpovědět tahem krále, a tím přijdeš o rošádu.")


def _paused(board: chess.Board, move: chess.Move, guard: dict[str, list[int]], pv: list[str] | None,
            mover_human: bool, en: bool, played: str | None = None) -> str:
    """A transit square the move attacks right now: castling is only paused, the right stays.

    Said only for the real position, and only when neither the engine's next move nor the move played next
    lifts the block (or the right) at once.
    """
    if not guard or not pv:
        return ""
    after = board.copy(stack=False)
    after.push(move)
    mover, them = board.turn, not board.turn
    laters = []
    for uci in dict.fromkeys(u for u in (pv[0], played) if u):
        reply = chess.Move.from_uci(uci)
        if reply not in after.legal_moves:
            return ""
        later = after.copy(stack=False)
        later.push(reply)
        laters.append(later)

    def lasts(later: chess.Board, side: str, square: int, guard_sq: int) -> bool:
        right = later.has_kingside_castling_rights(them) if side == "king" else later.has_queenside_castling_rights(them)
        return right and later.is_attacked_by(mover, square) and later.piece_at(guard_sq) == after.piece_at(guard_sq)

    for side, squares in guard.items():
        for square in squares:
            guards = list(after.attackers(mover, square))
            if not guards:
                continue
            guard_sq = move.to_square if move.to_square in guards else guards[0]
            if not all(lasts(later, side, square, guard_sq) for later in laters):
                continue
            where = chess.square_name(square)
            piece = _cap(_owner(after, guard_sq, mover_human, en))
            if en:
                side_en = "kingside" if side == "king" else "queenside"
                who = "your opponent cannot" if mover_human else "you cannot"
                return f"{piece} now covers {where}, so {who} castle {side_en} for the moment."
            kind = "krátkou" if side == "king" else "dlouhou"
            who = "soupeř zatím nemůže" if mover_human else "zatím nemůžeš"
            return f"{piece} teď hlídá pole {where}, takže {who} udělat {kind} rošádu."
    return ""


def _trapped(after: chess.Board, square: int, line: dict | None, mover: chess.Color, en: bool,
             tense: str = "present") -> str:
    """A trapped piece only when the engine's line confirms the material is won."""
    if not line or not line.get("pv"):
        return ""
    gain = motifs.settled_change(after, line["pv"], mover)
    if gain < max(2, motifs.VALUES[after.piece_type_at(square)] - 1) or not _wins_piece(after, line["pv"], mover, square):
        return ""
    piece = _name(after, square, en)
    if en:
        return {"past": f"{piece} had no safe square left, and Stockfish’s line won it.",
                "would": f"{piece} would have no safe square left, and Stockfish’s line would win it."}.get(
            tense, f"{piece} has no safe square left, and Stockfish’s line wins it.")
    fell = _past(after, square, "padl")
    return {"past": f"{piece} {_past(after, square, 'neměl')} kam bezpečně uhnout a ve variantě Stockfishe {fell}.",
            "would": f"{piece} by {_past(after, square, 'neměl')} kam bezpečně uhnout a ve variantě Stockfishe by {fell}."}.get(
        tense, f"{piece} nemá kam bezpečně uhnout a ve variantě Stockfishe padne.")


def _jobs(board: chess.Board, move: chess.Move, facts: insight.MoveFacts, mover_human: bool, en: bool,
          line: dict | None = None) -> str:
    after = board.copy(stack=False)
    after.push(move)
    pv = (line or {}).get("pv")
    jobs = []
    tactic = next((t for t in facts.techniques if _holds(board, move, t, pv)), None)
    benefits = list(facts.benefits)
    if "tactic" in benefits and tactic is None:
        # The named technique is not shown to win anything: count the move as a plain attack at most.
        plain = insight.threats(after, move.to_square) and not after.is_check()
        at = benefits.index("tactic")
        benefits[at:at + 1] = ["threat"] if plain else []
    # A check is one job. A fork or skewer through the king, or a discovered or double check, is that same check.
    if tactic and "check" in benefits and (
            tactic.kind in ("discovered_check", "double_check")
            or any(after.piece_type_at(t) == chess.KING for t in tactic.targets)):
        tactic = None
    for benefit in benefits:
        if benefit == "check":
            jobs.append("gives check" if en else "dává šach")
        elif benefit == "tactic" and tactic:
            kind = tactic.kind
            jobs.append({"pin": ("creates a pin", "vytváří vazbu"), "skewer": ("creates a skewer", "vytváří napíchnutí"),
                         "fork": ("forks two pieces", "napadá vidličkou dvě figury"),
                         "pawn_fork": ("forks two pieces with a pawn", "napadá pěšcem dvě figury"),
                         "discovered": ("uncovers an attack", "odkrývá útok"), "discovered_check": ("uncovers a check", "odkrývá šach"),
                         "double_check": ("gives double check", "dává dvojitý šach"),
                         "remove_defender": ("removes a defender", "odstraňuje obránce")}.get(kind, ("", ""))[0 if en else 1])
        elif benefit == "threat":
            targets = insight.threats(after, move.to_square)
            if targets:
                jobs.append(f"attacks {_name(after, targets[0], en)}" if en else f"napadá {_name(after, targets[0], en, True)}")
        elif benefit == "develops":
            jobs.append("brings a new piece into play" if en else "zapojuje do hry další figuru")
        elif benefit == "castling":
            # Only a lasting loss of the right is a benefit (see ``insight.move_facts``).
            jobs.append(("stops your opponent from castling" if mover_human else "stops you from castling") if en else
                        ("soupeři bere rošádu" if mover_human else "ti bere rošádu"))
        elif benefit == "defends":
            color = board.turn
            saved = [s for s in insight.hanging(board, color) if s != move.from_square
                     and s not in insight.hanging(after, color) and after.piece_at(s) == board.piece_at(s)]
            if saved:
                jobs.append(f"saves {_name(after, saved[0], en)}, which was under attack" if en else
                            f"zachraňuje {'napadeného' if _male(after, saved[0]) else 'napadenou'} "
                            f"{_name(after, saved[0], en, True)}")
        elif benefit == "castles":
            jobs.append("takes the king to safety" if en else "uklízí krále do bezpečí")
    jobs = [j for j in jobs if j]
    strong = {"check", "tactic", "castling"} & set(benefits)
    if tactic is None:
        strong.discard("tactic")
    if "threat" in benefits:
        targets = insight.threats(after, move.to_square)
        if targets and after.piece_type_at(targets[0]) in (chess.QUEEN, chess.ROOK):
            strong.add("threat")
    if len(jobs) < 2 or not strong:
        return ""
    return (f"The move does two jobs at once: it {jobs[0]} and {jobs[1]}." if en else
            f"Tah má dvě výhody najednou: {jobs[0]} a zároveň {jobs[1]}.")


def _forced(board: chess.Board, move: chess.Move, hypothetical: bool, mover_human: bool, en: bool) -> str:
    """The only legal answer to ``move``, always naming the move it answers."""
    if move not in board.legal_moves:
        return ""
    after = board.copy(stack=False)
    after.push(move)
    reply = insight.only_reply(after)
    if reply is None:
        return ""
    played, answer = _san(board, move, en), _san(after, reply, en)
    check = after.is_check()
    if en:
        if hypothetical:
            return (f"Had you played {played}, your opponent would have had no choice but {answer}." if mover_human else
                    f"Had your opponent played {played}, you would have had no choice but {answer}.")
        return (f"After your {played}, your opponent has no choice but {answer}." if mover_human else
                f"After your opponent’s {played}, you have no choice but {answer}.")
    if hypothetical:
        return (f"Kdybys zahrál {played}, soupeř by neměl jinou možnost než {answer}." if mover_human else
                f"Kdyby soupeř zahrál {played}, neměl bys jinou možnost než {answer}.")
    what = "šachu" if check else "tahu"
    return (f"Po tvém {what} {played} nemá soupeř jinou možnost než {answer}." if mover_human else
            f"Po soupeřově {what} {played} nemáš jinou možnost než {answer}.")


def _abandoned(board: chess.Board, move: chess.Move, pv: list[str] | None, mover_human: bool, en: bool,
               actual: bool, later: bool) -> str:
    """The moved piece was guarding one of its own pieces, and the opponent's best reply takes that piece.

    ``actual``: the reply was played in the game. ``later``: the game went on with another move.
    """
    squares = insight.abandoned(board, move)
    if not squares or not pv:
        return ""
    after = board.copy(stack=False)
    after.push(move)
    reply = chess.Move.from_uci(pv[0])
    if reply not in after.legal_moves or not after.is_capture(reply):
        return ""
    target = insight.capture_square(after, reply)
    if target not in squares:
        return ""
    taken = after.copy(stack=False)
    taken.push(reply)
    mate = taken.is_checkmate()
    if not mate and motifs.settled_change(after, pv, after.turn) < 2:
        return ""
    san = _san(after, reply, en)
    guard = _owner(board, move.from_square, mover_human, en)
    if en:
        head = f"{_cap(guard)} was guarding {_name(after, target, en)}."
        who = "your opponent" if mover_human else "you"
        if actual:
            return f"{head} Once it left, {who} took it{' and gave mate' if mate else ''} ({san})."
        verb = "could" if later else "can"
        return f"{head} Once it left, {who} {verb} take it{' and give mate' if mate else ''} ({san})."
    head = f"{_cap(guard)} {_past(board, move.from_square, 'kryl')} {_name(after, target, en, True)}."
    left = _past(board, move.from_square, "odešel")
    pronoun = "ho" if _male(after, target) else "ji"
    if actual:
        if mover_human:
            return f"{head} Když {left}, soupeř {pronoun} vzal{' a dal mat' if mate else ''} ({san})."
        return f"{head} Když {left}, vzal jsi {pronoun}{' a dal mat' if mate else ''} ({san})."
    give = " a dát mat" if mate else ""
    if mover_human:
        return f"{head} Když {left}, soupeř {pronoun} {'mohl' if later else 'může'} vzít{give} ({san})."
    return f"{head} Když {left}, {'mohl jsi' if later else 'můžeš'} {pronoun} vzít{give} ({san})."


def _diagonal(board: chess.Board, move: chess.Move, pv: list[str] | None, mover_human: bool, en: bool) -> str:
    """A bishop or queen the move sets on a free diagonal up to a piece next to the enemy king, when the
    engine's line then uses that diagonal."""
    if not pv:
        return ""
    after = board.copy(stack=False)
    after.push(move)
    mover = board.turn
    for tech in insight.king_diagonals(board, move):
        target, king = tech.targets
        b = after.copy(stack=False)
        used = False
        for uci in pv[:6]:
            step = chess.Move.from_uci(uci)
            if step not in b.legal_moves:
                break
            if b.turn == mover and step.from_square == tech.piece and step.to_square in tech.via:
                used = True
                break
            b.push(step)
        if not used:
            continue
        slider = _cap(_owner(after, tech.piece, mover_human, en))
        victim = _name(after, target, en, True)
        where = chess.square_name(king)
        if en:
            whose = "your opponent’s king" if mover_human else "your king"
            return f"{slider} now aims down the open diagonal at {victim} next to {whose} on {where}."
        whose = "soupeřova krále" if mover_human else "tvého krále"
        return f"{slider} teď míří po volné diagonále na {victim} vedle {whose} na {where}."
    return ""


def _guard_told(board: chess.Board, move: chess.Move, after: chess.Board, reply: chess.Move, card: str,
                en: bool) -> bool:
    """The card already says that the moved unit guarded the piece the reply takes (``teaching.decision_cause``)."""
    target = insight.capture_square(after, reply)
    origin = chess.square_name(move.from_square)
    name = re.escape(_name(after, target, en, True))
    pattern = rf"\bon {origin} guarded {name}" if en else rf"\bz {origin} kryl[ao]? {name}"
    return re.search(pattern, card) is not None


def _capture_after_guard(abandoned: str, after: chess.Board, reply: chess.Move, card: str, en: bool) -> str:
    """Only what happened to the guarded piece, when the card names the guard but not yet the capture."""
    target = insight.capture_square(after, reply)
    name = _name(after, target, en, True)
    verbs = ("takes", "took", "can take", "could take") if en else ("bere", "vzal", "vzít", "sebral", "sebere")
    if _san(after, reply, en) in card or any(f"{verb} {name}" in card for verb in verbs):
        return ""
    return abandoned.split(". ", 1)[1] if ". " in abandoned else ""


def _usable(text: str, card: str, used: set[str], family: str) -> bool:
    pattern = FAMILIES.get(family.removeprefix("better-").removeprefix("reply-"))
    if not text or family in used or (pattern and pattern.search(card)):
        return False
    used.add(family)
    return True


def _facts_sentences(board: chess.Board, move: chess.Move, mover_human: bool, en: bool, line: dict | None,
                     mode: str = "played", actual: bool = False, played: str | None = None) -> list[tuple[str, str]]:
    """(family, sentence) for the techniques one move creates.

    ``mode`` is ``played`` (the move on the card), ``reply`` (the engine's answer to it; ``actual`` when it
    was played in the game) or ``better`` (the engine's better move instead of the played one). ``line``
    holds the engine's continuation after ``move``; techniques that promise a gain need it to show the gain.
    """
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate() or after.is_stalemate():
        return []  # the game is over: nothing after the move can be exploited
    tense = "present" if mode == "played" else "past" if actual else "would"
    pv = (line or {}).get("pv")
    facts = insight.move_facts(board, move)
    san = _san(board, move, en)
    out = []
    for tech in facts.techniques:
        if tech.kind in ("fork", "pawn_fork") or tech.kind not in LABELS:
            continue
        if not _holds(board, move, tech, pv):
            continue
        body = technique(after, tech, en, tense)
        if not body:
            continue
        label_en, label_cs, label_acc = LABELS[tech.kind]
        if mode == "played":
            sentence = f"{_cap(label_en if en else label_cs)}: {body}"
        elif mode == "reply":
            if en:
                who = ("You answered" if actual else "You could answer") if mover_human else (
                    "Your opponent answered" if actual else "Your opponent can answer")
                sentence = f"{who} {san} with a {label_en}: {body}"
            else:
                who = ("Odpověděl jsi" if actual else "Mohl jsi odpovědět") if mover_human else (
                    "Soupeř odpověděl" if actual else "Soupeř může odpovědět")
                sentence = f"{who} {san} a využít {label_acc}: {body}" if not actual else f"{who} {san} a využil {label_acc}: {body}"
        else:
            if en:
                who = "you" if mover_human else "your opponent"
                sentence = f"After {san} {who} could have used a {label_en}: {body}"
            else:
                sentence = (f"Po {san} jsi mohl využít {label_acc}: {body}" if mover_human else
                            f"Po {san} mohl soupeř využít {label_acc}: {body}")
        out.append((tech.kind, sentence))
        break  # one technique per move keeps the card readable
    castling = _castling(facts.castling, mover_human, en, would=tense == "would", past=tense == "past")
    if castling:
        out.append(("castling", castling if mode == "played" else
                    (f"After {san}: " if en else f"Po {san}: ") + castling[:1].lower() + castling[1:]))
    elif mode == "played":
        paused = _paused(board, move, facts.guard, pv, mover_human, en, played)
        if paused:
            out.append(("castling", paused))
    for square in facts.trapped:
        trapped = _trapped(after, square, line, board.turn, en, tense)
        if trapped:
            label = "Trapped piece" if en else "Chycená figura"
            out.append(("trapped", f"{label}: {trapped}" if mode == "played" else
                        (f"After {san}: " if en else f"Po {san}: ") + trapped))
            break
    return out


def _unprepared(analysis: dict, ply: int, en: bool, card: str = "") -> str:
    """An attack the opponent parries by developing; a pawn move first would have forced a piece away."""
    m = analysis["moves"][ply]
    if m["cls"] not in ("inaccuracy", "mistake") or m["reasons"]:
        return ""
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = chess.Move.from_uci(m["uci"])
    after = board.copy(stack=False)
    after.push(move)
    attacked = insight.threats(after, move.to_square)
    lines = following.get("lines") or []
    if not attacked or not lines or not lines[0].get("pv") or after.is_check():
        return _sortie(analysis, ply, en, card)
    reply = chess.Move.from_uci(lines[0]["pv"][0])
    if reply not in after.legal_moves or after.is_capture(reply):
        return _sortie(analysis, ply, en, card)
    them = after.turn
    if after.piece_type_at(reply.from_square) not in (chess.KNIGHT, chess.BISHOP) or reply.from_square not in insight.HOME[them]:
        return _sortie(analysis, ply, en, card)
    parried = after.copy(stack=False)
    parried.push(reply)
    if any(t in insight.threats(parried, move.to_square) for t in attacked):
        return _sortie(analysis, ply, en, card)
    developer = _name(parried, reply.to_square, en, True)
    san = _san(after, reply, en)
    text = (f"Not exactly a mistake, but your opponent can parry the attack and develop {developer} at the same time ({san})." if en else
            f"Není to vyloženě chyba, ale soupeř se ubrání a přitom vyvine {developer} ({san}).")
    if m["by"] != "human":
        text = (f"Not exactly a mistake, but you could parry the attack and develop {developer} at the same time ({san})." if en else
                f"Není to vyloženě chyba, ale mohl ses ubránit a přitom vyvinout {developer} ({san}).")
    better = m.get("better") or {}
    if better.get("moves"):
        best = chess.Move.from_uci(better["moves"][0])
        if best in board.legal_moves and board.piece_type_at(best.from_square) == chess.PAWN and not board.is_capture(best):
            b = board.copy(stack=False)
            b.push(best)
            chased = [t for t in b.attacks(best.to_square) if b.color_at(t) == b.turn and insight.must_move(b, t)]
            if chased:
                text += (f" It was better to play {_san(board, best, en)} first: {_name(b, chased[0], en)} would have to retreat." if en else
                         f" Lepší bylo nejdřív {_san(board, best, en)}: {_name(b, chased[0], en)} by musel{'' if _male(b, chased[0]) else 'a'} ustoupit.")
    return text


# An early sortie: the queen, or a piece moving for the second time, goes after a target while development lags.
SORTIE_MOVES = 15


def _sortie(analysis: dict, ply: int, en: bool, card: str = "") -> str:
    """A premature sortie: the engine's reply attacks the piece with a cheaper one, and its line retreats it.

    Said once per piece: a sortie that follows the same piece's sortie on the previous move stays quiet.
    """
    m = analysis["moves"][ply]
    if m["cls"] not in ("inaccuracy", "mistake") or m["reasons"]:
        return ""
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = chess.Move.from_uci(m["uci"])
    if board.fullmove_number > SORTIE_MOVES or move not in board.legal_moves or board.is_capture(move):
        return ""
    me, them = board.turn, not board.turn
    piece = board.piece_type_at(move.from_square)
    if piece not in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT) or (
            piece != chess.QUEEN and move.from_square in insight.HOME[me]):
        return ""
    if not insight.undeveloped(board, me) or insight.developed(board, me) > insight.developed(board, them):
        return ""
    after = board.copy(stack=False)
    after.push(move)
    if after.is_check():
        return ""
    aims = {t for t in after.attacks(move.to_square) if after.color_at(t) == them and after.piece_type_at(t) != chess.KING}
    if not aims - set(board.attacks(move.from_square)):
        return ""
    if ply >= 2 and analysis["moves"][ply - 2]["uci"][2:4] == chess.square_name(move.from_square) and _sortie(analysis, ply - 2, en):
        return ""
    pv = ((following.get("lines") or [{}])[0] or {}).get("pv") or []
    if len(pv) < 2:
        return ""
    reply = chess.Move.from_uci(pv[0])
    if reply not in after.legal_moves or after.is_capture(reply):
        return ""
    chaser = after.piece_type_at(reply.from_square)
    chased = after.copy(stack=False)
    chased.push(reply)
    if (move.to_square not in chased.attacks(reply.to_square) or insight.value(chaser) >= insight.value(piece)
            or not insight.safe_square(chased, reply.to_square, them, chaser)):
        return ""
    retreat = chess.Move.from_uci(pv[1])
    if retreat not in chased.legal_moves or retreat.from_square != move.to_square or chased.is_capture(retreat):
        return ""
    develops = chaser in insight.MINORS and reply.from_square in insight.HOME[them]
    actual = (following.get("played") or {}).get("uci") == reply.uci()
    r_san, back = _san(after, reply, en), _san(chased, retreat, en)
    mine = m["by"] == "human"
    target = _owner(after, move.to_square, mine, en, obj=True)
    noun = C.EN[piece] if en else C.CS[piece][0]
    mistake = m["cls"] == "mistake"
    # The card already shows the reply attacking the piece: only the verdict and the retreat are new.
    shown = chess.square_name(reply.to_square) in card and chess.square_name(move.to_square) in card and (
        "attacks" in card or "napadá" in card)
    if en:
        lead = "The sortie is premature." if mistake else "Not exactly a mistake, but the sortie is premature."
        if not mine:
            lead = ("Your opponent’s sortie is premature." if mistake else
                    "Not exactly a mistake, but your opponent’s sortie is premature.")
        if shown:
            return f"{lead[:-1]}: in Stockfish’s line the {noun} then retreats ({back})."
        dev = ", developing a piece at the same time" if develops else ""
        if mine:
            answer = (f"Your opponent answered {r_san}, attacking {target}{dev}" if actual else
                      f"Your opponent can answer {r_san} and attack {target}{dev}")
        else:
            answer = (f"You answered {r_san}, attacking {target}{dev}" if actual else
                      f"You could answer {r_san} and attack {target}{dev}")
        return f"{lead} {answer}; in Stockfish’s line the {noun} then retreats ({back})."
    lead = "Výpad je předčasný." if mistake else "Není to vyloženě chyba, ale výpad je předčasný."
    if not mine:
        lead = "Soupeřův výpad je předčasný." if mistake else "Není to vyloženě chyba, ale soupeřův výpad je předčasný."
    if shown:
        return f"{lead[:-1]}: ve variantě Stockfishe pak {noun} ustupuje ({back})."
    if mine:
        answer = (f"Soupeř odpověděl {r_san} a napadl {target}{' a přitom vyvinul figuru' if develops else ''}" if actual else
                  f"Soupeř může odpovědět {r_san} a napadnout {target}{' a přitom vyvinout figuru' if develops else ''}")
    else:
        answer = (f"Odpověděl jsi {r_san} a napadl {target}{' a přitom vyvinul figuru' if develops else ''}" if actual else
                  f"Mohl jsi odpovědět {r_san} a napadnout {target}{' a přitom vyvinout figuru' if develops else ''}")
    retreats = "ustupuje"
    return f"{lead} {answer}; ve variantě Stockfishe pak {noun} {retreats} ({back})."


def _played_skewer(analysis: dict, ply: int, en: bool) -> str:
    """A check with a piece behind the king that the game then won: the king stepped aside and the checking
    piece took it. Only the game's own moves are told, so a block the engine also had is never ruled out."""
    moves = analysis["moves"]
    if ply + 2 >= len(moves):
        return ""
    board = chess.Board(analysis["positions"][ply]["fen"])
    move = chess.Move.from_uci(moves[ply]["uci"])
    after = board.copy(stack=False)
    after.push(move)
    if not after.is_check():
        return ""
    reply, take = (chess.Move.from_uci(moves[ply + i]["uci"]) for i in (1, 2))
    for tech in insight.move_facts(board, move).techniques:
        if tech.kind != "skewer" or after.piece_type_at(tech.targets[0]) != chess.KING:
            continue
        front, behind = tech.targets
        if reply not in after.legal_moves or reply.from_square != front:
            continue
        middle = after.copy(stack=False)
        middle.push(reply)
        if (take not in middle.legal_moves or take.from_square != tech.piece or take.to_square != behind
                or middle.piece_at(behind) != after.piece_at(behind)):
            continue
        rear = _name(after, behind, en)
        field = chess.square_name(reply.to_square)
        slider = C.EN[after.piece_type_at(tech.piece)] if en else C.CS[after.piece_type_at(tech.piece)][0]
        if en:
            return (f"Skewer: {rear} stood behind the king. In the game the king moved to {field} "
                    f"and the {slider} took the {C.EN[after.piece_type_at(behind)]}.")
        return (f"Napíchnutí: za králem {_past(after, behind, 'stál')} {rear}. V partii král uhnul na {field} "
                f"a {slider} {'ho' if _male(after, behind) else 'ji'} {_past(after, tech.piece, 'vzal')}.")
    return ""


def extras(analysis: dict, ply: int, lang: str, card: str, limit: int = 2) -> list[str]:
    en = lang == "en"
    m = analysis["moves"][ply]
    if m["forced"] or m["cls"] == "book":
        return []
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = chess.Move.from_uci(m["uci"])
    if move not in board.legal_moves:
        return []
    after = board.copy(stack=False)
    after.push(move)
    if after.is_game_over():
        return []
    human = m["by"] == "human"
    used: set[str] = set()
    out: list[str] = []

    def take(family: str, sentence: str) -> None:
        if len(out) < limit and _usable(sentence, card, used, family):
            out.append(sentence)

    take("unprepared", _unprepared(analysis, ply, en, card))
    lines = following.get("lines") or []
    line = lines[0] if lines else None
    if m["cls"] not in BAD:
        played = (following.get("played") or {}).get("uci")
        for family, sentence in _facts_sentences(board, move, human, en, line, played=played):
            take(family, sentence)
        skewer = _played_skewer(analysis, ply, en)
        take("skewer", skewer)
        take("diagonal", _diagonal(board, move, (line or {}).get("pv"), human, en))
        take("forced", _forced(board, move, False, human, en))
        jobs = _jobs(board, move, insight.move_facts(board, move), human, en, line)
        # A skewer told from the game already says what the check did.
        if ("castling" not in used or not FAMILIES["castling"].search(jobs)) and skewer not in out:
            take("two", jobs)
        return out
    if line and line.get("pv"):
        reply = chess.Move.from_uci(line["pv"][0])
        if reply in after.legal_moves:
            played = (following.get("played") or {}).get("uci")
            actual = played == reply.uci()
            abandoned = _abandoned(board, move, line["pv"], human, en, actual, played is not None)
            if abandoned and _guard_told(board, move, after, reply, card, en):
                take("abandoned-capture", _capture_after_guard(abandoned, after, reply, card, en))
            else:
                take("abandoned", abandoned)
            follow = {"pv": line["pv"][1:]} if len(line["pv"]) > 1 else None
            for family, sentence in _facts_sentences(after, reply, not human, en, follow, "reply", actual):
                take("reply-" + family, sentence)
    better = m.get("better") or {}
    if better.get("moves"):
        best = chess.Move.from_uci(better["moves"][0])
        if best in board.legal_moves and best != move:
            follow = {"pv": better["moves"][1:]} if len(better["moves"]) > 1 else None
            for family, sentence in _facts_sentences(board, best, human, en, follow, "better"):
                take("better-" + family, sentence)
            take("forced", _forced(board, best, True, human, en))
    return out
