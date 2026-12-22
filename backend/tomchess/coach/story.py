"""The game story: a short chronological account built only from verified facts.

Outline: one sentence about the course of the whole game, the opening and the plans it left, at most three
turning points (the decisive one, the biggest missed chance or a missed mate, the most instructive), how the
game ended and the game's lessons. Turning points come from changes of the player's state (won, better,
equal, worse, lost) on the engine's expected score, so returns to an earlier state count as well; what
changed between two turning points is told in one connecting sentence. Every paragraph that talks about a
concrete moment carries the ply it can be shown at, at most one paragraph per ply and in game order. A
lesson tied to one of those moments is attached to its paragraph; the other lessons carry no ply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

from ..analysis import insight, motifs
from ..analysis.classify import BAD, MISTAKE, ep, mate_for
from . import formulate
from . import teaching as T
from .notation import to_czech

# Expected score of the player: won, better, equal, worse, lost.
WON, BETTER, EQUAL, WORSE, LOST = 4, 3, 2, 1, 0
MAX_MOMENTS = 3
RETURN_PLIES = 3
# An error of the player that lost at least this much expected score is never "accurate".
SERIOUS = .2
# "Endgame" only without queens, with at most a rook and a minor piece per side, from move 20 on.
ENDGAME_PIECES = 8
ENDGAME_MOVE = 20
VALUES = {chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
MATE_CS = {1: "mat jedním tahem", 2: "mat ve dvou tazích", 3: "mat ve třech tazích"}
MATE_EN = {1: "mate in one", 2: "mate in two", 3: "mate in three"}
TIMES_CS = {2: "dvakrát", 3: "třikrát", 4: "čtyřikrát", 5: "pětkrát", 6: "šestkrát", 7: "sedmkrát", 8: "osmkrát"}
TIMES_EN = {2: "twice", 3: "three times", 4: "four times", 5: "five times", 6: "six times", 7: "seven times",
            8: "eight times"}
# "4 points up" in an exchange verdict and "4 points of material up" in the plans tell the same count.
MATERIAL_UP = re.compile(r"(\d+) (?:body|bodů|bod|points?)(?: materiálu| of material)? (?:víc|up)\b")
# Whom an exchange verdict (teaching.trade_verdict) says the trade helped: 1 the player, -1 the opponent.
TRADE_HELPED = {"The trade helped you.": 1, "Výměna pomohla tobě.": 1,
                "The trade helped your opponent.": -1, "Výměna pomohla soupeři.": -1}
TRADE_PROSPECTS = ("your prospects after the trade are better", "máš po výměně lepší vyhlídky")
# Openings of decision sentences about a move that was not played.
HYPOTHETICAL = ("Lepší", "Better", "Místo", "Instead", "Kdyby", "If ", "Jedna možná odpověď", "One possible reply")


def state(score: float) -> int:
    if score >= .85:
        return WON
    if score >= .65:
        return BETTER
    if score > .35:
        return EQUAL
    if score > .15:
        return WORSE
    return LOST


# The words for a standing use finer bands of the same expected score than the five states: from BIG up to
# won it is a big advantage, from SLIGHT up to better only slightly better, from equal up to SLIGHTLY_WORSE
# only slightly worse; between SLIGHTLY_WORSE and SLIGHT the position is level.
BIG, SLIGHT, SLIGHTLY_WORSE = .75, .57, .43


def band(score: float) -> str:
    if score >= .85:
        return "won"
    if score >= BIG:
        return "big"
    if score >= .65:
        return "better"
    if score >= SLIGHT:
        return "slight"
    if score > SLIGHTLY_WORSE:
        return "level"
    if score > .35:
        return "slightly_worse"
    if score > .15:
        return "worse"
    return "lost"


@dataclass
class Paragraph:
    key: str
    text: str
    ply: int | None = None
    # Key of the paragraph this one is appended to (a lesson tied to that moment), shown without its own ply.
    attach: str | None = None
    # Sentences of the template a rewritten paragraph must keep (lead, reason, better move, verdict, mate).
    must: list[str] = field(default_factory=list)


@dataclass
class Moment:
    kind: str  # decisive, mate, missed, slip, instructive, good
    ply: int
    weight: float


def _scores(analysis: dict, human: str) -> list[float]:
    return [ep(p["eval"], human) for p in analysis["positions"]]


def _states(analysis: dict, human: str) -> list[int]:
    return [state(s) for s in _scores(analysis, human)]


def endgame(board: chess.Board) -> bool:
    """No queens, at most a rook and a minor piece per side, from move 20 on."""
    if board.pieces(chess.QUEEN, chess.WHITE) or board.pieces(chess.QUEEN, chess.BLACK):
        return False
    material = [sum(VALUES[p.piece_type] for p in board.piece_map().values()
                    if p.color == color and p.piece_type in VALUES) for color in chess.COLORS]
    return board.fullmove_number >= ENDGAME_MOVE and max(material) <= ENDGAME_PIECES


def _phase(analysis: dict, m: dict, en: bool) -> str:
    """The phase of a move for the story; empty when no word fits (a queen ending is not an "endgame")."""
    board = chess.Board(analysis["positions"][m["ply"]]["fen"])
    queens = board.pieces(chess.QUEEN, chess.WHITE) or board.pieces(chess.QUEEN, chess.BLACK)
    if endgame(board):
        return "in the endgame" if en else "v koncovce"
    if m["phase"] == "opening":
        return "in the opening" if en else "v zahájení"
    if not queens:
        return "after the queen trade" if en else "po výměně dam"
    if m["phase"] == "middlegame":
        return "in the middlegame" if en else "ve střední hře"
    return ""


def _standing(score: float, en: bool) -> str:
    """The standing at one position, in the words of its band."""
    if en:
        return {"won": "you were winning", "big": "you had a big advantage", "better": "you were better",
                "slight": "you were slightly better", "level": "the position was level",
                "slightly_worse": "you were slightly worse", "worse": "you were worse",
                "lost": "you were losing"}[band(score)]
    return {"won": "jsi měl vyhráno", "big": "jsi měl velkou výhodu", "better": "jsi stál lépe",
            "slight": "jsi stál o něco lépe", "level": "byla pozice vyrovnaná", "slightly_worse": "jsi stál o něco hůř",
            "worse": "jsi stál hůř", "lost": "jsi stál na prohru"}[band(score)]


def _verdict(before: int, score: float, en: bool, move: str = "") -> str:
    """The standing right after a turning point (``score``); "only" when an advantage shrank but stayed.

    ``move`` (the played move, numbered) replaces "after that" when the sentence before is about a move that was
    not played, so the standing cannot be read as the result of the better move."""
    b = band(score)
    after = (f"After {move}," if en else f"Po tahu {move}") if move else ("After that" if en else "Potom")
    if before == WON and b == "big":
        return f"{after} you still had a big advantage." if en else f"{after} jsi měl pořád velkou výhodu."
    shrank = ((before == WON and b == "better") or (before >= BETTER and b == "slight")
              or (before == LOST and b == "worse") or (before <= WORSE and b == "slightly_worse"))
    if shrank:
        words = _standing(score, en)
        return (words.replace("you were ", f"{after} you were only ") + ".") if en else (
            f"{after} už jsi stál jen " + words.split("jsi stál ")[1] + ".")
    return (f"{after} " + _standing(score, en) + ".") if en else (f"{after} už " + _standing(score, en) + ".")


def _slipped(before: int, score: float, en: bool) -> str:
    """How much of an advantage the player's own move gave away, judged right after it; empty if none."""
    if state(score) >= before:
        return ""
    b = band(score)
    if b in ("big", "better"):
        return "This is where you gave away part of your advantage." if en else "Tady jsi o část výhody přišel."
    if b == "slight":
        if before == WON:
            return "This is where you gave away most of your advantage." if en else "Tady jsi o většinu výhody přišel."
        return "Your lead shrank." if en else "Tvůj náskok se zmenšil."
    return "This is where you let the advantage slip." if en else "Tady ses o výhodu připravil."


