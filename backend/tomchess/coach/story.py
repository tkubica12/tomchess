"""The game story: a short chronological account built only from verified facts.

Outline: one sentence about the course of the game, the opening and the plans it left, at most three
turning points (the decisive one, the biggest missed chance, the most instructive), how the game ended and
the game's lessons. Turning points come from changes of the player's state (won, better, equal, worse,
lost) on the engine's expected score, so returns to an earlier state count as well. Every paragraph that
talks about a concrete moment carries the ply it can be shown at.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis import insight, motifs
from ..analysis.classify import BAD, MISTAKE, ep
from . import teaching as T

# Expected score of the player: won, better, equal, worse, lost.
WON, BETTER, EQUAL, WORSE, LOST = 4, 3, 2, 1, 0
MAX_MOMENTS = 3
RETURN_PLIES = 3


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


@dataclass
class Paragraph:
    key: str
    text: str
    ply: int | None = None


@dataclass
class Moment:
    kind: str  # decisive, missed, instructive, good
    ply: int
    weight: float


def _states(analysis: dict, human: str) -> list[int]:
    return [state(ep(p["eval"], human)) for p in analysis["positions"]]


def _phase(m: dict, en: bool) -> str:
    return {"opening": ("in the opening", "v zahájení"), "middlegame": ("in the middlegame", "ve střední hře"),
            "endgame": ("in the endgame", "v koncovce")}[m["phase"]][0 if en else 1]


def _standing(s: int, en: bool) -> str:
    if en:
        return {WON: "you were winning", BETTER: "you were better", EQUAL: "the position was level",
                WORSE: "you were worse", LOST: "you were losing"}[s]
    return {WON: "jsi měl vyhráno", BETTER: "jsi stál lépe", EQUAL: "byla pozice vyrovnaná",
            WORSE: "jsi stál hůř", LOST: "jsi stál na prohru"}[s]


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


def moments(analysis: dict, human: str, result: dict, lang: str) -> list[Moment]:
    """At most three moments in game order: decisive, biggest missed chance, most instructive."""
    moves = analysis["moves"]
    if not moves:
        return []
    states = _states(analysis, human)
    chosen: list[Moment] = []
    taken: set[int] = set()

    def add(kind: str, ply: int | None, weight: float) -> None:
        if ply is None or len(chosen) >= MAX_MOMENTS:
            return
        if any(abs(ply - p) <= 2 for p in taken):
            return
        chosen.append(Moment(kind, ply, weight))
        taken.add(ply)

    decisive = _decisive(analysis, states, human, result)
    add("decisive", decisive, moves[decisive]["loss"] if decisive is not None else 0)

    # The game's main lesson outranks a nearby missed chance: both are one episode, told once.
    mine = [m for m in moves if m["color"] == human and m["by"] == "human" and not m["forced"]]
    missed = [m for m in mine if m["cls"] in ("miss", "more") or m["missedMate"]
              or (m["cls"] in BAD and states[m["ply"]] >= BETTER and _settled(states, m["ply"]) < states[m["ply"]])]
    lessons = T._plan(analysis, lang)
    if lessons:
        main = next(iter(lessons))
        add("missed" if any(m["ply"] == main and m["cls"] != "more" for m in missed) else "instructive", main, 0.0)

    if missed:
        best = max(missed, key=lambda m: (m["cls"] != "more", m["loss"] + (0.2 if m["missedMate"] else 0), -m["ply"]))
        add("missed", best["ply"], best["loss"])

    for m in sorted((m for m in mine if m["cls"] in BAD and m["loss"] >= MISTAKE), key=lambda m: -m["loss"]):
        if state(m["epBefore"]) != state(m["epAfter"]):
            add("instructive", m["ply"], m["loss"])
    if len(chosen) < MAX_MOMENTS:
        good = [m for m in mine if m["cls"] in ("brilliant", "great")]
        if good:
            add("good", max(good, key=lambda m: (m["cls"] == "brilliant", m["epAfter"]))["ply"], 0.0)
    return sorted(chosen, key=lambda c: c.ply)


def _what(analysis: dict, m: dict, mine: bool, lang: str) -> str:
    """Plain description of the decision: the verified summary sentence, else the move card."""
    en = lang == "en"
    text = T._decision(analysis, m, False, mine, en)
    generic = ("The engine saw the biggest setback" in text) or ("Nejvíc se pozice zhoršila" in text)
    if text and not generic:
        return text
    card = T._lesson(analysis, m["ply"], lang).point
    for prefix in ("V partii ", "In the game "):
        if card.startswith(prefix):
            card = card[len(prefix)].upper() + card[len(prefix) + 1:]
    return card


def _moment_text(analysis: dict, moment: Moment, human: str, lang: str) -> str:
    en = lang == "en"
    moves = analysis["moves"]
    m = moves[moment.ply]
    mine = m["by"] == "human"
    states = _states(analysis, human)
    before, after = states[m["ply"]], states[m["ply"] + 1]
    phase = _phase(m, en)
    number = T._numbered(chess.Board(analysis["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1)
    blame = not mine and m["cls"] in BAD
    at = "" if blame else (f" with {number}" if en else f" tahem {number}")
    if moment.kind == "decisive":
        lead = (f"The decisive turn came {phase}{at}." if en else
                f"Rozhodující zlom přišel {phase}{at}.")
    elif moment.kind == "missed":
        lead = (f"Your biggest chance came {phase}, at {number}." if en else
                f"Největší šanci jsi měl {phase} u tahu {number}.")
    elif moment.kind == "good":
        lead = (f"Your best moment came {phase} with {number}." if en else
                f"Nejlepší chvíli jsi měl {phase} tahem {number}.")
    else:
        lead = (f"An instructive moment came {phase} with {number}." if en else
                f"Poučná chvíle přišla {phase} u tahu {number}.")
    parts = [lead]
    if moment.kind != "good":
        parts.append(("Until then " + _standing(before, en) + ".") if en else
                     ("Do té chvíle " + _standing(before, en) + "."))
    if blame:
        parts.append(f"Then your opponent went wrong with {number}." if en else f"Pak soupeř chyboval tahem {number}.")
    parts.append(_what(analysis, m, mine, lang))
    if moment.kind != "good" and after != before:
        parts.append(("After that " + _standing(after, en) + ".") if en else ("Potom už " + _standing(after, en) + "."))
        nxt = m["ply"] + 1
        if nxt < len(moves) and moves[nxt]["cls"] in BAD and (states[nxt + 1] - after) * (before - after) > 0:
            parts.append(("Your opponent did not make use of it." if mine else "You did not make use of it.") if en else
                         ("Soupeř to ale nevyužil." if mine else "Ty jsi to ale nevyužil."))
    return " ".join(p for p in parts if p)


def _intro(analysis: dict, human: str, result: dict, lang: str) -> str:
    en = lang == "en"
    moves = analysis["moves"]
    states = _states(analysis, human)
    opening_end = next((m["ply"] for m in moves if m["phase"] != "opening"), len(moves))
    later = states[opening_end:] or states[-1:]
    winner = result.get("winner")
    if winner == human:
        text = ("You were in control: your opponent never got the upper hand." if min(later) >= EQUAL else
                "You won even though you were worse at one stage.") if en else (
            "Partii jsi měl pevně v rukou, soupeř se do výhody nedostal." if min(later) >= EQUAL else
            "Vyhrál jsi, i když jsi v jedné fázi stál hůř.")
    elif winner:
        text = ("You lost even though you were better at one point." if max(later) >= BETTER else
                "Your opponent took the lead and did not let it go." if min(later) < EQUAL else
                "The game was decided late.") if en else (
            "Prohrál jsi, přestože jsi byl v jedné chvíli ve výhodě." if max(later) >= BETTER else
            "Soupeř se dostal do vedení a už ho nepustil." if min(later) < EQUAL else
            "Partie se rozhodla až na konci.")
    else:
        text = ("A draw, although you were better at one point." if max(later) >= BETTER else
                "A draw, although you were worse at one point." if min(later) <= WORSE else
                "A balanced game that ended in a draw.") if en else (
            "Remíza, i když jsi byl v jedné chvíli ve výhodě." if max(later) >= BETTER else
            "Remíza, i když jsi v jedné chvíli stál hůř." if min(later) <= WORSE else
            "Vyrovnaná partie, která skončila remízou.")
    own = [m for m in moves if m["color"] == human and not m["forced"]]
    quality = T._quality(analysis["accuracy"][human], True, en, len(own))
    return " ".join(filter(None, [text, quality]))


def _files(files: list[int], en: bool) -> str:
    names = [chess.FILE_NAMES[f] for f in files]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + (" and " if en else " a ") + names[-1]
    if en:
        return f"the {joined}-file" if len(names) == 1 else f"the {'-, '.join(names[:-1])}- and {names[-1]}-files"
    return f"sloupci {joined}" if len(names) == 1 else f"sloupcích {joined}"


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
    if ply > len(moves) - 4:
        return "", None  # the game was over before any plan could matter
    board = chess.Board(analysis["positions"][ply]["fen"])
    me = chess.WHITE if human == "white" else chess.BLACK
    them = not me
    sentences = []
    mine_castled, their_castled = insight.castled(board, me), insight.castled(board, them)
    if mine_castled != their_castled:
        if en:
            sentences.append("You had castled, while your opponent’s king was still in the centre." if mine_castled else
                             "Your opponent had castled, while your king was still in the centre.")
        else:
            sentences.append("Ty jsi měl rošádu hotovou, soupeřův král ale zůstal ve středu." if mine_castled else
                             "Soupeř měl rošádu hotovou, tvůj král ale zůstal ve středu.")
    elif not mine_castled and not their_castled and board.king(me) in (chess.E1, chess.E8):
        sentences.append("Neither king had castled yet." if en else "Ani jeden král ještě nebyl v bezpečí po rošádě.")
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
    if abs(balance) >= 2:
        sentences.append((f"{'You were' if balance > 0 else 'Your opponent was'} {abs(balance)} points of material up." if en else
                          f"{'Ty jsi měl' if balance > 0 else 'Soupeř měl'} o {abs(balance)} body materiálu víc."
                          if abs(balance) < 5 else
                          f"{'Ty jsi měl' if balance > 0 else 'Soupeř měl'} o {abs(balance)} bodů materiálu víc."))
    if not sentences:
        return "", None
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
    out = []
    for n, (habit, ply) in enumerate(found[:3]):
        lead = ("Next time: " if en else "Pro příště: ") if n == 0 else ("Also: " if en else "A ještě: ")
        out.append(Paragraph(f"lesson{n}", lead + habit, ply))
    if not out:
        mine = [m for m in analysis["moves"] if m["color"] == human and m["by"] == "human" and not m["forced"]]
        if len(mine) >= 8 and not any(m["cls"] in BAD for m in mine):
            out.append(Paragraph("lesson0", "No big lesson today: you played carefully." if en else
                                 "Dnes žádná velká lekce, hrál jsi pozorně."))
    return out


def story(game: dict, analysis: dict, lang: str) -> list[Paragraph]:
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
    plans, at = _plans(analysis, human, lang)
    if plans:
        out.append(Paragraph("plans", plans, at))
    for n, moment in enumerate(moments(analysis, human, result, lang)):
        out.append(Paragraph(f"moment{n}", _moment_text(analysis, moment, human, lang), moment.ply))
    out.append(Paragraph("end", T._finish(result, human, analysis, en)))
    out.extend(_lessons(analysis, human, result, patterns, lang))
    return [p for p in out if p.text]
