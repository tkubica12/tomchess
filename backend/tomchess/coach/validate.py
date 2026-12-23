"""Validation of coach text before it is shown (LLM-3).

Chess facts reach the player in two ways only:

* Moves the text names must come from the verified lines; their check signs, their order and the squares pieces
  stand on are taken from the concrete positions, never from the model.
* Facts about a position (captures and material, attacked, defended and pinned pieces, what a moved piece attacks,
  check and mate, forced moves, forks and pawn structure) are stated by citing a verified claim (``[T3]``) that code
  computed from those positions (:mod:`claims`). :func:`check` puts the claim's exact wording in its place; a claim
  must stand as its own sentence or clause, and an unknown citation is rejected.

The same kinds of statements in the model's own words are rejected, in Czech and in English alike whatever the
account language, unless a narrow check proves them on the board: what a named move takes, wins, attacks or covers,
whether it gives check or mate, what it prevents or allows, whether the engine endorsed or graded it, and which piece
stands on a named square in the position the sentence talks about. Every rejection carries a reason, so the service
can ask the model again instead of showing a cut answer. The engine facts stay the only source of chess truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

from . import claims as C
from .claims import Claim
from .notation import PIECE_TYPE, SAN_TOKEN, bare, in_language, names_square, to_czech, to_english

SENTENCE_END = re.compile(r"(?<=[.!?…])[ \t]+")
NOT_LISTED = re.compile(r"is not check$| moves (?:forward|backward|sideways|closer) | on rank \d|"
                        r" is on the edge of the board | (?:stays on|leaves) the back rank$|"
                        r"attacks no square$|but no enemy piece$")
BRIEF_SKIP = re.compile(r"material is level|attacked but defended|doubled|isolated|passed pawn|on rank \d")
FOOTNOTE = re.compile("(?<=[^\\s.;:!?,(–—\ue100-\ue8ff])([ \t\u00a0]+)([\ue100-\ue8ff])"
                      "(?=[ \t]*(?:[.!?]|$|[\ue100-\ue8ff]))")
CITE_GAP = re.compile("([\ue100-\ue8ff])([ \t]+)(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ\ue100-\ue8ff]|\\d{1,3}(?:\\.|…))")
# "bere pěšce na c3 [T2], ale…": a citation tucked into a sentence as a footnote to what it already says.
MID_FOOTNOTE = re.compile("(?<=[^\\s.;:!?,(–—\ue100-\ue8ff])([ \t\u00a0]+)([\ue100-\ue8ff])"
                          "(?=[ \t]*[,;:]|[ \t]+(?:a|ale|i|takže|protože|and|but|so|because)(?!\\w))", re.IGNORECASE)
SENTENCE_STOP = re.compile(r"[.!?…:][\"“”»)\]]*$")
# "4. Jxe5" / "4… Jf6": bind the move number to its move so it never ends a sentence.
MOVE_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))[ \t]+(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?x?[a-hO0])")
# "1.e4" written without a space gets the same binding space; needs a real square so "2.5" stays a number.
MOVE_NUMBER_TIGHT = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.|…))(?=[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?[a-h]?[1-8]?x?[a-h][1-8]|O-O|0-0)")
MARKDOWN = re.compile(r"\*\*|__|`|^#{1,6}\s+|^\s*[-*•]\s+", re.MULTILINE)
PARAGRAPH = re.compile(r"\n\s*")
# Moves joined only by spaces and move numbers ("1. e4 e5 2. Jf3") form one claimed sequence.
RUN_GLUE = re.compile(r"[\s\u00a0]*(?:\d{1,3}(?:\.|…)[\s\u00a0]*)?")
VALUES = C.VALUES
GOOD_GRADES = {"brilliant", "great", "best", "excellent", "book"}
BAD_GRADES = {"inaccuracy", "mistake", "blunder", "miss"}

# ------------------------------------------------------------------ citations

# A cited claim stands in the text as one private-use character until the text is approved.
SENTINEL = 0xE100
POISON = "\ue000"
CITED = re.compile("[\ue100-\ue8ff]")
CITE = re.compile(r"[\[(]\s*(T\d+(?:-\d+)?(?:\s*[,;]\s*T\d+(?:-\d+)?)*)\s*[\])]", re.IGNORECASE)
RAW_CITE = re.compile(r"\[\s*T|\bT\d+(?:-\d+)?\b")
JOINERS = r"a|ale|i|takže|protože|proto|neboť|že|když|pak|tedy|and|but|so|because|since|that|then|while|zatímco"
# A claim is a whole sentence: it starts a sentence or follows a semicolon, colon, dash, comma or conjunction, and
# it ends the sentence or is followed by one of them.
PLACE_BEFORE = re.compile(
    rf"(?:^|[;:(–—,\ue100-\ue8ff]|(?<!\w)(?:{JOINERS}))[\s\u00a0\"„“'‚‘]*$", re.IGNORECASE)
PLACE_AFTER = re.compile(rf"[\s\u00a0\"“”'‘’]*(?:$|[.!?;:,)–—…]|(?:{JOINERS})(?!\w))", re.IGNORECASE)


def _balance(board: chess.Board) -> int:
    return sum(VALUES[p.piece_type] * (1 if p.color == chess.WHITE else -1) for p in board.piece_map().values())


def _parse(board: chess.Board, core: str) -> chess.Move | None:
    try:
        return board.parse_san(to_english(core, czech_first=True))
    except ValueError:
        return None


@dataclass
class Facts:
    """What the text may rely on: verified moves and lines, engine grades and the verified claims."""

    moves: set[str] = field(default_factory=set)
    lines: list[list[str]] = field(default_factory=list)
    suffixes: dict[str, set[str]] = field(default_factory=dict)
    # Where each verified move is played (FEN before it); the moves the engine itself chose or rated as good and
    # its grades of played or asked moves, both keyed by (move, FEN before it or "" when unknown); and
    # (FEN, UCI) pairs the engine found clearly worse.
    before: dict[str, list[str]] = field(default_factory=dict)
    endorsed: set[tuple[str, str]] = field(default_factory=set)
    grades: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    refuted: set[tuple[str, str]] = field(default_factory=set)
    # The player's colour (claims say "tvůj"/"soupeřův"); None names the sides ("bílý"/"černý").
    you: chess.Color | None = None
    prefix: str = "T"
    claims: dict[str, Claim] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    # Claim ids about one move, keyed by (FEN before it, UCI): what it takes, whether it checks, what it attacks.
    about: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    # How claims name a position ("v této pozici", "po 4. Jc3") and the positions sentences may talk about.
    wheres: dict[str, tuple[str, str]] = field(default_factory=dict)
    rooted: set[str] = field(default_factory=set)
    current: list[str] = field(default_factory=list)
    # Material each move nets its side by the end of a verified line, and moves of lines that end in mate.
    net: dict[tuple[str, str], int] = field(default_factory=dict)
    mating: set[tuple[str, str]] = field(default_factory=set)
    # Per line through a move: the mover's net gain by the line's end and the piece types the mover takes on the way.
    later: dict[tuple[str, str], list[tuple[int, frozenset[int]]]] = field(default_factory=dict)
    # The move the text is about (the commented or explained move): "napadáš pěšce" with no move named is its deed.
    topic: tuple[str, str] | None = None
    # Moves that are the only legal move or the only good one (the engine's second choice is a mistake or worse).
    only: dict[tuple[str, str], str] = field(default_factory=dict)
    # Actual UCI move at each position on the review card, before adding the engine's continuations.
    game_moves: dict[str, str] = field(default_factory=dict)
    # Open mode (the player's own questions): the text may use its own words. A kind of chess fact (material,
    # threat, check…) is allowed in them only when a verified claim states one; squares and numbers only when a
    # claim or the question names them. Moves, their deeds and grades and pieces on squares are checked as ever.
    open: bool = False
    allowed: set[str] = field(default_factory=set)
    free: frozenset[str] = frozenset()
    named: frozenset[str] = frozenset()
    # Kinds a claim states are absent ("soupeř nemá žádnou přímou hrozbu"): the text may say so in its own words.
    denied: frozenset[str] = frozenset()
    # The player's standing in the position asked about (a ``story.band`` name), for "nobody is better here".
    standing: str | None = None
    # Moves (FEN before, UCI) after which the computed threat can no longer be played: "it stops the threat".
    parries: set[tuple[str, str]] = field(default_factory=set)
    # Open mode: piece types some claim says are taken or won (see ``open_support``).
    taken: frozenset = frozenset()
    # Open mode, a question about a chess term: kinds allowed only in general sentences about no square or move.
    general: frozenset = frozenset()

    # ------------------------------------------------------------- claims

    def add_claim(self, cs: str, en: str, about: tuple[str, str] | None = None) -> str:
        cid = self.texts.get(cs)
        if cid is None:
            n = len(self.claims) + 1
            while f"{self.prefix}{n}" in self.claims:
                n += 1
            cid = f"{self.prefix}{n}"
            self.claims[cid] = Claim(cid, cs, en)
            self.texts[cs] = cid
        if about is not None:
            ids = self.about.setdefault(about, [])
            if cid not in ids:
                ids.append(cid)
        return cid

    def lookup(self, cid: str) -> Claim | None:
        cid = cid.upper()
        return self.claims.get(self.aliases.get(cid, cid))

    def useful(self, cid: str) -> bool:
        """Keep literal geometry and absent threats available for direct questions, not as reasons."""
        return not NOT_LISTED.search(self.claims[cid].en)

    def claim_list(self, lang: str = "cs", brief: bool = False, required: tuple[str, ...] = ()) -> list[str]:
        return [f"[{c.id}] {c.en if lang == 'en' else c.cs}" for c in self.claims.values()
                if c.id in required or (self.useful(c.id) and not (brief and BRIEF_SKIP.search(c.en)))]

    def root(self, board: chess.Board, where: tuple[str, str] = C.ROOT, full: bool = True) -> None:
        """The position the text is about, named ``where`` in claims: material, and unless only that is wanted
        (``full=False``, a short live comment), structure, attacked and pinned pieces."""
        self.wheres[board.fen()] = where
        self._root_claims(board, full)

    def _root_claims(self, board: chess.Board, full: bool = True) -> None:
        fen = board.fen()
        if fen not in self.wheres and not self.wheres:
            self.wheres[fen] = C.ROOT
        if fen in self.rooted or fen not in self.wheres:
            return
        self.rooted.add(fen)
        if fen not in self.current:
            self.current.append(fen)
        where = self.wheres[fen]
        self.add_claim(*C.material(board, self.you, where))
        if not full:
            return
        for cs, en in (C.structure_claims(board, self.you, where) + C.attacked_claims(board, self.you, where)
                       + C.pinned_claims(board, self.you, where)):
            self.add_claim(cs, en)

    def add_mate(self, board: chess.Board, move: chess.Move, mating: chess.Color) -> None:
        """The engine scores the line starting with ``move`` as a forced mate for ``mating``."""
        key = (board.fen(), move.uci())
        self.mating.add(key)
        self.add_claim(*C.mate_claim(board, move, mating, self.you), about=key)

    def add_no_mate(self) -> None:
        if not self.mating:
            self.add_claim(*C.NO_MATE)

    def add_only_good(self, board: chess.Board, move: chess.Move) -> None:
        self.add_claim(*C.only_good_claim(board, move), about=(board.fen(), move.uci()))
        self.only.setdefault((board.fen(), move.uci()), "good")

    # -------------------------------------------------------------- moves

    def add_move(self, san_cz: str) -> None:
        core = bare(san_cz)
        self.moves.add(core)
        self.suffixes.setdefault(core, set()).add(san_cz[len(core):].rstrip("!?"))

    def grade(self, san_cz: str, cls: str, board: chess.Board | None = None) -> None:
        """The engine's grade of a move played or asked about in ``board``; a good grade also endorses it."""
        key = (bare(san_cz), board.fen() if board is not None else "")
        self.grades.setdefault(key, set()).add(cls)
        if cls in GOOD_GRADES:
            self.endorsed.add(key)

    def add_line(self, san_cz: list[str], board: chess.Board | None = None, endorse_from: int | None = None,
                 detail: bool = False) -> None:
        """A verified line; with its start position also where each move is played and the claims about it.
        Moves from index ``endorse_from`` on are the engine's own choices. ``detail`` adds what the first moves
        attack, whether they check and which pieces are attacked or pinned after the first move."""
        self.lines.append(list(san_cz))
        for san in san_cz:
            self.add_move(san)
        if board is None:
            if endorse_from is not None:
                self.endorsed |= {(bare(san), "") for san in san_cz[endorse_from:]}
            return
        b = board.copy()
        if b.fen() not in self.current:
            self.current.append(b.fen())
        self._root_claims(b)
        played: list[tuple[chess.Board, chess.Move]] = []
        # Lines can share the card's move. Name the actual reply, or the first deviation, not the shared move.
        deviation = None
        previous = None
        for i, san in enumerate(san_cz):
            move = _parse(b, bare(san))
            if move is None:
                break
            fen = b.fen()
            seen = self.before.setdefault(bare(san), [])
            if fen not in seen:
                seen.append(fen)
            if endorse_from is not None and i >= endorse_from:
                self.endorsed.add((bare(san), fen))
            label = C.label(b, move)
            in_game = deviation is None and self.game_moves.get(fen) == move.uci()
            context = C.branch_after(deviation or previous, in_game) if previous else None
            if not in_game and deviation is None:
                deviation = label
            previous = label
            self._move_claims(b, move, first=i == 0, detail=detail and i < 2, line=context)
            if i == 0 and (detail or endorse_from == 0):
                for cs, en in C.motion_claims(b, move, self.you):
                    self.add_claim(cs, en, about=(fen, move.uci()))
            before = b.copy(stack=False)
            b.push(move)
            played.append((before, move))
            if i == 0:
                if b.fen() not in self.current:
                    self.current.append(b.fen())
                where = C.where_after(C.label(before, move))
                self.wheres.setdefault(b.fen(), where)
                if detail:
                    for cs, en in C.attacked_claims(b, self.you, where) + C.pinned_claims(b, self.you, where):
                        self.add_claim(cs, en)
        if not played:
            return
        end = _balance(b)
        for j, (before, move) in enumerate(played):
            key = (before.fen(), move.uci())
            gain = (end - _balance(before)) * (1 if before.turn == chess.WHITE else -1)
            self.net[key] = max(self.net.get(key, -99), gain)
            taken = frozenset(_taken(pb, pm)[1].piece_type for pb, pm in played[j + 2::2]
                              if pb.is_capture(pm))
            self.later.setdefault(key, []).append((gain, taken))
            if b.is_checkmate():
                self.mating.add(key)
        if len(played) > 1:
            where = (C.where_line_end(deviation, previous) if deviation and deviation != previous
                     else C.branch_after(previous, deviation is None))
            if C.material(b, self.you, ("", ""))[0] != C.material(board, self.you, ("", ""))[0]:
                self.add_claim(*C.material(b, self.you, where))
            for cs, en in C.structure_claims(b, self.you, where, since=board):
                self.add_claim(cs, en)

    def _move_claims(self, board: chess.Board, move: chess.Move, first: bool, detail: bool,
                     line: tuple[str, str] | None = None) -> None:
        """Claims about one move with its verified branch context."""
        key = (board.fen(), move.uci())
        capture = C.capture_claim(board, move, self.you, line)
        if capture:
            self.add_claim(*capture, about=key)
        only = C.only_legal_claim(board, move, line)
        if only:
            self.add_claim(*only, about=key)
            self.only[key] = "legal"
        if board.gives_check(move) or (first and detail):
            self.add_claim(*C.check_claim(board, move, line), about=key)
        if detail or first:
            after = board.copy(stack=False)
            after.push(move)
            hits = any(after.piece_at(sq) is not None and after.piece_at(sq).color != board.turn
                       for sq in after.attacks(move.to_square))
            if detail or hits:
                self.add_claim(*C.reach_claim(board, move, self.you, line), about=key)

    def merge(self, other: "Facts") -> None:
        self.moves |= other.moves
        self.lines += other.lines
        for core, signs in other.suffixes.items():
            self.suffixes.setdefault(core, set()).update(signs)
        for core, fens in other.before.items():
            seen = self.before.setdefault(core, [])
            seen += [fen for fen in fens if fen not in seen]
        self.endorsed |= other.endorsed
        for core, cls in other.grades.items():
            self.grades.setdefault(core, set()).update(cls)
        self.refuted |= other.refuted
        renamed = {}
        for cid, claim in other.claims.items():
            known = self.texts.get(claim.cs)
            if known is None:
                if cid in self.claims:
                    known = self.add_claim(claim.cs, claim.en)
                else:
                    self.claims[cid] = claim
                    self.texts[claim.cs] = known = cid
            if known != cid:
                self.aliases[cid] = known
            renamed[cid] = known
        self.aliases.update({k: renamed.get(v, v) for k, v in other.aliases.items()})
        for key, ids in other.about.items():
            mine = self.about.setdefault(key, [])
            mine += [renamed.get(i, i) for i in ids if renamed.get(i, i) not in mine]
        for fen, where in other.wheres.items():
            self.wheres.setdefault(fen, where)
        self.rooted |= other.rooted
        self.current += [fen for fen in other.current if fen not in self.current]
        for key, gain in other.net.items():
            self.net[key] = max(self.net.get(key, -99), gain)
        for key, runs in other.later.items():
            self.later.setdefault(key, []).extend(runs)
        self.mating |= other.mating
        for key, kind in other.only.items():
            self.only[key] = "legal" if "legal" in (kind, self.only.get(key)) else kind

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
    # What was rejected and why (a code from REASONS), for asking the model again.
    rejected: list[tuple[str, str]] = field(default_factory=list)
    citations: set[str] = field(default_factory=set)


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
# "po 9… d5 10. Df3", "after 3. d5": the moves that set the time of a statement, not its subject.
ANCHOR = re.compile(r"(?:\bpo|\bafter|\bfollowing)\s+(?:(?:tahu|move)\s+)?(?:\d{1,3}(?:\.|…)[\s\u00a0]*)?$",
                    re.IGNORECASE)
