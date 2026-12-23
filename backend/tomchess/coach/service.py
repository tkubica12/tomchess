"""The coach: turns verified engine facts into short explanations in the account language (Czech or English).

The language model only explains. Facts (evaluations, classes, verified lines) come from the analysis;
answers to questions about other moves are computed by Stockfish first. Chess facts about a position reach the
text only as cited verified claims. Answers to questions pass through :func:`validate.check`;
reviews select whole verified lessons by ID (:mod:`study`). Live comments in training use no model (:mod:`live`). Never show clipped or unchecked model output.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import time

import chess

from ..analysis.classify import BAD, BEST_EPS, MISTAKE, ep, other, variant, verdict as line_verdict
from ..analysis import motifs
from ..analysis.evaluate import line_dict, position_key
from . import claims as C
from . import notation
from . import live, questions, teaching
from .study import CoachError, Study
from .validate import Checked, Facts, check

log = logging.getLogger(__name__)

CLASS_CZ = {
    "brilliant": "brilantní", "great": "skvělý", "best": "nejlepší", "excellent": "výborný", "good": "dobrý",
    "book": "teorie", "inaccuracy": "nepřesnost", "mistake": "chyba", "blunder": "hrubá chyba",
    "miss": "promarněná šance", "more": "šlo víc",
}
REASON_CZ = {
    "forced": "jediný možný tah",
    "book": "známá teorie zahájení",
    "only_move": "jediný tah, který drží pozici",
    "sacrifice": "korektní oběť materiálu",
    "best_move": "tah, který doporučuje engine",
    "missed_mate": "přehlédnutý vynucený mat",
    "allowed_mate": "tah dovolil soupeři vynucený mat",
    "hanging_piece": "tah nechal figuru nekrytou a soupeř ji může vzít",
    "lost_material": "po nejlepší odpovědi soupeře se ztrácí materiál",
    "missed_material": "šlo získat materiál",
    "allowed_fork": "soupeř má vidličku",
    "missed_fork": "šlo zahrát vidličku",
    "missed_win": "z vyhrané pozice se stala nejistá",
}
COLOR_CZ = {"white": "bílý", "black": "černý"}

SYSTEM = """Jsi trenér šachu v aplikaci TomChess pro hráče, kteří mají zhruba 400–800 bodů (chess.com rapid).
Pravidla:
- Piš česky a hráči tykej. Krátce, konkrétně a přátelsky, bez obecných frází.
- Šachy sám nepočítáš. Vycházíš jen z faktů v JSON, které spočítal engine; nic si nedomýšlej.
- Tahy piš přesně tak, jak jsou ve faktech, v české notaci (K král, D dáma, V věž, S střelec, J jezdec, pěšec bez písmene). Žádný jiný tah ani variantu nepiš.
- Odpověď slož z citací ze seznamu ověřenáTvrzení. Vrať jen vybrané odkazy jako celé věty s tečkou: „[T4]. [T7]. [T9].“ Kód místo nich vloží věty. Každou použij jen jednou. Odkazy nejsou poznámky pod čarou!
- Vyber nejprve odpověď či hodnocení, pak konkrétní důvod a užitečný tip. Dej přednost významu před výčtem polí. Co chybí, vynech. Žádná vlastní fakta, pohyby, popisy polohy, čísla ani procenta. Nepřepisuj citace vlastními slovy.
- Používej správné české šachové výrazy (figura, pěšec, jezdec, střelec, věž, dáma, král, braní, šach, mat, vidlička, vazba, rošáda), nikdy „kámen“.
- Hráče neoslovuj jménem a nepiš žádné osobní údaje.
- Piš prostý text bez Markdownu (žádné hvězdičky, nadpisy ani odrážky). Tahy s číslem piš jako „4. Jxe5“ nebo „4… Jf6“."""

ASK_TASK = ("Odpověz přímo na každou část otázky. Začni všemi citacemi z povinnéCitace, bez přeformulování. "
            "Je-li uveden seznam možnéDůvody, přidej z něj aspoň jednu citaci jako konkrétní důvod. "
            "Neodbočuj k jiným tahům ani k procentům.")
# Only facts with percentages need the rule about them.
OUTLOOK = "\n- Vyhlídky jsou očekávané skóre podle enginu, ne šance na výhru. Použij pouze příslušnou citaci."
OUTLOOK_EN = "\n- Outlook is the engine's expected score, not a win probability. Use only its corresponding citation."
TASKS_CS = {"ask": ASK_TASK}

# ------------------------------------------------------------------ English

SYSTEM_EN = """You are a chess coach in the TomChess app for players rated roughly 400–800 (chess.com rapid).
Rules:
- Write in English and address the player as "you". Short, concrete and friendly, no generic phrases.
- You do not calculate chess yourself. Use only the facts in the JSON, which the engine computed; never invent anything.
- Write moves exactly as they appear in the facts, in English algebraic notation (K king, Q queen, R rook, B bishop, N knight, pawns without a letter). Do not write any other move or line.
- Compose the answer from verifiedClaims. Return only selected references as complete sentences with full stops: "[T4]. [T7]. [T9]." Code inserts the sentences. Use each only once. These are NOT footnotes!
- Choose the answer or grade first, then a concrete reason and useful advice. Prefer meaning to lists of squares. Omit missing facts. No free-form facts, movement, locations, numbers or percentages. Do not paraphrase citations.
- Use correct English chess terms (piece, pawn, knight, bishop, rook, queen, king, capture, check, checkmate, fork, pin, castling).
- Never address the player by name and never write personal data.
- Write plain text without Markdown (no asterisks, headings or bullet points). Write numbered moves as "4. Nxe5" or "4… Nf6"."""

TASKS_EN = {
    "ask": ("Answer each part of the question directly. Start with all requiredCitations, without paraphrasing. "
            "If possibleReasons is present, include at least one of those citations as a concrete reason. "
            "Do not stray to other moves or percentages."),
}

# The facts are built once in Czech; an English account gets the same facts with English keys, labels and notation.
KEY_EN = {
    "pozice": "position", "naTahu": "toMove", "hráčHraje": "playerPlays", "vyhlídkyHráče%": "playerOutlook%",
    "zahranýTah": "movePlayed", "tah": "move", "kdo": "playedBy", "známka": "grade", "důvody": "reasons",
    "vyhlídkyTáhnoucíhoPřed%": "moverOutlookBefore%", "vyhlídkyTáhnoucíhoPo%": "moverOutlookAfter%",
    "přehlédnutýMatVTazích": "missedMateInMoves", "nejlepšíTah": "bestMove", "lepšíPokračování": "betterContinuation",
    "nejlepšíOdpověďSoupeře": "opponentBestReply", "běžnýTahHráčůTvéÚrovně": "usualMoveAtYourLevel",
    "pokračováníVPartii": "continuationInGame", "tahy": "moves", "nejlepšíVariantyEnginu": "engineBestLines",
    "vyhlídkyTáhnoucího%": "moverOutlook%", "druhMomentu": "momentKind", "partie": "game", "výsledek": "result",
    "důvodKonce": "endReason", "početTahů": "moveCount", "zahájení": "opening", "přesnostHráče%": "playerAccuracy%",
    "přesnostSoupeře%": "opponentAccuracy%", "známkyHráče": "playerGrades", "klíčovéMomenty": "keyMoments",
    "otázka": "question", "varianta": "line", "dotazovanýTah": "askedMove", "variantaPoNěm": "lineAfterIt",
    "hodnocení": "verdict", "zahranýTahVPartii": "moveInGame", "pravděpodobnéPokračování": "likelyContinuation",
    "lepšíTah": "betterMove", "stejněDobrýJeTaké": "equallyGoodIs", "nekrytéFiguryPoTahu": "undefendedAfterMove",
    "ověřenáTvrzení": "verifiedClaims", "povinnéCitace": "requiredCitations", "tvrzeníShrnutí": "summaryClaims",
    "možnéDůvody": "possibleReasons",
}
CLASS_EN = {
    "brilliant": "brilliant", "great": "great", "best": "best", "excellent": "excellent", "good": "good",
    "book": "book", "inaccuracy": "inaccuracy", "mistake": "mistake", "blunder": "blunder", "miss": "miss",
    "more": "faster win",
}
REASON_EN = {
    "forced": "the only legal move",
    "book": "known opening theory",
    "only_move": "the only move that holds the position",
    "sacrifice": "a sound material sacrifice",
    "best_move": "the move the engine recommends",
    "missed_mate": "a forced mate was missed",
    "allowed_mate": "the move allowed the opponent a forced mate",
    "hanging_piece": "the move left a piece undefended and the opponent can take it",
    "lost_material": "after the opponent's best reply material is lost",
    "missed_material": "material could have been won",
    "allowed_fork": "the opponent has a fork",
    "missed_fork": "a fork was possible",
    "missed_win": "a winning position became unclear",
}
VALUE_EN = {
    **{CLASS_CZ[k]: CLASS_EN[k] for k in CLASS_CZ},
    **{REASON_CZ[k]: REASON_EN[k] for k in REASON_CZ},
    "bílý": "White", "černý": "Black", "bílými": "White", "černými": "Black",
    "hráč": "player", "soupeř": "opponent", "soupeř (bot)": "opponent (bot)",
    "povedené rozhodnutí": "good decision", "promarněná příležitost": "missed opportunity",
    "situace k procvičení": "position to practise",
    "výhra hráče": "the player won", "prohra hráče": "the player lost", "remíza": "draw",
    "stejně dobrý jako nejlepší": "as good as the best move", "nejlepší tah podle enginu": "the engine's best move",
}
# Values passed through untouched: the player's own words, positions, ids, names and codes.
RAW_FACTS = {"otázka", "fen", "id", "zahájení", "důvodKonce"}


def english_facts(value, key: str | None = None):
    """The Czech facts for an English account: keys and labels translated, moves in English notation."""
    if isinstance(value, dict):
        return {KEY_EN.get(k, VALUE_EN.get(k, k)): english_facts(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [english_facts(v, key) for v in value]
    if isinstance(value, str) and key not in RAW_FACTS:
        return VALUE_EN.get(value) or notation.english_text(value)
    return value


def facts_for(data: dict, lang: str) -> dict:
    return english_facts(data) if lang == "en" else data


def _pct(x: float) -> int:
    return int(round(x * 100))


def _grade_claim(facts: Facts, board: chess.Board, move: chess.Move, verdict: str) -> str:
    label = C.label(board, move)
    return facts.add_claim(f"{label}: {verdict}", f"{notation.english_text(label)}: {VALUE_EN[verdict]}")


def _compact_grade(text: str, data: dict, lang: str) -> str:
    """Merge adjacent grade and action sentences only when both name exactly the same move."""
    played = data.get("zahranýTah", {})
    grade = played.get("známka")
    if not grade:
        return text
    label = notation.in_language(played["tah"], lang).replace(" ", C.NBSP)
    grade = VALUE_EN[grade] if lang == "en" else grade
    opening = f"{label}: {grade}. "
    if text.startswith(opening):
        rest = text[len(opening):]
        for prefix in ("", "After ", "With ", "Po ", "Tahem ", "Při "):
            start = prefix + label
            if rest.startswith((start + " ", start + ",")):
                return f"{start} ({grade}){rest[len(start):]}"
    return text


def _game_line(facts: Facts, analysis: dict, ply: int) -> list[chess.Move]:
    if ply >= len(analysis["moves"]) or not (mine := analysis["moves"][ply].get("mine")):
        return []
    facts.game_moves = {p["fen"]: uci for p, uci in zip(analysis["positions"][ply:], mine["moves"])}
    return [chess.Move.from_uci(uci) for uci in mine["moves"]]


def _recommend(facts: Facts, board: chess.Board, pv: list[str], played: list[chess.Move],
               choice: tuple[chess.Move | None, chess.Move | None] = (None, None)) -> dict | None:
    """The engine's recommendation and its line. Where the line leaves the game, say who could play what instead
    and return that branch as a variant, so the sentence always has its own Show button."""
    moves = [chess.Move.from_uci(uci) for uci in pv[:6]]
    if not moves or moves[0] not in board.legal_moves:
        return None
    recommended, equal = choice
    recommended = recommended or moves[0]
    first = C.label(board, recommended)
    facts.add_claim(f"engine doporučuje {first}", f"the engine recommends {notation.english_text(first)}")
    if equal is not None:
        facts.add_claim(*C.equally_good(board, recommended, equal))
    cz = notation.czech_line(board, pv[:6])
    if len(cz) < 2:
        return None
    split = next((i for i, (a, b) in enumerate(zip(moves[:4], played)) if a != b), None)
    if split is None:
        line = _numbered(board, cz[:4])
        facts.add_claim(f"zkus si přehrát variantu {line}", f"try playing through {notation.english_text(line)}")
        return None
    at = board.copy(stack=False)
    for move in moves[:split]:
        at.push(move)
    if played[split] not in at.legal_moves:
        return None
    branch = cz[split:max(4, split + 2)]
    facts.add_claim(*C.instead(at, played[split], _numbered(at, branch), reply=at.turn != board.turn))
    san, b = [], at.copy(stack=False)
    for uci in pv[split:]:
        san.append(b.san(chess.Move.from_uci(uci)))
        b.push(chess.Move.from_uci(uci))
    return variant("alternative", "Jiná možnost", at.fen(), pv[split:], san)


def _canonical(analysis: dict, ply: int, board: chess.Board) -> tuple[chess.Move | None, chess.Move | None]:
    """The move the review recommends at a game position and a practically equal engine choice. A played move
    graded as good as the best is the one recommended, so the review, its explanation and answers agree."""
    lines = analysis["positions"][ply].get("lines") or []
    if not lines or ply >= len(analysis["moves"]):
        return None, None
    a = analysis["moves"][ply]
    top, played = chess.Move.from_uci(lines[0]["uci"]), board.parse_san(a["san"])
    if played != top and a["cls"] not in BAD and a["epBefore"] - a["epAfter"] <= BEST_EPS:
        return played, top
    return top, None


def _agreed(analysis: dict, ply: int, board: chess.Board, fresh: list[dict],
            mover: str) -> tuple[chess.Move | None, chess.Move | None]:
    """The review's recommendation, kept in an answer while the answer's own calculation rates it practically
    as good as its best move; otherwise the fresh best move."""
    recommended, equal = _canonical(analysis, ply, board)
    values = {ln["uci"]: ep(ln, mover) for ln in fresh}
    top = fresh[0]["uci"]
    if recommended is None:
        return None, None
    if recommended.uci() in values:
        if values[top] - values[recommended.uci()] > BEST_EPS:
            return None, None
    elif equal is None or equal.uci() != top:
        return None, None
    if equal is None and recommended.uci() != top:
        equal = chess.Move.from_uci(top)
    return recommended, equal


def _add_variant(variants: list[dict], extra: dict | None, vid: str | None = None) -> None:
    """Keep the first playable line for each starting FEN and complete UCI sequence."""
    if not extra or not extra["moves"]:
        return
    if any(v["fen"] == extra["fen"] and v["moves"] == extra["moves"] for v in variants):
        return
    variants.append({**extra, "id": vid} if vid is not None else extra)


def _move_label(board: chess.Board, san_cz: str) -> str:
    return f"{board.fullmove_number}. {san_cz}" if board.turn == chess.WHITE else f"{board.fullmove_number}… {san_cz}"


def _numbered(board: chess.Board, cz: list[str]) -> str:
    """``4. Jg5 d5 5. exd5``, or ``4… d5 5. exd5`` when the line starts with Black's move."""
    out = []
    for i, san in enumerate(cz):
        white = (board.turn == chess.WHITE) == (i % 2 == 0)
        number = board.fullmove_number + (i + (0 if board.turn == chess.WHITE else 1)) // 2
        out.append(f"{number}. {san}" if white else f"{number}… {san}" if i == 0 else san)
    return " ".join(out)


