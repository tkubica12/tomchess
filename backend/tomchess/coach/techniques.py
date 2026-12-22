"""Named techniques for move cards, each verified on the board (and by an engine line where it says so).

``extras`` returns at most two short sentences that a card does not already say: the technique of the
played move, the technique the opponent's best reply would use, the technique and forced reply behind the
better move, a move doing two jobs at once, and an attack that was not prepared.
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
    "forced": re.compile(r"jinou možnost|no other|musel|must", re.I),
    "two": re.compile(r"dvě výhody|two jobs", re.I),
}


def _name(board: chess.Board, square: int, en: bool, obj: bool = False) -> str:
    piece = board.piece_type_at(square)
    noun = C.EN[piece] if en else C.CS[piece][int(obj)]
    return f"the {noun} on {chess.square_name(square)}" if en else f"{noun} na {chess.square_name(square)}"


def _male(board: chess.Board, square: int) -> bool:
    return C.CS[board.piece_type_at(square)][4] == "m"


def _san(board: chess.Board, move: chess.Move, en: bool) -> str:
    san = board.san(move)
    return san if en else to_czech(san)


LABELS = {
    "pin": ("pin", "vazba", "vazbu"),
    "skewer": ("skewer", "napíchnutí", "napíchnutí"),
    "discovered": ("discovered attack", "odtažný útok", "odtažný útok"),
    "discovered_check": ("discovered check", "odtažný šach", "odtažný šach"),
    "double_check": ("double check", "dvojitý šach", "dvojitý šach"),
    "remove_defender": ("removal of the defender", "odstranění obránce", "odstranění obránce"),
}


def technique(after: chess.Board, tech: insight.Technique, en: bool) -> str:
    """What ``tech`` does on the board after the move that created it (no label)."""
    kind, sq = tech.kind, tech.piece
    if kind == "pin":
        pinned, behind = tech.targets
        if after.piece_type_at(behind) == chess.KING:
            king = chess.square_name(behind)
            return (f"{_name(after, sq, en)} pins {_name(after, pinned, en)} to the king on {king}, so it may not move." if en else
                    f"{_name(after, sq, en)} váže {_name(after, pinned, en, True)} ke králi na {king}, takže ta figura nesmí uhnout.")
        noun = C.CS[after.piece_type_at(sq)][0]
        verb = "mohl" if _male(after, sq) else "mohla"
        return (f"{_name(after, sq, en)} pins {_name(after, pinned, en)}; if it moved away, {_name(after, behind, en)} could be taken." if en else
                f"{_name(after, sq, en)} váže {_name(after, pinned, en, True)}. Kdyby ta figura uhnula, {noun} by {verb} vzít {_name(after, behind, en, True)}.")
    if kind == "skewer":
        front, behind = tech.targets
        if after.piece_type_at(front) == chess.KING:
            return (f"{_name(after, sq, en)} gives check, and once the king moves, {_name(after, behind, en)} behind it can be taken." if en else
                    f"{_name(after, sq, en)} dává šach, a až král uhne, přijde na řadu {_name(after, behind, en)} za ním.")
        return (f"{_name(after, sq, en)} attacks {_name(after, front, en)}; if it moves away, {_name(after, behind, en)} behind it can be taken." if en else
                f"{_name(after, sq, en)} napadá {_name(after, front, en, True)}, a když ta figura uhne, přijde na řadu {_name(after, behind, en)} za ní.")
    if kind in ("discovered", "discovered_check"):
        rel = "který" if _male(after, sq) else "která"
        if kind == "discovered_check":
            return (f"the move uncovers {_name(after, sq, en)}, which gives check." if en else
                    f"tah odkrývá {_name(after, sq, en, True)}, {rel} dává šach.")
        targets = (" and " if en else " i ").join(_name(after, t, en, True) for t in tech.targets[:2])
        return (f"the move uncovers {_name(after, sq, en)}, which attacks {targets}." if en else
                f"tah odkrývá {_name(after, sq, en, True)}, {rel} napadá {targets}.")
    if kind == "double_check":
        return ("the king has to move, because two attackers cannot be blocked or taken at once." if en else
                "král musí uhnout, protože dva útočníky nejde najednou zakrýt ani vzít.")
    if kind == "remove_defender":
        target = tech.targets[0]
        return (f"the captured piece was guarding {_name(after, target, en)}, which is now unprotected." if en else
                f"sebraná figura kryla {_name(after, target, en, True)}. Teď je {_name(after, target, en)} bez ochrany.")
    return ""


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _castling(blocked: list[str], mover_human: bool, en: bool, would: bool = False) -> str:
    if not blocked:
        return ""
    if blocked == ["all"]:
        if en:
            who = "your opponent" if mover_human else "you"
            verb = "would have" if would else ("has" if mover_human else "have")
            lose = "lose" if would else ("loses" if mover_human else "lose")
            return f"{_cap(who)} {verb} to answer the check with a king move and {'would ' if would else ''}{lose} the right to castle."
        if would:
            return ("soupeř by musel na šach odpovědět tahem krále a přišel by o rošádu." if mover_human else
                    "na šach bys musel odpovědět tahem krále a přišel bys o rošádu.")
        return ("Soupeř musí na šach odpovědět tahem krále, a tím přijde o rošádu." if mover_human else
                "Na šach musíš odpovědět tahem krále, a tím přijdeš o rošádu.")
    side = blocked[0]
    if en:
        who = "your opponent" if mover_human else "you"
        can = "could no longer" if would else "can no longer"
        return (f"{_cap(who)} {can} castle {'kingside' if side == 'king' else 'queenside'}: "
                "the king would have to cross an attacked square.")
    kind = "krátkou" if side == "king" else "dlouhou"
    if would:
        return (f"soupeř by nemohl udělat {kind} rošádu, protože král by musel přejít přes napadené pole." if mover_human else
                f"nemohl bys udělat {kind} rošádu, protože král by musel přejít přes napadené pole.")
    return (f"Soupeř teď nemůže udělat {kind} rošádu, protože král by musel přejít přes napadené pole." if mover_human else
            f"Teď nemůžeš udělat {kind} rošádu, protože král by musel přejít přes napadené pole.")


def _trapped(after: chess.Board, square: int, line: dict | None, mover: chess.Color, en: bool) -> str:
    """A trapped piece only when the engine's line confirms the material is won."""
    if not line or not line.get("pv"):
        return ""
    gain = motifs.settled_change(after, line["pv"], mover)
    if gain < max(2, motifs.VALUES[after.piece_type_at(square)] - 1):
        return ""
    pronoun = "něj" if _male(after, square) else "ni"
    return (f"{_name(after, square, en)} has no safe square left, and Stockfish’s line wins it." if en else
            f"{_name(after, square, en)} nemá kam bezpečně uhnout a ve variantě Stockfishe o {pronoun} majitel přijde.")