# Moves joined by "or", "and", commas or move numbers name one group ("2… cxd4 or 2… e6").
GROUP_GLUE = re.compile(r"\s*(?:(?:,|/|\bor\b|\band\b|\bnebo\b|\bči\b|\ba\b|\bi\b)\s*)?(?:\d{1,3}(?:\.|…)\s*)?",
                        re.IGNORECASE)
CLAUSE_BREAK = re.compile(
    r"[;:]\s+|\s+[–—]\s+|,\s+(?=(?:which|so|because|but|and|while|since|as|whereas|though|although|then|both|"
    r"který|která|které|což|protože|ale|takže|tak|aby|jenže|neboť|kdežto|zatímco|přičemž|tím|oba|obě)\b)"
    r"|\s+(?=(?:because|since|protože|neboť|jelikož)\b)", re.IGNORECASE)

POSITIVE = (r"better|best|stronger|strongest|correct|(?<!you\sare\s)(?<!you[’']re\s)right(?!\s+(?:now|away|here|there"
            r"|after|before|then|next|into|back|behind|on|in|at|to|from|under|over|side|wing|corner|of|with)\b)"
            r"|excellent|great|brilliant|strong"
            r"|lepší|nejlepší|silnější|nejsilnější|správn\w*|výborn\w*|skvěl\w*|brilantn\w*|siln(?:ý|á|é)")
MILD = r"good|solid|fine|reasonable|useful|playable|dobr\w*|solidn\w*|rozumn\w*|užitečn\w*|hrateln\w*"
NEGATIVE = (r"mistake|blunder|inaccuracy|error|worse|weaker|bad|chyb\w*|hrub\w+\s+chyb\w*|nepřesn\w*|horší|slabší"
            r"|špatn\w*")
NEGATIVE_WORD = re.compile(rf"(?:{NEGATIVE})$", re.IGNORECASE)
MILD_WORD = re.compile(rf"(?:{MILD})$", re.IGNORECASE)
VERDICT_WORD = re.compile(rf"\b(?:{POSITIVE}|{MILD}|{NEGATIVE})\b", re.IGNORECASE)
# "it wasn't a good move", "nebyl to dobrý tah": a good word denied.
NEGATED_VERDICT = re.compile(
    rf"(?:\b(?:not|never|nebyl\w*|není|nejsou|nebude)|n[’']t)\s+(?:(?:to|a|an|the|tak|moc|příliš|really|very|so)\s+)*"
    rf"(?P<w>{POSITIVE}|{MILD})(?!\w)", re.IGNORECASE)
CASTLING_WORD = re.compile(r"\b(?:rošád\w*|castl\w*)", re.IGNORECASE)
# "2… cxd4 was better", "2… Jc6 je chyba"
VERDICT_AFTER = re.compile(
    r"\s+(?:(?:was|is|were|are|would\s+(?:have\s+been|be)|looks?|seems?)\s+"
    r"(?:(?:also|clearly|much|even|probably|simply|still|far|a|an|the|very|really)\s+)*"
    r"(?:(?:much|clearly|even|far|big|serious|real)\s+)?"
    r"|(?:by\s+)?(?:bylo|byl|byla|byly|je|jsou|bude|budou)\s+(?:by\s+)?"
    r"(?:(?:také|taky|jasně|mnohem|ještě|určitě|asi|tady|zde|velká|vážná|velmi|moc|opravdu)\s+)*)"
    rf"(?P<w>{POSITIVE}|{MILD}|{NEGATIVE})(?!\w)", re.IGNORECASE)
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
# "the engine recommends 4. Jc3": a move named as the engine's choice must be one.
RECOMMEND = re.compile(r"\b(?:doporuč\w*|recommend\w*|prefer\w*|navrhuj\w*|suggest\w*|volí|chooses|picks)\b",
                       re.IGNORECASE)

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
# "dámské křídlo", "královská rošáda" name a wing or castling, not a queen or a king.
PIECE_WORDS = (r"pawns?|knights?|bishops?|rooks?|queens?|kings?|pěš\w*|jezd\w*|střel\w*|věž\w*|dám(?!sk)\w*"
               r"|král(?!ovsk)\w*")
ANY_PIECE = r"pieces?|figur\w*"
CAPTURE_VERB = (r"takes?|took|taking|captur(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|eliminat(?:e|es|ed|ing)|grabs?|grabbed"
                r"|snaps?\s+off|picks?\s+off|bere|bereš|brát|vezme|vezmeš|vzít|vzal\w*|sebere|sebereš|sebral\w*"
                r"|odstran(?:í|íš|il\w*)|zbaví\w*\s+se")
GAIN_VERB = (r"wins?|won|winning|gains?|gained|nets?|netted|picks?\s+up|picked\s+up|získ(?:á|áš|al\w*|at|áv\w*)"
             r"|vyhra(?:je|ješ|l\w*)|vyhráv\w*")
# "získáš za jezdce a věž jeho dámu": the price after "za" comes before what is won.
PRICE = (rf"(?:za\s+(?:[\w’']+\s+)?(?:{PIECE_WORDS})(?:\s*(?:,|a|i)\s+(?:[\w’']+\s+)?(?:{PIECE_WORDS}))*\s+"
         rf"(?=(?:[\w’']+\s+){{0,2}}?(?:{PIECE_WORDS}|{ANY_PIECE})(?!\w)))?")
CAPTURE = re.compile(
    rf"\b(?:(?P<gain>{GAIN_VERB})\s+{PRICE}|(?:{CAPTURE_VERB})\s+)(?:back\s+)?(?:(?!(?:with|by)\b)[\w’']+\s+){{0,2}}?"
    rf"(?!(?:pěšcem|jezdcem|střelcem|věží|dámou|králem)\b)(?P<piece>{PIECE_WORDS}|{ANY_PIECE}|kvalit\w*|exchange)(?!\w)"
    rf"|(?!(?:pěšec|jezdec|střelec|dáma|figura)\b)(?P<piece2>pěš\w*|jezd\w*|střel\w*|věž\w*|dám\w*|figur\w*)\s+"
    rf"(?:(?!(?:a|i|ale|and|but)\s)\w+\s+){{0,2}}?"
    rf"(?P<verb2>bere|vezme|sebere|odstraní|vezmeš|sebereš|(?P<gain2>získ(?:á|áš)|vyhraje\w*))(?!\w)",
    re.IGNORECASE)