def _move_in(fullmove: int) -> str:
    """Czech "v"/"ve" before an ordinal move number, as it is read aloud ("ve 2.", "v 5.", "ve 29.")."""
    if 100 <= fullmove < 300:
        return "ve"
    n = fullmove % 100
    if n < 20:
        return "ve" if n in (2, 3, 4, 7, 12, 13, 14, 17) else "v"
    return "ve" if n // 10 in (2, 3, 4, 7) else "v"


def _settled(states: list[int], i: int) -> int:
    """The state after move ``i`` once a one-ply blip has passed."""
    after = states[i + 1]
    if i + 2 < len(states) and states[i + 2] != after and i + 3 < len(states) and states[i + 3] == states[i + 2]:
        return states[i + 2]
    return after


def _decisive(analysis: dict, states: list[int], human: str, result: dict) -> int | None:
    """The last move that took the game for good into the region it ended in (or the result decided)."""
    winner = result.get("winner")
    if winner is None:
        return None
    good = winner == human
    moves = analysis["moves"]
    for i in range(len(moves) - 1, -1, -1):
        before, after = states[i], states[i + 1]
        crossed = (before <= EQUAL < after) if good else (before >= EQUAL > after)
        if crossed and all((s > EQUAL) if good else (s < EQUAL) for s in states[i + 1:]):
            return i
    return None


def _mine(analysis: dict, human: str) -> list[dict]:
    return [m for m in analysis["moves"] if m["color"] == human and m["by"] == "human" and not m["forced"]]


def _slip(m: dict, states: list[int]) -> bool:
    """The player's own error that cost a real advantage (not a missed chance the opponent offered)."""
    i = m["ply"]
    before, settled = states[i], _settled(states, i)
    return (m["cls"] in BAD and before >= BETTER and settled < before
            and (m["loss"] >= MISTAKE or settled <= EQUAL))


def _kind(m: dict, states: list[int]) -> str:
    if m["missedMate"]:
        return "mate"
    if m["cls"] == "miss":
        return "missed"
    if _slip(m, states):
        return "slip"
    return "instructive"


def _mate_group(analysis: dict, human: str) -> list[dict]:
    """The player's missed short mates told together: those in at most two moves, else those in three."""
    mates = [m for m in _mine(analysis, human) if m["missedMate"]]
    short = [m for m in mates if m["missedMate"] <= 2]
    return short or mates


def moments(analysis: dict, human: str, result: dict, lang: str) -> list[Moment]:
    """At most three moments in game order: decisive, a missed mate or the biggest missed chance, most instructive."""
    moves = analysis["moves"]
    if not moves:
        return []
    states = _states(analysis, human)
    chosen: list[Moment] = []

    def add(kind: str, ply: int | None, weight: float, near: bool = True) -> None:
        if ply is None or len(chosen) >= MAX_MOMENTS:
            return
        if any(c.ply == ply or (near and abs(ply - c.ply) <= 2) for c in chosen):
            return
        if kind == "missed" and any(c.kind == kind for c in chosen):
            kind = "instructive"  # one biggest chance
        if kind == "mate" and any(moves[c.ply]["missedMate"] and moves[c.ply]["color"] == human for c in chosen):
            kind = "instructive"  # one missed mate; the others are counted in it
        chosen.append(Moment(kind, ply, weight))

    decisive = _decisive(analysis, states, human, result)
    add("decisive", decisive, moves[decisive]["loss"] if decisive is not None else 0)

    # A missed short mate is always told, even right next to another moment.
    mates = _mate_group(analysis, human)
    if mates:
        add("mate", mates[0]["ply"], mates[0]["loss"], near=False)

    # The game's main lesson outranks a nearby missed chance: both are one episode, told once.
    mine = _mine(analysis, human)
    lessons = T._plan(analysis, lang)
    if lessons:
        main = next(iter(lessons))
        add(_kind(moves[main], states), main, 0.0)

    missed = [m for m in mine if m["cls"] == "miss" and not m["missedMate"]]
    if missed and not any(c.kind == "missed" for c in chosen):
        best = max(missed, key=lambda m: (m["loss"], -m["ply"]))
        add("missed", best["ply"], best["loss"])

    for m in sorted((m for m in mine if _slip(m, states)), key=lambda m: -m["loss"]):
        add("slip", m["ply"], m["loss"])
    for m in sorted((m for m in mine if m["cls"] in BAD and m["loss"] >= MISTAKE), key=lambda m: -m["loss"]):
        if state(m["epBefore"]) != state(m["epAfter"]):
            add(_kind(m, states), m["ply"], m["loss"])
    if len(chosen) < MAX_MOMENTS:
        good = [m for m in mine if m["cls"] in ("brilliant", "great")]
        if good:
            add("good", max(good, key=lambda m: (m["cls"] == "brilliant", m["epAfter"]))["ply"], 0.0)
    return sorted(chosen, key=lambda c: c.ply)


def _mate_text(analysis: dict, m: dict, mine: bool, en: bool) -> str:
    """The missed mate with its verified line: in one move the whole line, longer ones by their first move."""
    k = m["missedMate"]
    board = chess.Board(analysis["positions"][m["ply"]]["fen"])
    line = (m.get("better") or {}).get("moves", [])[:2 * k - 1]
    verified = T._mates(board, line)
    shown = T._numbered(board, line, en, 2 * k - 1 if k == 1 else 1) if verified else ""
    played = m["san"] if en else to_czech(m["san"])
    if en:
        mate = MATE_EN[k]
        tail = "" if not shown else (f": {shown}" if k == 1 else f", starting with {shown}")
        return (f"Instead of {played} you had {mate}{tail}." if mine else
                f"Instead of {played} your opponent had {mate}{tail}.")
    mate = MATE_CS[k]
    tail = "" if not shown else (f": {shown}" if k == 1 else f", začínal tahem {shown}")
    return (f"Místo tahu {played} jsi mohl dát {mate}{tail}." if mine else
            f"Místo tahu {played} mohl soupeř dát {mate}{tail}.")


