"""Validation of coach text before it is shown (LLM-3).

Every move in the text must come from the verified lines handed to the model; sentences that cite
another move, claim a mate or a material gain the facts do not contain, or quote numbers that are not
in the facts are dropped. Claims about what a move does are checked on the positions where it is played: that it
prevents or allows another move (the move must be illegal, or clearly worse by the engine, after it; or legal),
that it is the better or best move or a mistake (the engine endorsed or graded it so), that it takes or attacks a
piece. A clause with such a claim that cannot be verified is cut off; the sentence goes when its first clause does. Claims are recognised in Czech and in English alike, whatever the account language, so an
English text can never pass an unverified claim. Moves are printed in the notation of the account language. Check and mate signs, move order and the squares pieces stand on are taken
from the concrete verified positions, never from the model. The engine facts stay the only source of
chess truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

from .notation import SAN_TOKEN, bare, in_language, names_square, to_czech, to_english

SENTENCE_END = re.compile(r"(?<=[.!?…])[ \t]+")
# "4. Jxe5" / "4… Jf6": bind the move number to its move so it never ends a sentence.
MOVE_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))[ \t]+(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?x?[a-hO0])")
# "1.e4" written without a space gets the same binding space; needs a real square so "2.5" stays a number.
MOVE_NUMBER_TIGHT = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?[a-h]?[1-8]?x?[a-h][1-8]|O-O|0-0)")
MARKDOWN = re.compile(r"\*\*|__|`|^#{1,6}\s+|^\s*[-*•]\s+", re.MULTILINE)
PARAGRAPH = re.compile(r"\n\s*")
MATE_WORD = re.compile(r"\b(?:za)?mat(?:em|u|y|ovat|uje|uješ|ující|ová|ovou|ové|ový|ovací)?\b", re.IGNORECASE)
MATE_WORD_EN = re.compile(r"\b(?:check)?mat(?:e|es|ed|ing)\b", re.IGNORECASE)
GAIN_WORD = re.compile(r"(?:získ|vyhra|sebr|seber|ukořist|vyměníš.*za|ztrat|ztrác|přijde[šm]? o|odevzd|daruj)",
                       re.IGNORECASE)
GAIN_WORD_EN = re.compile(
    r"\b(?:win|wins|winning|won|gain\w*|grab\w*|pick\w* up|captur\w*|take|takes|taking|took|trade\w*.*\bfor|"
    r"los(?:e|es|ing)|lost|hang\w*|drop\w*|give\w* (?:up|away)|giving (?:up|away)|blunder\w*|sacrific\w*|"
    r"free (?:piece|pawn|queen|rook|knight|bishop))\b", re.IGNORECASE)
PIECE_VALUE = (
    (re.compile(r"\bdám", re.IGNORECASE), 9),
    (re.compile(r"\bvěž", re.IGNORECASE), 5),
    (re.compile(r"\bkvalit", re.IGNORECASE), 2),
    (re.compile(r"\b(?:střel|jezd|figur|lehk)", re.IGNORECASE), 3),
    (re.compile(r"\bpěš", re.IGNORECASE), 1),
    (re.compile(r"\bqueens?\b", re.IGNORECASE), 9),
    (re.compile(r"\brooks?\b", re.IGNORECASE), 5),
    (re.compile(r"\bexchange\b", re.IGNORECASE), 2),
    (re.compile(r"\b(?:bishops?|knights?|pieces?|minor)\b", re.IGNORECASE), 3),
    (re.compile(r"\bpawns?\b", re.IGNORECASE), 1),
)
PERCENT = re.compile(r"\d+(?:[.,]\d+)?\s?%")
DECIMAL = re.compile(r"[+−-]?\d+[.,]\d+")
# Moves joined only by spaces and move numbers ("1. e4 e5 2. Jf3") form one claimed sequence.
RUN_GLUE = re.compile(r"[\s\u00a0]*(?:\d{1,3}(?:\.|…)[\s\u00a0]*)?")
# "jezdec na f3", "dámu na d1": a claim that such a piece stands on that square.
PIECE_ON = re.compile(r"\b(král|dám|věž|střel|jezd|pěš)\w*\s+na\s+([a-h][1-8])\b", re.IGNORECASE)
PIECE_ON_EN = re.compile(r"\b(king|queen|rook|bishop|knight|pawn)s?\s+(?:on|at)\s+([a-h][1-8])\b", re.IGNORECASE)
PIECE_WORD = {"král": "K", "dám": "D", "věž": "V", "střel": "S", "jezd": "J", "pěš": "P",
              "king": "K", "queen": "D", "rook": "V", "bishop": "S", "knight": "J", "pawn": "P"}
PIECE_LETTER = {chess.KING: "K", chess.QUEEN: "D", chess.ROOK: "V", chess.BISHOP: "S", chess.KNIGHT: "J",
                chess.PAWN: "P"}
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
GOOD_GRADES = {"brilliant", "great", "best", "excellent", "book"}
BAD_GRADES = {"inaccuracy", "mistake", "blunder", "miss"}


def _balance(board: chess.Board) -> int:
    return sum(VALUES[p.piece_type] * (1 if p.color == chess.WHITE else -1) for p in board.piece_map().values())


@dataclass
class Facts:
    """What the text may rely on: moves (Czech SAN), lines, the largest material swing, mates and numbers."""

    moves: set[str] = field(default_factory=set)
    material: int = 0
    mate: bool = False
    numbers: set[str] = field(default_factory=set)
    lines: list[list[str]] = field(default_factory=list)
    suffixes: dict[str, set[str]] = field(default_factory=dict)
    occupied: set[tuple[str, str]] = field(default_factory=set)
    # Where each verified move is played (FEN before it); the moves the engine itself chose or rated as good and
    # its grades of played or asked moves, both keyed by (move, FEN before it or "" when unknown); and
    # (FEN, UCI) pairs the engine found clearly worse.
    before: dict[str, list[str]] = field(default_factory=dict)
    endorsed: set[tuple[str, str]] = field(default_factory=set)
    grades: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    refuted: set[tuple[str, str]] = field(default_factory=set)

    def add_move(self, san_cz: str) -> None:
        core = bare(san_cz)
        self.moves.add(core)
        self.suffixes.setdefault(core, set()).add(san_cz[len(core):].rstrip("!?"))
        if san_cz.endswith("#"):
            self.mate = True

    def add_position(self, board: chess.Board) -> None:
        for square, piece in board.piece_map().items():
            self.occupied.add((PIECE_LETTER[piece.piece_type], chess.square_name(square)))

    def grade(self, san_cz: str, cls: str, board: chess.Board | None = None) -> None:
        """The engine's grade of a move played or asked about in ``board``; a good grade also endorses it."""
        key = (bare(san_cz), board.fen() if board is not None else "")
        self.grades.setdefault(key, set()).add(cls)
        if cls in GOOD_GRADES:
            self.endorsed.add(key)

    def add_line(self, san_cz: list[str], board: chess.Board | None = None, endorse_from: int | None = None) -> None:
        """A verified line; with its start position also where each move is played, the squares occupied and the
        material at its end. Moves from index ``endorse_from`` on are the engine's own choices."""
        self.lines.append(list(san_cz))
        for san in san_cz:
            self.add_move(san)
        if board is None:
            if endorse_from is not None:
                self.endorsed |= {(bare(san), "") for san in san_cz[endorse_from:]}
            return
        b = board.copy(stack=False)
        start = _balance(b)
        self.add_position(b)
        for i, san in enumerate(san_cz):
            try:
                move = b.parse_san(to_english(bare(san), czech_first=True))
            except ValueError:
                break
            seen = self.before.setdefault(bare(san), [])
            if b.fen() not in seen:
                seen.append(b.fen())
            if endorse_from is not None and i >= endorse_from:
                self.endorsed.add((bare(san), b.fen()))
            b.push(move)
            self.add_position(b)
        self.material = max(self.material, abs(_balance(b) - start))

    def merge(self, other: "Facts") -> None:
        self.moves |= other.moves
        self.mate = self.mate or other.mate
        self.material = max(self.material, other.material)
        self.lines += other.lines
        for core, signs in other.suffixes.items():
            self.suffixes.setdefault(core, set()).update(signs)
        self.occupied |= other.occupied
        for core, fens in other.before.items():
            seen = self.before.setdefault(core, [])
            seen += [fen for fen in fens if fen not in seen]
        self.endorsed |= other.endorsed
        for core, cls in other.grades.items():
            self.grades.setdefault(core, set()).update(cls)
        self.refuted |= other.refuted

    def sequence(self, cores: list[str]) -> list[str] | None:
        """The verified SAN (with its own check signs) of a contiguous run of moves, if any line has it."""
        n = len(cores)
        for line in self.lines:
            bare_line = [bare(san) for san in line]
            for i in range(len(bare_line) - n + 1):
                if bare_line[i:i + n] == cores:
                    return [san.rstrip("!?") for san in line[i:i + n]]
        return None


