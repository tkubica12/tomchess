"""Free formulation of verified facts, with a fact reference behind every sentence.

The code decides what is true: each fact is a sentence produced and checked by the teaching engine. The model
only joins chosen facts into natural prose and cites, for every sentence, the facts it rests on. A sentence is
accepted when everything concrete in it (squares, moves, numbers, pieces, sides) and every kind of claim it makes
(pin, fork, mate, forced, because, better or worse, a grade ...) also appears in the facts it cites. A group that
fails gets one repair round; after that the verified template is used unchanged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

TIMEOUT_S = 45

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])")
# A move number such as "12. Jf3" does not end a sentence; a square such as "na e5." does.
_MOVE_NUMBER = re.compile(r"(?:^|[\s(])\d+\.+$")
_SQUARE = re.compile(r"(?<![A-Za-z])[a-h][1-8](?![0-9])")
_SAN = re.compile(r"O-O(?:-O)?|(?<![A-Za-z])[KQRBNDVSJ][a-h1-8]?x?[a-h][1-8](?:=[QRBNDVSJ])?|(?<![A-Za-z])[a-h]x[a-h][1-8]")
_NUMBER = re.compile(r"(?<![a-h\d])\d+(?!\d)")
_WORD_NUMBERS = {"dva": "2", "dvě": "2", "dvou": "2", "tři": "3", "tří": "3", "čtyři": "4", "čtyř": "4", "pět": "5",
                 "two": "2", "three": "3", "four": "4", "five": "5"}

PIECES = {
    "king": r"\bkrál(?!ov)|\bking\b|\bkings\b",
    "queen": r"\bdám[auyěo]|\bdámou|\bqueen",
    "rook": r"\bvěž|\brook",
    "bishop": r"\bstřel[cek]|\bbishop",
    "knight": r"\bjezd[ce]|\bjezdc|\bkoně?\b|\bknight",
    "pawn": r"\bpěš[cáe]|\bpěšák|\bpawn",
}

# A sentence may only make a kind of claim that one of its cited facts makes as well.
FAMILIES = {
    "pin": r"vazb|\bváže|vázan|\bpin(s|ned|ning)?\b",
    "skewer": r"napíchn|skewer",
    "fork": r"vidlič|dvojit[ýé]m? útok|\bfork|double attack",
    "mate": r"\bmat(u|em|ov\w*|ující)?\b|checkmate|\bmate[sd]?\b|\bmating\b",
    "check": r"\bšach(?!ov|ist)|\bcheck(s|ing)?\b",
    "castling": r"rošád|castl",
    "forced": (r"\bmusí|\bmusel|\bmusíš|jedin|nemá jinou|neměl jinou|nemáš jinou|neměl bys jinou|vynucen|no choice|"
               r"\bonly\b|\bmust\b|\bforced|\bhas to\b|\bhad to\b|\bhave to\b"),
    "causal": (r"protože|\bproto\b|takže|tudíž|díky tomu|kvůli|tím pádem|because|therefore|\bso that\b|thanks to|"
               r"which is why|as a result|\bhence\b"),
    "trapped": r"chycen|uvězn|trapped|no escape|nemá kam",
    "discovered": r"odtažn|odkry|discover|uncover",
    "defender": r"obránc|obránce|defender",
    "overload": r"přetíž|overload",
    "development": r"vývin|vyvin|vyvíj|develop",
    "centre": r"střed|\bcent(re|er)",
    "structure": r"izolovan|zdvojen|isolated|doubled|volný pěš|passed pawn",
    "file": r"sloupc|sloupec|\bfiles?\b",
    # A half-open file is not an open one: each claim needs a fact that makes the same one.
    "open_line": r"(?<!polo)otevř|(?<!polo)otevír|(?<!half-)(?<!half )(?<!semi-)\bopen(s|ed)?\b",
    "semi_open": r"polootevř|half-open|half open|semi-open",
    "diagonal": r"diagonál|diagonal",
    "initiative": r"\btemp[oa]\b|iniciativ|initiative",
    "bishop_pair": r"dvojic[ie] střelců|bishop pair",
    "trade_verdict": r"prospěl|prospěj|benefit|helped|výhodn|favou?r",
    "better": r"lepš|lépe|\bbetter\b|stronger|silnější",
    "worse": r"horš|hůř|\bworse\b|weaker|slabší",
    "winning": r"vyhran|vyhráv|rozhoduj|\bwinning\b|\bwon\b|decisive",
    "losing": r"prohran|prohráv|\blosing\b|\blost\b",
    "equal": r"vyrovnan|\bequal|\blevel\b",
    "advantage": r"výhod|převah|advantage|edge\b",
    "blunder": r"hrub[áé]\w* chyb|blunder",
    "mistake": r"\bchyb|mistake|\berror",
    "inaccuracy": r"nepřesn|inaccura",
    "brilliant": r"brilantn|brilliant",
    "best": r"nejlepš|\bbest\b",
    "missed": r"přehléd|promarn|minul|\bmiss|overlook",
    "material": r"materiál|material|\bbod[yůu]?\b|\b(\d+|one|two|three|four|five|six|seven|eight|nine)\s+points?\b",
    "threat": r"hrozb|hroz[íi]|threat",
}
SIDES = {
    "you": r"\btv[ůoéáýu]\w*|\bty\b|\btobě\b|\btebe\b|\byou\b|\byour\b",
    "opponent": r"soupeř|opponent|\btheir\b|\bthey\b",
    "white": r"\bbíl[ýéá]\w*|\bwhite\b",
    "black": r"\bčern[ýéá]\w*|\bblack\b",
}
SYSTEM_CS = """Jsi šachový trenér začátečníka (rating 400–800). Dostaneš ověřená fakta o partii, každé má ID.
Pro každý klíč napiš krátký souvislý výklad česky, tykej hráči. Fakta C* jsou kontext (kdo táhl), fakta F* jsou
ověřený výklad, ze kterého vycházíš.