def _same_start(analysis: dict, group: list[dict]) -> tuple[str, list[dict]]:
    """The first move of the anchor mate and every move of the player that let a mate starting with it go,
    including longer engine mates that were never flagged as missed."""
    first = ((group[0].get("better") or {}).get("moves") or [None])[0]
    if not first:
        return "", []
    human = group[0]["color"]
    out = []
    for m in analysis["moves"]:
        p = analysis["positions"][m["ply"]]
        lines = p.get("lines") or []
        if (m["color"] == human and m["uci"] != first and lines and lines[0].get("uci") == first
                and mate_for(p.get("eval"), human) and mate_for(lines[0], human)):
            out.append(m)
    return first, out


def _mate_count(analysis: dict, group: list[dict], en: bool) -> str:
    """"You missed mate in one three times, first on move 29." when the same chance came back."""
    first, same = _same_start(analysis, group)
    if len(same) > len([m for m in group if (m.get("better") or {}).get("moves", [None])[0] == first]):
        # Longer mates the engine saw with the same first move: count them as one repeated chance.
        n = len(same)
        board = chess.Board(analysis["positions"][same[0]["ply"]]["fen"])
        san = board.san(chess.Move.from_uci(first))
        move = board.fullmove_number
        if en:
            return f"You missed a forced mate starting with {san} {TIMES_EN.get(n, f'{n} times')}, first on move {move}."
        return (f"Vynucený mat začínající tahem {to_czech(san)} jsi minul {TIMES_CS.get(n, f'{n}krát')}, "
                f"poprvé {_move_in(move)} {move}. tahu.")
    if len(group) < 2:
        return ""
    depths = {m["missedMate"] for m in group}
    n = len(group)
    first = chess.Board(analysis["positions"][group[0]["ply"]]["fen"]).fullmove_number
    if en:
        what = MATE_EN[depths.pop()] if len(depths) == 1 else "a short forced mate"
        return f"You missed {what} {TIMES_EN.get(n, f'{n} times')}, first on move {first}."
    what = MATE_CS[depths.pop()] if len(depths) == 1 else "krátký vynucený mat"
    return f"{what[0].upper() + what[1:]} jsi minul {TIMES_CS.get(n, f'{n}krát')}, poprvé {_move_in(first)} {first}. tahu."


def _what(analysis: dict, m: dict, mine: bool, lang: str) -> str:
    """Plain description of the decision: the verified summary sentence, else the move card."""
    en = lang == "en"
    if m["missedMate"]:
        return _mate_text(analysis, m, mine, en)
    text = T._decision(analysis, m, False, mine, en)
    generic = ("The engine saw the biggest setback" in text) or ("Nejvíc se pozice zhoršila" in text)
    if text and not generic:
        return text
    card = T._lesson(analysis, m["ply"], lang).point
    for prefix in ("V partii ", "In the game "):
        if card.startswith(prefix):
            card = card[len(prefix)].upper() + card[len(prefix) + 1:]
    return card


def _plain(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split()).rstrip(".")


def _better(sentence: str) -> bool:
    return sentence.startswith(("Lepší", "Better"))


def _hypothetical(body: list[str]) -> bool:
    """The decision text turns to a move that was not played (the better move, its line or reason, a possible
    reply, a mate instead of the move); what follows it is no longer about the played move."""
    return any(s.startswith(HYPOTHETICAL) for s in body)


def _reasons(analysis: dict, m: dict, lang: str, what: str) -> tuple[str, list[str]]:
    """The player's error explained further: what the moved piece stopped doing and the concrete better move with
    its verified why, each when the coach can prove it and the decision text does not say it yet.

    Returns the decision text and the sentences to add after it. The cause goes before the alternative; a verified
    better move replaces the card's plainer alternative and the line after it; with neither alternative in the
    text, the card's alternative is added.
    """
    said = _plain(what)
    cause_fn, reason_fn = getattr(T, "decision_cause", None), getattr(T, "better_reason", None)
    cause = (cause_fn(analysis, m["ply"], lang) or "") if cause_fn else ""
    reason = (reason_fn(analysis, m["ply"], lang) or "") if reason_fn else ""
    cause = cause if cause and _plain(cause) not in said else ""
    parts = formulate.sentences(what)
    alternative = next((i for i, s in enumerate(parts) if i and _better(s)), None)
    head, tail = (parts[:alternative], parts[alternative:]) if alternative is not None else (parts, [])
    if reason and _plain(reason) not in said:
        tail = [reason]
    elif not reason and not tail and not (parts and _better(parts[0])):
        card = formulate.sentences(T._lesson(analysis, m["ply"], lang).point)
        extra = next((s for s in card if _better(s) and _plain(s) not in said), "")
        if extra:
            return (what, [cause, extra] if cause else [extra])
    if not cause and tail == parts[alternative or len(parts):]:
        return what, []
    return " ".join(head), ([cause] if cause else []) + tail


def _first_sentence(text: str) -> str:
    parts = formulate.sentences(text)
    return parts[0] if parts else text


def _trade_way(text: str) -> int:
    """Whom an exchange verdict says the trade helped: 1 the player, -1 the opponent, 0 neither."""
    sentences = formulate.sentences(text)
    helped = next((TRADE_HELPED[s] for s in sentences if s in TRADE_HELPED), 0)
    return helped or (1 if any(p in text for p in TRADE_PROSPECTS) else 0)


def _trade(analysis: dict, ply: int, human: str, en: bool, said: str = "") -> list[str]:
    """The verified verdict on the played exchange move ``ply`` belongs to (the same for every move of it), as
    sentences, without those ``said`` already has; [] when there is none.

    The story repeats it only when the exchange was a turning point: the player's state after its last move
    differs from the state before its first move in the direction the verdict gives (helped the player: better,
    helped the opponent: worse). Otherwise the verdict stays on the card alone."""
    verdict = getattr(T, "trade_verdict", None)
    span = getattr(T, "_exchange_span", None)
    text = (verdict(analysis, ply, "en" if en else "cs") or "") if verdict and span else ""
    way = _trade_way(text)
    if not way:
        return []
    try:
        bounds = span(analysis["moves"], analysis["positions"], ply)
    except (KeyError, IndexError):
        return []
    if not bounds:
        return []
    scores = _scores(analysis, human)
    if (state(scores[bounds[1] + 1]) - state(scores[bounds[0]])) * way <= 0:
        return []
    known = _plain(said)
    return [s for s in formulate.sentences(text) if _plain(s) not in known]


def _with_trades(analysis: dict, told: list[tuple[str, int | None]], human: str, en: bool,
                 said: str = "") -> list[str]:
    """Sentences naming moves (with the ply each names), each exchange verdict after the last sentence naming a
    move of that exchange, once."""
    verdicts = [_trade(analysis, ply, human, en, said) if ply is not None else [] for _, ply in told]
    out: list[str] = []
    for i, (sentence, _) in enumerate(told):
        out.append(sentence)
        if verdicts[i] and verdicts[i] not in verdicts[i + 1:] and verdicts[i][0] not in out:
            out += verdicts[i]
    return out