@dataclass
class Checked:
    text: str
    dropped: int
    # (FEN, UCI) of moves claimed prevented that stay legal there: the engine may still find them clearly worse.
    pending: list[tuple[str, str]] = field(default_factory=list)


def _verified_core(token: str, facts: Facts) -> str | None:
    """The verified Czech SAN (without signs) a token refers to, or None when the move is not verified."""
    core = bare(token)
    if core in facts.moves:
        return core
    english = to_english(core, czech_first=False)
    czech = to_czech(english) if english and english[0] in "KQRBN" else english
    if czech in facts.moves:
        return czech
    czech_promo = to_czech(to_english(core, czech_first=True))
    if czech_promo in facts.moves:
        return czech_promo
    return None


def _signed(core: str, claimed: str, facts: Facts) -> str | None:
    """Print a single move with the check sign it really has; an unverified mate sign drops the sentence."""
    signs = facts.suffixes.get(core, {""})
    if claimed == "#" and "#" not in signs:
        return None
    if len(signs) == 1:
        return core + next(iter(signs))
    return core + (claimed if claimed in signs else "")


# ------------------------------------------------------------------ claims about what a move does

NUMBER_BEFORE = re.compile(r"(\d{1,3})(\.|…)\s*$")
# "instead of 2… Jc6", "than e5", "místo Jc6": the move something is compared with, never the subject of a claim.
COMPARED = re.compile(r"(?:\binstead\s+of|\brather\s+than|\bthan|\bmísto|\bnež|\boproti)\s+(?:\d{1,3}(?:\.|…)\s*)?$",
                      re.IGNORECASE)