ATTACK = re.compile(
    r"\b(?:attack(?:s|ed|ing)?|chas(?:e|es|ed|ing)|kick(?:s|ed|ing)?|hit(?:s|ting)?|threaten(?:s|ed|ing)?"
    r"|harass(?:es|ed|ing)?|go(?:es)?\s+after|napad(?:á|áš|ne|neš|l\w*)|(?:za)?útoč(?:í|íš|il\w*)\s+na"
    r"|vyžen(?:e|eš)|vyhnal\w*|zažen(?:e|eš)|zahnal\w*|ohrožuj(?:e|eš)|ohroz(?:í|íš|il\w*)|hon(?:í|íš))"
    rf"\s+(?:[\w’']+\s+){{0,2}}(?P<piece>{PIECE_WORDS}|{ANY_PIECE})(?!\w)", re.IGNORECASE)
COVER = re.compile(
    r"\b(?:napad(?:á|áš|ne|neš)|kontroluj(?:e|eš)|pokrýv(?:á|áš)|hlíd(?:á|áš)|míř(?:í|íš)\s+na|controls?|covers?"
    r"|attacks?|eyes|targets?|hits?|attacking|controlling|covering|eyeing|targeting|hitting)\s+(?:(?:i\s+|also\s+)?(?:pole|the|squares?|na)\s+)?"
    r"(?P<sq>[a-h][1-8](?:(?:\s*,\s*|\s+(?:a|and|i)\s+)[a-h][1-8])*)(?!\w)", re.IGNORECASE)
CHECK_DEED = re.compile(
    r"\b(?:(?P<n1>ne)?(?:dává|dá|dal\w*|dáváš|dáš)\s+(?:\w+\s+)?šach(?:em)?\b|(?P<n2>není|nebude|nebyl\w*)\s+šach\b"
    r"|je\s+(?:to\s+)?(?:(?:zároveň|také|taky|navíc|i)\s+)?šach\b|se\s+šachem|šachuj(?:e|eš)\b"
    r"|(?:a\s+)?(?:zároveň|také|taky|navíc)\s+(?:i\s+)?šach\b|(?<!pod\s)(?<!\w)šachem\b"
    r"|(?:and\s+)?(?:also\s+)?(?:is\s+|was\s+)?(?:also\s+)?(?:a\s+)?check\s+(?:as\s+well|too)\b"
    r"|giv(?:es|ing|e)\s+(?:a\s+)?check\b|(?:is|was)\s+(?P<n3>not\s+)?(?:a\s+)?check\b|(?P<n4>isn[’']t)\s+(?:a\s+)?check\b"
    r"|with\s+(?:a\s+)?check\b|checks\s+the\s+king)", re.IGNORECASE)
MATE_DEED = re.compile(
    r"\b(?:(?P<n1>ne)?(?:dává|dá|dáváš|dáš)\s+(?:\w+\s+)?mat\b|(?P<n2>není)\s+(?:to\s+)?mat\b|je\s+(?:to\s+)?mat\b"
    r"|matuje\b|(?P<lead>vede\s+k\s+(?:vynucenému\s+)?matu)|(?:is|was)\s+(?P<n3>not\s+)?(?:a\s+)?(?:check)?mate\b"
    r"|(?P<n4>isn[’']t)\s+(?:a\s+)?(?:check)?mate\b|(?:gives|delivers)\s+(?:check)?mate\b|mates\b"
    r"|(?P<lead2>leads?\s+to\s+(?:a\s+)?(?:forced\s+)?(?:check)?mate))", re.IGNORECASE)
# Words that may stand between a move and its verb ("2… cxd4 only takes", "3. d5 a ten vyžene", "10. Df3 může").
SUBJECT_GAP = re.compile(
    r"[\s\u00a0]*(?:(?:only|just|then|also|both|simply|immediately|would|will|and|can|could|you|now|jen|jenom|také"
    r"|taky|i|hned|pak|právě|už|a|ten|to|tak|by|jsi|jste|se|si|ti|mu|ho|jí|ji|může|můžeš|mohou|můžou|teď|soupeř|bílý|černý"
    r"|white|black|the\s+opponent|opponent)\s+)*", re.IGNORECASE)
# The Czech verbs (and object-first phrases) whose subject may follow them ("Pěšce odstraní jen 2… cxd4").
CZECH_DEED = re.compile(r"(?:bere|brát|vzít|vezm|vzal|sebe|sebr|odstran|zbav|napad|útoč|zaútoč|vyžen|vyhnal|zažen|zahnal|ohrož"
                        r"|ohroz|hon|pěš|jezd|střel|věž|dám|figur|získ|vyhra|dává|dá|kontrol|pokrýv|hlíd|míř)",
                        re.IGNORECASE)
# "takes a pawn with 3. Nxd5", "take a pawn, for example 3. Nxd5 or 3. exd5": the moves after the verb do it.
INSTRUMENT = re.compile(r"[\s,]*(?:with|by|via|using|for\s+example|e\.g\.|such\s+as|například|např\.|třeba)[\s,]+"
                        r"(?:the\s+)?(?:move\s+)?(?:\d{1,3}(?:\.|…)[\s\u00a0]*)?", re.IGNORECASE)
# "the only good move was 11. bxc3", "jediný dobrý tah je 9. Dd3": the move after "was" is the subject.
COPULA = re.compile(r"\s+(?:was|is|would\s+have\s+been|would\s+be|je|bylo|byl|byla|by\s+byl[oa]?)\s+"
                    r"(?:\d{1,3}(?:\.|…)[\s\u00a0]*)?", re.IGNORECASE)
ANAPHOR = re.compile(
    r"\b(?:it|this|that|which|they|both|either|each|these|those|ten|tento|tenhle|to|tím|tímto|což|který|která"
    r"|které|kterým|kterou|kterého|jenž|jímž|oba|obě|ty)(?:\s+(?:move|moves|push|tah|tahy|tahem|postup))?\s+"
    r"(?:(?:would|will|also|then|by|také|taky|hned|pak|ti|tomu|you|můžeš|můžete)\s+)*$", re.IGNORECASE)
# "9. e3, po kterém získáš pěšce", "after which you win": the time is after the move named before.
AFTER_WHICH = re.compile(r"\b(?:po\s+(?:kterém|které|něm|němž)|after\s+(?:which|it|that))\s+(?:[\w’']+\s+){0,2}$",
                         re.IGNORECASE)
SIDE_CAN = re.compile(r"\b(?:soupeř|opponent|bílý|černý|white|black)\w*\s+(?:\w+\s+)?(?:může|můžou|mohou|can"
                      r"|could)\s+$", re.IGNORECASE)
# Another piece or side named as the subject ("tvoje dáma napadá", "soupeř bere"): not the earlier move's deed.
PIECE_SUBJECT = re.compile(rf"\b(?:{PIECE_WORDS}|{ANY_PIECE}|soupeř\w*|opponent\w*|bíl\w*|čern\w*|white|black"
                           r"|he|she)(?!\w)", re.IGNORECASE)
# Who does it: "bereš", "získáš", "you win" (the player) or "soupeř vezme", "White takes".
SECOND_PERSON = re.compile(r"(?:eš|íš|áš|ěš)$", re.IGNORECASE)
ACTOR_BEFORE = re.compile(r"\b(?P<a>you|jsi|soupeř\w*|opponent|bíl\w+|white|čern\w+|black)\b(?:\s+[\w’']+){0,2}\s*$",
                          re.IGNORECASE)
ACTOR_AFTER = re.compile(r"^\s+(?:[\w’']+\s+)?(?P<a>soupeř\w*|bíl\w+|čern\w+)\b", re.IGNORECASE)

# Statements that only a cited claim may make. Each is checked per clause, outside the spans proven above.
DEFENCE = re.compile(
    r"\b(?:kry(?:je|ješ|jí|l\w*|t\w*)|nekry\w*|nekrýt\w*|chrán(?:í|íš|il\w*|ěn\w*)|vis(?:í|ící\w*|et)|visel\w*"
    r"|brán(?:í|íš|il\w*)\s+(?:\w+\s+)?(?:pěšc\w*|jezdc\w*|střelc\w*|věž\w*|dám\w*|král\w*|figur\w*|pole)"
    r"|(?-i:defen[cdsz]\w*)|undefended|unprotected|protect\w*|hang(?:s|ing)?|hung|loose|en\s+prise|guard\w*"
    r"|(?:to|can|could|will|would)\s+be\s+(?:taken|captured|won|lost)|for\s+free|zadarmo|bez\s+náhrady"
    r"|(?:lze|jde|dá\s+se)\s+(?:\w+\s+)?(?:vzít|sebrat|brát))\b",
    re.IGNORECASE)
FORCING = re.compile(
    r"\b(?:vynucen\w*|vynut\w*|jedin(?:ý|á|é|ou|ého|ým)\s+(?:\w+\s+)?(?:tah\w*|odpověď\w*|možnost\w*|obran\w*"
    r"|pokračování|cest\w*)|nezbývá|nemá\s+(?:jinou|jiný|na\s+výběr)"
    r"|musí(?:š|te|me)?\s+(?:\w+\s+)?(?:hrát|zahrát|táhnout|brát|vzít|ustoupit|odpovědět|krýt|bránit|jít|uhnout"
    r"|vrátit|reagovat|obětovat|vyměnit|ztratit|dát)"
    r"|forc(?:e|es|ed|ing)|only\s+(?:\w+\s+)?(?:move|reply|defen[cs]e|option|way)"
    r"|(?:has|have|had)\s+to\s+(?:\w+\s+)?(?:play|take|move|retreat|give|block|defend|go|recapture|respond|answer"
    r"|lose|trade|sacrifice)|must\s+(?:\w+\s+)?(?:play|take|move|retreat|give|block|defend|go|recapture|respond"
    r"|answer|lose|trade|sacrifice)|no\s+(?:other\s+)?(?:choice|option|alternative)|nothing\s+better)\b",
    re.IGNORECASE)
THREAT = re.compile(r"\b(?:hroz(?:í|íš|ba|by|bu|bou|eb|bě|ící\w*|il\w*)|ohrož\w*|ohroz\w*|threat\w*)\b", re.IGNORECASE)
TACTIC = re.compile(
    r"\b(?:vaz(?:ba|by|bu|bou|eb|bě)|vázan\w*|vázal\w*|vázat|váže|sváz\w*|sváž\w*|připout\w*|přiváz\w*|přiváž\w*|vidli\w*|past(?:i|í|ích|mi)?|pins?|pinn\w*|forks?|forking|forked"
    r"|skewer\w*|trap\w*|odtažn\w*|discovered|x-ray|rentgen\w*)\b", re.IGNORECASE)
# What a pin or a fork does, in any words: a piece held to its king, or one move hitting two pieces at once.
TACTIC_SHAPE = re.compile(
    r"\bke\s+král\w*|\bodkryl\w*\s+(?:\w+\s+)?krále|\bto\s+(?:the|their|his|her|your)\s+king\b"
    r"|\bexpos\w*\s+(?:the|their|his|her|your)\s+king\b|\bnapad\w*\s+(?:[\w’']+\s+){1,4}?(?:i|a\s+zároveň)\s"
    r"|\battack\w*\s+both\b", re.IGNORECASE)
CHECK_WORD = re.compile(r"\b(?:šach(?:u|em|ů|uj\w*|ov(?:at|al\w*|ání\w*)|ující\w*)?|checks?|checking|checked)\b",
                        re.IGNORECASE)
MATE_WORD = re.compile(r"\b(?:(?:za)?mat(?:em|u|y|ovat|uje|uješ|ující|ová|ovou|ové|ový|ovací)?|(?:check)?mat(?:e|es|ed"
                       r"|ing))\b", re.IGNORECASE)