def _variant_facts(var: dict | None, facts: Facts, endorse_from: int | None = None) -> dict | None:
    if not var or not var.get("moves"):
        return None
    cz = notation.czech_line(chess.Board(var["fen"]), var["moves"])
    facts.add_line(cz, chess.Board(var["fen"]), endorse_from)
    return {"id": var["id"], "tahy": cz}


def _color(name: str) -> chess.Color:
    return chess.WHITE if name == "white" else chess.BLACK


def _mates(facts: Facts, board: chess.Board, lines: list[dict]) -> None:
    """Engine lines scored as a forced mate become verified mate claims."""
    for line in lines:
        if line.get("mate") and line.get("pv"):
            facts.add_mate(board, chess.Move.from_uci(line["pv"][0]), chess.WHITE if line["mate"] > 0 else chess.BLACK)


def _forced(facts: Facts, board: chess.Board, lines: list[dict]) -> None:
    """The engine's first move is the only good one when its second choice is at least a mistake worse."""
    mover = "white" if board.turn == chess.WHITE else "black"
    if len(lines) >= 2 and lines[0].get("pv") and ep(lines[0], mover) - ep(lines[1], mover) >= MISTAKE:
        facts.add_only_good(board, chess.Move.from_uci(lines[0]["pv"][0]))