# Moves joined by "or", "and", commas or move numbers name one group ("2… cxd4 or 2… e6").
GROUP_GLUE = re.compile(r"\s*(?:(?:,|/|\bor\b|\band\b|\bnebo\b|\bči\b|\ba\b|\bi\b)\s*)?(?:\d{1,3}(?:\.|…)\s*)?",
                        re.IGNORECASE)
CLAUSE_BREAK = re.compile(
    r"[;:]\s+|\s+[–—]\s+|,\s+(?=(?:which|so|because|but|and|while|since|as|whereas|though|although|then|both|"
    r"který|která|které|což|protože|ale|takže|tak|aby|jenže|neboť|kdežto|zatímco|přičemž|tím|oba|obě)\b)"
    r"|\s+(?=(?:because|since|protože|neboť|jelikož)\b)", re.IGNORECASE)

POSITIVE = (r"better|best|stronger|strongest|correct|right|lepší|nejlepší|silnější|nejsilnější|správn\w*")
NEGATIVE = (r"mistake|blunder|inaccuracy|error|worse|weaker|chyb\w*|hrub\w+\s+chyb\w*|nepřesn\w*|horší|slabší")
NEGATIVE_WORD = re.compile(rf"(?:{NEGATIVE})$", re.IGNORECASE)
# "2… cxd4 was better", "2… Jc6 je chyba"
VERDICT_AFTER = re.compile(
    r"\s+(?:(?:was|is|were|are|would\s+(?:have\s+been|be)|looks?|seems?)\s+"
    r"(?:(?:also|clearly|much|even|probably|simply|still|far)\s+)*(?:the\s+|a\s+|an\s+)?"
    r"(?:(?:much|clearly|even|far|big|serious|real)\s+)?"
    r"|(?:by\s+)?(?:bylo|byl|byla|byly|je|jsou|bude|budou)\s+(?:by\s+)?"
    r"(?:(?:také|taky|jasně|mnohem|ještě|určitě|asi|tady|zde|velká|vážná)\s+)*)"
    rf"(?P<w>{POSITIVE}|{NEGATIVE})(?!\w)", re.IGNORECASE)