MATERIAL = re.compile(
    r"\b(?:(?:pěšc\w*|pěšák\w*|figur\w*|jezdc\w*|střelc\w*|věž\w*|dám\w*|kvalit\w*)\s+navíc|má(?:š|te|me)?\s+"
    r"(?:\w+\s+){0,2}navíc|o\s+(?:\w+\s+)?(?:pěšce|pěšáka|figuru|kvalitu|jezdce|střelce|věž|dámu)\s+(?:víc|více|míň"
    r"|méně|napřed|pozadu)|materiál\w*|material\w*|(?:pawn|piece|exchange|knight|bishop|rook|queen)s?\s+(?:up|down"
    r"|ahead|behind)|(?:up|down|ahead|behind)\s+(?:by\s+)?(?:a|an|one|two|three|the)\s+(?:pawn|piece|exchange"
    r"|knight|bishop|rook|queen)s?|extra\s+(?:pawn|piece|knight|bishop|rook|queen|exchange)s?"
    r"|(?:get|gets|got|getting|win|wins|won)\s+(?:[\w’']+\s+){0,3}back"
    r"|(?:získ\w*|dostan\w*|vezm\w*|ber\w*|vyhraj\w*|máš|má)\s+(?:\w+\s+){0,2}(?:zpátky|zpět)"
    r"|(?:zpátky|zpět)\s+(?:\w+\s+)?(?:pěšc\w*|figur\w*|jezdc\w*|střelc\w*|věž\w*|dám\w*))\b", re.IGNORECASE)
STRUCTURE = re.compile(
    r"\b(?:zdvojen\w*|izolovan\w*|voln(?:ý|ého|ým|é|í|ých)\s+pěš\w*|pěšc\w*\s+(?:je\s+)?voln\w*|opožděn\w*"
    r"|pěšcov\w+\s+ostrov\w*|slab(?:ý|ého|é|í)\s+pěš\w*|doubled|isolated|isolani|passed\s+pawns?|passers?"
    r"|backward|pawn\s+islands?|hanging\s+pawns|weak\s+pawns?)\b", re.IGNORECASE)
EVENT_VERB = (r"získ\w*|vyhra\w*|vyhraj\w*|ztrat\w*|ztrác\w*|přij(?:de|deš|dou)\s+o|přišel\w*\s+o|odevzd\w*|daruj\w*"
              r"|oběť\w*|obětov\w*|sebr\w*|seber\w*|ukořist\w*|vymění\w*|vyměn\w*|výměn\w*|bere\w*|vezm\w*|vzal\w*"
              r"|vzít|brát|win|wins|winning|won|gain\w*|grab\w*|picks?\s+up|picked\s+up|captur\w*|take|takes|taking"
              r"|took|los(?:e|es|ing)|lost|drop\w*|giv(?:e|es|ing)\s+(?:up|away)|gave\s+(?:up|away)|sacrific\w*|trade\w*"
              r"|exchang\w*|blunder\w*")
EVENT_OBJECT = rf"{PIECE_WORDS}|{ANY_PIECE}|materiál\w*|material|kvalit\w*"
# "gaining space with a pawn push", "získáš čas": space and time are not material.
NOT_MATERIAL = r"(?!\s+(?:space|time|tempo|tempi|the\s+initiative|prostor\w*|čas\w*|tempa?|iniciativ\w*)\b)"
EVENT = re.compile(rf"\b(?:{EVENT_VERB}){NOT_MATERIAL}(?:\s+[\w’']+){{0,3}}?\s+(?:{EVENT_OBJECT})(?!\w)"
                   rf"|\b(?:{EVENT_OBJECT})(?:\s+[\w’']+){{0,2}}?\s+(?:{EVENT_VERB})(?!\w)", re.IGNORECASE)
# "2. dxe5 je jediný dobrý tah", "it is the only good move": replayed against the engine's only-move facts.
ONLY_DEED = re.compile(
    r"\b(?:jedin(?:ý|ým|é|ou)\s+(?:(?P<good>(?:dobr|rozumn|správn)\w+)\s+|(?:možn|legáln)\w+\s+)?(?:tah\w*|možnost\w*)"
    r"|(?:the\s+)?only\s+(?:(?P<good2>good|playable|reasonable|correct)\s+|legal\s+)?(?:move|option))\b",
    re.IGNORECASE)
# "pěšec na c4 je napadený a nekrytý", "your pawn on e4 is attacked and undefended": the state of a named square in
# the position after the move named last, read the way the claims read it.
STATE_VERB_CS = r"(?:je|zůstává|zůstane|bude)"
STATE = re.compile(
    rf"\b(?:{STATE_VERB_CS}\s+)?(?:(?:tvůj|tvoje|tvá|tvou|soupeřův|soupeřova|soupeřovo|bílý|bílá|černý|černá)\s+)?"
    rf"(?P<piece>{PIECE_WORDS})\s+(?:na\s+)?(?P<sq>[a-h][1-8])\s+(?:{STATE_VERB_CS}\s+)?"
    r"(?:(?:teď|nyní|stále|pořád|ještě|pak)\s+)?(?P<state>napaden(?:ý|á|é)(?:\s*(?:,\s*|\s+a\s+)(?:(?:ale|byť|však)\s+)?"
    r"(?:ne)?kryt(?:ý|á|é))?|(?:ne)?kryt(?:ý|á|é))(?!\w)"
    r"|\b(?:(?:your|the\s+opponent[’']s|white[’']s|black[’']s|the)\s+)?(?:(?P<piece2>pawn|knight|bishop|rook|queen)"
    r"\s+on\s+(?P<sq2>[a-h][1-8])|(?P<sq3>[a-h][1-8])[\s-](?P<piece3>pawn|knight|bishop|rook|queen))\s+"
    r"(?:is|remains|stays)\s+(?:(?:still|now|left)\s+)?(?P<state2>attacked(?:\s*(?:,\s*|\s+and\s+|\s+but\s+)"
    r"(?:un|not\s+)?(?:defended|protected))?|(?:un|not\s+)?(?:defended|protected))\b", re.IGNORECASE)
# "the knight attacks no enemy piece", "nenapadá žádnou figuru": the moved piece attacks nothing of the opponent's,
# pawns included, as the claims count it.
NO_ATTACK = re.compile(
    r"\b(?:attacks?\s+no\s+(?:enemy\s+|opponent[’']s\s+)?(?:pieces?|units?)|(?:does\s+not|doesn[’']t)\s+attack\s+any"
    r"\s+(?:enemy\s+)?pieces?|(?:(?:ne)?napad(?:á|áš)|ale)\s+žádn(?:ou|é)\s+(?:soupeřov\w+\s+)?figur\w*(?:\s+soupeře)?"
    r"|but\s+no\s+(?:enemy\s+|opponent[’']s\s+)?pieces?)", re.IGNORECASE)
BEFORE_WORD = re.compile(r"\b(?:před|předtím|dřív|before|previously|earlier)\b", re.IGNORECASE)
DEEDS = (("capture", CAPTURE), ("no_attack", NO_ATTACK), ("attack", ATTACK), ("cover", COVER), ("only", ONLY_DEED), ("check", CHECK_DEED),
         ("mate", MATE_DEED), ("state", STATE))
# "bere pěšce na c6 a dává šach": a verb joined to the previous deed by "and" has the same subject.
JOINED = re.compile(r"(?:\s+(?:na|on|at)\s+[a-h][1-8])?\s*,?\s*(?:a|and|i)\s+(?:(?:also|zároveň|také|taky|navíc"
                    r"|ještě|then|pak|hned)\s+)*", re.IGNORECASE)
# The clause after "…napadá jezdce na c6": "ale je krytý", "který je nekrytý", "but it is defended".
DEFENDED_TAIL = re.compile(
    r"\s*(?:(?:ale|avšak|jenže|a)\s+)?(?:(?:který|která|které|ten|ta|to)\s+)?(?:je\s+)?(?:ale\s+)?"
    r"(?:(?P<neg>ne)kryt(?:ý|á|é)|kryt(?:ý|á|é))[.!]?\s*"
    r"|\s*(?:(?:but|which|and|though)\s+)?(?:(?:it|that\s+piece|the\s+piece)\s+)?(?:is|was|['’]s)?\s*"
    r"(?:(?P<neg2>not\s+|un)?(?:defended|protected))[.!]?\s*", re.IGNORECASE)
DETECTORS = (("material", MATERIAL), ("material", EVENT), ("structure", STRUCTURE), ("defence", DEFENCE),
             ("forcing", FORCING), ("threat", THREAT), ("tactic", TACTIC), ("mate", MATE_WORD),
             ("check", CHECK_WORD))
# General advice ("Příště si zkontroluj, jestli je figura krytá.") with no move or square states no fact.
GENERIC = re.compile(
    r"^[\s\"„“']*(?:pravidlo|tip|příště|vždy|vždycky|nikdy|obecně|když|pokud|jestli|kdykoli|než|před|zapamatuj"
    r"|pamatuj|nezapomeň|hlídej|kontroluj|zkontroluj|dávej|ujisti|zkus|snaž|nenechávej|nenech|nehraj|hraj|kryj"
    r"|chraň|vyvíjej|rozvíjej|mysli|počítej|sleduj|podívej|dívej|pozor|rule|next\s+time|always|never|in\s+general"
    r"|generally|whenever|when|if|before|remember|don[’']t|do\s+not|make\s+sure|check\s+whether|check\s+if"
    r"|look\s+for|try\s+to|keep|watch|protect|defend|develop|castle|think|count|avoid)\b", re.IGNORECASE)
# "jezdec na f3", "the knight on c6", "the d4 pawn", "pěšec d4": a claim that such a piece stands on that square.
PIECE_AT = re.compile(
    r"\b(?P<w>král\w*|dám(?:a|u|y|ou|ě)\b|věž\w*|střel\w*|jezd\w*|pěš\w*|figur\w*|kings?|queens?|rooks?|bishops?"
    r"|knights?|pawns?|pieces?)\s+(?:(?:na|on|at)\s+(?:pol(?:i|e)\s+)?)?(?P<sq>[a-h][1-8])(?!\w)"
    r"|\b(?:the\s+(?=[a-h][1-8][\s-])|(?=[a-h][1-8]-))(?P<sq2>[a-h][1-8])[\s-]"
    r"(?P<w2>king|queen|rook|bishop|knight|pawn|piece)\b", re.IGNORECASE)
# Possessives may stand one word before the piece ("your active knight"); a colour word only right before it
# ("černého střelce", "the white knight"), so a subject ("černý může vzít střelce") is not taken for the owner.
OWNER = re.compile(
    r"(?:(?P<o>tv(?:ůj|oje|oji|ojí|ého|ému|ým|ou|é|á|í|ých|ými)(?!\s+soupeř)|your(?!\s+opponent)|soupeřův|soupeřov\w*"
    r"|opponent[’']s)"
    r"\s+(?:[\w’']+\s+)?|(?P<c>bíl\w+|white(?:[’']s)?|čern\w+|black(?:[’']s)?)\s+)$", re.IGNORECASE)


@dataclass
class Placed:
    """A verified move where it is played: the position before it and the move there."""

    core: str
    ply: int
    board: chess.Board
    move: chess.Move

    def after(self) -> chess.Board:
        board = self.board.copy(stack=False)
        board.push(self.move)
        return board


@dataclass
class Mention:
    start: int
    end: int
    core: str
    placed: Placed | None
    compared: bool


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


def _word_verdict_ok(clause: str, keys: set[tuple[str, str]], facts: Facts) -> bool:
    grades = set().union(*(facts.grades.get(key, set()) for key in keys))
    words = [m.group(0) for m in VERDICT_WORD.finditer(clause)]
    denied = NEGATED_VERDICT.search(clause)
    if denied and not any(NEGATIVE_WORD.match(w) for w in words):
        # "it wasn't a good move": a bad grade; "it wasn't the best move": any grade but a top one.
        if MILD_WORD.match(denied.group("w")):
            return bool(grades & BAD_GRADES)
        return bool(grades) and not keys & facts.endorsed and not grades & GOOD_GRADES
    if any(NEGATIVE_WORD.match(w) for w in words):
        return bool(grades & BAD_GRADES)
    if any(MILD_WORD.match(w) for w in words):
        return bool(keys & facts.endorsed or grades & (GOOD_GRADES | {"good"}))
    return bool(keys & facts.endorsed or grades & GOOD_GRADES)