Pravidla:
- Použij jen informace z faktů téhož klíče. Nic nepřidávej: žádné nové tahy, pole, figury, čísla, hodnocení,
  motivy ani důvody. Nespojuj fakta příčinou (protože, takže, díky tomu), pokud tu příčinu neříká citovaný fakt.
- Ke každé větě uveď ID faktů, ze kterých vychází. Slova jako vazba, vidlička, mat, šach, musí, jediný, protože,
  lepší, horší, chyba nebo výhoda použij jen tehdy, když je obsahuje některý z citovaných faktů.
- Nikdy neměň, kdo táhl (ty, nebo soupeř), barvu, pole ani figuru.
- Piš lidsky a konkrétně: co se stalo, proč na tom záleží a co bylo lepší. Fakta spoj do plynulého textu,
  vynech opakování. Notaci používej střídmě.
- Klíče kind=story piš v minulém čase. Klíče kind=move mohou být v přítomném čase.
- Nejvýš max_sentences vět na klíč. Fakta v seznamu must použij vždy, ostatní podle důležitosti.

Vrať jen JSON objekt: {"klíč": [{"t": "věta", "f": ["F1", "F2"]}]} pro všechny zadané klíče."""
SYSTEM_EN = """You coach a chess beginner (rated 400–800). You receive verified facts about a game, each with an ID.
For every key write a short connected explanation in English, addressing the player as "you". Facts C* are
context (who moved); facts F* are the verified explanation you work from.

Rules:
- Use only information from the facts of the same key. Add nothing: no new moves, squares, pieces, numbers,
  evaluations, motifs or reasons. Do not link facts as cause and effect (because, so, therefore) unless a cited
  fact states that cause.
- Cite, for every sentence, the IDs of the facts it rests on. Words such as pin, fork, mate, check, must, only,
  because, better, worse, mistake or advantage may appear only when one of the cited facts contains them.
- Never change who moved (you or your opponent), the colour, a square or a piece.
- Write naturally and concretely: what happened, why it matters and what was better. Join the facts into flowing
  text without repetition. Use notation sparingly.
- Write keys with kind=story in the past tense. Keys with kind=move may use the present tense.
- At most max_sentences sentences per key. Always use the facts listed in must, the rest by importance.