def _before(board: chess.Board, move: chess.Move) -> tuple[str, str]:
    lbl = C.label(board, move)
    return f"před tahem {lbl}", f"before {notation.english_text(lbl)}"


def _position(game: dict, analysis: dict, ply: int) -> chess.Board:
    """Retain history only when the replay matches this exact analysis position."""
    board = chess.Board(analysis["positions"][ply]["fen"])
    moves = game.get("moves") or analysis["moves"]
    if len(moves) >= ply and all("uci" in m for m in moves[:ply]):
        initial = game.get("initialFen") or (None if game.get("setupMoves") else analysis["positions"][0]["fen"])
        replay = chess.Board(initial or chess.STARTING_FEN)
        for uci in list(game.get("setupMoves") or []) + [m["uci"] for m in moves[:ply]]:
            move = chess.Move.from_uci(uci) if uci and notation.UCI_TOKEN.fullmatch(uci) else None
            if move is None or move not in replay.legal_moves:
                log.warning("coach: incomplete move history at ply %d", ply)
                return board
            replay.push(move)
        if replay.fen() == board.fen():
            return replay
    return board


def move_facts(analysis: dict, game: dict, ply: int, prefix: str = "T") -> tuple[dict, Facts, list[dict]]:
    """Facts about the move played from position ``ply`` (or the position itself at the end)."""
    positions = analysis["positions"]
    pos = positions[ply]
    board = _position(game, analysis, ply)
    human = game["humanColor"]
    facts = Facts(you=_color(human), prefix=prefix)
    data: dict = {
        "pozice": {"naTahu": COLOR_CZ[pos["turn"]], "hráčHraje": "bílými" if human == "white" else "černými",
                   "fen": pos["fen"]},
    }
    data["pozice"]["vyhlídkyHráče%"] = _pct(ep(pos["eval"], human))
    variants: list[dict] = []
    game_line = _game_line(facts, analysis, ply)
    if ply < len(analysis["moves"]):
        a = analysis["moves"][ply]
        san_cz = notation.to_czech(a["san"])
        played = board.parse_san(a["san"])
        facts.topic = (board.fen(), played.uci())
        facts.root(board, _before(board, played))
        facts.add_line([san_cz], board, detail=True)
        facts.grade(san_cz, a["cls"], board)
        before, after = _pct(a["epBefore"]), _pct(a["epAfter"])
        _grade_claim(facts, board, played, CLASS_CZ[a["cls"]])
        facts.add_claim(*C.outlook(board, played, after, before))
        data["zahranýTah"] = {
            "tah": _move_label(board, san_cz),
            "kdo": "hráč" if a["by"] == "human" else ("soupeř" if game.get("mode") == "imported" else "soupeř (bot)"),
            "známka": CLASS_CZ[a["cls"]],
            "důvody": [REASON_CZ[r] for r in a["reasons"] if r in REASON_CZ],
            "vyhlídkyTáhnoucíhoPřed%": before,
            "vyhlídkyTáhnoucíhoPo%": after,
        }
        if a.get("missedMate"):
            data["zahranýTah"]["přehlédnutýMatVTazích"] = a["missedMate"]
        if a.get("best"):
            data["nejlepšíTah"] = notation.to_czech(a["best"]["san"])
            facts.add_line([data["nejlepšíTah"]], board, endorse_from=0)
            better = C.label(board, chess.Move.from_uci(a["best"]["uci"]))
            facts.add_claim(f"lepší bylo {better}", f"{notation.english_text(better)} was better")
        if ply + 1 < len(positions):
            following = positions[ply + 1]
            _mates(facts, chess.Board(following["fen"]), following.get("lines", [])[:1])
        # The engine's own lines are endorsed; the usual move at the player's level and the game's own
        # continuation are not.
        for key, label, endorse_from in (("better", "lepšíPokračování", 0), ("refutation", "nejlepšíOdpověďSoupeře", 0),
                                         ("human", "běžnýTahHráčůTvéÚrovně", None),
                                         ("mine", "pokračováníVPartii", None)):
            var = a.get(key)
            vf = _variant_facts(var, facts, endorse_from)
            if vf:
                data[label] = vf
                variants.append(var)
        refutation = a.get("refutation")
        if refutation and refutation.get("moves"):
            # "5. Jf3 5… Jc6": the played move followed by the reply that punishes it is one verified line.
            facts.add_line([san_cz] + notation.czech_line(chess.Board(refutation["fen"]), refutation["moves"]), board,
                           endorse_from=1)
            reply = _numbered(board, [san_cz] + notation.czech_line(chess.Board(refutation["fen"]), refutation["moves"][:3]))
            facts.add_claim(f"podívej se na odpověď soupeře: {reply}",
                            f"look at the opponent’s reply: {notation.english_text(reply)}")
    else:
        facts.root(board)
    others = []
    for index, line in enumerate(pos.get("lines", [])[:3]):
        cz = notation.czech_line(board, line["pv"][:6])
        facts.add_line(cz, board, endorse_from=0 if index == 0 else 1)
        others.append({"tahy": cz, "vyhlídkyTáhnoucího%": _pct(ep(line, pos["turn"]))})
        if index == 0:
            _add_variant(variants, _recommend(facts, board, line["pv"], game_line, _canonical(analysis, ply, board)),
                         f"{ply}-alternative")
    if others:
        data["nejlepšíVariantyEnginu"] = others
    _mates(facts, board, pos.get("lines", [])[:3])
    _forced(facts, board, pos.get("lines", []))
    facts.add_no_mate()
    return data, facts, variants