def _castling_verdict_ok(clause: str, facts: Facts) -> bool:
    """Open mode: "Rošáda byla nejlepší tah" names castling in words; the engine's grade of O-O/O-O-O decides."""
    if not CASTLING_WORD.search(clause):
        return False
    keys = {key for key in facts.grades if key[0] in ("O-O", "O-O-O")}
    keys |= {key for key in facts.endorsed if key[0] in ("O-O", "O-O-O")}
    return bool(keys) and _word_verdict_ok(clause, keys, facts)


# "Je to hrubá chyba", "It's the engine's best move": a verdict on the move named last, by a pronoun.
PRONOUN_VERDICT = re.compile(r"^\W*(?:\w+\s+){0,3}?(?:je\s+to|to\s+je|to\s+byl\w*|byl\w*\s+to|není\s+to|to\s+není"
                             r"|nebyl\w*\s+to|to\s+nebyl\w*|it[’']s|it\s+(?:is|was)|it\s+(?:isn|wasn)[’']t"
                             r"|that[’']s|that\s+(?:is|was)|that\s+(?:isn|wasn)[’']t|this\s+(?:is|was))\b", re.IGNORECASE)


def _verdicts_ok(clause: str, groups: list[list[Mention]], facts: Facts,
                 history: list[list[Placed]] | None = None) -> bool:
    """"X was better/best/good" needs a move the engine chose or graded so; "X is a mistake" one it graded so."""
    recommend = RECOMMEND.search(clause) is not None
    if not groups and (recommend or VERDICT_WORD.search(clause)):
        if not facts.open:
            return False
        if _castling_verdict_ok(clause, facts) or _standing_ok(clause, facts):
            return True
        if history and history[-1] and PRONOUN_VERDICT.search(clause):
            last = history[-1][-1]
            return _word_verdict_ok(clause, {(last.core, ""), (last.core, last.board.fen())}, facts)
        return False
    for group in groups:
        subject = [m for m in group if not m.compared]
        if not subject:
            continue
        after = VERDICT_AFTER.match(clause, group[-1].end)
        before = VERDICT_BEFORE.search(clause[:group[0].start])
        word = after.group("w") if after else (
            before.group("w") or before.group("w2") or before.group("w3") or "better") if before else None
        if word is None and recommend:
            word = "best"
        if word is None:
            continue
        negative = NEGATIVE_WORD.match(word) is not None
        mild = MILD_WORD.match(word) is not None
        for m in subject:
            keys = {(m.core, "")} | ({(m.core, m.placed.board.fen())} if m.placed else set())
            grades = set().union(*(facts.grades.get(key, set()) for key in keys))
            if negative and not grades & BAD_GRADES:
                return False
            if mild and not (keys & facts.endorsed or grades & (GOOD_GRADES | {"good"})):
                return False
            if not negative and not mild and not keys & facts.endorsed:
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
    board = actor.after()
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
    if prevent and not here and facts.open and history and history[-1]:
        # "That stops the threat to your bishop": the move named last parries the computed threat.
        last = history[-1][-1]
        return (last.board.fen(), last.move.uci()) in facts.parries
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


def _own_piece(gap: str, subject: list[Placed | None], you: chess.Color | None) -> bool:
    """"Tvůj pěšec na c4 napadá…": the one piece named before the verb is the piece the subject move moved."""
    words = list(PIECE_SUBJECT.finditer(gap))
    if len(words) != 1 or not re.fullmatch(PIECE_WORDS, words[0].group(0), re.IGNORECASE):
        return False
    kind = _piece_type(words[0].group(0))
    lead = gap[:words[0].start()]
    for p in subject:
        if p is None:
            return False
        mover = p.board.turn
        if kind != (p.move.promotion or p.board.piece_type_at(p.move.from_square)):
            return False
        squares = re.findall(r"(?<!\w)[a-h][1-8](?!\w)", gap[words[0].end():])
        if squares and squares != [chess.square_name(p.move.to_square)]:
            return False
        if re.search(r"\b(?:tv\w*|your)\s+$", lead, re.IGNORECASE) and you is not None and mover != you:
            return False
        if re.search(r"\b(?:soupeř\w*|opponent\W?s?)\s+$", lead, re.IGNORECASE) and (you is None or mover == you):
            return False
        if re.search(r"\b(?:bíl\w*|white)\s+$", lead, re.IGNORECASE) and mover != chess.WHITE:
            return False
        if re.search(r"\b(?:čern\w*|black)\s+$", lead, re.IGNORECASE) and mover != chess.BLACK:
            return False
    return True


def _subject(clause: str, start: int, end: int, groups: list[list[Mention]],
             history: list[list[Placed]], you: chess.Color | None = None,
             piece_ok: bool = False, side_ok: bool = False) -> tuple[list[Placed | None] | None, bool]:
    """The moves doing what the verb says: right before it, in Czech also right after it, or "it"/"ten"; and
    whether they only set the time ("po 10. Df3 může vzít…")."""
    for group in reversed(groups):
        if group[-1].end <= start and SUBJECT_GAP.fullmatch(clause[group[-1].end:start]):
            anchored = ANCHOR.search(clause[:group[0].start]) is not None
            subject = [m.placed for m in group if not m.compared]
            # "po 9… d5 10. Df3 může vzít…": the time is after the last move of the group.
            return (subject[-1:] if anchored else subject), anchored
    czech = CZECH_DEED.match(clause[start:end]) is not None
    for group in groups:
        if group[0].start < end:
            continue
        gap = clause[end:group[0].start]
        if INSTRUMENT.fullmatch(gap) or COPULA.fullmatch(gap) or (czech and re.fullmatch(r"[\s,]*(?:\w+[\s,]+){0,2}(?:\d{1,3}(?:\.|…)\s*)?",
                                                                 gap)):
            return [m.placed for m in group if not m.compared], False
        break
    earlier = [g for g in groups if g[-1].end <= start]
    if AFTER_WHICH.search(clause[:start]) and (earlier or history):
        named = [m.placed for m in earlier[-1] if not m.compared] if earlier else list(history[-1])
        return named[-1:], True
    # "2. c4…, kterým napadáš", "it attacks": the move named last, in this clause or before it.
    if ANAPHOR.search(clause[:start]) and (earlier or history):
        return ([m.placed for m in earlier[-1] if not m.compared] if earlier else list(history[-1])), False
    # "2. dxe5 je nejlepší tah a bereš pěšce": the move named earlier in the clause, else the last one named,
    # unless another piece is named as the subject in between.
    if earlier:
        group = earlier[-1]
        anchored = ANCHOR.search(clause[:group[0].start]) is not None
        subject = [m.placed for m in group if not m.compared]
        subject = subject[-1:] if anchored else subject
        gap = clause[group[-1].end:start]
    elif history:
        subject, anchored, gap = list(history[-1]), False, clause[:start]
    else:
        return None, False
    if PIECE_SUBJECT.search(gap) and not (piece_ok and _own_piece(gap, subject, you)):
        # "4. Dd5 je chyba, soupeř může vzít pěšce": a side that can do it is the position after the move.
        if side_ok and SIDE_CAN.search(gap) and not re.search(rf"\b(?:{PIECE_WORDS}|{ANY_PIECE})(?!\w)", gap,
                                                              re.IGNORECASE):
            return subject[-1:], True
        return None, False
    return subject, anchored


def _piece_type(word: str) -> int | None:
    """The piece a word names; None for "figura"/"piece" (any piece but a pawn or the king)."""
    return next((t for prefix, t in PIECE_TYPE if word.lower().startswith(prefix)), None)


def _kind_ok(piece: chess.Piece | None, kind: int | None) -> bool:
    if piece is None:
        return False
    return piece.piece_type == kind if kind is not None else piece.piece_type not in (chess.PAWN, chess.KING)


UNKNOWN = "?"


def _actor(clause: str, match: re.Match, you: chess.Color | None) -> chess.Color | None | str:
    """Who the verb says acts: a colour, None when the move's own side, UNKNOWN when it names an unknown "you"."""
    verb = match.groupdict().get("verb2") or match.group(0).split()[0]
    named = ACTOR_BEFORE.search(clause[:match.start()]) or ACTOR_AFTER.match(clause[match.end():])
    word = named.group("a").lower() if named else ""
    # "můžeš vzít", "musíš brát": the modal before the verb names the player.
    modal = re.search(r"([\w’']+)\s+$", clause[:match.start()])
    second = SECOND_PERSON.search(verb) or (modal is not None and SECOND_PERSON.search(modal.group(1))
                                            and modal.group(1).lower() != "příliš")
    if word in ("you", "jsi") or (second and not word):
        return UNKNOWN if you is None else you
    if word.startswith(("soupeř", "opponent")):
        return UNKNOWN if you is None else not you
    if word.startswith(("bíl", "white")):
        return chess.WHITE
    if word.startswith(("čern", "black")):
        return chess.BLACK
    return None


def _square_after(clause: str, end: int) -> int | None:
    found = re.match(r"\s+(?:na|on|at)\s+([a-h][1-8])\b", clause[end:], re.IGNORECASE)
    return chess.parse_square(found.group(1)) if found else None


def _taken(board: chess.Board, move: chess.Move) -> tuple[int, chess.Piece | None]:
    square = C.capture_square(board, move)
    return square, board.piece_at(square)


def _captures(p: Placed, kind: int | None, square: int | None, actor, gain: bool, facts: Facts) -> bool:
    if not p.board.is_capture(p.move) or (actor is not None and actor != p.board.turn):
        return False
    where, piece = _taken(p.board, p.move)
    if not _kind_ok(piece, kind) or (square is not None and where != square):
        return False
    need = max(1, VALUES[piece.piece_type] - 2)
    return not gain or facts.net.get((p.board.fen(), p.move.uci()), -99) >= need


def _gains_after(p: Placed, kind: int | None, actor, facts: Facts) -> bool:
    """"Po 9. e3 získáš jezdce": in a verified line through ``p`` its mover later takes such a piece and is up
    by at least that much at the line's end, not counting what ``p`` itself takes."""
    if actor is not None and actor != p.board.turn:
        return False
    piece = _taken(p.board, p.move)[1] if p.board.is_capture(p.move) else None
    own = VALUES[piece.piece_type] if piece else 0
    need = max(1, VALUES[kind] - 2) if kind else 1
    later = facts.later.get((p.board.fen(), p.move.uci()), [])
    return any(gain - own >= need and (kind is None or kind in taken) for gain, taken in later)


def _can_capture(p: Placed, kind: int | None, square: int | None, actor) -> bool:
    """After ``p`` the side to move has a legal capture of such a piece (on ``square``)."""
    board = p.after()
    if actor is not None and actor != board.turn:
        return False
    for move in board.legal_moves:
        if board.is_capture(move):
            where, piece = _taken(board, move)
            if _kind_ok(piece, kind) and (square is None or where == square):
                return True
    return False


def _attacks(p: Placed, kind: int | None, square: int | None, only_moved: bool = False) -> bool:
    """After ``p`` the moved piece, or (unless ``only_moved``) a line it opened, attacks such an enemy piece."""
    side = p.board.turn
    after = p.after()
    for target, piece in after.piece_map().items():
        if piece.color == side or not _kind_ok(piece, kind) or (square is not None and target != square):
            continue
        if target in after.attacks(p.move.to_square):
            return True
        if only_moved:
            continue
        if after.is_attacked_by(side, target) and not p.board.is_attacked_by(side, target):
            return True
    return False