def _jobs(board: chess.Board, move: chess.Move, facts: insight.MoveFacts, mover_human: bool, en: bool) -> str:
    after = board.copy(stack=False)
    after.push(move)
    jobs = []
    tactic = facts.techniques[0] if facts.techniques else None
    # A check is one job. A fork or skewer through the king, or a discovered or double check, is that same check.
    if tactic and "check" in facts.benefits and (
            tactic.kind in ("discovered_check", "double_check")
            or any(after.piece_type_at(t) == chess.KING for t in tactic.targets)):
        tactic = None
    for benefit in facts.benefits:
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
    strong = {"check", "tactic", "castling"} & set(facts.benefits)
    if tactic is None:
        strong.discard("tactic")
    if "threat" in facts.benefits:
        targets = insight.threats(after, move.to_square)
        if targets and after.piece_type_at(targets[0]) in (chess.QUEEN, chess.ROOK):
            strong.add("threat")
    if len(jobs) < 2 or not strong:
        return ""
    return (f"The move does two jobs at once: it {jobs[0]} and {jobs[1]}." if en else
            f"Tah má dvě výhody najednou: {jobs[0]} a zároveň {jobs[1]}.")


def _forced(board_after: chess.Board, hypothetical: bool, mover_human: bool, en: bool) -> str:
    reply = insight.only_reply(board_after)
    who = ("your opponent" if mover_human else "you") if en else ("soupeř" if mover_human else "ty")
    if reply is not None:
        san = _san(board_after, reply, en)
        if en:
            return (f"{who.capitalize()} would then have no choice but {san}." if hypothetical else
                    f"{who.capitalize()} {'has' if mover_human else 'have'} no choice but {san}.")
        if mover_human:
            return f"Soupeř by pak neměl jinou možnost než {san}." if hypothetical else f"Soupeř teď nemá jinou možnost než {san}."
        return f"Pak bys neměl jinou možnost než {san}." if hypothetical else f"Nemáš jinou možnost než {san}."
    return ""


