"""Czech (K, D, V, S, J) and English (K, Q, R, B, N) algebraic notation and recognising moves typed in free text."""

from __future__ import annotations

import re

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
# Words after which a bare square names a square ("na f7", "pole e4", "on f7", "the e4 square"), not a pawn move.
SQUARE_CONTEXT = re.compile(
    r"(?:\bpol(?:e|i|em|í|ích)|\bna|\bz|\bze|\bdo|\bpřes|\bproti|\bk|\bke|\bu|\bkolem|\bmezi|\bdiagonál\w*|\břad\w*|\bsloupc\w*"
    r"|\bsquares?|\bon|\bat|\bto|\bfrom|\bvia|\bonto|\binto|\btowards?|\bagainst|\baround|\bbetween|\bnear|\bthe"
    r"|\bdiagonals?|\branks?|\bfiles?)\s*$",
    re.IGNORECASE)
# A Czech piece letter starting a move ("Jf3", "Sxc4+") or naming a promotion piece ("e8=D").
CZECH_PIECE = re.compile(r"(?<![\w-])([DVSJ])(?=[a-h]?[1-8]?x?[a-h][1-8])")
CZECH_PROMOTION = re.compile(r"(?<=[a-h][18])=([DVSJ])")


def names_square(text: str, start: int, token: str) -> bool:
    """A bare square right after a square word is a square, never a move suggestion."""
    return SQUARE.fullmatch(token) is not None and SQUARE_CONTEXT.search(text[:start]) is not None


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