def _run_of(groups: list[list[Mention]], start: int, subject: list[Placed | None]) -> list[Placed | None]:
    """The whole run of moves that ends with the deed's subject ("po 12. Vxc7 Dxc7 …" is anchored to its last move)."""
    for group in reversed(groups):
        if group[-1].end <= start:
            placed = [m.placed for m in group if not m.compared and m.placed is not None]
            return placed if subject and placed and placed[-1] is subject[-1] else subject
    return subject


def _deeds(clause: str, groups: list[list[Mention]], history: list[list[Placed]],
           facts: Facts) -> tuple[list[tuple[int, int]], str | None, tuple[chess.Board, int] | None]:
    """Spans of verified deeds of named moves, or the code of the first deed that does not hold; and the last
    square a deed took or attacked on (with its board), for a following "ale je krytý"."""
    spans: list[tuple[int, int]] = []
    found = sorted(((m.start(), kind, m) for kind, pattern in DEEDS for m in pattern.finditer(clause)),
                   key=lambda item: item[0])
    prev: tuple[int, list[Placed | None], bool] | None = None
    target: tuple[chess.Board, int] | None = None
    for _start, kind, match in found:
        if any(s <= match.start() < e for s, e in spans):
            continue
        if kind == "state":
            target = _state_ok(clause, match, groups, history)
            if target is None:
                return spans, "defence", None
            spans.append(match.span())
            continue
        # "bere pěšce na c6 a dává šach", "taking the knight and giving check": the same subject does both.
        if prev is not None and not prev[2] and JOINED.fullmatch(clause[prev[0]:match.start()]):
            subject, anchored = prev[1], False
        else:
            subject, anchored = _subject(clause, match.start(), match.end(), groups, history, facts.you,
                                         piece_ok=kind in ("capture", "attack", "no_attack", "cover"),
                                         side_ok=kind == "capture")
        actor = _actor(clause, match, facts.you) if kind in ("capture", "attack", "no_attack", "cover") else None
        if facts.open and not subject:
            # "dáma ti sebere jezdce" with no move named: a kind of fact, allowed only when a claim states one, and a
            # capture only of a piece some claim says is taken ("hrozí ti vzít dámu" needs a claim about the queen).
            if kind == "capture":
                word = match.group("piece") or match.group("piece2")
                piece = None if word.lower().startswith(("kvalit", "exchange")) else _piece_type(word)
                if piece is not None and piece not in facts.taken:
                    return spans, "deed", None
            continue
        if not subject or actor == UNKNOWN or any(p is None for p in subject):
            return spans, "own_words", None
        if kind == "capture":
            word = match.group("piece") or match.group("piece2")
            if word.lower().startswith(("kvalit", "exchange")):
                return spans, "own_words", None
            piece = _piece_type(word)
            gain = bool(match.group("gain") or match.group("gain2"))
            square = _square_after(clause, match.end())
            # Open mode: "v té variantě získáš dámu za věž a jezdce", "po 12. Vxc7 Dxc7 získáš jen pěšce" sum up a
            # whole computed line: the actor takes such a piece somewhere in it (what it loses is a separate claim).
            line = _run_of(groups, match.start(), subject) if facts.open else subject
            line_ok = facts.open and len(line) > 1 and any(
                _captures(p, piece, square, actor, False, facts) for p in line)
            for p in ([] if line_ok else subject):
                if not (_captures(p, piece, square, actor, gain, facts)
                        or (anchored and not gain and _can_capture(p, piece, square, actor))
                        or (anchored and gain and _gains_after(p, piece, actor, facts))):
                    return spans, "deed", None
            p = subject[-1]
            if square is not None:
                target = (p.after(), square) if anchored else (p.board, _taken(p.board, p.move)[0])
            if not _adjective_ok(match.group(0), target):
                return spans, "defence", None
        elif kind == "attack":
            piece = _piece_type(match.group("piece"))
            square = _square_after(clause, match.end())
            named = re.search(rf"\b(?:{PIECE_WORDS})(?!\w)", clause[:match.start()], re.IGNORECASE) is not None
            if not all((actor is None or actor == p.board.turn) and _attacks(p, piece, square, only_moved=named)
                       for p in subject):
                return spans, "deed", None
            if square is not None:
                target = (subject[-1].after(), square)
            if not _adjective_ok(match.group(0), target if square is not None else None):
                return spans, "defence", None
        elif kind == "no_attack":
            for p in subject:
                after = p.after()
                if (actor is not None and actor != p.board.turn) or any(
                        after.color_at(sq) == (not p.board.turn) for sq in after.attacks(p.move.to_square)):
                    return spans, "deed", None
        elif kind == "cover":
            squares = [chess.parse_square(s) for s in re.findall(r"[a-h][1-8]", match.group("sq"))]
            for p in subject:
                reach = p.after().attacks(p.move.to_square)
                if (actor is not None and actor != p.board.turn) or not all(sq in reach for sq in squares):
                    return spans, "deed", None
        elif kind == "only":
            good = bool(match.group("good") or match.group("good2"))
            # "the only good move" is the engine's fact; "the only move" with no word for good is the only legal one.
            if not all(facts.only.get((p.board.fen(), p.move.uci())) in (("good", "legal") if good else ("legal",))
                       for p in subject):
                return spans, "deed", None
        elif kind == "check":
            negative = any(match.group(n) for n in ("n1", "n2", "n3", "n4"))
            if any(p.after().is_check() == negative for p in subject):
                return spans, "deed", None
        else:
            negative = any(match.group(n) for n in ("n1", "n2", "n3", "n4"))
            lead = bool(match.group("lead") or match.group("lead2"))
            for p in subject:
                mate = (p.board.fen(), p.move.uci()) in facts.mating if lead else p.after().is_checkmate()
                if mate == negative:
                    return spans, "deed", None
        spans.append(match.span())
        prev = (match.end(), subject, anchored)
    return spans, None, target


def _state_ok(clause: str, match: re.Match, groups: list[list[Mention]],
              history: list[list[Placed]]) -> tuple[chess.Board, int] | None:
    """The named square holds such a piece, attacked and/or (un)defended as said, after the move named last:
    that position and square, or None."""
    if BEFORE_WORD.search(clause):
        return None
    earlier = [m.placed for g in groups for m in g if m.end <= match.start() and not m.compared]
    placed = earlier[-1] if earlier else next((g[-1] for g in reversed(history) if g), None)
    if placed is None:
        return None
    board = placed.after()
    square = chess.parse_square((match.group("sq") or match.group("sq2") or match.group("sq3")).lower())
    piece = board.piece_at(square)
    if not _kind_ok(piece, _piece_type(match.group("piece") or match.group("piece2") or match.group("piece3"))):
        return None
    state = (match.group("state") or match.group("state2")).lower()
    if ("napaden" in state or "attacked" in state) and not board.attackers(not piece.color, square):
        return None
    said = re.search(r"(ne|un|not\s+)?(?:kryt|defended|protected)", state)
    if said is not None and bool(board.attackers(piece.color, square)) == bool(said.group(1)):
        return None
    return board, square


def _adjective_ok(words: str, target: tuple[chess.Board, int] | None) -> bool:
    """"napadáš nekrytého pěšce na c4": a word for defended or not on the piece taken or attacked holds there."""
    adj = re.search(r"\b(?:(ne)kryt\w*|kryt\w*|(un)defended|(un)protected|defended|protected)\b", words, re.IGNORECASE)
    if adj is None:
        return True
    if target is None:
        return False
    board, square = target
    piece = board.piece_at(square)
    if piece is None:
        return False
    return bool(board.attackers(piece.color, square)) != bool(adj.group(1) or adj.group(2) or adj.group(3))


def _defended_ok(clause: str, target: tuple[chess.Board, int] | None) -> bool | None:
    """"…na c6, ale je krytý", "…, which is defended": None when the clause says nothing else, else whether the
    piece just taken or attacked is defended (as the claims count it) as the clause says."""
    tail = DEFENDED_TAIL.fullmatch(clause)
    if tail is None:
        return None
    if target is None:
        return False
    board, square = target
    piece = board.piece_at(square)
    if piece is None:
        return False
    defended = bool(board.attackers(piece.color, square))
    return defended != bool(tail.group("neg") or tail.group("neg2"))


def _positions(at: int, mentions: list[Mention], history: list[list[Placed]], facts: Facts) -> list[chess.Board]:
    """The positions a sentence talks about at offset ``at``: around the last move named before it, else the
    verified positions of the request."""
    prior = [m.placed for m in mentions if m.end <= at and m.placed is not None]
    placed = prior[-1] if prior else next((group[-1] for group in reversed(history) if group), None)
    if placed is not None:
        return [placed.board, placed.after()]
    return [chess.Board(fen) for fen in facts.current]


def _line_boards(at: int, mentions: list[Mention], history: list[list[Placed]]) -> list[chess.Board]:
    """Every position of the line named last before ``at``: an answer may say "tvoje věž na e8 váže dámu" after the
    whole line, about a moment inside it."""
    line = [m.placed for m in mentions if m.end <= at and m.placed is not None]
    line = line or next((group for group in reversed(history) if group), [])
    return [p.board for p in line] + [line[-1].after()] if line else []


def _pieces_ok(clause: str, offset: int, mentions: list[Mention], history: list[list[Placed]], facts: Facts) -> bool:
    """"tvůj jezdec na g7", "the pawn on c4": that piece of that colour stands there in the position meant."""
    for match in PIECE_AT.finditer(clause):
        word = match.group("w") or match.group("w2")
        square = chess.parse_square((match.group("sq") or match.group("sq2")).lower())
        kind = _piece_type(word)
        owner = OWNER.search(clause[max(0, match.start() - 40):match.start()])
        color: chess.Color | None = None
        if owner:
            o = (owner.group("o") or owner.group("c")).lower()
            if o.startswith(("tv", "your", "soupeř", "opponent")):
                if facts.you is None:
                    return False
                color = facts.you if o.startswith(("tv", "your")) else not facts.you
            else:
                color = chess.WHITE if o.startswith(("bíl", "white")) else chess.BLACK
        positions = _positions(offset + match.start(), mentions, history, facts)
        if facts.open:
            positions += _line_boards(offset + match.start(), mentions, history)
        if not any(_kind_ok(b.piece_at(square), kind) and (color is None or b.piece_at(square).color == color)
                   for b in positions):
            return False
    return True


# "soupeř nemusí brát tvého jezdce dámou": the taking piece is in the instrumental, the taken one in the accusative.
# "Soupeř jezdcem brát nemusí" swaps them: the side named as taking must have a piece of that kind.
TAKE_VERB = re.compile(r"\b(?:br[aá]t|bere(?:š|te|me|ou)?|vzít|vezm(?:e|eš|ou|i)|vzal\w*|sebrat|seber\w*|dobr(?:at|al\w*)"
                       r"|dobírá\w*|dober\w*|take[sn]?|taking|took|captur\w*|recaptur\w*)\b", re.IGNORECASE)
TAKER_CS = re.compile(r"(?<!výměn[ěuy]\s)(?<!výměnou\s)\b(?:(?P<own>sv(?:ým|ou)|tv(?:ým|ou)|jeho|její|soupeřov(?:ým|ou)"
                      r"|bíl(?:ým|ou)|čern(?:ým|ou))\s+)?(?P<piece>pěšcem|jezdcem|střelcem|věží|dámou|králem)\b",
                      re.IGNORECASE)
TAKER_EN = re.compile(r"\bwith\s+(?:(?P<own>your|his|her|their|the|a|(?:your\s+)?opponent[’']s|white[’']s|black[’']s)"
                      r"\s+)?(?P<piece>pawn|knight|bishop|rook|queen|king)\b", re.IGNORECASE)
TAKER_KIND = {"pěšcem": chess.PAWN, "jezdcem": chess.KNIGHT, "střelcem": chess.BISHOP, "věží": chess.ROOK,
              "dámou": chess.QUEEN, "králem": chess.KING, "pawn": chess.PAWN, "knight": chess.KNIGHT,
              "bishop": chess.BISHOP, "rook": chess.ROOK, "queen": chess.QUEEN, "king": chess.KING}
