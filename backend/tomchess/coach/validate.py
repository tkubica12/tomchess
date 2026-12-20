"""Validation of coach text before it is shown (LLM-3).

Every move in the text must come from the verified lines handed to the model; sentences that cite
another move, claim a mate or a material gain the facts do not contain, or quote numbers that are not
in the facts are dropped. The engine facts stay the only source of chess truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .notation import SAN_TOKEN, bare, to_czech, to_english

SENTENCE_END = re.compile(r"(?<=[.!?…])[ \t]+")
# "4. Jxe5" / "4… Jf6": bind the move number to its move so it never ends a sentence.
MOVE_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))[ \t]+(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?x?[a-hO0])")
# "1.e4" written without a space gets the same binding space; needs a real square so "2.5" stays a number.
MOVE_NUMBER_TIGHT = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?[a-h]?[1-8]?x?[a-h][1-8]|O-O|0-0)")
MARKDOWN = re.compile(r"\*\*|__|`|^#{1,6}\s+|^\s*[-*•]\s+", re.MULTILINE)
PARAGRAPH = re.compile(r"\n\s*")
MATE_WORD = re.compile(r"\b(?:za)?mat(?:em|u|y|ovat|uje|uješ|ující|ová|ovou|ové|ový|ovací)?\b", re.IGNORECASE)
GAIN_WORD = re.compile(r"(?:získ|vyhra|sebr|seber|ukořist|vyměníš.*za|ztrat|ztrác|přijde[šm]? o|odevzd|daruj)",
                       re.IGNORECASE)
PIECE_VALUE = (
    (re.compile(r"\bdám", re.IGNORECASE), 9),
    (re.compile(r"\bvěž", re.IGNORECASE), 5),
    (re.compile(r"\bkvalit", re.IGNORECASE), 2),
    (re.compile(r"\b(?:střel|jezd|figur|lehk)", re.IGNORECASE), 3),
    (re.compile(r"\bpěš", re.IGNORECASE), 1),
)
PERCENT = re.compile(r"\d+(?:[.,]\d+)?\s?%")
DECIMAL = re.compile(r"[+−-]?\d+[.,]\d+")
SQUARE_CONTEXT = re.compile(
    r"(?:\bpol(?:e|i|em|í|ích)|\bna|\bz|\bze|\bdo|\bpřes|\bproti|\bk|\bke|\bu|\bkolem|\bmezi|\bdiagonál\w*|\břad\w*|\bsloupc\w*)\s*$",
    re.IGNORECASE)


@dataclass
class Facts:
    """What the text may rely on: moves (Czech SAN), the largest material swing, mates and numbers."""

    moves: set[str] = field(default_factory=set)
    material: int = 0
    mate: bool = False
    numbers: set[str] = field(default_factory=set)

    def add_line(self, san_cz: list[str]) -> None:
        self.moves.update(bare(s) for s in san_cz)
        if any(s.endswith("#") for s in san_cz):
            self.mate = True


@dataclass
class Checked:
    text: str
    dropped: int


def _normalise_token(token: str, facts: Facts) -> str | None:
    """Return the Czech SAN to print for a token, or None when the move is not verified."""
    core = bare(token)
    suffix = token[len(core):]
    if core in facts.moves:
        return token
    english = to_english(core, czech_first=False)
    czech = to_czech(english) if english and english[0] in "KQRBN" else english
    if czech in facts.moves:
        return czech + suffix
    czech_promo = to_czech(to_english(core, czech_first=True))
    if czech_promo in facts.moves:
        return czech_promo + suffix
    return None


def _sentence_ok(sentence: str, facts: Facts) -> str | None:
    out = []
    last = 0
    for match in SAN_TOKEN.finditer(sentence):
        token = match.group(0)
        fixed = _normalise_token(token, facts)
        if fixed is None:
            is_square = re.fullmatch(r"[a-h][1-8]", token) is not None
            if is_square and SQUARE_CONTEXT.search(sentence[:match.start()]):
                continue
            return None
        out.append(sentence[last:match.start()])
        out.append(fixed)
        last = match.end()
    out.append(sentence[last:])
    text = "".join(out)
    if MATE_WORD.search(text) and not facts.mate:
        return None
    if GAIN_WORD.search(text):
        claimed = max((value for pattern, value in PIECE_VALUE if pattern.search(text)), default=0)
        if claimed and facts.material < claimed - 1:
            return None
    for match in PERCENT.finditer(text):
        if match.group(0).replace(" ", "") not in facts.numbers:
            return None
    for match in DECIMAL.finditer(text):
        if match.group(0) not in facts.numbers:
            return None
    return text


def check(text: str, facts: Facts) -> Checked:
    paragraphs, dropped = [], 0
    text = MOVE_NUMBER.sub(lambda m: m.group(1) + "\u00a0", MARKDOWN.sub("", text))
    text = MOVE_NUMBER_TIGHT.sub(lambda m: m.group(1) + "\u00a0", text)
    for paragraph in PARAGRAPH.split(text.strip()):
        kept = []
        for sentence in SENTENCE_END.split(paragraph.strip()):
            sentence = sentence.strip()
            if not sentence:
                continue
            ok = _sentence_ok(sentence, facts)
            if ok is None:
                dropped += 1
            else:
                kept.append(ok)
        if kept:
            paragraphs.append(" ".join(kept))
    return Checked("\n\n".join(paragraphs), dropped)