def _referenced(text: str, variants: list[dict], fallback: bool) -> list[dict]:
    used = []
    for var in variants:
        if not var or not var.get("moves"):
            continue
        first = notation.bare(notation.czech_line(chess.Board(var["fen"]), var["moves"][:1])[0])
        if any(re.search(rf"(?<![\w]){re.escape(san)}(?![\w])", text) for san in {first, notation.english_text(first)}):
            _add_variant(used, var)
    if not used and fallback:
        for var in variants:
            if var and var["id"].endswith(("better", "refutation")):
                _add_variant(used, var)
    return used


FEEDBACK = {
    "relevance": ("chybí odpověď na část otázky, uveď tuto citaci či tah", "missing part of the answer: include this citation or move"),
    "reason": ("vysvětli proč pomocí některé z těchto citací", "explain why with one of these citations"),
    "move": ("tah, který není v ověřených variantách, nebo tahy v jiném pořadí či se znaménkem, které nemají",
             "a move that is not in the verified lines, or moves in another order or with a sign they do not have"),
    "number": ("čísla nebo procenta mimo citaci", "numbers or percentages outside a citation"),
    "wording": ("vlastní popis pozice nebo pohybu, použij jen citace", "free description of the position or motion; use citations only"),
    "verdict": ("hodnocení tahu (lepší, nejlepší, dobrý, chyba…), které engine nedal",
                "a verdict on a move (better, best, good, mistake…) that the engine did not give"),
    "cause": ("tvrzení, že tah něčemu zabrání nebo něco dovolí, které ověřené pozice nepotvrzují",
              "a claim that a move prevents or allows something that the verified positions do not confirm"),
    "deed": ("tvrzení, co tah bere, získá nebo napadá, či zda dává šach nebo mat, které na desce neplatí",
             "a claim about what a move takes, wins or attacks, or whether it gives check or mate, that is false"),
    "piece_on": ("figura na poli, kde v té pozici nestojí (nesedí druh, barva nebo pole)",
                 "a piece on a square where it does not stand in that position (kind, colour or square is wrong)"),
    "unknown_claim": ("citace, která není v seznamu ověřených tvrzení", "a citation that is not in the verified claims"),
    "claim_inline": ("citace [T#] uvnitř věty; dej ji jako samostatnou větu nebo za středník",
                     "a citation [T#] inside a sentence; put it as its own sentence or after a semicolon"),
    "own_words": ("šachový fakt vlastními slovy", "a chess fact in your own words"),
    "material": ("materiál vlastními slovy", "material in your own words"),
    "structure": ("struktura pěšců vlastními slovy", "pawn structure in your own words"),
    "defence": ("krytí nebo nekryté figury vlastními slovy", "defended or undefended pieces in your own words"),
    "forcing": ("vynucený nebo jediný tah vlastními slovy", "a forced or only move in your own words"),
    "threat": ("hrozba vlastními slovy", "a threat in your own words"),
    "tactic": ("vazba, vidlička nebo past vlastními slovy", "a pin, fork or trap in your own words"),
    "check": ("šach vlastními slovy", "check in your own words"),
    "mate": ("mat vlastními slovy", "mate in your own words"),
    "empty": ("prázdná nebo neúplná odpověď", "an empty or incomplete answer"),
}