# "better was 2… cxd4", "lepší bylo 2… cxd4", "you should have played", "měl jsi hrát"
VERDICT_BEFORE = re.compile(
    r"(?:\b(?P<w>better|best|stronger|strongest|correct|right)(?:\s+(?:move|choice|option|reply|try|idea))?"
    r"\s+(?:was|is|were|would\s+have\s+been|would\s+be)\s+(?:(?:instead|simply|still)\s+)?(?:to\s+play\s+)?"
    r"|\b(?P<w2>lepší|nejlepší|silnější|nejsilnější|správn\w*)(?:\s+(?:tah|volba|odpověď|pokračování))?\s+"
    r"(?:by\s+)?(?:bylo|byl|byla|je|bude)\s+(?:by\s+)?(?:(?:místo\s+toho|raději|radši|spíš|tady|zde|asi|určitě)\s+)*"
    r"(?:hrát\s+|zahrát\s+|tah\s+)?"
    r"|\b(?:bylo|byl|byla|je|bude)\s+(?:by\s+)?(?:(?:tady|zde|asi|určitě|mnohem|ještě)\s+)?"
    r"(?P<w3>lepší|nejlepší|silnější|nejsilnější|správn\w*)\s+(?:(?:hrát|zahrát|tah)\s+)?"
    r"|\bshould\s+(?:have\s+played|play)\s+(?:instead\s+)?"
    r"|\bměl(?:a|i)?\s+(?:jsi|bys|by|jste)\s+(?:(?:spíš|raději|radši|místo\s+toho)\s+)?(?:hrát|zahrát|táhnout)\s+)"
    r"(?:\d{1,3}(?:\.|…)\s*)?$", re.IGNORECASE)

# A move that stops another one ("avoids that push", "zabrání postupu d5", "after e6, d5 is not possible").
PREVENT = re.compile(
    r"\b(?:avoid(?:s|ed|ing)?|prevent(?:s|ed|ing)?|stop(?:s|ped|ping)?|dodg(?:e|es|ed|ing)|sidestep(?:s|ped|ping)?"
    r"|rul(?:e|es|ed|ing)\s+out|den(?:y|ies|ied|ying)|keep(?:s|ing)?\s+\w+\s+from|kept\s+\w+\s+from"
    r"|(?:does|do|did|would|will)(?:\s+not|n[’']t)\s+(?:allow|let|permit)|no\s+longer\s+(?:allow|let|permit)s?"
    r"|takes?\s+away|took\s+away|(?:remov|eliminat)(?:e|es|ed|ing)\s+(?:the\s+|that\s+|this\s+)?"
    r"(?:threat|idea|option|possibility|push|move|check|advance)"
    r"|can(?:not|[’']t|\s+no\s+longer)\s+(?:play|push|go|take|advance)|(?:is|are)\s+(?:no\s+longer|not)\s+possible"
    r"|zabrán(?:í|íš|il|ila|ilo|ili|ily|ěno)|zabraňuj(?:e|eš|í)|předejd(?:e|eš|ou)|předešl\w*|předešel"
    r"|předcház(?:í|íš)|nepust(?:í|íš|il|ila|ilo|ili)|zamez(?:í|íš|il|ila|ilo|ili|uje)"
    r"|znemožn(?:í|íš|il|ila|ilo|ili|uje)|vyhne(?:š|me|te)?|vyhnou|vyhnul\w*|vyhýb(?:á|áš|ají)"
    r"|nedovol(?:í|íš|il|ila|ilo|ili|uje)|neumožn(?:í|íš|il|ila|ilo|ili|uje)|zastav(?:í|íš|il|ila|ilo|ili|uje)"
    r"|brán(?:í|íš)\s+(?:\w+\s+){0,2}v|odstran(?:í|íš|il\w*)\s+(?:\w+\s+)?(?:hrozb\w*|možnost\w*|nápad\w*|postup\w*)"
    r"|nemůž(?:e|eš|ou)\s+(?:už\s+)?(?:hrát|zahrát|táhnout|postoupit|brát|vzít)|nejde\s+(?:už\s+)?(?:hrát|zahrát)"
    r"|(?:není|nebude)\s+(?:už\s+)?možn\w*)(?!\w)", re.IGNORECASE)
