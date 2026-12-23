"""Czech (K, D, V, S, J) and English (K, Q, R, B, N) algebraic notation and recognising moves typed in free text."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

EN_TO_CZ = {"K": "K", "Q": "D", "R": "V", "B": "S", "N": "J"}
CZ_TO_EN = {v: k for k, v in EN_TO_CZ.items()}
FIGURINE_TO_EN = {"♔": "K", "♕": "Q", "♖": "R", "♗": "B", "♘": "N", "♚": "K", "♛": "Q", "♜": "R", "♝": "B", "♞": "N"}

# A move token in Czech or English SAN (or with figurines), or castling. Longest alternatives first.
SAN_TOKEN = re.compile(
    r"(?<![\w-])(?:"
    r"[0O]-[0O](?:-[0O])?[+#]?"
    r"|[KDVSJQRBN♔♕♖♗♘♚♛♜♝♞]?[a-h]?[1-8]?x?[a-h][1-8](?:=?[DVSJQRBN])?[+#]?"
    r")(?![\w])"
)
UCI_TOKEN = re.compile(r"(?<![\w-])[a-h][1-8][a-h][1-8][qrbn]?(?![\w])")
SQUARE = re.compile(r"[a-h][1-8]")
# Words after which a bare square names a square ("na f7", "pole e4", "on f7", "the e4 square", "pěšec d4",
# "napadá f7"), not a pawn move.
SQUARE_CONTEXT = re.compile(
    r"(?:\bpol(?:e|i|em|í|ích)|\bna|\bz|\bze|\bdo|\bpřes|\bproti|\bk|\bke|\bu|\bkolem|\bmezi|\bdiagonál\w*|\břad\w*|\bsloupc\w*"
    r"|\bsquares?|\bon|\bat|\bto|\bfrom|\bvia|\bonto|\binto|\btowards?|\bagainst|\baround|\bbetween|\bnear|\bthe"
    r"|\bdiagonals?|\branks?|\bfiles?|\bpěš\w*|\bjezd\w*|\bstřel\w*|\bvěž\w*|\bdám(?:a|u|y|ou|ě)|\bkrál\w*|\bfigur\w*"
    r"|\bnapad(?:á|ám|áš|ne|neš)|\bkontroluj\w*|\bpokrýv\w*|\bhlíd(?:á|áš)|\bcontrols?|\bcovers?|\battacks?|\beyes"
    r"|\battacking|\bcontrolling|\bcovering|\beyeing|\btargets?|\btargeting|\bhits?|\bhitting)\s*$",
    re.IGNORECASE)
# "f7, g7" / "f7 a g7": a square listed after a named square is a square too.
SQUARE_LIST = re.compile(r"([a-h][1-8])(?:\s*,\s*|\s+(?:a|i|and|or|nebo)\s+)$", re.IGNORECASE)
# "the d4-pawn", "the d4 square": a square joined to a piece word, or followed by a square word.
SQUARE_BEFORE = re.compile(r"[-\s](?:pawns?|pieces?|knights?|bishops?|rooks?|queens?|kings?)\b|-(?:pěšc\w*|pěšec)\b"
                           r"|\s+(?:squares?|pole|poli|(?:un)?defended|attacked|(?:ne)?kryt\w*|napaden\w*)\b", re.IGNORECASE)
MOVE_NUMBER_END = re.compile(r"(?<!\w)\d{1,3}(?:\.|…|\.\.\.)\s*$")
# A Czech piece letter starting a move ("Jf3", "Sxc4+") or naming a promotion piece ("e8=D").
CZECH_PIECE = re.compile(r"(?<![\w-])([DVSJ])(?=[a-h]?[1-8]?x?[a-h][1-8])")
CZECH_PROMOTION = re.compile(r"(?<=[a-h][18])=([DVSJ])")


def names_square(text: str, start: int, token: str) -> bool:
    """A bare square right after a square word (or listed after such a square) is a square, never a move; right
    after a move number ("10… f6 defended …") it is always the move."""
    if SQUARE.fullmatch(token) is None:
        return False
    if MOVE_NUMBER_END.search(text[:start]):
        return False
    if SQUARE_CONTEXT.search(text[:start]) is not None or SQUARE_BEFORE.match(text, start + len(token)):
        return True
    listed = SQUARE_LIST.search(text[:start])
    return listed is not None and names_square(text, listed.start(1), listed.group(1))


def to_czech(san: str) -> str:
    """English SAN from python-chess → Czech SAN (``Nf3`` → ``Jf3``, ``e8=Q`` → ``e8=D``)."""
    if san.startswith("O-O"):
        return san
    out = EN_TO_CZ.get(san[0], san[0]) + san[1:] if san[0] in EN_TO_CZ else san
    if "=" in out:
        head, _, tail = out.partition("=")
        out = head + "=" + EN_TO_CZ.get(tail[0], tail[0]) + tail[1:]
    return out


def english_text(text: str) -> str:
    """Czech SAN inside a text written in English notation (``12. Jf3 Sc5`` → ``12. Nf3 Bc5``)."""
    text = CZECH_PIECE.sub(lambda m: CZ_TO_EN[m.group(1)], text)
    return CZECH_PROMOTION.sub(lambda m: "=" + CZ_TO_EN[m.group(1)], text)


def in_language(san_cz: str, lang: str) -> str:
    """A verified Czech SAN written in the notation of ``lang``."""
    return english_text(san_cz) if lang == "en" else san_cz


def to_english(token: str, czech_first: bool = True) -> str:
    """Normalise a typed token to English SAN for python-chess."""
    token = token.replace("0", "O") if token.startswith("0-0") else token
    if token and token[0] in FIGURINE_TO_EN:
        token = FIGURINE_TO_EN[token[0]] + token[1:]
    if czech_first and token and token[0] in CZ_TO_EN:
        token = CZ_TO_EN[token[0]] + token[1:]
    if "=" in token:
        head, _, tail = token.partition("=")
        token = head + "=" + CZ_TO_EN.get(tail[0], tail[0]) + tail[1:]
    elif len(token) >= 3 and token[-1] in "DVSJ" and token[-2] in "18":
        token = token[:-1] + "=" + CZ_TO_EN[token[-1]]
    return token


def bare(san: str) -> str:
    return san.rstrip("+#!?")


def parse_token(board: chess.Board, token: str) -> chess.Move | None:
    """Interpret one typed token as a legal move; Czech letters win over English (``S`` is střelec)."""
    for candidate in dict.fromkeys([to_english(token, True), to_english(token, False)]):
        try:
            return board.parse_san(candidate)
        except ValueError:
            continue
    if UCI_TOKEN.fullmatch(token):
        move = chess.Move.from_uci(token)
        if move in board.legal_moves:
            return move
    return None


def playable(board: chess.Board, token: str) -> bool | None:
    """Whether a typed move can be played here; None when the token does not read as a move at all."""
    result = None
    for candidate in dict.fromkeys([to_english(token, True), to_english(token, False)]):
        try:
            board.parse_san(candidate)
            return True
        except chess.AmbiguousMoveError:
            return True
        except chess.IllegalMoveError:
            result = False
        except ValueError:
            continue
    if UCI_TOKEN.fullmatch(token):
        return chess.Move.from_uci(token) in board.legal_moves
    return result


def located_tokens(text: str) -> list[tuple[int, str]]:
    """Move-like tokens with their offsets, in order of appearance (SAN, figurine SAN, castling or UCI)."""
    found: list[tuple[int, str]] = [(m.start(), m.group(0)) for m in SAN_TOKEN.finditer(text)]
    found += [(m.start(), m.group(0)) for m in UCI_TOKEN.finditer(text)]
    seen: set[int] = set()
    out = []
    for start, token in sorted(found):
        if start in seen:
            continue
        seen.add(start)
        out.append((start, token))
    return out


def tokens(text: str) -> list[str]:
    return [token for _start, token in located_tokens(text)]


def find_move(board: chess.Board, text: str) -> tuple[chess.Move | None, str | None]:
    """The first token in ``text`` that is a legal move here, else the first move-like token (illegal).

    Squares named as squares ("Co hrozí na f7?") are not moves and are skipped.
    """
    first = None
    for start, token in located_tokens(text):
        if names_square(text, start, token):
            continue
        move = parse_token(board, token)
        if move is not None:
            return move, token
        first = first or token
    return None, first


# "3.d5" is White's move 3, "2…e6", "2...e6" and "2..e6" Black's move 2; "po e6" / "after 2...e6" comes first.
NUMBER_HINT = re.compile(r"(\d{1,3})\s*(\.\.\.|…|\.\.|\.)\s*$")
AFTER_HINT = re.compile(r"(?:\bpo|\bafter|\bfollowing)\s+(?:(?:tahu|move)\s+)?(?:\d{1,3}\s*(?:\.\.\.|…|\.\.|\.)\s*)?$",
                        re.IGNORECASE)
SIDE_HINT = re.compile(r"\b(?P<w>bíl\w*|white|čern\w*|black)\b(?:\s+[\w’']+){0,2}\s*$", re.IGNORECASE)
# "místo 10… f6", "namísto tahu f6", "instead of 10...f6", "rather than playing f6": the move the question replaces,
# never the move it asks about.
INSTEAD_BEFORE = re.compile(
    r"(?:\b(?:na)?místo|\binstead\s+of|\brather\s+than)(?:\s+(?:tahu|tah|svého|mého|svůj|můj|svým|mým|playing|the|my"
    r"|move))*\s*(?:\d{1,3}\s*(?:\.\.\.|…|\.\.|\.)\s*)?$", re.IGNORECASE)
# "místo právě zahrané rošády", "místo mého posledního tahu", "instead of my last move", "instead of castling".
INSTEAD_LAST = re.compile(
    r"\b(?:na)?místo\s+(?:(?:právě|teď|posledního|předchozího|zahraného|zahrané|mého|svého|mé|své|tohoto|této|toho|"
    r"té)\s+){0,3}(?P<cs>rošády)\b"
    r"|\b(?:na)?místo\s+(?:(?:právě|teď|posledního|předchozího|zahraného|mého|svého|tohoto|toho)\s+){1,3}(?P<cs2>tahu)\b"
    r"|\binstead\s+of\s+(?:(?:my|the|that|this|last|previous|just|played)\s+){1,3}(?P<en2>move)\b"
    r"|\binstead\s+of\s+(?:(?:my|the|that)\s+)?(?P<en>castling)\b", re.IGNORECASE)
# "Mohl jsem…", "Měl jsem…", "Co kdybych…", "Could I have…", "If I had…": the player's own previous move.
PAST_MINE = re.compile(
    r"\b(?:ne)?(?:mohl|měl)a?\s+jsem\b|\bkdybych\b|\bproč\s+jsem\b|\b(?:could|should)\s+I\s+have\b"
    r"|\bif\s+I\s+had\b|\bif\s+I[’']d\b|\bI\s+(?:could|should)\s+have\b|\bwhy\s+didn[’']?t\s+I\b", re.IGNORECASE)
PIECE_TYPE = (("pawn", chess.PAWN), ("pěš", chess.PAWN), ("knight", chess.KNIGHT), ("jezd", chess.KNIGHT),
              ("bishop", chess.BISHOP), ("střel", chess.BISHOP), ("rook", chess.ROOK), ("věž", chess.ROOK),
              ("queen", chess.QUEEN), ("dám", chess.QUEEN), ("king", chess.KING), ("král", chess.KING))
TOPICS = {
    "capture": r"takes?|taking|took|captures?|captured|recaptur\w*|(?:se)?ber\w*|(?:se)?vezm\w*|vzít|brát|vzal\w*|braní",
    "attack": r"attack\w*|hits?|controls?|targets?|napad\w*|(?:za)?útoč\w*|kontroluj\w*|ohrož\w*",
    "check": r"check|checks|checking|šach|šachu|šachem|šachuj\w*",
    "mate": r"checkmate|mate|mat(?:u|em)?",
    "material": (r"materiál\w*|material|(?:win\w*|gain\w*|lose|up|down|ahead|získ\w*|ztrat\w*|vyhr\w*)"
                 r"\s+(?:\w+\s+){0,2}(?:pawn|piece|rook|bishop|knight|queen|pěš\w*|figur\w*|věž\w*|střel\w*|"
                 r"jezd\w*|dám\w*)|navíc|pawn up|pawn down|overall|celkově"),
    "play": r"(?:can|could|may|můž\w*|lze|jde)\b[^?;]{0,54}\b(?:play|hrát|zahrát|táhnout)|legal|legální",
    "forced": (r"must|have to|forced|only (?:legal |possible |good )?move|musí\w*|vynucen\w*|"
               r"jedin\w* (?:možný |legální |dobrý )?tah"),
    "only_good": r"only good move|jedin\w* dobr\w* tah",
    "why": r"why|proč|důvod\w*|reason|what does that achieve",
    "best": r"best move|nejlepší tah|what (?:should|would|can) (?:I|you) play|co (?:mám |měl bych |můžu )?(?:hrát|zahrát)",
    "defence": r"(?:un)?defend\w*|protect\w*|(?:ne)?kryt\w*|kryj\w*",
    # "Does 2...Nc6 prevent 3.d5?" / "Zabrání 2...Jc6 tahu 3.d5?": whether the second move is still legal.
    "prevent": (r"prevent\w*|stop\w*|avoid\w*|zabrán\w*|zabránit|zastav\w*|nepust\w*|zamez\w*|"
                r"předejd\w*|předejít"),
    "allow": r"allow\w*|permit\w*|dovol\w*|umožn\w*|pust[íi]\w*|stihn\w*",
}
TOPIC_PATTERNS = {kind: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for kind, words in TOPICS.items()}
MY_MOVE = re.compile(r"\b(?:my (?:last )?move|did I|do I|svým tahem|můj (?:poslední )?tah|mým tahem|"
                     r"dávám|napadám|beru|zahrál jsem)\b", re.IGNORECASE)
OPEN_QUESTION = re.compile(r"\b(?:what|which|who|why|how|where|co|kter\w*|jak\w*|proč|kdo|kde|čím|"
                           r"not|isn't|doesn't|není|nedáv\w*|neber\w*|nemůž\w*)\b", re.I)


def _pieces(text: str) -> tuple[chess.PieceType, ...]:
    return tuple(kind for word in re.findall(r"\w+", text.lower()) for prefix, kind in PIECE_TYPE
                 if word.startswith(prefix) and not word.startswith(("dámsk", "královsk")) and word != "dám")


def _question_square(text: str, start: int, token: str) -> bool:
    # "Can the king take g7?" names a target, not a pawn move. Keep the prose validator separate.
    return names_square(text, start, token) or bool(SQUARE.fullmatch(token) and re.search(
        r"\b(?:takes?|captures?|brát|vzít|bere|vezme)\s+$", text[:start], re.I))


@dataclass(frozen=True)
class Subject:
    """One part of a question. A following part without a move refers to the same move, not the engine reply."""

    topics: frozenset[str]
    squares: tuple[chess.Square, ...]
    pieces: tuple[chess.PieceType, ...]
    mine: bool
    token: str | None
    side: chess.Color | None
    number: int | None
    attacker: bool
    polar: bool
    capturer: chess.PieceType | None
    capture_side: chess.Color | None
    victim: chess.PieceType | None
    # The second move of the part ("3.d5" in "Does 2...Nc6 prevent 3.d5?"), with its side and number hints.
    follow: str | None = None
    follow_side: chess.Color | None = None
    follow_number: int | None = None


def _subject(text: str) -> Subject:
    topics = {kind for kind, pattern in TOPIC_PATTERNS.items() if pattern.search(text)}
    if topics.intersection({"best", "forced"}):
        topics.discard("play")
    if "mate" in topics and re.search(r"\b(?:forc\w*|vynuc\w*|vede|hroz\w*|threat\w*)\b", text, re.I):
        topics.remove("mate")
        topics.discard("forced")
        topics.add("forced_mate")
    squares, tokens = [], []
    for start, token in located_tokens(text):
        if _question_square(text, start, token):
            squares.append(chess.parse_square(token))
        elif not _replaced(text, start):
            tokens.append((start, token))
    if not topics and tokens and re.search(r"\b(?:can|could|may|můž\w*|lze|jde)\b", text[:tokens[-1][0]], re.I):
        if not text[tokens[-1][0] + len(tokens[-1][1]):].strip():
            topics.add("play")
    pieces = _pieces(text)
    # In “is the knight protected by my queen, or can the king take it?” only the king is the actor.
    clause = re.split(r"\b(?:or|nebo)\b", text, flags=re.I)[-1]
    polar = not OPEN_QUESTION.search(re.split(r"\s+(?:and|a)\s+", clause, flags=re.I)[0])
    if len(topics.intersection({"check", "mate", "capture", "play", "forced"})) > 1:
        polar = False
    capturer = capture_side = victim = None
    if capture := TOPIC_PATTERNS["capture"].search(clause):
        head = re.split(r"[,;]|\b(?:can|could|may|můž\w*)\b", clause[:capture.start()], flags=re.I)[-1]
        actor, target = _pieces(head), _pieces(clause[capture.end():])
        capturer = actor[-1] if actor else None
        victim = target[0] if target else None
        if side_word := re.search(r"\b(white|black|čern\w*|bíl\w*)\b", head, re.I):
            capture_side = side_word[1].lower().startswith(("white", "bíl"))
    elif re.search(r"\b(?:or|nebo)\b", text, re.I):
        polar = False
    side, number = _hints(text, tokens[0][0])[:2] if tokens else (None, None)
    follow_side, follow_number = _hints(text, tokens[1][0])[:2] if len(tokens) > 1 else (None, None)
    attacker = bool(re.search(r"\b(?:what does|what (?:is|can) my|which squares|co (?:můj|moje|napadá)|"
                              r"která pole|jaká pole)\b", text, re.I))
    return Subject(frozenset(topics), tuple(squares), pieces, bool(MY_MOVE.search(text)),
                   tokens[0][1] if tokens else None, side, number, attacker, polar, capturer, capture_side, victim,
                   tokens[1][1] if len(tokens) > 1 else None, follow_side, follow_number)


@dataclass
class Question:
    """What a question asks about: moves played first ("after 2...e6"), then the move asked about."""

    prefix: list[chess.Move] = field(default_factory=list)
    asked: chess.Move | None = None
    token: str | None = None
    # "illegal": the move cannot be played there; "wrong_side": it is the other side's move; "wrong_number": the
    # move number names another moment of the game.
    problem: str | None = None
    side: chess.Color | None = None
    number: int | None = None
    subjects: list[Subject] = field(default_factory=list)
    # The move the question replaces ("místo 10… f6"): its token, "castle" or "last" ("místo právě zahraného tahu").
    instead: str | None = None

    @property
    def label(self) -> str:
        """The move as the question wrote it: "3. d5", "7… e6" or just "d5"."""
        if self.number is None:
            return self.token or ""
        return f"{self.number}{'.' if self.side == chess.WHITE else '…'} {self.token}"


def _hints(text: str, start: int) -> tuple[chess.Color | None, int | None, bool]:
    head = text[:start]
    number = NUMBER_HINT.search(head)
    side = None
    if number:
        side = chess.WHITE if number.group(2) == "." else chess.BLACK
    else:
        word = SIDE_HINT.search(head)
        if word:
            side = chess.WHITE if word.group("w").lower().startswith(("bíl", "white")) else chess.BLACK
    return side, int(number.group(1)) if number else None, AFTER_HINT.search(head) is not None


def parse_question(board: chess.Board, text: str) -> Question:
    """The moves a question names, with move numbers and sides read from the text: "Can White play 3.d5 after
    2...e6?" plays 2… e6 first and asks about 3. d5; a move of the side not on move is not taken for the other
    side's move with the same letters."""
    parsed = _parse_moves(board, text)
    parsed.subjects = [_subject(part) for part in text.split("?") if part.strip()]
    replaced = [token for start, token in located_tokens(text)
                if not _question_square(text, start, token) and _replaced(text, start)]
    if replaced:
        parsed.instead = replaced[0]
    elif last := INSTEAD_LAST.search(text):
        parsed.instead = "castle" if (last.group("cs") or last.group("en")) else "last"
    return parsed


