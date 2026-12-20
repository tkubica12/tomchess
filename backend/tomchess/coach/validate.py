"""Validation of coach text before it is shown (LLM-3).

Every move in the text must come from the verified lines handed to the model; sentences that cite
another move, claim a mate or a material gain the facts do not contain, or quote numbers that are not
in the facts are dropped. Claims are recognised in Czech and in English alike, whatever the account language, so an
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

    def add_move(self, san_cz: str) -> None:
        core = bare(san_cz)
        self.moves.add(core)
        self.suffixes.setdefault(core, set()).add(san_cz[len(core):].rstrip("!?"))
        if san_cz.endswith("#"):
            self.mate = True

    def add_position(self, board: chess.Board) -> None:
        for square, piece in board.piece_map().items():
            self.occupied.add((PIECE_LETTER[piece.piece_type], chess.square_name(square)))

    def add_line(self, san_cz: list[str], board: chess.Board | None = None) -> None:
        """A verified line; with its start position also the squares occupied and the material at its end."""
        self.lines.append(list(san_cz))
        for san in san_cz:
            self.add_move(san)
        if board is None:
            return
        b = board.copy(stack=False)
        start = _balance(b)
        self.add_position(b)
        for san in san_cz:
            try:
                b.push(b.parse_san(to_english(bare(san), czech_first=True)))
            except ValueError:
                break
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


def _sentence_ok(sentence: str, facts: Facts, lang: str = "cs") -> str | None:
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
    return text


def check(text: str, facts: Facts, lang: str = "cs") -> Checked:
    paragraphs, dropped = [], 0
    text = MOVE_NUMBER.sub(lambda m: m.group(1) + "\u00a0", MARKDOWN.sub("", text))
    text = MOVE_NUMBER_TIGHT.sub(lambda m: m.group(1) + "\u00a0", text)
    for paragraph in PARAGRAPH.split(text.strip()):
        kept = []
        for sentence in SENTENCE_END.split(paragraph.strip()):
            sentence = sentence.strip()
            if not sentence:
                continue
            ok = _sentence_ok(sentence, facts, lang)
            if ok is None:
                dropped += 1
            else:
                kept.append(ok)
        if kept:
            paragraphs.append(" ".join(kept))
    return Checked("\n\n".join(paragraphs), dropped)