# A move that lets another one happen ("lets White push 3. d5", "pustí bílého do 3. d5").
PERMIT = re.compile(
    r"\b(?:allow(?:s|ed|ing)?|let(?:s|ting)?|permit(?:s|ted|ting)?|invit(?:e|es|ed|ing)"
    r"|dovol(?:í|il\w*|uje)|umožn(?:í|il\w*|uje)|pust(?:í|il\w*)|nech(?:á|al\w*)\s+\w+\s+(?:zahrát|hrát|táhnout))(?!\w)",
    re.IGNORECASE)
# Advice ("Next time avoid…", "Příště nedovol…") names no move that does anything.
ADVICE = re.compile(
    r"^\s*(?:(?:next\s+time|in\s+(?:the\s+)?future|always|so|then|instead|try\s+to|remember\s+to|rule|tip|příště|vždy"
    r"|vždycky|proto|zkus|raději|radši|pravidlo|tip)\W+)*(?:avoid|prevent|stop|dodge|don[’']t|do\s+not|never)\b",
    re.IGNORECASE)
PIECE_WORDS = r"pawns?|knights?|bishops?|rooks?|queens?|kings?|pěš\w*|jezd\w*|střel\w*|věž\w*|dám\w*|král\w*"
CAPTURE = re.compile(
    r"\b(?:takes?|took|taking|captur(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|eliminat(?:e|es|ed|ing)|grabs?|grabbed"
    r"|snaps?\s+off|picks?\s+off|bere|bereš|vezme|vezmeš|vzal\w*|sebere|sebereš|sebral\w*|odstran(?:í|íš|il\w*)"
    rf"|zbaví\w*\s+se)\s+(?:back\s+)?(?:\w+\s+){{0,2}}(?P<piece>{PIECE_WORDS})(?!\w)"
    rf"|(?P<piece2>pěš\w*|jezd\w*|střel\w*|věž\w*|dám\w*)\s+(?:\w+\s+){{0,2}}(?:bere|vezme|sebere|odstraní|vezmeš|sebereš)(?!\w)",
    re.IGNORECASE)
ATTACK = re.compile(
    r"\b(?:attack(?:s|ed|ing)?|chas(?:e|es|ed|ing)|kick(?:s|ed|ing)?|hit(?:s|ting)?|threaten(?:s|ed|ing)?"
    r"|harass(?:es|ed|ing)?|go(?:es)?\s+after|napad(?:á|áš|ne|neš|l\w*)|(?:za)?útoč(?:í|íš|il\w*)\s+na"
    r"|vyžen(?:e|eš)|vyhnal\w*|zažen(?:e|eš)|zahnal\w*|ohrožuj(?:e|eš)|ohroz(?:í|íš|il\w*)|hon(?:í|íš))"
    rf"\s+(?:\w+\s+){{0,2}}(?P<piece>{PIECE_WORDS})(?!\w)", re.IGNORECASE)
PIECE_TYPE = (("pawn", chess.PAWN), ("pěš", chess.PAWN), ("knight", chess.KNIGHT), ("jezd", chess.KNIGHT),
              ("bishop", chess.BISHOP), ("střel", chess.BISHOP), ("rook", chess.ROOK), ("věž", chess.ROOK),
              ("queen", chess.QUEEN), ("dám", chess.QUEEN), ("king", chess.KING), ("král", chess.KING))
# Words that may stand between a move and its verb ("2… cxd4 only takes", "3. d5 a ten vyžene").
SUBJECT_GAP = re.compile(
    r"\s*(?:(?:only|just|then|also|both|simply|immediately|would|will|and|jen|jenom|také|taky|i|hned|pak|právě|už|a"
    r"|ten|to|tak|by)\s+)*", re.IGNORECASE)
# The Czech verbs (and object-first phrases) whose subject may follow them ("Pěšce odstraní jen 2… cxd4").
CZECH_DEED = re.compile(r"(?:bere|vezm|vzal|sebe|sebr|odstran|zbav|napad|útoč|zaútoč|vyžen|vyhnal|zažen|zahnal|ohrož"
                        r"|ohroz|hon|pěš|jezd|střel|věž|dám)", re.IGNORECASE)