def _retry_note(previous: tuple[str, list[tuple[str, str]]], lang: str) -> str:
    """The rejected answer and the validator's reasons, appended to the task so the model writes it again."""
    raw, rejected = previous
    english = lang == "en"
    reasons = "\n".join(
        (f'- "{fragment[:160]}": ' if english else f"- „{fragment[:160]}“: ")
        + FEEDBACK.get(code, FEEDBACK["own_words"])[1 if english else 0] for fragment, code in rejected[:8])
    if english:
        return (f"\n\nYour previous answer failed the fact check:\n{raw.strip()}\n\nRejected parts:\n{reasons}\n\n"
                "Write the whole answer again as the task asks. State such facts only by citing a verified claim [T#] "
                "as its own sentence or after a semicolon, or leave them out. State each fact once.")
    return (f"\n\nTvoje předchozí odpověď neprošla kontrolou faktů:\n{raw.strip()}\n\nZamítnuté části:\n{reasons}\n\n"
            "Napiš celou odpověď znovu podle zadání. Takové fakty uveď jen citací ověřeného tvrzení [T#] jako "
            "samostatnou větu nebo za středníkem, nebo je vynech. Každý fakt uveď jen jednou.")


def _sentences(facts: Facts, ids: list[str], lang: str, limit: int = 3, quiet: bool = False) -> list[str]:
    """Keep quiet details only when they answer the question directly."""
    out: list[str] = []
    for cid in ids:
        claim = facts.lookup(cid)
        if claim is None or (not quiet and not facts.useful(claim.id)):
            continue
        words = claim.en if lang == "en" else claim.cs
        sentence = words[:1].upper() + words[1:] + "."
        if sentence not in out:
            out.append(sentence)
        if len(out) >= limit:
            break
    return out


def _move_ids(facts: Facts, board: chess.Board, move: chess.Move) -> list[str]:
    return list(facts.about.get((board.fen(), move.uci()), []))


def _numbered_en(board: chess.Board, moves: list[chess.Move]) -> str:
    b = board.copy(stack=False)
    out = []
    for i, move in enumerate(moves):
        out.append(f"{b.fullmove_number}. {b.san(move)}" if b.turn == chess.WHITE else
                   f"{b.fullmove_number}… {b.san(move)}" if i == 0 else b.san(move))
        b.push(move)
    return " ".join(out)