def _consequence(before: int, score: float, own: bool, en: bool, again: bool = False, repeat: bool = False) -> str:
    """The standing right after a named error (``score``), as the end of "... went wrong with X and ...".

    ``repeat``: the sentence before ended with the same standing, which was lost in between and is back now."""
    after, b = state(score), band(score)
    if repeat:
        return ({"won": "you were winning again", "big": "you had a big advantage again",
                 "better": "you were better again", "slight": "you were slightly better again",
                 "level": "the position was level again", "slightly_worse": "you were slightly worse again",
                 "worse": "you were worse again", "lost": "you were losing again"} if en else
                {"won": "zase jsi měl vyhráno", "big": "zase jsi měl velkou výhodu", "better": "zase jsi stál lépe",
                 "slight": "zase jsi stál o něco lépe", "level": "pozice se zase vyrovnala",
                 "slightly_worse": "zase jsi stál o něco hůř", "worse": "zase jsi stál hůř",
                 "lost": "zase jsi stál na prohru"})[b]
    if own:
        if before >= BETTER and after <= WORSE:
            return "the game turned" if en else "hra se obrátila"
        return ({"won": "you were still winning", "big": "you still had a big advantage",
                 "better": "only a smaller edge was left", "slight": "only a slight edge was left",
                 "level": "the position was level", "slightly_worse": "you were slightly worse",
                 "worse": "you were worse", "lost": "you were losing"} if en else
                {"won": "dál jsi měl vyhráno", "big": "zbyla ti pořád velká výhoda",
                 "better": "zbyla ti jen menší výhoda", "slight": "zbyla ti jen malá výhoda",
                 "level": "pozice se vyrovnala", "slightly_worse": "stál jsi o něco hůř",
                 "worse": "stál jsi hůř", "lost": "stál jsi na prohru"})[b]
    if again and after >= BETTER:
        return ({"won": "you were winning again", "big": "you had a big advantage again",
                 "better": "you were better again"} if en else
                {"won": "zase jsi měl vyhráno", "big": "zase jsi měl velkou výhodu",
                 "better": "zase jsi stál lépe"})[b]
    if before <= WORSE and after >= BETTER:
        return "the game turned" if en else "hra se obrátila"
    return ({"won": "you were winning", "big": "you had a big advantage", "better": "you were better",
             "slight": "you were slightly better", "level": "the position was level",
             "slightly_worse": "you were only slightly worse", "worse": "you were only worse",
             "lost": "you were still losing"} if en else
            {"won": "měl jsi vyhráno", "big": "měl jsi velkou výhodu", "better": "stál jsi lépe",
             "slight": "stál jsi o něco lépe", "level": "pozice se vyrovnala",
             "slightly_worse": "stál jsi už jen o něco hůř", "worse": "stál jsi už jen hůř",
             "lost": "dál jsi stál na prohru"})[b]


def _drift(origin: int, before: int, then: str, en: bool) -> str:
    """A change of standing between two moments that no single error caused."""
    if en:
        text = ("the position gradually levelled out" if before == EQUAL else
                "you gradually built a winning position" if before == WON and before > origin else
                "you gradually got the better position" if before == BETTER and before > origin else
                "your position gradually improved, though you were still worse" if before > origin else
                "your advantage gradually shrank" if before == BETTER else
                "you gradually drifted into a worse position" if before == WORSE else
                "you gradually drifted into a lost position")
        return f"{then} {text}."
    text = ("se pozice postupně vyrovnala" if before == EQUAL else
            "sis postupně vypracoval vyhranou pozici" if before == WON and before > origin else
            "ses postupně dostal do lepší pozice" if before == BETTER and before > origin else
            "se tvoje pozice postupně zlepšila, ale stál jsi dál hůř" if before > origin else
            "se tvoje výhoda postupně zmenšila" if before == BETTER else
            "ses postupně dostal do horší pozice" if before == WORSE else
            "ses postupně dostal do prohrané pozice")
    return f"{then} {text}."