INSTRUMENT = re.compile(r"\s*(?:with|by|via|using)\s+(?:the\s+)?(?:move\s+)?(?:\d{1,3}(?:\.|…)\s*)?", re.IGNORECASE)
ANAPHOR = re.compile(
    r"\b(?:it|this|that|which|they|both|either|each|these|those|ten|tento|tenhle|to|tím|tímto|což|který|která"
    r"|které|jenž|oba|obě|ty)(?:\s+(?:move|moves|push|tah|tahy|tahem|postup))?\s+(?:(?:would|will|also|then|by|také"
    r"|taky|hned|pak|ti|tomu)\s+)*$", re.IGNORECASE)


@dataclass
class Placed:
    """A verified move where it is played: the position before it and the move there."""

    core: str
    ply: int
    board: chess.Board
    move: chess.Move


@dataclass
class Mention:
    start: int
    end: int
    core: str
    placed: Placed | None
    compared: bool


def _parse(board: chess.Board, core: str) -> chess.Move | None:
    try:
        return board.parse_san(to_english(core, czech_first=True))
    except ValueError:
        return None


def _place(core: str, facts: Facts, ply: int | None) -> Placed | None:
    """The verified position of a move; a move number in the text picks between several."""
    found = []
    for fen in facts.before.get(core, ()):
        board = chess.Board(fen)
        move = _parse(board, core)
        if move is not None:
            found.append(Placed(core, (board.fullmove_number - 1) * 2 + (board.turn == chess.BLACK), board, move))
    exact = [p for p in found if p.ply == ply]
    return (exact or sorted(found, key=lambda p: p.ply) or [None])[0]


def _mentions(text: str, facts: Facts) -> list[Mention]:
    out = []
    for match in SAN_TOKEN.finditer(text):
        token = match.group(0)
        if names_square(text, match.start(), token):
            continue
        core = _verified_core(token, facts)
        if core is None:
            continue
        head = text[:match.start()]
        number = NUMBER_BEFORE.search(head)
        ply = (int(number.group(1)) - 1) * 2 + (number.group(2) == "…") if number else None
        out.append(Mention(match.start(), match.end(), core, _place(core, facts, ply), bool(COMPARED.search(head))))
    return out


def _groups(text: str, mentions: list[Mention]) -> list[list[Mention]]:
    groups: list[list[Mention]] = []
    for m in mentions:
        last = groups[-1][-1] if groups else None
        if last and not m.compared and not last.compared and GROUP_GLUE.fullmatch(text[last.end:m.start]):
            groups[-1].append(m)
        else:
            groups.append([m])
    return groups


def _verdicts_ok(clause: str, groups: list[list[Mention]], facts: Facts) -> bool:
    """"X was better/best" needs a move the engine chose or graded well; "X is a mistake" one it graded so."""
    for group in groups:
        subject = [m for m in group if not m.compared]
        if not subject:
            continue
        after = VERDICT_AFTER.match(clause, group[-1].end)
        before = VERDICT_BEFORE.search(clause[:group[0].start])
        word = after.group("w") if after else (
            before.group("w") or before.group("w2") or before.group("w3") or "better") if before else None
        if word is None:
            continue
        negative = NEGATIVE_WORD.match(word) is not None
        for m in subject:
            keys = {(m.core, "")} | ({(m.core, m.placed.board.fen())} if m.placed else set())
            if negative and not any(facts.grades.get(key, set()) & BAD_GRADES for key in keys):
                return False
            if not negative and not keys & facts.endorsed:
                return False
    return True


def _roles(here: list[Placed], history: list[list[Placed]]) -> tuple[list[Placed], list[Placed]] | None:
    """Which named moves act (A) and which are acted upon (X): A comes first, X is the other side's reply."""
    earlier = [p for group in history for p in group]
    if here:
        sides = {p.board.turn for p in here}
        if len(sides) == 2:
            first = min(here, key=lambda p: p.ply).board.turn
            return [p for p in here if p.board.turn == first], [p for p in here if p.board.turn != first]
        side = here[0].board.turn
        opposite = next((p for p in reversed(earlier) if p.board.turn != side), None)
        if opposite is None:
            return None
        if opposite.ply < min(p.ply for p in here):
            group = next(g for g in reversed(history) if opposite in g)
            return [p for p in group if p.board.turn == opposite.board.turn], here
        return here, [opposite]
    if not history:
        return None
    group = history[-1]
    side = group[0].board.turn
    actors = [p for p in group if p.board.turn == side]
    opposite = next((p for p in reversed(earlier) if p.board.turn != side and p not in group), None)
    return (actors, [opposite]) if opposite else None