def _replaced(text: str, start: int) -> bool:
    return INSTEAD_BEFORE.search(text[:start]) is not None


def _parse_moves(board: chess.Board, text: str) -> Question:
    found = []
    previous_end = None
    for start, token in located_tokens(text):
        if _question_square(text, start, token) or _replaced(text, start):
            continue
        side, number, after = _hints(text, start)
        # "po 9...d5 10.Df3 tahem dxc4": the contiguous sequence belongs to "po".
        if previous_end is not None and found[-1][3] and re.fullmatch(
                r"\s+(?:\d{1,3}\s*(?:\.{1,3}|…)\s*)?", text[previous_end:start]):
            after = True
        found.append((token, side, number, after))
        previous_end = start + len(token)
    b = board.copy(stack=False)
    prefix: list[chess.Move] = []

    def ply(f) -> int | None:
        return f[2] * 2 + (f[1] == chess.BLACK) if f[2] is not None else None

    # "Is 2...Nc6 mate? After 3.d5, must my knight go back?": a numbered move after the move asked about is a
    # follow-up question, not a move played before it.
    asked_first = next((f for f in found if not f[3]), None)
    limit = ply(asked_first) if asked_first is not None else None
    anchored = [f for f in found if f[3] and (limit is None or ply(f) is None or ply(f) < limit)]
    anchored.sort(key=lambda f: ply(f) or 0)
    for token, side, number, _after in anchored:
        problem = mismatch(b, side, number)
        move = parse_token(b, token) if problem is None else None
        if move is None:
            return Question(prefix, None, token, problem or "illegal", side, number)
        prefix.append(move)
        b.push(move)
    first: Question | None = None
    for token, side, number, after in found:
        if after:
            continue
        problem = mismatch(b, side, number)
        move = parse_token(b, token) if problem is None else None
        if move is not None:
            return Question(prefix, move, token, None, side, number)
        first = first or Question(prefix, None, token, problem or "illegal", side, number)
    return first or Question(prefix)


def mismatch(board: chess.Board, side: chess.Color | None, number: int | None) -> str | None:
    if side is not None and side != board.turn:
        return "wrong_side"
    if number is not None and number != board.fullmove_number:
        return "wrong_number"
    return None


def follow_up(board: chess.Board, part: Subject) -> chess.Move | None:
    if part.token and mismatch(board, part.side, part.number) is None:
        return parse_token(board, part.token)
    return None


def czech_line(board: chess.Board, ucis: list[str]) -> list[str]:
    b = board.copy(stack=False)
    out = []
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        out.append(to_czech(b.san(move)))
        b.push(move)
    return out


def move_label(ply_index: int, san_cz: str) -> str:
    """``12. Jf3`` for White, ``12… Jf6`` for Black; ply_index counts from 0 at a standard start."""
    number = ply_index // 2 + 1
    return f"{number}. {san_cz}" if ply_index % 2 == 0 else f"{number}… {san_cz}"