Return only a JSON object: {"key": [{"t": "sentence", "f": ["F1", "F2"]}]} for every key given."""
REPAIR_CS = ("\n\nTyto věty neprošly kontrolou faktů. Přepiš jen uvedené klíče, celé znovu, a drž se pravidel:\n")
REPAIR_EN = ("\n\nThese sentences failed the fact check. Rewrite only these keys, in full, following the rules:\n")


@dataclass
class Fact:
    id: str
    text: str
    families: set[str] = field(default_factory=set)
    squares: set[str] = field(default_factory=set)
    moves: set[str] = field(default_factory=set)
    numbers: set[str] = field(default_factory=set)
    pieces: set[str] = field(default_factory=set)
    sides: set[str] = field(default_factory=set)


@dataclass
class Group:
    key: str
    kind: str  # "story" or "move"
    template: str
    facts: dict[str, Fact]
    must: list[str]
    max_sentences: int


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for part in _SENTENCE.split(" ".join(text.split())):
        part = part.strip()
        if not part:
            continue
        if out and _MOVE_NUMBER.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def _scan(text: str) -> Fact:
    low = text.lower()
    numbers = set(_NUMBER.findall(text))
    for word, digit in _WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b", low):
            numbers.add(digit)
    return Fact("", text,
                families={name for name, rx in FAMILIES.items() if re.search(rx, low)},
                squares=set(_SQUARE.findall(text)),
                moves={m.rstrip("+#") for m in _SAN.findall(text)},
                numbers=numbers,
                pieces={name for name, rx in PIECES.items() if re.search(rx, low)},
                sides={name for name, rx in SIDES.items() if re.search(rx, low)})


def facts(texts: list[str], start: int = 1, prefix: str = "F") -> dict[str, Fact]:
    result = {}
    for n, text in enumerate(texts, start):
        fact = _scan(text)
        fact.id = f"{prefix}{n}"
        result[fact.id] = fact
    return result


def group(key: str, kind: str, template: str, extra: list[str] | None = None, max_sentences: int = 4,
          must: list[int] | None = None) -> Group:
    """``extra`` are verified context facts (C1, C2 ...) that are not in the template, such as who moved."""
    parts = sentences(template)
    table = {**facts(extra or [], prefix="C"), **facts(parts)}
    required = [f"F{i + 1}" for i in (must if must is not None else [0]) if i < len(parts)]
    return Group(key, kind, template, table, required, max_sentences)


def check(sentence: str, cited: list[str], g: Group) -> list[str]:
    """Problems with one sentence, empty when it is grounded in its cited facts."""
    if not cited:
        return ["no fact cited"]
    unknown = [c for c in cited if c not in g.facts]
    if unknown:
        return [f"unknown fact {', '.join(unknown)}"]
    sources = [g.facts[c] for c in cited]
    have = _scan(sentence)
    problems = []
    for attr, label in (("squares", "square"), ("moves", "move"), ("numbers", "number"), ("pieces", "piece"),
                        ("sides", "side")):
        allowed = set().union(*(getattr(f, attr) for f in sources))
        extra = getattr(have, attr) - allowed
        if extra:
            problems.append(f"{label} not in cited facts: {', '.join(sorted(extra))}")
    missing = have.families - set().union(*(f.families for f in sources))
    if missing:
        problems.append(f"claim not in cited facts: {', '.join(sorted(missing))}")
    return problems


def validate(raw: object, g: Group) -> tuple[str | None, list[str]]:
    """The accepted text for a group, or None with the reasons it was rejected."""
    if not isinstance(raw, list) or not raw:
        return None, ["missing"]
    texts, problems, used = [], [], set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("t"), str) or not isinstance(item.get("f"), list):
            return None, ["malformed sentence"]
        text = " ".join(item["t"].split())
        cited = [str(c) for c in item["f"]]
        if not text:
            continue
        found = check(text, cited, g)
        if found:
            problems.append(f"\"{text}\": {'; '.join(found)}")
        texts.append(text)
        used.update(cited)
    if not texts:
        return None, ["empty"]
    if len(texts) > g.max_sentences:
        problems.append(f"too many sentences ({len(texts)} > {g.max_sentences})")
    absent = [m for m in g.must if m not in used]
    if absent:
        problems.append(f"required facts not used: {', '.join(absent)}")
    if problems:
        return None, problems
    return " ".join(texts), []


def _payload(groups: list[Group], lang: str) -> str:
    data = {g.key: {"kind": g.kind, "max_sentences": g.max_sentences, "must": g.must,
                    "facts": {f.id: f.text for f in g.facts.values()}} for g in groups}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _parse(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):]
    try:
        parsed = json.loads(raw)
    except ValueError:
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            parsed = json.loads(raw[start:end + 1])
        except ValueError:
            return {}
    return parsed if isinstance(parsed, dict) else {}


@dataclass
class Outcome:
    texts: dict[str, str]
    formulated: set[str]
    calls: int = 0
    rejected: int = 0
    repaired: int = 0
    # Why each group was sent back (the last attempt), for logs and model comparisons.
    problems: dict[str, list[str]] = field(default_factory=dict)


async def formulate(llm, groups: list[Group], lang: str, tier: str = "review", max_tokens: int = 6000,
                    purpose: str = "review") -> Outcome:
    """Natural text per group. Falls back to the template for any group the model cannot ground."""
    outcome = Outcome({g.key: g.template for g in groups}, set())
    if not groups:
        return outcome
    en = lang == "en"
    system = SYSTEM_EN if en else SYSTEM_CS
    pending = {g.key: g for g in groups}
    prompt = _payload(groups, lang)
    for attempt in range(2):
        try:
            async with asyncio.timeout(TIMEOUT_S):
                raw = await llm.complete(system, prompt, tier=tier, max_output_tokens=max_tokens,
                                         purpose=purpose + ("-retry" if attempt else ""))
        except Exception as exc:  # noqa: BLE001 - the template is always a valid answer
            log.warning("formulation unavailable: %s", type(exc).__name__)
            return outcome
        outcome.calls += 1
        answers = _parse(raw)
        failures = {}
        for key, g in list(pending.items()):
            text, problems = validate(answers.get(key), g)
            if text is None:
                failures[key] = problems
                outcome.problems[key] = problems
                outcome.rejected += 1
                continue
            outcome.texts[key] = text
            outcome.formulated.add(key)
            if attempt:
                outcome.repaired += 1
            del pending[key]
        if not pending:
            break
        log.info("formulation rejected %d of %d groups", len(failures), len(groups))
        note = (REPAIR_EN if en else REPAIR_CS) + json.dumps(failures, ensure_ascii=False)
        prompt = _payload(list(pending.values()), lang) + note
    return outcome