def _usable(text: str, card: str, used: set[str], family: str) -> bool:
    pattern = FAMILIES.get(family.removeprefix("better-").removeprefix("reply-"))
    if not text or family in used or (pattern and pattern.search(card)):
        return False
    used.add(family)
    return True


def _facts_sentences(board: chess.Board, move: chess.Move, mover_human: bool, en: bool, line: dict | None,
                     mode: str = "played", actual: bool = False) -> list[tuple[str, str]]:
    """(family, sentence) for the techniques one move creates.

    ``mode`` is ``played`` (the move on the card), ``reply`` (the engine's answer to it; ``actual`` when it
    was played in the game) or ``better`` (the engine's better move instead of the played one).
    """
    after = board.copy(stack=False)
    after.push(move)
    facts = insight.move_facts(board, move)
    san = _san(board, move, en)
    out = []
    for tech in facts.techniques:
        if tech.kind in ("fork", "pawn_fork") or tech.kind not in LABELS:
            continue
        body = technique(after, tech, en)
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
    castling = _castling(facts.castling, mover_human, en, would=mode == "better")
    if castling:
        out.append(("castling", castling if mode == "played" else
                    (f"After {san}: " if en else f"Po {san}: ") + castling[:1].lower() + castling[1:]))
    for square in facts.trapped:
        trapped = _trapped(after, square, line, board.turn, en)
        if trapped:
            label = "Trapped piece" if en else "Chycená figura"
            out.append(("trapped", f"{label}: {trapped}" if mode == "played" else
                        (f"After {san}: " if en else f"Po {san}: ") + trapped))
            break
    return out


def _unprepared(analysis: dict, ply: int, en: bool) -> str:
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
        return ""
    reply = chess.Move.from_uci(lines[0]["pv"][0])
    if reply not in after.legal_moves or after.is_capture(reply):
        return ""
    them = after.turn
    if after.piece_type_at(reply.from_square) not in (chess.KNIGHT, chess.BISHOP) or reply.from_square not in insight.HOME[them]:
        return ""
    parried = after.copy(stack=False)
    parried.push(reply)
    if any(t in insight.threats(parried, move.to_square) for t in attacked):
        return ""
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

    take("unprepared", _unprepared(analysis, ply, en))
    lines = following.get("lines") or []
    if m["cls"] not in BAD:
        for family, sentence in _facts_sentences(board, move, human, en, lines[0] if lines else None):
            take(family, sentence)
        take("forced", _forced(after, False, human, en))
        take("two", _jobs(board, move, insight.move_facts(board, move), human, en))
        return out
    if lines and lines[0].get("pv"):
        reply = chess.Move.from_uci(lines[0]["pv"][0])
        if reply in after.legal_moves:
            actual = (following.get("played") or {}).get("uci") == reply.uci()
            follow = {"pv": lines[0]["pv"][1:]} if len(lines[0]["pv"]) > 1 else None
            for family, sentence in _facts_sentences(after, reply, not human, en, follow, "reply", actual):
                take("reply-" + family, sentence)
    better = m.get("better") or {}
    if better.get("moves"):
        best = chess.Move.from_uci(better["moves"][0])
        if best in board.legal_moves and best != move:
            b = board.copy(stack=False)
            b.push(best)
            follow = {"pv": better["moves"][1:]} if len(better["moves"]) > 1 else None
            for family, sentence in _facts_sentences(board, best, human, en, follow, "better"):
                take("better-" + family, sentence)
            take("forced", _forced(b, True, human, en))
    return out