def _after(actor: Placed, target: Placed) -> tuple[chess.Board, chess.Move | None] | None:
    board = actor.board.copy(stack=False)
    board.push(actor.move)
    if board.turn != target.board.turn:
        return None
    return board, _parse(board, target.core)


def _causes_ok(clause: str, local: list[Mention], history: list[list[Placed]], facts: Facts,
               pending: list[tuple[str, str]]) -> bool:
    prevent = PREVENT.search(clause)
    permit = None if prevent else PERMIT.search(clause)
    if not (prevent or permit) or ADVICE.search(clause):
        return True
    if any(m.placed is None for m in local):
        return False
    here = [m.placed for m in local]
    if permit and not here:
        return True
    roles = _roles(here, history)
    if roles is None:
        return False
    ok = True
    for actor in roles[0]:
        for target in roles[1]:
            after = _after(actor, target)
            if after is None:
                return False
            board, move = after
            if permit:
                if move is None:
                    return False
                continue
            if move is None:
                continue
            key = (board.fen(), move.uci())
            if key not in facts.refuted:
                pending.append(key)
                ok = False
    return ok


def _subject(clause: str, start: int, end: int, groups: list[list[Mention]],
             history: list[list[Placed]]) -> list[Placed | None] | None:
    """The moves doing what the verb says: right before it, in Czech also right after it, or "it"/"ten"."""
    for group in reversed(groups):
        if group[-1].end <= start and SUBJECT_GAP.fullmatch(clause[group[-1].end:start]):
            return [m.placed for m in group if not m.compared]
    czech = CZECH_DEED.match(clause[start:end]) is not None
    for group in groups:
        if group[0].start < end:
            continue
        gap = clause[end:group[0].start]
        if INSTRUMENT.fullmatch(gap) or (czech and re.fullmatch(r"\s*(?:\w+\s+){0,2}(?:\d{1,3}(?:\.|…)\s*)?", gap)):
            return [m.placed for m in group if not m.compared]
        break
    if ANAPHOR.search(clause[:start]) and history:
        return list(history[-1])
    return None


def _piece_type(word: str) -> int:
    return next(t for prefix, t in PIECE_TYPE if word.lower().startswith(prefix))


def _deeds_ok(clause: str, groups: list[list[Mention]], history: list[list[Placed]]) -> bool:
    """"2… cxd4 takes the pawn" must be such a capture; "3. d5 attacks the knight" must attack one."""
    for match in CAPTURE.finditer(clause):
        subject = _subject(clause, match.start(), match.end(), groups, history)
        if subject is None:
            continue
        kind = _piece_type(match.group("piece") or match.group("piece2"))
        for p in subject:
            if p is None or not p.board.is_capture(p.move):
                return False
            taken = chess.PAWN if p.board.is_en_passant(p.move) else p.board.piece_type_at(p.move.to_square)
            if taken != kind:
                return False
    for match in ATTACK.finditer(clause):
        subject = _subject(clause, match.start(), match.end(), groups, history)
        if subject is None:
            continue
        kind = _piece_type(match.group("piece"))
        for p in subject:
            if p is None:
                return False
            board = p.board.copy(stack=False)
            board.push(p.move)
            side = p.board.turn
            if not any(board.is_attacked_by(side, sq) for sq in board.pieces(kind, not side)):
                return False
    return True


def _claims_ok(text: str, facts: Facts, history: list[list[Placed]], pending: list[tuple[str, str]],
               cuts: list[str] | None = None) -> str | None:
    """Check the claims clause by clause; an unverified clause and the rest of its sentence are cut off."""
    mentions = _mentions(text, facts)
    bounds, last = [], 0
    for brk in CLAUSE_BREAK.finditer(text):
        bounds.append((last, brk.start()))
        last = brk.end()
    bounds.append((last, len(text)))
    seen = list(history)
    for i, (start, end) in enumerate(bounds):
        clause = text[start:end]
        local = [Mention(m.start - start, m.end - start, m.core, m.placed, m.compared)
                 for m in mentions if start <= m.start < end]
        groups = _groups(clause, local)
        if not (_verdicts_ok(clause, groups, facts) and _causes_ok(clause, local, seen, facts, pending)
                and _deeds_ok(clause, groups, seen)):
            if i == 0:
                return None
            kept = text[:bounds[i - 1][1]].rstrip(" ,;:–—\u00a0")
            ending = text.rstrip()[-1:] if text.rstrip()[-1:] in (".", "!", "?", "…") else ""
            history[:] = seen
            if cuts is not None:
                cuts.append(text[bounds[i][0]:])
            return kept + ("" if kept.endswith((".", "!", "?", "…")) else ending)
        seen += [[m.placed for m in group if m.placed is not None] for group in groups
                 if any(m.placed is not None for m in group)]
    history[:] = seen
    return text