class Coach:
    def __init__(self, repo, llm, engines, settings, now=lambda: int(time.time() * 1000)):
        self.repo = repo
        self.llm = llm
        self.engines = engines
        self.settings = settings
        self.now = now

    @property
    def enabled(self) -> bool:
        return self.llm is not None and self.llm.enabled

    # ----------------------------------------------------------------- limits

    async def _spend(self, user_id: str) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.now() / 1000))
        item_id = f"usage:{day}"
        for _ in range(3):
            found = await self.repo.get(user_id, item_id)
            if found is None:
                try:
                    await self.repo.create({"id": item_id, "type": "usage", "userId": user_id, "count": 1,
                                            "ttl": 3 * 24 * 3600})
                    return
                except Exception:  # noqa: BLE001 - concurrent create, retry as replace
                    continue
            doc, etag = found
            if doc.get("count", 0) >= self.settings.llm_daily_limit:
                raise CoachError(429, "coach_limit")
            doc["count"] = doc.get("count", 0) + 1
            try:
                await self.repo.replace(doc, etag)
                return
            except Exception:  # noqa: BLE001 - lost a race, read again
                continue

    async def _complete(self, task: str, data: dict, tier: str, max_tokens: int = 1500, lang: str = "cs",
                        retry: tuple[str, list[tuple[str, str]]] | None = None) -> str:
        if not self.enabled:
            raise CoachError(503, "coach_unavailable")
        english = lang == "en"
        prompt = ((TASKS_EN if english else TASKS_CS)[task] + ("\n\nFacts (JSON):\n" if english else "\n\nFakta (JSON):\n")
                  + json.dumps(facts_for(data, lang), ensure_ascii=False))
        if retry is not None:
            prompt += _retry_note(retry, lang)
        system = SYSTEM_EN if english else SYSTEM
        if '%"' in prompt:
            system += OUTLOOK_EN if english else OUTLOOK
        try:
            return await self.llm.complete(system, prompt, tier=tier,
                                           max_output_tokens=max_tokens, purpose=task + ("-retry" if retry else ""))
        except CoachError:
            raise
        except Exception as exc:  # noqa: BLE001 - any model failure is "unavailable" for the player
            log.warning("coach model call failed: %s", type(exc).__name__)
            raise CoachError(503, "coach_unavailable") from exc

    async def _checked(self, raw: str, facts: Facts, lang: str) -> Checked:
        """``check``, with Stockfish asked about moves claimed prevented that stay legal: a claim holds when the
        move became clearly worse (a mistake or more) after the alternative, otherwise it is rejected."""
        asked: set[tuple[str, str]] = set()
        for _ in range(3):
            result = check(raw, facts, lang)
            fresh = [key for key in result.pending if key not in asked][:4]
            if not fresh or self.engines is None:
                return result
            for key in fresh:
                asked.add(key)
                if await self._clearly_worse(*key):
                    facts.refuted.add(key)
        return check(raw, facts, lang)

    async def _answer(self, task: str, data: dict, facts: Facts, tier: str, max_tokens: int, lang: str,
                      retries: int, plan: questions.AnswerPlan | None = None) -> str | None:
        """The model's text once it passes the check whole; a rejected text is written again with the reasons
        (up to ``retries`` times). None when no attempt passed: the caller answers from the facts alone."""
        required = tuple(plan.required) if plan else ()
        if required:
            data["povinnéCitace"] = [f"[{cid}]" for cid in required]
        if plan and plan.reasons:
            data["možnéDůvody"] = [f"[{cid}]" for cid in plan.reasons]
        data["ověřenáTvrzení"] = facts.claim_list(lang, required=required)
        previous = None
        for attempt in range(retries + 1):
            try:
                raw = await self._complete(task, data, tier, max_tokens, lang, retry=previous)
            except CoachError:
                if attempt == 0:
                    raise
                return None
            result = await self._checked(raw, facts, lang)
            if plan and result.text:
                result.rejected.extend(plan.missing(result))
            if result.text and not result.rejected:
                return _compact_grade(result.text, data, lang)
            previous = (raw, result.rejected or [(raw.strip()[:160], "empty")])
            log.info("coach %s rejected (attempt %d): %s", task, attempt + 1,
                     ",".join(code for _f, code in previous[1]))
            log.debug("coach %s rejected fragments: %s", task, previous[1])
        return None

    async def _clearly_worse(self, fen: str, uci: str) -> bool:
        board = chess.Board(fen)
        mover = "white" if board.turn == chess.WHITE else "black"
        try:
            top = [ln for ln in await self.engines.quick_eval(board, multipv=1, time_s=0.2) if ln.pv]
            own = [ln for ln in await self.engines.quick_eval(board, multipv=1, time_s=0.2,
                                                               root_moves=[chess.Move.from_uci(uci)]) if ln.pv]
        except Exception:  # noqa: BLE001 - without the engine the claim stays unverified
            return False
        if not top or not own:
            return False
        return ep(line_dict(board, top[0]), mover) - ep(line_dict(board, own[0]), mover) >= MISTAKE

    # ------------------------------------------------------------------ review

    def study(self, user_id: str, game: dict, analysis: dict, lang: str) -> Study:
        return Study(self, user_id, game, analysis, lang)

    async def review(self, game: dict, analysis: dict, lang: str = "cs") -> dict:
        if not self.enabled:
            return {"status": "disabled"}
        study = self.study(game["userId"], game, analysis, lang)
        state, acquired = await study.reserve()
        if acquired:
            await study.prepare()
            return await study.state()
        return state

    async def _store(self, doc: dict, etag: str | None) -> None:
        doc.pop("_etag", None)
        try:
            if etag is None:
                await self.repo.create(doc)
            else:
                await self.repo.replace(doc, etag)
        except Exception:  # noqa: BLE001 - cache only; a lost race just repeats the call later
            log.info("coach cache write skipped")

    async def explain(self, user_id: str, game: dict, analysis: dict, ply: int, lang: str = "cs") -> dict:
        return await self.study(user_id, game, analysis, lang).explain(ply)

    # --------------------------------------------------------------------- ask

    async def ask(self, user_id: str, game: dict, analysis: dict, ply: int, branch: list[str], question: str,
                  lang: str = "cs") -> dict:
        positions = analysis["positions"]
        if not 0 <= ply < len(positions):
            raise CoachError(422, "invalid_ply")
        board = _position(game, analysis, ply)
        for uci in branch:
            move = chess.Move.from_uci(uci) if notation.UCI_TOKEN.fullmatch(uci) else None
            if move is None or move not in board.legal_moves:
                raise CoachError(422, "invalid_branch")
            board.push(move)
        if board.is_game_over():
            raise CoachError(422, "game_over_position")
        parsed = notation.parse_question(board, question)
        if parsed.problem in ("wrong_side", "wrong_number", "illegal") and not branch and ply > 0:
            # "Proč ne 12. Jc3?" asked at the position after 12. Jf3 is about the move that led here.
            earlier = _position(game, analysis, ply - 1)
            again = notation.parse_question(earlier, question)
            previous = analysis["moves"][ply - 1] if ply <= len(analysis["moves"]) else {}
            known = {previous.get("uci"), (previous.get("best") or {}).get("uci")}
            if (again.problem is None and (again.asked is not None or again.prefix)
                    and (parsed.problem != "illegal" or (again.asked and again.asked.uci() in known))):
                ply, board, parsed = ply - 1, earlier, again
        if parsed.problem == "illegal":
            # "Po 2...cxd4 zabrání to 3.d5?" is answered yes when the move cannot be played.
            prevent = bool(parsed.prefix) and any(s.polar and "prevent" in s.topics for s in parsed.subjects)
            polar = any(s.polar and s.topics.intersection({"play", "capture", "check", "mate", "forced", "allow"})
                        for s in parsed.subjects)
            en = f"{'Yes, ' if prevent else 'No, ' if polar else ''}{parsed.token} cannot be played in this position."
            cs = f"{'Ano, tah' if prevent else 'Ne, tah' if polar else 'Tah'} {parsed.token} v této pozici zahrát nejde."
            return {"question": question, "ply": ply, "moves": branch,
                    "checked": {"text": parsed.token, "legal": False},
                    "answer": {"text": en if lang == "en" else cs, "variants": []}}
        if parsed.problem is not None:
            return {"question": question, "ply": ply, "moves": branch, "checked": None,
                    "answer": {"text": _misread(parsed, board, lang), "variants": []}}
        prefix_text = _numbered_en(board, parsed.prefix) if parsed.prefix else None
        for move in parsed.prefix:
            board.push(move)
            branch = branch + [move.uci()]
        if board.is_game_over():
            raise CoachError(422, "game_over_position")
        asked = parsed.asked
        if not branch and questions.asks_for_habit(parsed, question):
            at = ply - 1 if ply and positions[ply-1]["turn"] == game["humanColor"] else ply
            if at < len(analysis["moves"]):
                card = teaching.lesson(analysis, at, lang)
                move = analysis["moves"][at]
                text = card.habit + "\n\n" + card.point
                return {"question": question, "ply": at, "moves": [], "checked": None,
                        "answer": {"text": text, "variants": _referenced(text, [move["better"], move["refutation"]], True),
                                   "tier": "main"}}

        if not await self.engines.ensure_ready(timeout=60):
            raise CoachError(503, "engines_not_ready")
        mover = "white" if board.turn == chess.WHITE else "black"
        human = game["humanColor"]
        facts = Facts(you=_color(human))
        facts.root(board)
        game_line = [] if branch else _game_line(facts, analysis, ply)
        top = await self.engines.deep_eval(board, depth=16, max_time_s=1.5, multipv=min(2, board.legal_moves.count()))
        if not top or not top[0].pv:
            raise CoachError(503, "engines_not_ready")
        best = line_dict(board, top[0])
        best_cz = notation.czech_line(board, best["pv"][:8])
        facts.add_line(best_cz, board, endorse_from=0, detail=asked is not None and asked.uci() == best["uci"])
        best_ep = ep(best, mover)
        fresh = [best] + [line_dict(board, ln) for ln in top[1:2] if ln.pv]
        _mates(facts, board, [best])
        _forced(facts, board, fresh)
        fen = board.fen()
        variants = [variant("ask-best", "Nejlepší pokračování", fen, best["pv"], best["pvSan"])]
        data: dict = {
            "otázka": question,
            "pozice": {"naTahu": COLOR_CZ[mover], "hráčHraje": "bílými" if human == "white" else "černými", "fen": fen},
            "nejlepšíTah": {"varianta": best_cz, "vyhlídkyTáhnoucího%": _pct(best_ep)},
        }
        agreed = _agreed(analysis, ply, board, fresh, mover) if game_line else (None, None)
        _add_variant(variants, _recommend(facts, board, best["pv"], game_line, agreed), "ask-alternative")
        facts.add_claim(*C.outlook(board, chess.Move.from_uci(best["uci"]), _pct(best_ep)))
        checked = None
        played = None
        verdict_id = None
        if asked is not None:
            if asked.uci() == best["uci"]:
                line = best  # one calculation, one number: the asked move is the engine's choice
            else:
                asked_lines = await self.engines.deep_eval(board, depth=16, max_time_s=1.5, multipv=1,
                                                           root_moves=[asked])
                line = line_dict(board, asked_lines[0]) if asked_lines and asked_lines[0].pv else None
            san_cz = notation.to_czech(board.san(asked))
            facts.add_line([san_cz], board, detail=True)
            checked = {"san": board.san(asked), "uci": asked.uci(), "legal": True}
            if prefix_text:
                checked["after"] = prefix_text
            if line is best:
                facts.grade(san_cz, "best", board)
                data["dotazovanýTah"] = {"tah": san_cz, "hodnocení": "nejlepší tah podle enginu",
                                         "variantaPoNěm": best_cz, "vyhlídkyTáhnoucího%": _pct(best_ep)}
            elif line is not None:
                asked_cz = notation.czech_line(board, line["pv"][:8])
                facts.add_line(asked_cz, board, endorse_from=1, detail=True)
                asked_ep = ep(line, mover)
                loss = max(0.0, best_ep - asked_ep)
                graded = line_verdict(loss, line, best, mover)
                facts.grade(san_cz, graded, board)
                verdict = "stejně dobrý jako nejlepší" if graded == "best" else CLASS_CZ[graded]
                _mates(facts, board, [line])
                data["dotazovanýTah"] = {"tah": san_cz, "variantaPoNěm": asked_cz,
                                         "vyhlídkyTáhnoucího%": _pct(asked_ep), "hodnocení": verdict}
                facts.add_claim(*C.outlook(board, asked, _pct(asked_ep)))
                variants.insert(0, variant("ask-move", f"Po {san_cz}", fen, line["pv"], line["pvSan"]))
            if line is not None:
                verdict_id = _grade_claim(facts, board, asked, data["dotazovanýTah"]["hodnocení"])
        elif not branch and ply < len(analysis["moves"]):
            played = board.parse_san(analysis["moves"][ply]["san"])
            move_data, move_fact, move_variants = move_facts(analysis, game, ply, prefix=f"T{ply}-")
            data["zahranýTahVPartii"] = move_data.get("zahranýTah")
            facts.merge(move_fact)
            variants += move_variants
        facts.add_no_mate()
        best_move = chess.Move.from_uci(best["uci"])
        second = chess.Move.from_uci(top[1].pv[0]) if len(top) > 1 and top[1].pv else None
        plan = questions.plan(parsed, board, played, best_move, facts, verdict_id, second, agreed[0])
        text = None
        attack = questions.direct_attack(parsed, board, asked, facts.you) if asked and checked else None
        if attack:
            text = ("Yes, " + attack[1] if lang == "en" else "Ano, " + attack[0]) + "."
        elif not plan.unknown:
            await self._spend(user_id)
            text = await self._answer("ask", data, facts, "main", 1500, lang, retries=2, plan=plan)
        if not text:
            text = _ask_fallback(facts, plan, lang)
        return {"question": question, "ply": ply, "moves": branch, "checked": checked,
                "answer": {"text": text, "variants": _referenced(text, variants, True), "tier": "main"}}

    # ----------------------------------------------------------- live comments

    async def comment(self, user_id: str, game: dict, ply: int, lang: str = "cs", confirm: bool = False,
                      item_id: str | None = None, known: dict[str, dict] | None = None) -> dict:
        """Grade of the human move ``ply`` of an active training game, by the review's rules, with a short
        verified comment or a question only at moments that matter (:mod:`live`). No language model is involved.

        The move never waits for it: the client asks after the move was accepted and drops stale answers.
        With comments switched off the grade still comes, without words. A quick grade is an estimate
        (``final: false``): ``preliminary`` when its sign is clear (its word is shown, marked as an estimate),
        ``pending`` otherwise (no grade and no words yet). The client then asks again with ``confirm``: the review's
        own search of the positions around the move. Its values are saved with the game's comments and the review
        reuses them, so the confirmed grade is the review's grade. A confirmation that fails or cannot be saved
        stays an estimate (``unconfirmed``), never final.

        An alternative game played from a review passes its own ``item_id`` (its grades never mix with the game's)
        and ``known``: the review's searches of the game's positions, which win over any other saved value, so a move
        there is graded on the very values the review showed.
        """
        if game.get("mode") != "training":
            raise CoachError(409, "not_training")
        if game.get("status") != "active":
            raise CoachError(409, "game_not_active")
        moves = game["moves"]
        if not 0 <= ply < len(moves) or moves[ply]["by"] != "human":
            raise CoachError(422, "invalid_ply")
        played = moves[ply]
        comments = bool(game.get("coachComments"))
        item_id = item_id or live.comments_item_id(game["gameId"])

        def shared(current: dict) -> dict[str, dict]:
            return {**live.shared(current), **(known or {})}

        found = await self.repo.get(user_id, item_id)
        cache, etag = found if found else ({"id": item_id, "type": "comments", "userId": user_id,
                                            "gameId": game["gameId"], "items": {}, "ttl": 14 * 24 * 3600}, None)
        items = cache.setdefault("items", {})
        positions = live.replay(game, ply)
        # After a takeback the same move at the same index can stand in another position: key by both.
        hit = live.known(items, positions, ply)
        if hit and hit.get("lang", "cs") == lang and hit.get("comments") == comments and "result" in hit:
            if not confirm or hit["result"].get("final", True):
                return hit["result"]
        # A confirmed grade asked for in another language is graded again on its saved values, without a search.
        deep = confirm or bool(hit and hit.get("deep") and (hit.get("result") or {}).get("final"))
        fresh = confirm and not (hit and hit.get("deep"))
        params = live.review_params(self.settings)
        reply = moves[ply + 1]["uci"] if ply + 1 < len(moves) else None
        base = {"ply": ply, "uci": played["uci"], "san": played["san"], "cls": None, "final": True,
                "preliminary": False, "pending": False, "tentative": False, "text": "", "tier": "engine"}
        values: dict[str, dict] = {}
        searched: set[str] = set()
        quick: tuple[dict, dict] | None = None
        try:
            if deep:
                values, searched = await live.confirm_values(self.engines, positions, ply, shared(items), params)
            else:
                if self.engines is None:
                    raise RuntimeError("no engines")
                quick = await live.evaluate(self.engines, chess.Board(positions[ply]["fen"]),
                                            chess.Move.from_uci(played["uci"]))
        except Exception as exc:  # noqa: BLE001 - without the engine the move simply has no grade (yet)
            log.warning("live grade failed: %s", type(exc).__name__)
            if confirm:
                # The estimate stays an estimate; the client may ask for the confirmation once more.
                return self._unconfirmed(hit["result"] if hit and "result" in hit else {**base, "pending": True})
            return base

        def build(current: dict) -> tuple[dict, dict]:
            pos = live.replay(game, ply)
            live.fill_earlier(pos, ply, shared(current), params, current)
            if deep:
                live.fill(pos, values)
            else:
                pos[ply].update(quick[0])
                pos[ply + 1].update(quick[1])
            record, earlier = live.grade(pos, ply, current)
            state = "final" if deep else live.estimate(record, pos[ply], pos[ply + 1])
            # A pending grade keeps its guess in ``cls`` (``tentative`` is its older name); the client shows no word.
            result = {**base, "cls": record["cls"], "final": state == "final", "preliminary": state == "preliminary",
                      "pending": state == "pending", "tentative": state == "pending"}
            moment = live.Moment()
            if comments and state != "pending":
                moment = live.moment(record, pos, earlier, lang, reply)
                if not live.speaks(moment, live.own_index(pos, ply), live.history(pos, ply, current)):
                    moment = live.Moment()
            spoken = bool(moment.text or moment.prompt)
            if spoken:
                result["text"] = moment.text
                if moment.prompt:
                    result["prompt"] = moment.prompt
            after = pos[ply + 1]
            item = {
                "uci": played["uci"], "fen": pos[ply]["fen"], "lang": lang, "comments": comments, "result": result,
                "cls": record["cls"], "loss": record["loss"], "kind": moment.kind if spoken else "",
                "theme": moment.theme if spoken else "", "afterFen": after["fen"], "afterEval": after["eval"],
                "afterLines": live.trimmed_lines(after["lines"]),
            }
            if deep:
                # The review's own values of the positions around the move: the worker grades on these very values.
                item["deep"] = {**params, "positions": copy.deepcopy(values)}
            return result, item

        def rebuild(current: dict) -> dict:
            # Another write came first. A position it saved keeps that value (the first saved one wins), so the
            # grade is made again on it: each position has one value in every grade and in the review.
            latest = shared(current)
            for pos in positions:
                key = position_key(pos["ply"], pos["fen"])
                other = live.saved(latest, pos, params) if key in searched else None
                if other:
                    values[key] = {"eval": copy.deepcopy(other["eval"]), "lines": copy.deepcopy(other["lines"])}
            return build(current)[1]

        result, item = build(items)
        items[str(ply)] = item
        item, stored = await self._store_item(cache, etag, str(ply), item, rebuild if searched else None)
        result = item["result"]
        if fresh:
            self._count_confirmation(hit, result)
        if searched and not stored:
            # The review would not find these values: the grade is not yet the review's.
            return self._unconfirmed(result)
        return result

    @staticmethod
    def _unconfirmed(result: dict) -> dict:
        return {**result, "final": False, "preliminary": not result.get("pending"), "unconfirmed": True}

    def _count_confirmation(self, hit: dict | None, result: dict) -> None:
        """How often a confirmation changes the quick grade, and how often it turns good into bad or back."""
        stats = getattr(self, "_live_stats", None)
        if stats is None:
            stats = self._live_stats = live.Confirmations()
        guess = hit.get("cls") if hit else None
        shown = bool(hit and hit.get("result") and not hit["result"].get("pending"))
        changed, flipped = stats.add(guess, shown, result["cls"])
        log.log(logging.WARNING if flipped else logging.INFO,
                "live grade confirmed: %s -> %s; %d confirmations, %d changed the grade, %d flipped its sign "
                "(%d of them shown)", guess, result["cls"], stats.confirmed, stats.changed, stats.flipped,
                stats.shown_flips)

    async def _store_item(self, cache: dict, etag: str | None, key: str, item: dict, rebuild=None
                          ) -> tuple[dict, bool]:
        """A confirmation and the next move's grade can be written at the same time: on a lost race the item is
        written into the newer document once more instead of being dropped. ``rebuild`` makes the item again on
        the newer document's items. Returns the item written and whether it was written."""
        try:
            doc = dict(cache)
            doc.pop("_etag", None)
            if etag is None:
                await self.repo.create(doc)
            else:
                await self.repo.replace(doc, etag)
            return item, True
        except Exception:  # noqa: BLE001 - retried once below
            pass
        found = await self.repo.get(cache["userId"], cache["id"])
        if not found:
            return item, False
        newer, newer_etag = found
        items = newer.setdefault("items", {})
        if rebuild is not None:
            item = rebuild(items)
        items[key] = item
        newer.pop("_etag", None)
        try:
            await self.repo.replace(newer, newer_etag)
            return item, True
        except Exception:  # noqa: BLE001 - cache only; the next call grades the move again
            log.info("coach cache write skipped")
            return item, False