SUBJECT_OPPONENT = re.compile(r"\b(?:soupeř|opponent|he|they)\b", re.IGNORECASE)
SUBJECT_YOU = re.compile(r"\b(?:\w+(?:eš|íš|áš)|jsi|you)\b", re.IGNORECASE)
SUBJECT_COLOUR = re.compile(r"\b(?P<c>bílý|černý|white|black)\b(?![’']s)", re.IGNORECASE)


def _taker_side(own: str | None, clause: str, facts: Facts) -> chess.Color | None:
    """Whose piece takes: from its possessive, else from the subject of the clause; None when unclear."""
    if own:
        o = own.lower()
        if o.startswith(("bíl", "white")):
            return chess.WHITE
        if o.startswith(("čern", "black")):
            return chess.BLACK
        if facts.you is None:
            return None
        if o.startswith(("tv", "your")) and "opponent" not in o:
            return facts.you
        if o.startswith(("jeho", "její", "soupeř", "his", "her", "their")) or "opponent" in o:
            return not facts.you
    colour = SUBJECT_COLOUR.search(clause)
    if colour:
        return chess.WHITE if colour.group("c").lower() in ("bílý", "white") else chess.BLACK
    if facts.you is None:
        return None
    opponent, you = SUBJECT_OPPONENT.search(clause), SUBJECT_YOU.search(clause)
    if bool(opponent) == bool(you):
        return None
    return (not facts.you) if opponent else facts.you


def _taker_ok(clause: str, offset: int, mentions: list[Mention], history: list[list[Placed]], facts: Facts) -> bool:
    """A side said to take with a kind of piece has one: in some position meant it owns a piece of that kind."""
    if not TAKE_VERB.search(clause):
        return True
    for pattern in (TAKER_CS, TAKER_EN):
        for match in pattern.finditer(clause):
            side = _taker_side(match.group("own"), clause, facts)
            if side is None:
                continue
            kind = TAKER_KIND[match.group("piece").lower()]
            positions = _positions(offset + match.start(), mentions, history, facts)
            if positions and not any(b.pieces(kind, side) for b in positions):
                return False
    return True


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(s < span[1] and span[0] < e for s, e in spans)


# "kvůli vazbě se nemůže pohnout", "the pinned pawn can't move": a piece that has no legal move. A condition after it
# ("can't move without losing the queen", "nemůže uhnout, aniž…") is advice, not a fact about legality.
IMMOBILE = re.compile(
    r"\b(?:ne(?:může|můžeš|mohou|můžou)|nedokáže)\s+(?:se\s+)?(?:vůbec\s+|teď\s+|ani\s+)?"
    r"(?:pohnout|hnout|táhnout|uhnout|ustoupit|odtáhnout|odejít|utéct)\b(?P<cs>.*)"
    r"|\b(?:can[’']?t|cannot|can\s+not|is\s+unable\s+to|isn[’']t\s+able\s+to)\s+(?:even\s+|now\s+)?"
    r"(?:move|retreat|go\s+anywhere|get\s+away|step\s+aside)\b(?P<en>.*)"
    r"|\bis\s+(?:completely\s+)?(?:stuck|frozen|paralysed|paralyzed)\b(?P<en2>.*)", re.IGNORECASE)
IMMOBILE_CONDITION = re.compile(r"\b(?:bez|aniž|jinak|pokud|kdyby|dokud|mimo|z\s+linie|ze\s+sloupce|z\s+řady"
                                r"|z\s+diagonály|without|unless|or\s+else|otherwise|off\s+the|away\s+from|until)\b",
                                re.IGNORECASE)


def _can_move(board: chess.Board, square: int) -> bool:
    piece = board.piece_at(square)
    turned = board.copy(stack=False)
    turned.turn = piece.color
    turned.ep_square = None
    return any(move.from_square == square for move in turned.legal_moves)


def _mobility_ok(clause: str, offset: int, mentions: list[Mention], history: list[list[Placed]], facts: Facts,
                 state: dict) -> bool:
    """A piece said to have no move must have none: "pěšec na e3 je vázaný, takže se nemůže pohnout" is false when
    the pawn can still advance along the line of the pin. The piece is the one named in the clause, else the one
    named last before it in the sentence; without one the clause is not about a piece."""
    found = list(PIECE_AT.finditer(clause))
    immobile = IMMOBILE.search(clause)
    named = [chess.parse_square((m.group("sq") or m.group("sq2")).lower()) for m in found
             if immobile is None or m.start() < immobile.start()]
    square = named[-1] if named else state.get("piece_square")
    if found:
        state["piece_square"] = chess.parse_square((found[-1].group("sq") or found[-1].group("sq2")).lower())
    if immobile is None or square is None:
        return True
    if IMMOBILE_CONDITION.search(immobile.group("cs") or immobile.group("en") or immobile.group("en2") or ""):
        return True
    positions = [b for b in _positions(offset + immobile.start(), mentions, history, facts) if b.piece_at(square)]
    return not positions or not all(_can_move(b, square) for b in positions)


# Only connective language, verified move evaluations and general coaching can remain after the
# concrete, replayed parts of a clause have been accounted for. Unknown descriptions fail closed.
LINKS = frozenset("""
    a ale i či nebo jen jenom také taky oba obě místo než po před při pak hned tu tady teď v se si
    tak proto protože že kterým které který kterou kterém kterého tím to ten tah tahem tahy tahu tahů
    ty tvůj tvoje tvá jsi jste máš hraj hraješ hrál zahraj zahrál hrát zahrát může můžeš soupeř
    soupeře bílý bílého černý černého na do pustí zabrání postupu tomu ti mu ho právě zároveň
    je jsou bylo byla byl byly chyba hrubá nepřesnost nepřesný nepřesné dobrý dobré nejlepší lepší
    výborný skvělý přirozený známý podle enginu engine doporučuje pozice pořádku aktivně aktivní opatrně
    ano správně dobře zahráno zkus příště pravidlo tip
    an the as of by with for on to at here in instead after before then if or and but so because
    which that it both just also only this such now would can could yes no you your opponent
    white black play plays played playing move moves reply was were is are be s a lets push avoids avoid
    mistake blunder inaccuracy better best good excellent great natural known fine position actively active
    carefully next time try rule engine recommends well done
""".split())


def _wording_problem(clause: str, local: list[Mention], deeds: list[tuple[int, int]], generic: bool,
                     facts: Facts | None = None) -> str | None:
    spans = list(deeds)
    for mention in local:
        number = NUMBER_BEFORE.search(clause[:mention.start])
        if number and mention.placed:
            ply = (int(number[1]) - 1) * 2 + (number[2] == "…")
            if ply != mention.placed.ply:
                return "move"
        spans.append((number.start() if number else mention.start, mention.end))
        if mention.placed and chess.BB_SQUARES[mention.placed.move.to_square] & chess.BB_CENTER:
            centre = re.match(r"\s+(?:obsazuje střed|takes the centre)\b", clause[mention.end:], re.I)
            if centre:
                spans.append((mention.end, mention.end + centre.end()))
    # The target after a verified capture or attack was replayed by _deeds, including en passant.
    for _, end in deeds:
        square = re.match(r"\s+(?:na|on|at)\s+[a-h][1-8]\b", clause[end:], re.I)
        if square:
            spans.append((end, end + square.end()))
    spans.extend(m.span() for m in PIECE_AT.finditer(clause))
    rest = list(clause)
    for start, end in spans:
        rest[start:end] = " " * (end - start)
    words = "".join(rest)
    if facts is not None and facts.open:
        # Own words are allowed; a square or a number only when a verified claim or the question names it.
        for token in re.findall(r"(?<!\w)(?:[a-h][1-8]|\d+)(?!\w)", words):
            if token.lower() not in facts.named:
                return "number" if token.isdigit() else "wording"
        return "number" if re.search(r"[%‰]", words) else None
    if re.search(r"(?<!\w)[a-h][1-8]\b", words):
        return "wording"
    if any(ch.isnumeric() or ch in "%‰" for ch in words):
        return "number"
    if deeds:
        # A named actor ("your bishop attacks …") has already passed _own_piece.
        words = re.sub(rf"\b(?:{PIECE_WORDS})\b", "", words, flags=re.I)
    if generic and re.fullmatch(r"(?:pravidlo:\s*)?kryj figury[.!]?|watch the check[.!]?|pozor na šach[.!]?",
                                words.strip(), re.I):
        return None
    if not set(re.findall(r"\w+", words.lower())) <= LINKS:
        return "wording"
    return None


def _clause_problem(clause: str, offset: int, local: list[Mention], groups: list[list[Mention]],
                    mentions: list[Mention], seen: list[list[Placed]], facts: Facts,
                    pending: list[tuple[str, str]], generic: bool, state: dict) -> str | None:
    defended = _defended_ok(clause, state.get("target"))
    if defended is not None:
        return None if defended else "defence"
    if not _verdicts_ok(clause, groups, facts, seen):
        return "verdict"
    if not _causes_ok(clause, local, seen, facts, pending):
        return "cause"
    spans, code, target = _deeds(clause, groups, seen, facts)
    state["target"] = target
    if code:
        return code
    if not generic:
        general = not local and not THIS_POSITION.search(clause)
        for name, pattern in DETECTORS:
            if facts.open and (name in facts.free or (general and name in facts.general)
                               or (name in facts.denied and NEGATION.search(clause))
                               or (name == "material" and "material" in facts.denied and MATERIAL_LEVEL.search(clause)
                                   and not EVENT.search(clause))):
                continue
            for match in pattern.finditer(clause):
                if not _overlaps(match.span(), spans):
                    return name
    if not _pieces_ok(clause, offset, mentions, seen, facts) or not _taker_ok(clause, offset, mentions, seen, facts):
        return "piece_on"
    if not _mobility_ok(clause, offset, mentions, seen, facts, state):
        return "deed"
    return _wording_problem(clause, local, spans, generic, facts)


def _claims_ok(text: str, facts: Facts, history: list[list[Placed]], pending: list[tuple[str, str]],
               cuts: list[str], rejected: list[tuple[str, str]], generic: bool) -> str | None:
    """Check the claims clause by clause; an unverified clause and the rest of its sentence are cut off."""
    mentions = _mentions(text, facts)
    bounds, last = [], 0
    for brk in CLAUSE_BREAK.finditer(text):
        bounds.append((last, brk.start()))
        last = brk.end()
    bounds.append((last, len(text)))
    seen = list(history)
    state: dict = {}
    for i, (start, end) in enumerate(bounds):
        clause = text[start:end]
        local = [Mention(m.start - start, m.end - start, m.core, m.placed, m.compared)
                 for m in mentions if start <= m.start < end]
        groups = _groups(clause, local)
        code = _clause_problem(clause, start, local, groups, mentions, seen, facts, pending, generic, state)
        if code:
            rejected.append((text[start:].strip(), code))
            if i == 0:
                return None
            kept = text[:bounds[i - 1][1]].rstrip(" ,;:–—\u00a0")
            ending = text.rstrip()[-1:] if text.rstrip()[-1:] in (".", "!", "?", "…") else ""
            history[:] = seen
            cuts.append(text[bounds[i][0]:])
            return kept + ("" if kept.endswith((".", "!", "?", "…")) else ending)
        seen += [[m.placed for m in group if m.placed is not None] for group in groups
                 if any(m.placed is not None for m in group)]
    history[:] = seen
    return text


def _generic(text: str) -> bool:
    if CITED.search(text) or not GENERIC.match(text) or re.search(r"(?<!\w)[a-h][1-8](?!\w)", text):
        return False
    return not any(not names_square(text, m.start(), m.group(0)) for m in SAN_TOKEN.finditer(text))


QUANTITY = re.compile(r"[%‰]|(?<!\w)\d+\b(?![.…])")