def _sentence_ok(sentence: str, facts: Facts, lang: str = "cs", history: list[list[Placed]] | None = None,
                 pending: list[tuple[str, str]] | None = None, cuts: list[str] | None = None) -> str | None:
    runs: list[list[tuple[int, int, str, str]]] = []
    previous_end = None
    for match in SAN_TOKEN.finditer(sentence):
        token = match.group(0)
        core = _verified_core(token, facts)
        if core is None:
            if names_square(sentence, match.start(), token):
                previous_end = None
                continue
            return None
        item = (match.start(), match.end(), core, token[len(bare(token)):])
        glued = previous_end is not None and RUN_GLUE.fullmatch(sentence[previous_end:match.start()])
        if glued:
            runs[-1].append(item)
        else:
            runs.append([item])
        previous_end = match.end()

    replacements: list[tuple[int, int, str]] = []
    for run in runs:
        if len(run) == 1:
            start, end, core, claimed = run[0]
            printed = _signed(core, claimed, facts)
            if printed is None:
                return None
            replacements.append((start, end, in_language(printed, lang)))
            continue
        verified = facts.sequence([core for _s, _e, core, _c in run])
        if verified is None:
            return None
        for (start, end, _core, claimed), san in zip(run, verified):
            if claimed == "#" and not san.endswith("#"):
                return None
            replacements.append((start, end, in_language(san, lang)))
    out, last = [], 0
    for start, end, printed in replacements:
        out.append(sentence[last:start])
        out.append(printed)
        last = end
    out.append(sentence[last:])
    text = "".join(out)
    if (MATE_WORD.search(text) or MATE_WORD_EN.search(text)) and not facts.mate:
        return None
    if GAIN_WORD.search(text) or GAIN_WORD_EN.search(text):
        claimed = max((value for pattern, value in PIECE_VALUE if pattern.search(text)), default=0)
        if claimed and facts.material < claimed - 1:
            return None
    if facts.occupied:
        for match in [*PIECE_ON.finditer(text), *PIECE_ON_EN.finditer(text)]:
            letter = next(v for k, v in PIECE_WORD.items() if match.group(1).lower().startswith(k))
            if (letter, match.group(2)) not in facts.occupied:
                return None
    for match in PERCENT.finditer(text):
        if match.group(0).replace(" ", "") not in facts.numbers:
            return None
    for match in DECIMAL.finditer(text):
        if match.group(0) not in facts.numbers:
            return None
    return _claims_ok(text, facts, [] if history is None else history, [] if pending is None else pending, cuts)


def check(text: str, facts: Facts, lang: str = "cs") -> Checked:
    paragraphs, dropped = [], 0
    history: list[list[Placed]] = []
    pending: list[tuple[str, str]] = []
    cuts: list[str] = []
    text = MOVE_NUMBER.sub(lambda m: m.group(1) + "\u00a0", MARKDOWN.sub("", text))
    text = MOVE_NUMBER_TIGHT.sub(lambda m: m.group(1) + "\u00a0", text)
    for paragraph in PARAGRAPH.split(text.strip()):
        kept = []
        for sentence in SENTENCE_END.split(paragraph.strip()):
            sentence = sentence.strip()
            if not sentence:
                continue
            ok = _sentence_ok(sentence, facts, lang, history, pending, cuts)
            if ok is None:
                dropped += 1
            else:
                kept.append(ok)
        if kept:
            paragraphs.append(" ".join(kept))
    return Checked("\n\n".join(paragraphs), dropped + len(cuts), list(dict.fromkeys(pending)))