def _misread(parsed: notation.Question, board: chess.Board, lang: str) -> str:
    """A question naming a move of the side not on move, or another move number, is answered as such."""
    to_move_cs, to_move_en = ("bílý", "White") if board.turn == chess.WHITE else ("černý", "Black")
    if parsed.problem == "wrong_side":
        side_cs = "bílého" if parsed.side == chess.WHITE else "černého"
        side_en = "White" if parsed.side == chess.WHITE else "Black"
        if lang == "en":
            return (f"In this position {to_move_en} is to move, so {parsed.label} for {side_en} can't be played right "
                    "now. Ask about it together with the move before it, e.g. \"What about … after …?\"")
        return (f"V této pozici je na tahu {to_move_cs}, takže tah {parsed.label} za {side_cs} tu hned zahrát nejde. "
                "Zeptej se na něj i s tahem, který mu předchází, třeba „Co … po …?“")
    if lang == "en":
        return (f"The move number in your question ({parsed.label}) doesn't match this position: here it is move "
                f"{board.fullmove_number} with {to_move_en} to move. Pick the position you mean in the review, or "
                "write the move without its number.")
    return (f"Číslo tahu v otázce ({parsed.label}) nesedí na tuto pozici: tady je na řadě {board.fullmove_number}. tah "
            f"a na tahu je {to_move_cs}. Vyber v rozboru pozici, ke které se ptáš, nebo napiš tah bez čísla.")


def _ask_fallback(facts: Facts, plan: questions.AnswerPlan, lang: str) -> str:
    """Answer the question first, never substitute a line about a different move."""
    english = lang == "en"
    parts = _sentences(facts, plan.required, lang, len(plan.required), quiet=True)
    if plan.reasons:
        parts += _sentences(facts, plan.reasons, lang, 2)
    elif plan.unknown and plan.subject:
        parts += _sentences(facts, _move_ids(facts, *plan.subject), lang, 1)
    if plan.unknown or not parts:
        parts.insert(1 if plan.lead else 0, "I can't verify that reliably right now." if english else
                     "Tohle teď neumím spolehlivě ověřit.")
    return C.points_once(" ".join(dict.fromkeys(parts)))