def _link(analysis: dict, states: list[int], human: str, start: int, end: int, told: int | None,
          en: bool, said: str = "") -> tuple[str, int | None]:
    """How the standing got from the last told state to the moment at ``end``, and the ply of the last move it
    names (None when it names none).

    Every named error is followed by the standing right after it, never by a later one. The last error named is
    the last one that changed the state before ``end``; the error before it is named too when it started from
    the told state, otherwise the text says the position changed several times in between. "Did not make use
    of it" is said only when the state came back within two plies. A named move that belongs to a played
    exchange brings the exchange's verdict, unless ``said`` (the story so far) already has it.
    """
    moves = analysis["moves"]
    scores = _scores(analysis, human)
    target = states[end]
    first = told is None
    then = ("Before that," if first else "Then") if en else ("Předtím" if first else "Pak")
    if first and all(s == target for s in states[start:end + 1]):
        return (("Until then " + _standing(scores[end], en) + ".") if en else
                ("Do té chvíle " + _standing(scores[end], en) + ".")), None
    origin = states[start] if first else told
    errs = [m for m in moves[start:end] if m["cls"] in BAD and states[m["ply"]] != states[m["ply"] + 1]]

    def named(m: dict) -> str:
        return T._numbered(chess.Board(analysis["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1)

    def wrong(m: dict, opener: str, second: str = "", again: bool = False, repeat: bool = False) -> str:
        """``second``: "again" when the same side erred twice in a row, "but" when the other side answered;
        ``repeat``: the standing is the one the sentence before ended with (it then says "again" itself)."""
        own = m["color"] == human
        tail = _consequence(states[m["ply"]], scores[m["ply"] + 1], own, en, again, repeat)
        if repeat and second == "again":
            second = ""
        if en:
            who = "you" if own else "your opponent"
            opener = "Later, though," if second == "but" else opener
            return f"{opener} {who} {'again ' if second == 'again' else ''}went wrong with {named(m)} and {tail}."
        word = {"again": "znovu ", "but": "ale "}.get(second, "")
        subject = f"jsi {word}chyboval" if own else ("ale soupeř chyboval" if second == "but" else
                                                    f"soupeř {word}chyboval")
        return f"{opener} {subject} tahem {named(m)} a {tail}."

    def unused(m: dict) -> str:
        if m["color"] == human:
            return (f"{then} you went wrong with {named(m)}, but your opponent did not make use of it." if en else
                    f"{then} jsi chyboval tahem {named(m)}, ale soupeř to nevyužil.")
        return (f"{then} your opponent went wrong with {named(m)}, but you did not make use of it." if en else
                f"{then} soupeř chyboval tahem {named(m)}, ale ty jsi to nevyužil.")

    def came_back(k: int) -> bool:
        """The state before move ``k`` was back within two plies and stayed until the moment."""
        back = next((j for j in (k + 2, k + 3) if j <= end and states[j] == states[k]), None)
        return back is not None and all(s == states[k] for s in states[back:end + 1])

    def later(k: int) -> list[tuple[str, None]]:
        """A change no error caused between the last named error and the moment, told on its own."""
        return [] if states[k + 1] == target else [
            (_drift(states[k + 1], target, "After that" if en else "Potom", en), None)]

    def say(*told: tuple[str, int | None]) -> str:
        return " ".join(_with_trades(analysis, list(told), human, en, said))

    if not errs:
        if origin == target:
            if not first:
                return "", None
            return (("Before this move " + _standing(scores[end], en) + ".") if en else
                    ("Před tímto tahem " + _standing(scores[end], en) + ".")), None
        return _drift(origin, target, then, en), None
    last = errs[-1]
    k = last["ply"]
    if states[k] == origin:
        if target == origin and came_back(k):
            return say((unused(last), k)), k
        return say((wrong(last, then), k), *later(k)), k
    if len(errs) >= 2 and states[errs[-2]["ply"]] == origin:
        e = errs[-2]
        if target == origin and e["color"] != last["color"] and came_back(e["ply"]):
            return say((unused(e), e["ply"])), e["ply"]
        same = e["color"] == last["color"]
        again = last["color"] != human and origin >= BETTER
        repeat = band(scores[e["ply"] + 1]) == band(scores[k + 1])
        return say((wrong(e, then), e["ply"]),
                   (wrong(last, "Then" if en else "Potom", "again" if same else "but", again, repeat), k),
                   *later(k)), k
    if len(errs) == 1:
        return say((_drift(origin, states[k], then, en), None), (wrong(last, "Then" if en else "Potom"), k),
                   *later(k)), k
    if len(_sides(states[start:k + 1])) > 2:
        several = ("Before that, the lead changed hands several times." if first else
                   "The lead changed hands several times in between.") if en else (
            "Předtím se vedení několikrát změnilo." if first else "Vedení se mezitím několikrát změnilo.")
    else:
        several = ("Before that, your position changed several times." if first else
                   "Your position changed several times in between.") if en else (
            "Předtím se tvoje pozice několikrát změnila." if first else "Tvoje pozice se mezitím několikrát změnila.")
    return say((several, None), (wrong(last, "Then" if en else "Pak"), k), *later(k)), k


def _lead(analysis: dict, moment: Moment, m: dict, en: bool, told_phase: str = "", biggest: bool = True) -> str:
    """``told_phase``: the phase the previous moment already named; the same phase is not repeated.
    ``biggest``: a missed chance is the player's largest loss of the game, so it may be called the biggest."""
    phase = _phase(analysis, m, en)
    if phase == told_phase:
        phase = ""
    number = T._numbered(chess.Board(analysis["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1)
    blame = m["by"] != "human" and m["cls"] in BAD
    at = f" {phase}" if phase else ""
    if moment.kind == "decisive":
        if blame:
            return (f"The decisive turn came {phase}." if en else f"Rozhodující zlom přišel {phase}.") if phase else (
                "Then came the decisive turn." if en else "Přišel rozhodující zlom.")
        return f"The decisive turn came{at} with {number}." if en else f"Rozhodující zlom přišel{at} tahem {number}."
    if moment.kind == "mate":
        if en:
            return f"{phase[0].upper() + phase[1:]}, you overlooked a mate at {number}." if phase else (
                f"At {number} you overlooked a mate.")
        return f"{phase[0].upper() + phase[1:]} jsi u tahu {number} přehlédl mat." if phase else (
            f"U tahu {number} jsi přehlédl mat.")
    if moment.kind == "missed":
        if not biggest:
            return f"You had a good chance{at}, at {number}." if en else f"Dobrou příležitost jsi měl{at} u tahu {number}."
        return f"Your biggest chance came{at}, at {number}." if en else f"Největší šanci jsi měl{at} u tahu {number}."
    if moment.kind == "good":
        return f"Your best moment came{at} with {number}." if en else f"Nejlepší chvíli jsi měl{at} tahem {number}."
    if moment.kind == "slip":
        return f"A key moment came{at} at {number}." if en else f"Klíčová chvíle přišla{at} u tahu {number}."
    return f"An instructive moment came{at} with {number}." if en else f"Poučná chvíle přišla{at} u tahu {number}."


def _moment_texts(analysis: dict, chosen: list[Moment], human: str,
                  lang: str) -> list[tuple[str, list[str], str, int | None]]:
    """The moment paragraphs in game order: text, the sentences a rewrite must keep, the link and the move it names.

    The standing before the first moment is told once; later moments open with what changed since the
    previous one, naming the error that changed it.
    """
    en = lang == "en"
    moves = analysis["moves"]
    states = _states(analysis, human)
    scores = _scores(analysis, human)
    mates = _mate_group(analysis, human)
    top = max((x["loss"] for x in _mine(analysis, human)), default=0.0)
    told: int | None = None
    told_phase = ""
    start = 0
    out = []
    for moment in chosen:
        m = moves[moment.ply]
        mine = m["by"] == "human"
        before, after = states[m["ply"]], states[m["ply"] + 1]
        score = scores[m["ply"] + 1]
        number = T._numbered(chess.Board(analysis["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1)
        lead = _lead(analysis, moment, m, en, told_phase, biggest=m["loss"] >= top - 1e-9)
        told_phase = _phase(analysis, m, en)
        link, named = ("", None) if (told is None and moment.kind == "good") else _link(
            analysis, states, human, start, m["ply"], told, en, " ".join(t for t, *_ in out))
        parts = [lead, link] if told is None else [link, lead]
        must = [lead, link]
        if not mine and m["cls"] in BAD and moment.kind == "decisive":
            blame = (f"{'Then y' if told is None else 'Y'}our opponent went wrong with {number}." if en else
                     f"{'Pak s' if told is None else 'S'}oupeř chyboval tahem {number}.")
            parts.append(blame)
            must.append(blame)
        if moment.kind == "slip":
            slip = _slipped(before, score, en)
            parts.append(slip)
            must.append(slip)
        what = _what(analysis, m, mine, lang)
        reasons: list[str] = []
        own_error = mine and m["cls"] in BAD and moment.kind in ("slip", "decisive", "instructive")
        if own_error:
            what, reasons = _reasons(analysis, m, lang, what)
        # For the player's own error the sentences that say what went wrong are kept, not just the move.
        must += formulate.sentences(what)[:3] if own_error else [_first_sentence(what)]
        body = formulate.sentences(what) + reasons
        trade = [] if moment.kind == "mate" or m["missedMate"] else _trade(
            analysis, m["ply"], human, en, " ".join([*(t for t, *_ in out), link, *body]))
        if trade:
            # The exchange this move belongs to is judged once, before the better move like on its card.
            at = next((i for i, s in enumerate(body) if i and _better(s)), len(body))
            body[at:at] = trade
        parts += body
        must += reasons + trade
        if m["missedMate"] and mates and m["ply"] == mates[0]["ply"]:
            count = _mate_count(analysis, mates, en)
            parts.append(count)
            must.append(count)
        told, start = after, m["ply"] + 1
        if moment.kind != "good" and after != before:
            verdict = _verdict(before, score, en, number if _hypothetical(body) else "")
            parts.append(verdict)
            must.append(verdict)
            nxt = m["ply"] + 1
            if nxt < len(moves) and moves[nxt]["cls"] in BAD and (states[nxt + 1] - after) * (before - after) > 0:
                unused = (("Your opponent did not make use of it." if mine else "You did not make use of it.") if en else
                          ("Soupeř to ale nevyužil." if mine else "Ty jsi to ale nevyužil."))
                parts.append(unused)
                must.append(unused)  # the next moment's link starts from the standing this sentence tells
                told, start = states[nxt + 1], nxt + 1
        out.append((" ".join(p for p in parts if p), [s for s in must if s], link, named))
    return out


def _sides(states: list[int]) -> list[int]:
    """Who led, run by run; a lead that lasted a single position (taken straight back) does not count."""
    runs: list[list[int]] = []
    for s in states:
        side = 1 if s >= BETTER else -1 if s <= WORSE else 0
        if runs and runs[-1][0] == side:
            runs[-1][1] += 1
        else:
            runs.append([side, 1])
    out: list[int] = []
    for side, length in runs:
        if side and length > 1 and (not out or out[-1] != side):
            out.append(side)
    return out


def _accurate_but_mate(analysis: dict, states: list[int], human: str, en: bool) -> str:
    """The quality line of an accurate game with an overlooked mate: "only the mate" when no other error of the
    player lost at least ``SERIOUS`` of the expected score, otherwise the other errors too, and that they cost
    the advantage only when one of them did (the score right after it fell from at least better to below a slight
    edge), and that they reduced it when the player kept at least a slight edge after every such drop."""
    errors = [m for m in _mine(analysis, human) if not m["missedMate"] and m["loss"] >= SERIOUS]
    if not errors:
        return "You played accurately, but you overlooked a mate." if en else "Hrál jsi přesně, jen jsi přehlédl mat."
    scores = _scores(analysis, human)
    drops = [scores[m["ply"] + 1] for m in errors
             if states[m["ply"]] >= BETTER and state(scores[m["ply"] + 1]) < states[m["ply"]]]
    # The story still tells a slight edge (``SLIGHT``) as an advantage, so the intro must not call it lost.
    cost = any(after < SLIGHT for after in drops)
    reduced = not cost and bool(drops)
    one = len(errors) == 1
    if en:
        if cost:
            what = "one error cost you your advantage and you" if one else "a few errors cost you your advantage and you"
        elif reduced:
            what = "one error reduced your advantage and you" if one else "a few errors reduced your advantage and you"
        else:
            what = "you made one serious error and" if one else "you made a few serious errors and"
        return f"You mostly played accurately, but {what} also missed a mate."
    what = (("jedna chyba tě stála výhodu" if one else "pár chyb tě stálo výhodu") if cost else
            ("jedna chyba ti výhodu zmenšila" if one else "pár chyb ti výhodu zmenšilo") if reduced else
            ("jednou jsi hrubě chyboval" if one else "udělal jsi pár hrubých chyb"))
    return f"Většinou jsi hrál přesně, ale {what} a přehlédl jsi i mat."


def _intro(analysis: dict, human: str, result: dict, lang: str) -> str:
    """The course of the whole game, opening included, from every evaluated position."""
    en = lang == "en"
    moves = analysis["moves"]
    states = _states(analysis, human)
    sides = _sides(states)
    switches = len(sides) - 1
    winner = result.get("winner")
    low, high = min(states), max(states)
    if switches >= 2:
        times = TIMES_EN.get(switches, "several times") if en else ("dvakrát" if switches == 2 else "několikrát")
        if en:
            text = (f"The lead changed hands {times} before you won." if winner == human else
                    f"The lead changed hands {times}, but in the end you lost." if winner else
                    f"The lead changed hands {times} and the game ended in a draw.")
        else:
            text = (f"Vedení se {times} změnilo, nakonec jsi vyhrál." if winner == human else
                    f"Vedení se {times} změnilo, nakonec jsi ale prohrál." if winner else
                    f"Vedení se {times} změnilo, partie skončila remízou.")
    elif winner == human:
        ahead = next((i for i, s in enumerate(states) if s >= BETTER), None)
        held = ahead is not None and all(s >= BETTER for s in states[ahead:])
        if low >= EQUAL:
            text = (("You were in control: your opponent never got the upper hand." if held else
                     "Your opponent never got the upper hand.") if en else
                    ("Partii jsi měl pevně v rukou, soupeř se do výhody nedostal." if held else
                     "Soupeř se do výhody ani jednou nedostal."))
        elif low == LOST:
            text = ("You won even though you were losing at one stage." if en else
                    "Vyhrál jsi, i když jsi v jedné fázi stál na prohru.")
        else:
            text = ("You won even though you were worse at one stage." if en else
                    "Vyhrál jsi, i když jsi v jedné fázi stál hůř.")
    elif winner:
        behind = next((i for i, s in enumerate(states) if s < EQUAL), None)
        if high == WON:
            text = ("You lost even though you were winning at one point." if en else
                    "Prohrál jsi, přestože jsi v jedné chvíli měl vyhráno.")
        elif high >= BETTER:
            text = ("You lost even though you were better at one point." if en else
                    "Prohrál jsi, přestože jsi byl v jedné chvíli ve výhodě.")
        elif behind is not None and all(s < EQUAL for s in states[behind:]):
            text = ("Your opponent took the lead and did not let it go." if en else
                    "Soupeř se dostal do vedení a už ho nepustil.")
        elif behind is not None:
            text = ("Your opponent took the lead; the position levelled out again, but in the end you lost." if en else
                    "Soupeř se dostal do vedení, pozice se pak ještě vyrovnala, ale nakonec jsi prohrál.")
        else:
            text = "The game was decided late." if en else "Partie se rozhodla až na konci."
    else:
        text = ("A draw, although you were winning at one point." if high == WON else
                "A draw, although you were better at one point." if high >= BETTER else
                "A draw, although you were worse at one point." if low <= WORSE else
                "A balanced game that ended in a draw.") if en else (
            "Remíza, i když jsi v jedné chvíli měl vyhráno." if high == WON else
            "Remíza, i když jsi byl v jedné chvíli ve výhodě." if high >= BETTER else
            "Remíza, i když jsi v jedné chvíli stál hůř." if low <= WORSE else
            "Vyrovnaná partie, která skončila remízou.")
    own = [m for m in moves if m["color"] == human and not m["forced"]]
    quality = T._quality(analysis["accuracy"][human], True, en, len(own))
    accuracy = analysis["accuracy"][human] or 0
    decisive = _decisive(analysis, states, human, result) if winner and winner != human else None
    if quality and _mate_group(analysis, human) and accuracy >= 80:
        # High accuracy and an overlooked mate in the same game: say both, never "very accurately" alone, and
        # "only the mate" only when no other error of the player cost as much as a fifth of a point.
        quality = _accurate_but_mate(analysis, states, human, en)
    elif quality and accuracy >= 80 and decisive is not None and moves[decisive]["color"] == human \
            and moves[decisive]["cls"] in BAD:
        # A lost game the player's own error decided is never "played accurately" alone.
        m = moves[decisive]
        number = T._numbered(chess.Board(analysis["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1)
        quality = (f"You played accurately for most of the game, but {number} decided it." if en else
                   f"Většinu partie jsi hrál přesně, ale rozhodl tah {number}.")
    return " ".join(filter(None, [text, quality]))


def _files(files: list[int], en: bool) -> str:
    names = [chess.FILE_NAMES[f] for f in files]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + (" and " if en else " a ") + names[-1]
    if en:
        return f"the {joined}-file" if len(names) == 1 else f"the {'-, '.join(names[:-1])}- and {names[-1]}-files"
    return f"sloupci {joined}" if len(names) == 1 else f"sloupcích {joined}"


def _castling(analysis: dict, upto: int) -> dict[chess.Color, tuple[int, bool]]:
    """Ply and side (kingside?) of each side's castling before ``upto``, from the moves actually played."""
    moves = [chess.Move.from_uci(m["uci"]) for m in analysis["moves"][:upto]]
    start = chess.Board(analysis["positions"][0]["fen"])
    out: dict[chess.Color, tuple[int, bool]] = {}
    for color, i in insight.castling_history(start, moves).items():
        board = chess.Board(analysis["positions"][i]["fen"])
        out[color] = (i, board.is_kingside_castling(moves[i]))
    return out


def _sheltered(square: int, color: chess.Color, kingside: bool) -> bool:
    """The king still behind its castled wing: on the back rank of that wing or tucked in front of the corner."""
    home = 0 if color == chess.WHITE else 7
    second = 1 if color == chess.WHITE else 6
    rank, file = chess.square_rank(square), chess.square_file(square)
    if kingside:
        return (rank == home and file >= 5) or (rank == second and file >= 6)
    return (rank == home and file <= 3) or (rank == second and file <= 1)


def _kings(analysis: dict, board: chess.Board, ply: int, me: chess.Color, en: bool) -> list[str]:
    """Where the kings stood after the opening, judged from who castled and where the king went since."""
    castled = _castling(analysis, ply)
    out = []
    for color in (me, not me):
        if color not in castled:
            continue
        at, kingside = castled[color]
        king = board.king(color)
        if king is None or _sheltered(king, color, kingside):
            continue
        walk = None
        for m in analysis["moves"][at + 1:ply]:
            b = chess.Board(analysis["positions"][m["ply"]]["fen"])
            move = chess.Move.from_uci(m["uci"])
            if b.turn == color and b.piece_type_at(move.from_square) == chess.KING:
                walk = (b, move)
        if walk is None:
            continue
        b, move = walk
        sq = chess.square_name(move.to_square)
        mine, capture = color == me, b.is_capture(move)
        if en:
            out.append((f"You had already castled, but taking on {sq} brought your king back out." if capture else
                        f"You had already castled, but then your king walked out to {sq}.") if mine else
                       (f"Your opponent had already castled, but taking on {sq} brought the king back out." if capture else
                        f"Your opponent had already castled, but then the king walked out to {sq}."))
        else:
            out.append((f"Ty jsi už měl krále po rošádě schovaného, ale braním na {sq} jsi s ním vyšel ven." if capture else
                        f"Ty jsi už měl krále po rošádě schovaného, ale pak jsi s ním vyšel na {sq}.") if mine else
                       (f"Soupeř už měl krále po rošádě schovaného, ale braním na {sq} s ním vyšel ven." if capture else
                        f"Soupeř už měl krále po rošádě schovaného, ale pak s ním vyšel na {sq}."))
    if out:
        return out
    mine_castled, their_castled = me in castled, (not me) in castled
    if mine_castled != their_castled:
        other = board.king(not me if mine_castled else me)
        centre = other is not None and chess.square_file(other) in (3, 4)
        if en:
            return [("You had castled, while your opponent’s king was still in the centre." if mine_castled else
                     "Your opponent had castled, while your king was still in the centre.") if centre else
                    ("You had castled, your opponent had not." if mine_castled else
                     "Your opponent had castled, you had not.")]
        return [("Ty jsi měl rošádu hotovou, soupeřův král ale zůstal ve středu." if mine_castled else
                 "Soupeř měl rošádu hotovou, tvůj král ale zůstal ve středu.") if centre else
                ("Ty jsi měl rošádu hotovou, soupeř ne." if mine_castled else
                 "Soupeř měl rošádu hotovou, ty ne.")]
    if not mine_castled and not their_castled and board.king(me) in (chess.E1, chess.E8):
        return ["Neither king had castled yet." if en else "Ani jeden král ještě nebyl v bezpečí po rošádě."]
    return []


def _plans(analysis: dict, human: str, lang: str) -> tuple[str, int | None]:
    """Where the kings stood, development and pawn structure once the opening was over."""
    en = lang == "en"
    moves = analysis["moves"]
    if len(moves) < 12 or analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        return "", None
    ply = next((m["ply"] for m in moves if m["phase"] != "opening"), None)
    if ply is None:
        ply = min(len(moves), 20)
    ply = max(ply, 12)
    # Never count the material in the middle of an exchange: look after its last capture on the same square.
    while (ply < len(moves) and moves[ply - 1].get("captureSquare") is not None
           and moves[ply].get("captureSquare") == moves[ply - 1]["captureSquare"]):
        ply += 1
    if ply > len(moves) - 4:
        return "", None  # the game was over before any plan could matter
    board = chess.Board(analysis["positions"][ply]["fen"])
    me = chess.WHITE if human == "white" else chess.BLACK
    them = not me
    sentences = []
    sentences.extend(_kings(analysis, board, ply, me, en))
    dev_me, dev_them = insight.developed(board, me), insight.developed(board, them)
    if abs(dev_me - dev_them) >= 2:
        ahead = dev_me > dev_them
        if en:
            sentences.append(f"{'You were' if ahead else 'Your opponent was'} ahead in development: "
                             f"{max(dev_me, dev_them)} minor pieces out against {min(dev_me, dev_them)}.")
        else:
            sentences.append(f"{'Ty jsi byl' if ahead else 'Soupeř byl'} napřed ve vývinu: "
                             f"{max(dev_me, dev_them)} lehké figury ve hře proti {min(dev_me, dev_them)}.")
    for color, who in ((me, True), (them, False)):
        doubled = sorted(insight.doubled_files(board, color))
        isolated = sorted(insight.isolated_files(board, color) - set(doubled))
        if doubled:
            sentences.append((f"{'You' if who else 'Your opponent'} had doubled pawns on {_files(doubled, en)}." if en else
                              f"{'Ty jsi měl' if who else 'Soupeř měl'} zdvojené pěšce na {_files(doubled, en)}."))
        elif isolated:
            many = len(isolated) > 1
            if en:
                owner = "Your" if who else "Your opponent’s"
                sentences.append(f"{owner} {'pawns' if many else 'pawn'} on {_files(isolated, en)} "
                                 f"{'were' if many else 'was'} isolated.")
            elif many:
                sentences.append(f"{'Tvoji' if who else 'Soupeřovi'} pěšci na {_files(isolated, en)} byli izolovaní.")
            else:
                sentences.append(f"{'Tvůj' if who else 'Soupeřův'} pěšec na {_files(isolated, en)} byl izolovaný.")
    balance = motifs.balance(board, me)
    # Game 23, 11.hxg3: three points down with a bishop hanging is not the standing; the count is told only when the
    # evaluation does not contradict it.
    outlook = _scores(analysis, human)[ply]
    if (balance < 0 and outlook >= SLIGHT) or (balance > 0 and outlook <= SLIGHTLY_WORSE):
        balance = 0
    if abs(balance) >= 2:
        sentences.append((f"{'You were' if balance > 0 else 'Your opponent was'} {abs(balance)} points of material up." if en else
                          f"{'Ty jsi měl' if balance > 0 else 'Soupeř měl'} o {abs(balance)} body materiálu víc."
                          if abs(balance) < 5 else
                          f"{'Ty jsi měl' if balance > 0 else 'Soupeř měl'} o {abs(balance)} bodů materiálu víc."))
    if not sentences:
        return "", None
    if ply % 2 == 0:
        lead = f"After move {ply // 2}: " if en else f"Po {ply // 2}. tahu: "
    else:
        lead = "After the opening: " if en else "Po zahájení: "
    first = sentences[0]
    first = first[0].lower() + first[1:]
    return lead + " ".join([first] + sentences[1:3]), ply - 1


def _lessons(analysis: dict, human: str, result: dict, patterns: dict, lang: str) -> list[Paragraph]:
    """The game's main lesson first, then at most two more; situational tips only when no lesson covers them."""
    en = lang == "en"
    plan = T._plan(analysis, lang)
    themes = {theme for theme, _ in plan.values()}
    found: list[tuple[str, int | None]] = [(habit, ply) for ply, (_, habit) in plan.items()]
    tips = []
    if (result.get("reason") == "resign" and result.get("winner") not in (None, human)
            and ep(analysis["positions"][-1]["eval"], human) > .47):
        tips.append("Before resigning, check your forcing moves, especially checks and captures." if en else
                    "Než se vzdáš, projdi si vlastní šachy a braní. Najdeš ještě protiútok?")
    if result.get("reason") == "timeout" and result.get("winner") not in (None, human):
        tips.append("Keep a reserve on the clock. An advantage on the board is not enough if time runs out." if en else
                    "Nech si rezervu na hodinách. Převaha na desce nestačí, když dojde čas.")
    if ("accept", T.BLACKBURNE) in patterns.values() and "trap" not in themes:
        tips.append("Before taking a free pawn, look for a counterattack near your own king." if en else
                    "Než vezmeš nabízeného pěšce, hledej protiútok u vlastního krále.")
    last = chess.Board(analysis["positions"][-1]["fen"])
    if last.is_checkmate() and T._pinned_defence(last, en) and "pin" not in themes:
        tips.append("Check whether a defender is pinned before counting on it." if en else
                    "U každého obránce si ověř, jestli není ve vazbě.")
    for tip in tips:
        if all(tip != habit for habit, _ in found):
            found.insert(1 if found else 0, (tip, None))
    return [Paragraph(f"lesson{n}", habit, ply) for n, (habit, ply) in enumerate(found[:3])]


def _no_lesson(analysis: dict, human: str, en: bool) -> Paragraph | None:
    mine = [m for m in analysis["moves"] if m["color"] == human and m["by"] == "human" and not m["forced"]]
    if len(mine) >= 8 and not any(m["cls"] in BAD for m in mine):
        return Paragraph("lesson0", "No big lesson today: you played carefully." if en else
                         "Dnes žádná velká lekce, hrál jsi pozorně.")
    return None


def story(game: dict, analysis: dict, lang: str) -> list[Paragraph]:
    """The story in reading order: intro, opening, the plans and moments in game order, the ending, lessons.

    A lesson shown on one of the moments follows that moment's paragraph and is appended to it
    (``attach``); every other lesson is general and has no ply. "Next time" labels the first lesson read.
    """
    en = lang == "en"
    human = game["humanColor"]
    result = game.get("result") or {}
    moves = analysis["moves"]
    if not moves:
        return [Paragraph("end", T._ending(result, human, en))]
    patterns = {i: p for i in range(min(len(moves), T.BOOK_MAX_PLY)) if (p := T._pattern(analysis, i))}
    pattern = next((p for p in reversed(patterns.values()) if p[0] in ("trap", "offer")), None)
    out = [Paragraph("intro", _intro(analysis, human, result, lang)),
           Paragraph("start", T._start(analysis, lang, pattern))]
    chosen = moments(analysis, human, result, lang)
    lessons = _lessons(analysis, human, result, patterns, lang)
    narrative: list[tuple[int, int, list[Paragraph]]] = []
    plies = {c.ply for c in chosen}

    def nearest(ply: int | None) -> int | None:
        # A lesson within one move of a moment belongs to the same episode.
        near = [c.ply for c in chosen if ply is not None and abs(c.ply - ply) <= 2]
        return min(near, key=lambda c: (abs(c - ply), -c)) if near else None

    links: dict[str, tuple[str, int | None]] = {}
    for n, (moment, (text, must, link, named)) in enumerate(zip(chosen, _moment_texts(analysis, chosen, human, lang))):
        key = f"moment{n}"
        links[key] = (link, named)
        tied = [Paragraph(p.key, p.text, None, key) for p in lessons if nearest(p.ply) == moment.ply and text]
        narrative.append((moment.ply, 0, [Paragraph(key, text, moment.ply, must=must), *tied]))
    plans, at = _plans(analysis, human, lang)
    if plans:
        narrative.append((at, 1, [Paragraph("plans", plans, None if at in plies else at, must=[_first_sentence(plans)])]))
    narrative.sort(key=lambda x: (x[0], x[1]))
    for (_, _, group), (_, _, following) in zip(narrative, narrative[1:]):
        p, nxt = group[0], following[0]
        link, named = links.get(nxt.key, ("", None))
        if p.key == "plans" and p.ply is not None and named is not None and named <= p.ply and nxt.text.startswith(link + " "):
            # The change happened by the position the plans describe: tell it there, in game order.
            counted = set(MATERIAL_UP.findall(link))
            plans_text = formulate.sentences(p.text)
            plans_text = plans_text[:1] + [s for s in plans_text[1:] if not set(MATERIAL_UP.findall(s)) & counted]
            p.text, p.must = " ".join([link, *plans_text]), [link, *p.must]
            nxt.text, nxt.must = nxt.text[len(link) + 1:], [s for s in nxt.must if s != link]
    for _, _, paragraphs in narrative:
        out.extend(paragraphs)
    attached = {p.key for p in out if p.attach}
    # A lesson read anywhere but under its own move names the move it is about.
    elsewhere = {p.key: p.ply for p in lessons if p.ply is not None and (p.ply not in plies or p.key not in attached)}
    # A lesson without its own moment still comes before the final result, never after the mate.
    out.extend(Paragraph(p.key, p.text) for p in lessons if p.key not in attached)
    out.append(Paragraph("end", T._finish(result, human, analysis, en)))
    first = True
    for p in out:
        if p.key.startswith("lesson"):
            label = ("Next time" if en else "Pro příště") if first else ("Also" if en else "A ještě")
            if (at := elsewhere.get(p.key)) is not None and at < len(moves):
                m = moves[at]
                number = T._numbered(chess.Board(analysis["positions"][at]["fen"]), [m["uci"]], en, 1)
                label += f" (at {number})" if en else f" (k tahu {number})"
            p.text, first = f"{label}: {p.text}", False
    if not lessons and (plain := _no_lesson(analysis, human, en)):
        out.append(plain)
    return [p for p in out if p.text]