def _sentence_ok(sentence: str, facts: Facts, lang: str, history: list[list[Placed]],
                 pending: list[tuple[str, str]], cuts: list[str], rejected: list[tuple[str, str]],
                 copied: frozenset[str], used: list[Claim]) -> str | None:
    if POISON in sentence:
        rejected.append((sentence, "unknown_claim"))
        return None
    # Words the model copied itself fit its own sentence; a [T#] is put in place as a whole clause only.
    for cited in CITED.finditer(sentence):
        if QUANTITY.search(used[ord(cited[0]) - SENTINEL].en):
            # A valid evaluation is still wrong if the model prefixes it with a different move.
            clause = sentence[:cited.start()].rsplit(";", 1)[-1] + sentence[cited.end():].split(";", 1)[0]
            if clause.strip(" \t\u00a0.!?"):
                rejected.append((sentence, "claim_inline"))
                return None
        if cited.group(0) in copied:
            continue
        if not (PLACE_BEFORE.search(sentence[:cited.start()]) and PLACE_AFTER.match(sentence[cited.end():])):
            rejected.append((sentence, "claim_inline"))
            return None
    runs: list[list[tuple[int, int, str, str]]] = []
    previous_end = None
    for match in SAN_TOKEN.finditer(sentence):
        token = match.group(0)
        core = _verified_core(token, facts)
        if core is None:
            if names_square(sentence, match.start(), token):
                previous_end = None
                continue
            rejected.append((sentence, "move"))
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
                rejected.append((sentence, "move"))
                return None
            replacements.append((start, end, in_language(printed, lang)))
            continue
        verified = facts.sequence([core for _s, _e, core, _c in run])
        if verified is None:
            rejected.append((sentence, "move"))
            return None
        for (start, end, _core, claimed), san in zip(run, verified):
            if claimed == "#" and not san.endswith("#"):
                rejected.append((sentence, "move"))
                return None
            replacements.append((start, end, in_language(san, lang)))
    out, last = [], 0
    for start, end, printed in replacements:
        out.append(sentence[last:start])
        out.append(printed)
        last = end
    out.append(sentence[last:])
    text = "".join(out)
    if re.search(r"[%‰]|\d[.,]\d", text):
        rejected.append((sentence, "number"))
        return None
    return _claims_ok(text, facts, history, pending, cuts, rejected, _generic(text))


def _verbatim(wording: str) -> re.Pattern:
    """A claim copied word for word, whatever the spacing, case or "…"/"..." of its move numbers."""
    parts = [re.escape(word).replace("…", r"(?:…|\.\.\.?)") for word in re.split(r"[\s\u00a0]+", wording) if word]
    return re.compile(r"(?<!\w)" + r"[\s\u00a0]*".join(parts) + r"(?!\w)", re.IGNORECASE)


def _cite(text: str, facts: Facts, lang: str) -> tuple[str, list[Claim], frozenset[str]]:
    """Cited claims (and claims copied word for word) become sentinels; an unknown citation becomes POISON."""
    used: list[Claim] = []
    copied: set[str] = set()

    def mark(claim: Claim, copy: bool = False) -> str:
        used.append(claim)
        char = chr(SENTINEL + len(used) - 1)
        if copy:
            copied.add(char)
        return char

    def cite(match: re.Match) -> str:
        out = []
        for key in re.split(r"\s*[,;]\s*", match.group(1)):
            claim = facts.lookup(key)
            out.append(POISON if claim is None else mark(claim))
        return "; ".join(out)

    text = CITE.sub(cite, text)
    for claim in sorted(facts.claims.values(), key=lambda c: -len(c.cs)):
        if QUANTITY.search(claim.en):
            continue  # Quantities require an actual citation, never a copied number.
        pattern = _verbatim(claim.en if lang == "en" else claim.cs)
        text = pattern.sub(lambda _m, c=claim: mark(c, copy=True), text)
    return RAW_CITE.sub(POISON, text), used, frozenset(copied)


def _render(text: str, used: list[Claim], lang: str) -> str:
    def words(match: re.Match) -> str:
        claim = used[ord(match.group(0)) - SENTINEL]
        wording = claim.en if lang == "en" else claim.cs
        at_start = not text[:match.start()].strip(" \u00a0\"„“'")
        return wording[:1].upper() + wording[1:] if at_start else wording
    return CITED.sub(words, text)


def _shown(text: str, used: list[Claim]) -> str:
    """A rejected fragment as the model wrote it: claims back as ``[T3]``."""
    text = CITED.sub(lambda m: f"[{used[ord(m.group(0)) - SENTINEL].id}]", text)
    return text.replace(POISON, "[?]")


# Claims that state a kind of fact is absent ("material is level", "no forced mate") do not let the text state one.
ABSENT = re.compile(r"materiál vyrovnaný|material is level|stejná|roughly equal|neukazují vynucený mat|show no forced"
                    r"|nedává šach|is not check|není v šachu|is not in check|není to mat|not mate|nemá žádnou"
                    r"|has no direct|napaden\w*, ale kryt\w*|attacked but defended", re.IGNORECASE)
DEFENDED_CLAIM = re.compile(r"napaden\w*, ale kryt\w*|attacked but defended", re.IGNORECASE)
# "tady", "v této pozici", "here": a sentence about the board, not a general definition.
THIS_POSITION = re.compile(r"\b(?:tady|zde|teď|tuhle|téhle|této|tomhle|tímhle|tímto|here|now|this position|this move)\b",
                           re.IGNORECASE)


def open_support(facts: Facts) -> None:
    """In open mode: the kinds of facts verified claims state, and the squares and numbers they or the question name.
    ``"*"`` in ``facts.allowed`` (a general question about a chess term) frees every kind in general sentences only
    (``facts.general``): "a fork attacks two pieces at once", not "here 8… d5 was a fork"."""
    free, named, denied, taken = set(), set(facts.allowed), set(), set()
    for claim in facts.claims.values():
        for text in (claim.cs, claim.en):
            named.update(t.lower() for t in re.findall(r"(?<!\w)(?:[a-h][1-8]|\d+)(?!\w)", text))
            for match in CAPTURE.finditer(text):
                taken.add(_piece_type(match.group("piece") or match.group("piece2")))
            for match in EVENT.finditer(text):
                taken.update(_piece_type(w) for w in re.findall(rf"\b(?:{PIECE_WORDS})(?!\w)", match.group(0), re.I))
            kinds = {name for name, pattern in DETECTORS if pattern.search(text)}
            if ABSENT.search(text):
                # "attacked but defended" still states a defence; it only denies a threat or a material change.
                if DEFENDED_CLAIM.search(text):
                    free.update(kinds & {"defence"})
                    kinds -= {"defence"}
                denied.update(kinds)
                continue
            free.update(kinds)
    general = {name for name, _pattern in DETECTORS} - free if "*" in facts.allowed else set()
    facts.free, facts.named, facts.denied = frozenset(free), frozenset(named), frozenset(denied)
    facts.taken, facts.general = frozenset(taken), frozenset(general)


# "Soupeř teď nemá přímou hrozbu", "the lines show no forced mate": the clause denies a kind of fact.
NEGATION = re.compile(r"\b(?:není|nejsou|nemá|nemáš|nehrozí|neukazuj\w*|nevede|nedává|nikdo|nic|žádn\w*|no|not|"
                      r"nothing|none|neither|isn[’']t|aren[’']t|doesn[’']t|don[’']t|without)\b", re.IGNORECASE)
# "Material is equal", "materiál je vyrovnaný": what a "material is level" claim states.
MATERIAL_LEVEL = re.compile(r"\b(?:equal|level|even|balanced|vyrovnan\w*|stejn\w*)\b", re.IGNORECASE)
# The standing of a side in words, with no move named: "Nikdo tu nestojí lépe", "you are slightly better".
STANDING_LEVEL = re.compile(r"\b(?:neither|nobody|no\s+one|nikdo|žádn\w+\s+(?:ze\s+)?stran\w*|ani\s+jedn\w+\s+stran\w*"
                            r"|(?:roughly\s+)?(?:equal|level)|vyrovnan\w*)\b", re.IGNORECASE)
STANDING_YOU = re.compile(r"\b(?:you(?:[’']re)?|stojíš|máš|jsi|tvoje\s+pozice|your\s+position)\b", re.IGNORECASE)
STANDING_THEM = re.compile(r"\b(?:opponent\w*|soupeř\w*|they|stojí\s+lépe\s+soupeř)\b", re.IGNORECASE)
COMPARE_UP = re.compile(r"\b(?:better|stronger|lépe|lepší|silnější)\b", re.IGNORECASE)
COMPARE_DOWN = re.compile(r"\b(?:worse|weaker|hůř|hůře|horší|slabší)\b", re.IGNORECASE)
UP_BANDS = {"won", "big", "better", "slight"}
DOWN_BANDS = {"lost", "worse", "slightly_worse"}


def _standing_ok(clause: str, facts: Facts) -> bool:
    """Open mode: a clause comparing the sides with no move named agrees with the engine's standing."""
    band = facts.standing
    if band is None or not (COMPARE_UP.search(clause) or COMPARE_DOWN.search(clause) or STANDING_LEVEL.search(clause)):
        return False
    if STANDING_LEVEL.search(clause):
        return band == "level"
    up = COMPARE_UP.search(clause) is not None
    if STANDING_THEM.search(clause):
        return band in (DOWN_BANDS if up else UP_BANDS)
    if STANDING_YOU.search(clause):
        return band in (UP_BANDS if up else DOWN_BANDS)
    return False


def check(text: str, facts: Facts, lang: str = "cs") -> Checked:
    paragraphs, dropped = [], 0
    citations: set[str] = set()
    history: list[list[Placed]] = []
    if facts.open:
        open_support(facts)
    if facts.topic is not None:
        board = chess.Board(facts.topic[0])
        move = chess.Move.from_uci(facts.topic[1])
        history.append([Placed(bare(to_czech(board.san(move))), (board.fullmove_number - 1) * 2
                               + (board.turn == chess.BLACK), board, move)])
    pending: list[tuple[str, str]] = []
    cuts: list[str] = []
    rejected: list[tuple[str, str]] = []
    text = MOVE_NUMBER.sub(lambda m: m.group(1) + "\u00a0", MARKDOWN.sub("", CITED.sub(POISON, text)))
    text = MOVE_NUMBER_TIGHT.sub(lambda m: m.group(1) + "\u00a0", text)
    text, used, copied = _cite(text, facts, lang)
    # "[T6] Lepší bylo…", "[T6] [T7]": a citation the model did not end with a full stop still ends its sentence.
    text = CITE_GAP.sub(lambda m: m.group(1) + ("" if m.group(1) in copied else ".") + m.group(2), text)

    # "…napadáš pěšce na d5 [T3].": a citation put after a sentence like a footnote is a sentence of its own.
    def footnote(m: re.Match) -> str:
        if m.group(2) in copied or PLACE_BEFORE.search(text[:m.start()]):
            return m.group(0)
        return "." + m.group(1) + m.group(2)
    text = FOOTNOTE.sub(footnote, text)

    # A footnote inside a sentence repeats what the sentence says, which is checked on its own: it is left out.
    def inner(m: re.Match) -> str:
        if m.group(2) in copied or PLACE_BEFORE.search(text[:m.start()]):
            return m.group(0)
        return ""
    text = MID_FOOTNOTE.sub(inner, text)
    for paragraph in PARAGRAPH.split(text.strip()):
        kept = []
        for sentence in SENTENCE_END.split(paragraph.strip()):
            sentence = sentence.strip()
            if not sentence:
                continue
            ok = _sentence_ok(sentence, facts, lang, history, pending, cuts, rejected, copied, used)
            if ok is None:
                dropped += 1
            else:
                # A model can echo the exact claim and cite it again. Never discard part of a sentence.
                single = CITED.fullmatch(ok.rstrip(".!?…"))
                if single and used[ord(single[0]) - SENTINEL].id in citations:
                    continue
                citations.update(used[ord(m[0]) - SENTINEL].id for m in CITED.finditer(ok))
                shown = _render(ok, used, lang)
                # "… [T3]" at the end of a text: the claim's sentence still ends with a full stop.
                kept.append(shown if SENTENCE_STOP.search(shown) else shown + ".")
        if kept:
            paragraphs.append(" ".join(kept))
    return Checked(C.points_once("\n\n".join(paragraphs)), dropped + len(cuts), list(dict.fromkeys(pending)),
                   [(_shown(fragment, used), code) for fragment, code in rejected], citations)
