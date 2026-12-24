"""On-click hints for exercises (own mistakes, puzzles): a nudge towards the idea, then the piece to look at.

Every hint is derived by code from the verified solution (the stored engine line of a drill, the puzzle's own
solution), so it can never point to a wrong idea. The first hint names only the idea, the second also the piece and
its square; the third step is the solution itself, which the exercise shows with its usual verdict.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis.motifs import VALUES, fork_targets, hanging, settled_change

LEVELS = 2
MATE_PLIES = 7
WIN_PLIES = 8

# Czech: "nad svou věží" (instrumental with the possessive), gender for the past tense, the opponent's piece in the
# accusative ("ohrozit soupeřovu dámu").
CS = {
    chess.PAWN: ("svým pěšcem", "m", "soupeřova pěšce"),
    chess.KNIGHT: ("svým jezdcem", "m", "soupeřova jezdce"),
    chess.BISHOP: ("svým střelcem", "m", "soupeřova střelce"),
    chess.ROOK: ("svou věží", "f", "soupeřovu věž"),
    chess.QUEEN: ("svou dámou", "f", "soupeřovu dámu"),
    chess.KING: ("svým králem", "m", "soupeřova krále"),
}
EN = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen",
      chess.KING: "king"}


@dataclass(frozen=True)
class Idea:
    """What the first move of the solution does, checked on the board."""
    motif: str
    piece: int
    square: int
    target: int | None = None
    check: bool = False
    castling: bool = False


def _mates_in_one(board: chess.Board) -> bool:
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def _mate_in_line(board: chess.Board, pv: list[chess.Move]) -> bool:
    """The line itself ends in mate by the side to move (replayed, never taken from an engine score)."""
    b = board.copy(stack=False)
    for move in pv[:MATE_PLIES]:
        if move not in b.legal_moves:
            return False
        b.push(move)
        if b.is_checkmate():
            return b.turn != board.turn
    return False


def _threatens_mate(board: chess.Board) -> bool:
    """The side not to move would mate in one if it were its turn."""
    if board.is_check():
        return False
    b = board.copy(stack=False)
    b.push(chess.Move.null())
    return not b.is_check() and _mates_in_one(b)


def _captured(board: chess.Board, move: chess.Move) -> int | None:
    if board.is_en_passant(move):
        return chess.PAWN
    return board.piece_type_at(move.to_square)


def _new_pin(board: chess.Board, after: chess.Board, to: int) -> int | None:
    """A piece of the opponent pinned to its king by the piece now on ``to``, which was not pinned before."""
    them = after.turn
    for square, piece in after.piece_map().items():
        if piece.color != them or piece.piece_type == chess.KING:
            continue
        if after.is_pinned(them, square) and not board.is_pinned(them, square) and to in after.pin(them, square):
            return piece.piece_type
    return None


def _actor(board: chess.Board, move: chess.Move) -> tuple[int, int, int]:
    """The piece that does the work, with its squares before and after: in castling the rook (the player still moves
    the king, see ``derive``)."""
    if board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        kingside = board.is_kingside_castling(move)
        return chess.ROOK, chess.square(7 if kingside else 0, rank), chess.square(5 if kingside else 3, rank)
    return board.piece_type_at(move.from_square), move.from_square, move.to_square


def _threatens(after: chess.Board, attacker: int, square: int) -> bool:
    """The piece on ``attacker`` could really take on ``square`` next: not if that would expose its own king."""
    color = after.color_at(attacker)
    if square not in after.attacks(attacker):
        return False
    return not after.is_pinned(color, attacker) or square in after.pin(color, attacker)


def derive(board: chess.Board, pv: list[str]) -> Idea:
    """The idea of the first move of ``pv`` (a legal, verified solution line from ``board``).

    Castling is worked out with the rook (it is the rook that may give check), but the hint points to the king on its
    starting square, because castling is a king move. Its hint follows the board right after it: mate, check, or
    otherwise the king's safety (never a check that only comes later in the line).
    """
    idea = _derive(board, pv)
    move = chess.Move.from_uci(pv[0])
    if not board.is_castling(move):
        return idea
    after = board.copy(stack=False)
    after.push(move)
    motif = "mate" if after.is_checkmate() else "check" if after.is_check() else "king_safety"
    return Idea(motif, chess.KING, move.from_square, None, after.is_check(), castling=True)


def _derive(board: chess.Board, pv: list[str]) -> Idea:
    line = [chess.Move.from_uci(u) for u in pv]
    move = line[0]
    if move not in board.legal_moves:
        raise ValueError(f"illegal solution move {move.uci()}")
    me = board.turn
    piece, origin, to = _actor(board, move)
    after = board.copy(stack=False)
    after.push(move)
    check = after.is_check()
    idea = lambda motif, target=None: Idea(motif, piece, origin, target, check)  # noqa: E731

    if after.is_checkmate():
        return idea("mate")
    if _mate_in_line(board, line):
        return idea("mate_attack")
    if move.promotion:
        return idea("promote")
    if _threatens_mate(board) and not _mates_in_one(after):
        return idea("defend_mate")
    gain = settled_change(board, pv, me)
    gain_later = max(gain, settled_change(board, pv, me, plies=WIN_PLIES))
    captured = _captured(board, move)
    if captured is not None and gain >= 2:
        return idea("win_piece", captured)
    # A pinned piece still gives check, but cannot take anything off the line of its pin.
    real = [sq for sq in fork_targets(after, to) if after.piece_type_at(sq) == chess.KING or _threatens(after, to, sq)]
    if len(real) >= 2:
        return idea("fork_check" if check else "fork")
    queens = after.pieces(chess.QUEEN, not me)
    if piece != chess.QUEEN and any(_threatens(after, to, sq) for sq in queens):
        return idea("attack_queen", chess.QUEEN)
    if move.from_square in hanging(board, me) and move.to_square not in hanging(after, me):
        return idea("save_piece")
    pinned = _new_pin(board, after, to)
    if pinned is not None:
        return idea("pin", pinned)
    if check and to not in after.checkers():
        return idea("discovered_check")
    if check:
        return idea("check_win" if gain_later >= 2 else "check")
    if gain_later >= 2:
        return idea("win_material")
    if captured is not None:
        return idea("capture", captured)
    attacked = _new_target(board, after, origin, to)
    if attacked is not None:
        return idea("attack_piece", attacked)
    if board.is_check():
        return idea("escape_check")
    return idea("quiet")


def _new_target(board: chess.Board, after: chess.Board, origin: int, to: int) -> int | None:
    """The most valuable enemy piece the moved piece newly attacks and that is loose or worth more than the mover."""
    them = after.turn
    before = board.attacks(origin)
    loose = set(hanging(after, them))
    best = None
    for square in after.attacks(to):
        piece = after.piece_at(square)
        if piece is None or piece.color != them or piece.piece_type in (chess.KING, chess.QUEEN) or square in before \
                or not _threatens(after, to, square):
            continue
        if square in loose and (best is None or VALUES[piece.piece_type] > VALUES[best]):
            best = piece.piece_type
    return best


# Level 1 (the idea only), Czech and English.
IDEA = {
    "mate": ("Soupeřův král je v pasti. Najdeš mat jedním tahem?",
             "The opponent's king is trapped. Can you find mate in one?"),
    "mate_attack": ("Soupeřův král je slabý. Hledej útok, který skončí matem.",
                    "The opponent's king is weak. Look for an attack that ends in mate."),
    "promote": ("Tvůj pěšec může dojít až na konec šachovnice. Dokážeš ho proměnit?",
                "Your pawn can reach the last rank. Can you promote it?"),
    "defend_mate": ("Pozor, soupeř hrozí matem. Jak se ubráníš?",
                    "Careful, your opponent threatens mate. How do you defend?"),
    "win_piece": ("Podívej se, co můžeš výhodně sebrat.",
                  "Look for something you can win by capturing."),
    "fork": ("Hledej tah, kterým napadneš dvě soupeřovy figury najednou.",
             "Look for a move that attacks two of your opponent's pieces at once."),
    "fork_check": ("Hledej šach, který zároveň napadne další soupeřovu figuru.",
                   "Look for a check that also attacks another of your opponent's pieces."),
    "attack_queen": ("Soupeřova dáma nestojí úplně bezpečně. Dokážeš ji napadnout?",
                     "The opponent's queen is not quite safe. Can you attack it?"),
    "save_piece": ("Pozor, jedna z tvých figur je v ohrožení.",
                   "Careful, one of your pieces is under attack."),
    "pin": ("Hledej vazbu na soupeřova krále.",
            "Look for a pin against the opponent's king."),
    "discovered_check": ("Hledej odtažný šach: uhni kamenem, který stojí v cestě tvé figuře.",
                         "Look for a discovered check: move the unit that blocks one of your pieces."),
    "check": ("Prohlédni si šachy, které můžeš dát.",
              "Look at the checks you can give."),
    "check_win": ("Hledej šach, po kterém něco získáš.",
                  "Look for a check that wins something."),
    "win_material": ("Je tu tah, po kterém získáš materiál. Hledej, co soupeř nestihne ubránit.",
                     "There is a move that wins material. Look for what your opponent cannot defend in time."),
    "capture": ("Zkus se podívat na braní.",
                "Have a look at the captures."),
    "attack_piece": ("Dokážeš napadnout některou soupeřovu figuru, která nestojí bezpečně?",
                     "Can you attack one of your opponent's pieces that isn't safe?"),
    "escape_check": ("Jsi v šachu. Jak se z něj dostaneš nejlépe?",
                     "You are in check. What is the best way out?"),
    "king_safety": ("Mysli na bezpečí svého krále.",
                    "Think about the safety of your king."),
    "quiet": ("Nespěchej s braním ani šachy. Hledej tah, který zlepší tvou pozici.",
              "No need to rush with captures or checks. Look for a move that improves your position."),
}


def _question(idea: Idea, lang: str) -> str:
    """Level 2: the question about the piece; ``{p}`` is the past-tense ending (dokázal/dokázala)."""
    if idea.castling:
        if idea.motif == "king_safety":
            return "kde by byl v bezpečí?" if lang != "en" else "where would it be safe?"
        if idea.motif == "mate":
            return "jak bys jeho tahem mohl dát mat věží?" if lang != "en" else \
                "how could moving it let your rook deliver mate?"
        return "jak bys jeho tahem mohl dát šach věží?" if lang != "en" else \
            "how could moving it let your rook give check?"
    target_cs = CS[idea.target][2] if idea.target else ""
    target_en = EN[idea.target] if idea.target else ""
    cs, en = {
        "mate": ("dokázal{p} by dát mat?", "could it deliver mate?"),
        "mate_attack": ("dokázal{p} by zahájit útok na krále?", "could it start the attack on the king?"),
        "promote": ("dokázal by dojít až na konec šachovnice?", "could it reach the last rank?"),
        "defend_mate": ("dokázal{p} by tu hrozbu zastavit?", "could it stop that threat?"),
        "win_piece": (f"mohl{{p}} by sebrat {target_cs}?", f"could it capture the opponent's {target_en}?"),
        "fork": ("dokázal{p} by napadnout dvě figury zároveň?", "could it attack two pieces at once?"),
        "fork_check": ("dokázal{p} by dát šach a zároveň napadnout další figuru?",
                       "could it give check and attack another piece at the same time?"),
        "attack_queen": ("dokázal{p} by ohrozit soupeřovu dámu?", "could it attack the opponent's queen?"),
        "save_piece": ("je tam v bezpečí?", "is it safe there?"),
        "pin": (f"dokázal{{p}} by svázat {target_cs}?", f"could it pin the opponent's {target_en}?"),
        "check": ("dokázal{p} by dát šach?", "could it give check?"),
        "check_win": ("dokázal{p} by dát šach, po kterém něco získáš?", "could it give a check that wins something?"),
        "discovered_check": ("co kdyby uhnul{p} z cesty?", "what if it moved out of the way?"),
        "win_material": ("jak by ti mohl{p} pomoct něco získat?", "how could it help you win material?"),
        "capture": ("co by mohl{p} sebrat?", "what could it capture?"),
        "attack_piece": (f"dokázal{{p}} by napadnout {target_cs}?", f"could it attack the opponent's {target_en}?"),
        "escape_check": ("dokázal{p} by ten šach zastavit?", "could it stop the check?"),
        "quiet": ("kam by se mohl{p} postavit lépe?", "where could it stand better?"),
    }[idea.motif]
    if idea.motif == "escape_check" and idea.piece == chess.KING:
        cs, en = "kam by mohl uhnout?", "where could it step?"
    if idea.motif == "quiet" and idea.piece == chess.PAWN:
        cs, en = "co by se stalo, kdyby postoupil?", "what if it advanced?"
    if lang == "en":
        return en
    return cs.replace("{p}", "a" if CS[idea.piece][1] == "f" else "")


def text(idea: Idea, level: int, lang: str = "cs") -> str:
    en = lang == "en"
    if level <= 1:
        return IDEA[idea.motif][1 if en else 0]
    square = chess.square_name(idea.square)
    if en:
        out = f"Think about your {EN[idea.piece]} on {square} – {_question(idea, lang)}"
        if idea.motif == "mate_attack" and idea.check:
            out += " Start with a check."
        return out
    out = f"Zamysli se nad {CS[idea.piece][0]} na {square} – {_question(idea, lang)}"
    if idea.motif == "mate_attack" and idea.check:
        out += " Začni šachem."
    return out


def hint(board: chess.Board, pv: list[str], level: int, lang: str = "cs") -> dict:
    """The hint of ``level`` (1 or 2) for the position; the second one also marks the piece on the board."""
    level = max(1, min(LEVELS, level))
    idea = derive(board, pv)
    return {"level": level, "of": LEVELS, "motif": idea.motif, "text": text(idea, level, lang),
            "square": chess.square_name(idea.square) if level >= 2 else None}
