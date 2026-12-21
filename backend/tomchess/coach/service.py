"""The coach: turns verified engine facts into short explanations in the account language (Czech or English).

The language model only explains. Facts (evaluations, classes, verified lines) come from the analysis;
answers to questions about other moves are computed by Stockfish first. Chess facts about a position reach the
text only as cited verified claims (:mod:`claims`). Every text passes :func:`validate.check` before it is stored or
shown; a rejected text is written again with the validator's reasons, and when that fails too the player gets a
short answer built from the verified facts alone, never a cut one.
"""

from __future__ import annotations

import json
import logging
import re
import time

import chess

from ..analysis.classify import BAD, BEST_EPS, BLUNDER, EXCELLENT, INACCURACY, MISTAKE, ep, other, variant
from ..analysis import motifs
from ..analysis.evaluate import ANALYSIS_VERSION, line_dict
from ..analysis.opening_names import localize
from ..games.rules import build_board
from . import claims as C
from . import notation
from . import questions
from .validate import Checked, Facts, check

log = logging.getLogger(__name__)

CLASS_CZ = {
    "brilliant": "brilantní", "great": "skvělý", "best": "nejlepší", "excellent": "výborný", "good": "dobrý",
    "book": "teorie", "inaccuracy": "nepřesnost", "mistake": "chyba", "blunder": "hrubá chyba",
    "miss": "promarněná šance",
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

SHORT_TASK = ("Vysvětli tento tah ve 2–3 větách: co tah udělal, proč je dobrý nebo špatný a co bylo lepší. "
              "U chyby přidej jedno jednoduché pravidlo pro příště. Dobrý tah oceň.")
MORE_TASK = ("Vysvětli tento tah podrobněji v 5–8 větách: myšlenku nebo hrozbu v pozici, co se stane po zahraném tahu "
             "(projdi ověřenou odpověď soupeře), proč je lepší pokračování lepší (projdi jeho první tahy) "
             "a jedno pravidlo pro příště.")
ASK_TASK = ("Odpověz přímo na každou část otázky. Začni všemi citacemi z povinnéCitace, bez přeformulování. "
            "Je-li uveden seznam možnéDůvody, přidej z něj aspoň jednu citaci jako konkrétní důvod. "
            "Neodbočuj k jiným tahům ani k procentům.")
COMMENT_TASK = ("Vyber pouze odkazy ve tvaru [T4]. [T7]. Žádná slova. Nejprve známku, pak případný užitečný "
                "důsledek, u chyby i lepší možnost.")
REVIEW_TASK = ("Napiš krátké shrnutí partie (2–3 věty) a ke každému klíčovému momentu 2–3 věty výkladu. "
               "Odpověz pouze jako JSON ve tvaru {\"summary\": \"...\", \"moments\": {\"<ply>\": \"...\"}} "
               "s klíči ply z faktů. Pro summary vyber výsledek z tvrzeníShrnutí a jeden poučný moment. "
               "Pro každý moment použij pouze jeho vlastní ověřenáTvrzení.")
# Only facts with percentages need the rule about them.
OUTLOOK = "\n- Vyhlídky jsou očekávané skóre podle enginu, ne šance na výhru. Použij pouze příslušnou citaci."
OUTLOOK_EN = "\n- Outlook is the engine's expected score, not a win probability. Use only its corresponding citation."
TASKS_CS = {"short": SHORT_TASK, "more": MORE_TASK, "ask": ASK_TASK, "comment": COMMENT_TASK, "review": REVIEW_TASK}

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
    "short": ("Explain this move in 2–3 sentences: what the move did, why it is good or bad and what was better. "
              "For a mistake add one simple rule for next time. Praise a good move."),
    "more": ("Explain this move in more detail in 5–8 sentences: the idea or threat in the position, what happens after "
             "the move played (walk through the opponent's verified reply), why the better continuation is better "
             "(walk through its first moves) and one rule for next time."),
    "ask": ("Answer each part of the question directly. Start with all requiredCitations, without paraphrasing. "
            "If possibleReasons is present, include at least one of those citations as a concrete reason. "
            "Do not stray to other moves or percentages."),
    "comment": ("Return IDs only, e.g. [T4]. [T7]. No words. Select the grade first, then a useful consequence "
                "if available. For a mistake, also select a better move."),
    "review": ("Write a short summary of the game (2–3 sentences) and 2–3 sentences of explanation for each key moment. "
               "Answer only as JSON in the form {\"summary\": \"...\", \"moments\": {\"<ply>\": \"...\"}} "
               "with the ply keys from the facts. For summary select the result from summaryClaims and one "
               "instructive moment. For each moment use only its own verifiedClaims."),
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


class CoachError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def coach_item_id(game_id: str) -> str:
    return f"coach:{game_id}"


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
    if played != top and a["epBefore"] - a["epAfter"] <= BEST_EPS:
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


TIPS = (
    ("před tahem si zkus najít nejsilnější odpověď soupeře", "before moving, look for your opponent’s strongest reply"),
    ("při výměně počítej materiál až po dobrání", "when trading, count material after the recapture"),
    ("před útokem zkontroluj, které figury máš kryté", "before attacking, check which of your pieces are defended"),
    ("v zahájení zkus zapojit do hry oba jezdce i střelce", "in the opening, try to develop both knights and bishops"),
    ("při hledání tahu si nejdřív projdi šachy a braní", "when choosing a move, look at checks and captures first"),
)


def _tips(facts: Facts) -> None:
    for cs, en in TIPS:
        facts.add_claim(cs, en)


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


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```\w*\n?|```$", "", raw).strip()
    start, end = raw.find("{"), raw.rfind("}")
    return json.loads(raw[start:end + 1]) if start >= 0 and end > start else {}


def fallback_text(data: dict, lang: str = "cs") -> str:
    """A plain sentence from the facts when the model is unavailable or everything was dropped."""
    played = data.get("zahranýTah")
    if not played:
        return ""
    bad = played["známka"] in (CLASS_CZ[c] for c in BAD)
    # The better move is played instead of this one: the same number and side ("2… Jc6" → "2… cxd4").
    number = played["tah"].split(" ", 1)[0] if " " in played["tah"] else ""
    better = f"{number} {data.get('nejlepšíTah', '')}".strip()
    if lang == "en":
        en = english_facts(data)
        text = f"{en['movePlayed']['move']} is graded {en['movePlayed']['grade']}."
        if data.get("nejlepšíTah") and bad:
            text += f" {notation.english_text(better)} was better."
        return text
    text = f"Tah {played['tah']} je hodnocen jako {played['známka']}."
    if data.get("nejlepšíTah") and bad:
        text += f" Lepší bylo {better}."
    return text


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


def move_fallback(analysis: dict, ply: int, data: dict, facts: Facts, lang: str) -> str:
    """The grade, the better move and what the played move takes or attacks, from the verified facts only."""
    board = chess.Board(analysis["positions"][ply]["fen"])
    move = board.parse_san(analysis["moves"][ply]["san"])
    return C.points_once(" ".join([fallback_text(data, lang), *_sentences(facts, _move_ids(facts, board, move), lang, 2)])
                         .strip())


def summary_fallback(data: dict, lang: str) -> str:
    game = data["partie"]
    mine, theirs = game.get("přesnostHráče%"), game.get("přesnostSoupeře%")
    if lang == "en":
        text = {"výhra hráče": "You won the game.", "prohra hráče": "You lost the game."}.get(
            game["výsledek"], "The game ended in a draw.")
        if mine is not None:
            text += f" Your accuracy was {mine}%" + (f", your opponent's {theirs}%." if theirs is not None else ".")
        return text
    text = {"výhra hráče": "Partie skončila tvou výhrou.", "prohra hráče": "Partie skončila tvou prohrou."}.get(
        game["výsledek"], "Partie skončila remízou.")
    if mine is not None:
        text += f" Tvoje přesnost byla {mine} %" + (f", soupeřova {theirs} %." if theirs is not None else ".")
    return text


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
        if task in ("short", "more"):
            _tips(facts)
        required = tuple(plan.required) if plan else ()
        if required:
            data["povinnéCitace"] = [f"[{cid}]" for cid in required]
        if plan and plan.reasons:
            data["možnéDůvody"] = [f"[{cid}]" for cid in plan.reasons]
        data["ověřenáTvrzení"] = facts.claim_list(lang, brief=task == "comment", required=required)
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

    async def review(self, game: dict, analysis: dict, lang: str = "cs") -> dict:
        """Summary plus a short text for each key moment in ``lang``; the worker writes it after the engine pass."""
        if not self.enabled:
            return {"status": "disabled"}
        human = game["humanColor"]
        moments_data, moment_facts = {}, {}
        all_variants: dict[str, list[dict]] = {}
        for km in analysis["keyMoments"]:
            data, facts, variants = move_facts(analysis, game, km["ply"], prefix=f"T{km['ply']}-")
            data["druhMomentu"] = {"good": "povedené rozhodnutí", "missed": "promarněná příležitost",
                                   "practice": "situace k procvičení"}[km["kind"]]
            _tips(facts)
            data["ověřenáTvrzení"] = facts.claim_list(lang)
            moments_data[str(km["ply"])] = data
            moment_facts[str(km["ply"])] = facts
            all_variants[str(km["ply"])] = variants
        result = game.get("result") or {}
        summary_facts = Facts(you=_color(human))
        acc_h, acc_b = analysis["accuracy"].get(human), analysis["accuracy"].get(other(human))
        data = {
            "partie": {
                "hráčHraje": "bílými" if human == "white" else "černými",
                "výsledek": ("výhra hráče" if result.get("winner") == human else
                             "prohra hráče" if result.get("winner") else "remíza"),
                "důvodKonce": result.get("reason"),
                "početTahů": (len(analysis["moves"]) + 1) // 2,
                "zahájení": localize((analysis.get("opening") or {}).get("name"), lang),
                "přesnostHráče%": None if acc_h is None else round(acc_h),
                "přesnostSoupeře%": None if acc_b is None else round(acc_b),
                "známkyHráče": {CLASS_CZ[k]: v for k, v in analysis["counts"].get(human, {}).items()},
            },
            "klíčovéMomenty": moments_data,
        }
        summary_facts.add_claim(summary_fallback(data, "cs").rstrip("."), summary_fallback(data, "en").rstrip("."))
        count = data["partie"]["početTahů"]
        summary_facts.add_claim(f"počet tahů v partii: {count}", f"moves in the game: {count}")
        for cls, n in analysis["counts"].get(human, {}).items():
            if n:
                summary_facts.add_claim(f"tvoje tahy se známkou „{CLASS_CZ[cls]}“: {n}",
                                        f"your moves graded “{CLASS_EN[cls]}”: {n}")
        data["tvrzeníShrnutí"] = summary_facts.claim_list(lang)
        for facts in moment_facts.values():
            summary_facts.merge(facts)
        # Parts that pass are kept; the whole JSON is written again with the reasons for the parts that did not.
        texts: dict[str, str] = {}
        previous = None
        for attempt in range(3):
            try:
                raw = await self._complete("review", data, "main", max_tokens=2500, lang=lang, retry=previous)
                parsed = _parse_json(raw)
            except (CoachError, ValueError) as exc:
                if attempt == 0:
                    log.warning("coach review failed: %s", exc)
                    return {"status": "error", "at": self.now(), "lang": lang}
                break
            parts = [("summary", str(parsed.get("summary", "")), summary_facts)]
            parts += [(str(key), str(text), moment_facts[str(key)]) for key, text in (parsed.get("moments") or {}).items()
                      if str(key) in moment_facts]
            rejected: list[tuple[str, str]] = []
            for key, text, facts in parts:
                if key in texts:
                    continue
                checked = await self._checked(text, facts, lang)
                if checked.text and not checked.rejected:
                    texts[key] = checked.text if key == "summary" else _compact_grade(checked.text, moments_data[key], lang)
                else:
                    rejected += [(f"{key}: {fragment}", code) for fragment, code in
                                 checked.rejected or [(text[:160], "empty")]]
            if not rejected:
                break
            previous = (raw, rejected)
            log.info("coach review rejected (attempt %d): %s", attempt + 1, ",".join(c for _f, c in rejected))
            log.debug("coach review rejected fragments: %s", rejected)
        moments = {}
        for key in moment_facts:
            text = texts.get(key) or move_fallback(analysis, int(key), moments_data[key], moment_facts[key], lang)
            moments[key] = {"text": text, "variants": _referenced(text, all_variants[key], True), "tier": "main"}
        summary = texts.get("summary") or summary_fallback(data, lang)
        return {"status": "done", "summary": {"text": summary, "variants": []}, "moments": moments,
                "at": self.now(), "lang": lang}

    # ----------------------------------------------------------------- explain

    async def _cached(self, user_id: str, game: dict) -> tuple[dict, str | None]:
        found = await self.repo.get(user_id, coach_item_id(game["gameId"]))
        fresh = {"id": coach_item_id(game["gameId"]), "type": "coach", "userId": user_id, "gameId": game["gameId"],
                 "analysisVersion": ANALYSIS_VERSION, "gameRevision": game["revision"], "explain": {}}
        if found is None:
            return fresh, None
        doc, etag = found
        if doc.get("analysisVersion") != ANALYSIS_VERSION or doc.get("gameRevision") != game["revision"]:
            fresh["_etag"] = etag
            return fresh, etag
        return doc, etag

    async def _store(self, doc: dict, etag: str | None) -> None:
        doc.pop("_etag", None)
        try:
            if etag is None:
                await self.repo.create(doc)
            else:
                await self.repo.replace(doc, etag)
        except Exception:  # noqa: BLE001 - cache only; a lost race just repeats the call later
            log.info("coach cache write skipped")

    async def explain(self, user_id: str, game: dict, analysis: dict, ply: int, more: bool, lang: str = "cs") -> dict:
        if not 0 <= ply < len(analysis["moves"]):
            raise CoachError(422, "invalid_ply")
        # Czech keys keep their original form so explanations cached before English existed stay valid.
        key = ("" if lang == "cs" else f"{lang}:") + f"{ply}:{'more' if more else 'short'}"
        cache, etag = await self._cached(user_id, game)
        if key in cache["explain"]:
            return cache["explain"][key]
        data, facts, variants = move_facts(analysis, game, ply)
        await self._spend(user_id)
        tier = "deep" if more else "main"
        text = await self._answer("more" if more else "short", data, facts, tier, 2500 if more else 1200, lang,
                                  retries=2)
        text = text or move_fallback(analysis, ply, data, facts, lang)
        result = {"text": text, "variants": _referenced(text, variants, more), "tier": tier}
        cache["explain"][key] = result
        await self._store(cache, etag)
        return result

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
        if parsed.problem in ("wrong_side", "wrong_number") and not branch and ply > 0:
            # "Proč ne 12. Jc3?" asked at the position after 12. Jf3 is about the move that led here.
            earlier = _position(game, analysis, ply - 1)
            again = notation.parse_question(earlier, question)
            if again.problem is None and (again.asked is not None or again.prefix):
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
                graded = ("best" if loss <= BEST_EPS or line["uci"] == best["uci"] else
                          "excellent" if loss < EXCELLENT else "good" if loss < INACCURACY else
                          "inaccuracy" if loss < MISTAKE else "mistake" if loss < BLUNDER else "blunder")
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
        if not plan.unknown:
            await self._spend(user_id)
            text = await self._answer("ask", data, facts, "main", 1500, lang, retries=2, plan=plan)
        if not text:
            text = _ask_fallback(facts, plan, lang)
        return {"question": question, "ply": ply, "moves": branch, "checked": checked,
                "answer": {"text": text, "variants": _referenced(text, variants, True), "tier": "main"}}

    # ----------------------------------------------------------- live comments

    async def comment(self, user_id: str, game: dict, ply: int, lang: str = "cs") -> dict:
        """Short comment on the human move ``ply`` of an active training game (LLM-8, fast tier).

        The move never waits for it: the client asks after the move was accepted and drops stale answers.
        """
        if not self.enabled:
            raise CoachError(503, "coach_unavailable")
        if game.get("mode") != "training":
            raise CoachError(409, "not_training")
        if game.get("status") != "active":
            raise CoachError(409, "game_not_active")
        if not game.get("coachComments"):
            raise CoachError(409, "coach_comments_off")
        moves = game["moves"]
        if not 0 <= ply < len(moves) or moves[ply]["by"] != "human":
            raise CoachError(422, "invalid_ply")
        played = moves[ply]
        item_id = f"comments:{game['gameId']}"
        found = await self.repo.get(user_id, item_id)
        cache, etag = found if found else ({"id": item_id, "type": "comments", "userId": user_id,
                                            "gameId": game["gameId"], "items": {}, "ttl": 14 * 24 * 3600}, None)
        board = build_board(game.get("initialFen"),
                            list(game.get("setupMoves") or []) + [m["uci"] for m in moves[:ply]])
        # After a takeback the same move at the same index can stand in another position: key by both.
        position = board.fen()
        hit = cache["items"].get(str(ply))
        if hit and hit.get("uci") == played["uci"] and hit.get("fen") == position and hit.get("lang", "cs") == lang:
            return hit["result"]
        move = chess.Move.from_uci(played["uci"])
        mover = "white" if board.turn == chess.WHITE else "black"
        lines = [line_dict(board, ln) for ln in await self.engines.quick_eval(board, multipv=2, time_s=0.3) if ln.pv]
        best = lines[0] if lines else None
        same = next((ln for ln in lines if ln["uci"] == played["uci"]), None)
        if same is None:
            own = await self.engines.quick_eval(board, multipv=1, time_s=0.2, root_moves=[move])
            same = line_dict(board, own[0]) if own and own[0].pv else None
        cls = None
        facts = Facts(you=board.turn, topic=(board.fen(), move.uci()))
        facts.root(board, _before(board, move), full=False)
        played_cz = notation.to_czech(played["san"])
        label = _move_label(board, played_cz)
        facts.add_line([played_cz], board, detail=True)
        data: dict = {"zahranýTah": {"tah": label, "hráčHraje": "bílými" if mover == "white" else "černými"}}
        if best is not None and same is not None:
            loss = max(0.0, ep(best, mover) - ep(same, mover))
            cls = ("best" if loss <= BEST_EPS or same["uci"] == best["uci"] else "excellent" if loss < EXCELLENT
                   else "good" if loss < INACCURACY else "inaccuracy" if loss < MISTAKE
                   else "mistake" if loss < BLUNDER else "blunder")
            data["zahranýTah"]["známka"] = CLASS_CZ[cls]
            facts.grade(played_cz, cls, board)
            _grade_claim(facts, board, move, CLASS_CZ[cls])
            reply = notation.czech_line(board, same["pv"][:3])
            facts.add_line(reply, board, endorse_from=1)
            if len(reply) > 1:
                data["zahranýTah"]["pravděpodobnéPokračování"] = _numbered(board, reply)
            if cls in BAD and best["uci"] != same["uci"]:
                better = notation.czech_line(board, best["pv"][:3])
                facts.add_line(better, board, endorse_from=0)
                data["lepšíTah"] = _numbered(board, better[:1])
                facts.add_claim(f"lepší bylo {data['lepšíTah']}", f"{notation.english_text(data['lepšíTah'])} was better")
                data["lepšíPokračování"] = _numbered(board, better)
                # Another move about as good as the best: the advice is "for example", not the one right move.
                peer = next((ln for ln in lines[1:] if ln["uci"] not in (best["uci"], same["uci"])
                             and ep(best, mover) - ep(ln, mover) < EXCELLENT), None)
                if peer is not None:
                    alt = notation.czech_line(board, peer["pv"][:1])
                    facts.add_line(alt, board, endorse_from=0)
                    data["stejněDobrýJeTaké"] = _numbered(board, alt)
                    a, b = (chess.Move.from_uci(ln["uci"]) for ln in (best, peer))
                    options = (C.label(board, a), C.label(board, b))
                    target = C.capture_square(board, a)
                    if board.is_capture(a) and board.is_capture(b) and target == C.capture_square(board, b):
                        piece = board.piece_type_at(target)
                        cs = f"šlo brát {C.CS[piece][1]}"
                        en = f"you could take the {C.EN[piece]}"
                    else:
                        cs, en = "lepší byly jiné tahy", "other moves were better"
                    facts.add_claim(f"{cs}, například {options[0]} nebo {options[1]}",
                                    f"{en}, for example {notation.english_text(options[0])} or "
                                    f"{notation.english_text(options[1])}")
            _mates(facts, board, [best, same])
            _forced(facts, board, lines)
        await self._spend(user_id)
        tier = "fast"
        text = await self._answer("comment", data, facts, tier, 300, lang, retries=1)
        if not text:
            grade = data["zahranýTah"].get("známka")
            if lang == "en":
                text = f"{notation.english_text(label)}: {VALUE_EN.get(grade or '', 'played')}."
                if data.get("lepšíTah"):
                    text += f" {notation.english_text(data['lepšíTah'])} was better."
            else:
                text = f"Tah {label}: {grade or 'zahráno'}."
                if data.get("lepšíTah"):
                    text += f" Lepší bylo {data['lepšíTah']}."
        result = {"ply": ply, "uci": played["uci"], "san": played["san"], "cls": cls, "text": text,
                  "tier": "fast" if self.settings.azure_openai_fast_deployment else "main"}
        cache["items"][str(ply)] = {"uci": played["uci"], "fen": position, "lang": lang, "result": result}
        await self._store(cache, etag)
        return result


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
