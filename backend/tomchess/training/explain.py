"""Why the best move works and what goes wrong with the others (VYU-8), from one start position.

The module compares the best move with the player's try and the move from the game (the position of the day uses a
tempting human move instead). Every compared line is cut by its teaching value ("teaching line"): it ends once its
point is shown, never inside an exchange, on a check or right before the reply that matters, and not before the
material has reached the value the known line settles on. A stored engine line that ends too early is extended by
Stockfish in the same branch, bounded by depth, time and rounds.

The text is built by code from facts checked on the board, in Czech and English. The language model may only
rephrase it (see ``polish``); whatever it cannot ground falls back to the deterministic text.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

import chess

from ..analysis import insight
from ..analysis.classify import BAD, INACCURACY, ep, mate_for, variant, verdict
from ..analysis.motifs import VALUES, balance
from ..coach import claims, formulate, positional
from ..coach.asking import winning_capture
from . import hints

log = logging.getLogger(__name__)

VERSION = 8
MAX_PLIES = 16
MIN_PLIES = 2
QUIET_PLIES = 4
SHOW_PLIES = 8
SHOW_MAX = 10
STABLE_PLIES = 4
EXTEND_ROUNDS = 2
EXTEND_DEPTH = 14
EXTEND_STEP_S = 0.6
EXTEND_BUDGET_S = 1.5
TOTAL_BUDGET_S = 3.5
# A line that ends down material is extended when the engine rates it at least this much better than its material.
MISLEADS_CP = 100
LOCK_GRACE_S = 1.0
CLOSE_EP = 0.03
POLISH_TIMEOUT_S = 10.0
ROLES = ("best", "attempt", "played", "tempting")

INSTR = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
         chess.QUEEN: "dámou", chess.KING: "králem"}
NAMES_EN = hints.EN
# Accusative of the piece a pawn promotes to ("mění se v dámu").
PROMO_CS = {chess.QUEEN: "dámu", chess.ROOK: "věž", chess.BISHOP: "střelce", chess.KNIGHT: "jezdce"}
CLS_CS = {"best": "nejlepší tah", "excellent": "výborný tah", "good": "dobrý tah", "inaccuracy": "nepřesnost",
          "mistake": "chybu", "blunder": "hrubou chybu", "miss": "promarněnou šanci"}
CLS_EN = {"best": "the best move", "excellent": "an excellent move", "good": "a good move",
          "inaccuracy": "an inaccuracy", "mistake": "a mistake", "blunder": "a blunder", "miss": "a missed chance"}
ORDINALS_EN = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth"}
# Instrumental of Czech ordinals ("svým třetím tahem").
ORDINALS_CS = {2: "druhým", 3: "třetím", 4: "čtvrtým", 5: "pátým", 6: "šestým", 7: "sedmým", 8: "osmým"}


# ---------------------------------------------------------------------------------------------- teaching line

@dataclass
class TeachLine:
    """A branch from the start position; ``n`` plies of ``full`` are shown.

    ``curve`` is the material balance of the side to move at the start (in pawn units) after every ply of ``full``,
    ``curve[0]`` being the start. ``reason`` says why the line ends where it does: ``settled`` (its point is shown
    and the position is quiet), ``mate``, ``open`` (the known line never settles: shown to a quiet ply of a
    readable length, described by the engine's evaluation) or ``end``/``limit`` (not even a quiet ply to stop at).
    """
    full: list[str]
    full_san: list[str]
    curve: list[int]
    n: int
    reason: str
    extended: int = 0

    @property
    def moves(self) -> list[str]:
        return self.full[:self.n]

    @property
    def san(self) -> list[str]:
        return self.full_san[:self.n]

    @property
    def settled(self) -> bool:
        return self.reason in ("settled", "mate")

    @property
    def start(self) -> int:
        return self.curve[0]

    @property
    def end(self) -> int:
        return self.curve[self.n]

    @property
    def low(self) -> int:
        return min(self.curve[:self.n + 1])

    @property
    def high(self) -> int:
        return max(self.curve[:self.n + 1])

    def as_dict(self) -> dict:
        return {"moves": self.moves, "san": self.san, "plies": self.n, "known": len(self.full), "reason": self.reason,
                "settled": self.settled, "extended": self.extended, "curve": self.curve[:self.n + 1]}


def _legal(board: chess.Board, pv: list[str], limit: int) -> tuple[list[str], list[str]]:
    """The legal prefix of ``pv`` (at most ``limit`` plies, ending at a finished game) with its SAN."""
    b = board.copy(stack=False)
    moves, sans = [], []
    for uci in pv[:max(0, limit)]:
        try:
            move = chess.Move.from_uci(uci)
        except (TypeError, ValueError):
            break
        if move not in b.legal_moves:
            break
        sans.append(b.san(move))
        b.push(move)
        moves.append(move.uci())
        if b.is_game_over():
            break
    return moves, sans


def _settled(b: chess.Board, last: chess.Move, capture: bool, nxt: chess.Move | None, threats: bool = True) -> bool:
    """The position after ``last`` is quiet: no check to answer, no exchange running, no winning capture for the
    side to move and (with ``threats``) no threat of one by the side that just moved."""
    if b.is_game_over():
        return True
    if b.is_check() or winning_capture(b) is not None:
        return False
    if capture:
        square = last.to_square
        if nxt is not None and b.is_capture(nxt) and nxt.to_square == square:
            return False
        for reply in b.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
            actor = b.piece_type_at(reply.from_square)
            if VALUES[b.piece_type_at(square)] >= VALUES[actor] or not b.is_attacked_by(not b.turn, square):
                return False
    if not threats:
        return True
    threat = b.copy(stack=False)
    threat.push(chess.Move.null())
    return winning_capture(threat) is None


def _gained(curve: list[int], safe: list[bool], floor: int, top: int, upto: int) -> int | None:
    """The first ply (from ``floor``, at most ``top`` and ``SHOW_MAX``) after the mover's own move that has won
    material the line never gives back up to ``upto``, the opponent having no check to answer, nothing to win and no
    recapture: the point is shown, the rest only adds to it."""
    for k in range(max(1, floor), min(top, SHOW_MAX) + 1):
        if k % 2 and safe[k] and curve[k] > curve[0] and min(curve[k:upto + 1]) >= curve[k]:
            return k
    return None


def _late_point(curve: list[int], quiet: list[bool], shown: int) -> bool:
    """A settled cut beyond ``SHOW_MAX`` still shows the line's point when stopping at the limit would cut it: the
    material at the last quiet ply within the limit is turned back by the end (a loss won back, a gain given back),
    or the line's first material change starts within the limit and only settles later. A later change in the same
    direction, after the point is shown, is not worth the extra plies."""
    q = max((k for k in range(min(shown, SHOW_MAX + 1)) if quiet[k]), default=0)
    before, after = curve[q] - curve[0], curve[shown] - curve[q]
    if not after:
        return False
    if before:
        return (before > 0) != (after > 0)
    still = all(curve[k] == curve[0] for k in range(q + 1) if quiet[k])
    return still and any(curve[k] != curve[q] for k in range(q + 1, SHOW_MAX + 1))


def cut(board: chess.Board, pv: list[str], *, max_plies: int = MAX_PLIES, keep: int = 0,
        extended: int = 0) -> TeachLine:
    """Where a known line has shown its point (pure, no engine).

    A line ending in mate is shown to the mate. Otherwise, when the known line ends quiet, the cut is the first quiet
    ply that already has the material the line ends with, after the last quiet ply with a different material (so a
    temporary loss and its regain are both shown, but a later even exchange is not), at least ``MIN_PLIES`` and
    ``keep`` plies, and ``QUIET_PLIES`` when the material never changes. When the known line ends unsettled (checks
    at its end, say) but its material stopped changing at a quiet ply and stays so for ``STABLE_PLIES`` more plies,
    that ply is the settled cut. A cut longer than ``SHOW_MAX`` stays when its point started within the limit
    (``_late_point``: a loss won back, an exchange begun); otherwise (or with no cut) it gives way to the first ply
    where the mover has won material for good (the rest only adds to it). Otherwise the line is ``open``: shown to
    its last quiet ply within ``SHOW_PLIES`` (or the first one within ``SHOW_MAX``), and its text speaks of the
    engine's evaluation, not the final material.
    """
    mover = board.turn
    moves, sans = _legal(board, pv, max_plies)
    b = board.copy(stack=False)
    curve = [balance(b, mover)]
    quiet = [True]
    safe = [True]
    parsed = [chess.Move.from_uci(u) for u in moves]
    for k, move in enumerate(parsed):
        capture = b.is_capture(move)
        b.push(move)
        curve.append(balance(b, mover))
        nxt = parsed[k + 1] if k + 1 < len(parsed) else None
        quiet.append(_settled(b, move, capture, nxt))
        safe.append(quiet[-1] or _settled(b, move, capture, nxt, threats=False))
    n = len(moves)
    if n and b.is_checkmate():
        return TeachLine(moves, sans, curve, n, "mate", extended)
    if not n:
        return TeachLine(moves, sans, curve, 0, "end", extended)
    final = curve[n]
    shown = None
    if quiet[n]:
        last_diff = max((k for k in range(n) if quiet[k] and curve[k] != final), default=-1)
        still = all(curve[k] == curve[0] for k in range(n + 1) if quiet[k])
        floor = min(n, max(MIN_PLIES, keep, last_diff + 1, QUIET_PLIES if still else 0))
        shown = next(k for k in range(floor, n + 1) if quiet[k] and curve[k] == final)
    else:
        stable = 1 + max((k for k in range(n + 1) if curve[k] != final), default=-1)
        floor = max(MIN_PLIES, keep, stable, QUIET_PLIES if stable == 0 else 0)
        shown = next((k for k in range(floor, n - STABLE_PLIES + 1) if quiet[k]), None)
    if shown is not None and (shown <= SHOW_MAX or _late_point(curve, quiet, shown)):
        return TeachLine(moves, sans, curve, shown, "settled", extended)
    if shown is None:
        gain = _gained(curve, safe, max(MIN_PLIES, keep), n - STABLE_PLIES, n)
    else:
        gain = _gained(curve, safe, max(MIN_PLIES, keep), shown, shown)
    if gain is not None:
        return TeachLine(moves, sans, curve, gain, "settled", extended)
    # The point (a loss, say) is already shown within the limit and the rest of the line only goes the same way.
    q = max(k for k in range(min(n, SHOW_MAX) + 1) if quiet[k])
    later = curve[q:]
    if q < n and curve[q] != curve[0] and q >= max(MIN_PLIES, keep) and \
            (max(later) <= curve[q] if curve[q] < curve[0] else min(later) >= curve[q]):
        early = cut(board, moves[:q], max_plies=q, keep=keep)
        if early.settled:
            return TeachLine(moves, sans, curve, early.n, "settled", extended)
    low = min(n, max(MIN_PLIES, keep))
    high = max(low, SHOW_PLIES)
    shown = next((k for k in range(min(n, high), low - 1, -1) if quiet[k]), None)
    if shown is None:
        shown = next((k for k in range(high + 1, min(n, SHOW_MAX) + 1) if quiet[k]), None)
    if shown is not None:
        return TeachLine(moves, sans, curve, shown, "open", extended)
    shown = min(n, high)
    return TeachLine(moves, sans, curve, shown, "end" if shown == n and n < max_plies else "limit", extended)


def no_late_gain(board: chess.Board, line: TeachLine) -> TeachLine:
    """For a move the engine rates as losing ground: when its line costs nothing up to the first quiet ply after the
    reply and only later wins the mover material, it ends at that ply. What the opponent gives up afterwards buys
    them play; it is not the point, and a loss (temporary or not) is never hidden."""
    if line.reason not in ("settled", "open") or line.n <= MIN_PLIES:
        return line
    b = board.copy(stack=False)
    parsed = [chess.Move.from_uci(u) for u in line.full[:line.n]]
    for k, move in enumerate(parsed[:-1], 1):
        capture = b.is_capture(move)
        b.push(move)
        if k >= MIN_PLIES and _settled(b, move, capture, parsed[k]):
            if line.curve[0] <= line.curve[k] < line.end:
                return TeachLine(line.full, line.full_san, line.curve, k, "settled", line.extended)
            return line
    return line


def plies(board: chess.Board, pv: list[str], keep: int = 0) -> int:
    """How many plies of a stored line to show (the pure cut, for a quick verdict before the explanation)."""
    return cut(board, pv, keep=keep).n


def mate_plies(score: dict | None, mover: chess.Color) -> int | None:
    """Plies to the mate a line's score announces from the start position, for either side."""
    if not score:
        return None
    me = "white" if mover == chess.WHITE else "black"
    mine = mate_for(score, me)
    if mine:
        return 2 * mine - 1
    theirs = mate_for(score, "black" if me == "white" else "white")
    return 2 * theirs if theirs else None


def _wants_more(line: TeachLine, mate: int | None, max_plies: int, mover: chess.Color = chess.WHITE,
                score: dict | None = None) -> bool:
    """The known line may not have shown its point yet: it ends unsettled, before the mate its score announces, or
    with less material than at the start while the engine rates it clearly better than that material (the data may
    end just before the material comes back)."""
    known = len(line.full)
    if known >= max_plies or line.reason == "mate":
        return False
    if not line.settled or known < MIN_PLIES:
        return True
    if line.curve[known] < line.start and score and score.get("mate") is None and score.get("cp") is not None:
        cp = score["cp"] if mover == chess.WHITE else -score["cp"]
        if cp >= 100 * line.curve[known] + MISLEADS_CP:
            return True
    return mate is not None and mate <= max_plies and known < mate


async def teaching_line(engines, board: chess.Board, pv: list[str], *, score: dict | None = None, keep: int = 0,
                        max_plies: int = MAX_PLIES, rounds: int = EXTEND_ROUNDS, depth: int = EXTEND_DEPTH,
                        step_s: float = EXTEND_STEP_S, budget_s: float = EXTEND_BUDGET_S) -> TeachLine:
    """``cut`` of the known line; when it ends unsettled (or before a mate its score announces), Stockfish extends
    the same branch from its last position, at most ``rounds`` times within ``budget_s`` seconds."""
    line = cut(board, pv, max_plies=max_plies, keep=keep)
    if engines is None or budget_s <= 0 or not getattr(engines, "ready", True):
        return line
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget_s
    mate = mate_plies(score, board.turn)
    for _ in range(rounds):
        if not _wants_more(line, mate, max_plies, board.turn, score):
            break
        left = deadline - loop.time()
        if left <= 0.05:
            break
        end = board.copy(stack=False)
        for uci in line.full:
            end.push_uci(uci)
        if end.is_game_over():
            break
        try:
            async with asyncio.timeout(left + LOCK_GRACE_S):
                found = await engines.deep_eval(end, depth=depth, max_time_s=max(0.05, min(step_s, left)), multipv=1)
        except Exception as exc:  # noqa: BLE001 - the known line is still a valid answer
            log.info("teaching line not extended: %s", type(exc).__name__)
            break
        more = _legal(end, found[0].pv if found else [], max_plies - len(line.full))[0]
        if not more:
            break
        longer = cut(board, line.full + more, max_plies=max_plies, keep=keep, extended=line.extended + len(more))
        if line.settled and not longer.settled:
            # The point was shown; what follows only changes material later and must not blur it.
            break
        line = longer
    return line


# ---------------------------------------------------------------------------------------------- branch facts

@dataclass
class Branch:
    role: str
    roles: list[str]
    uci: str
    san: str
    score: dict
    ep: float
    loss: float
    cls: str | None
    line: TeachLine
    facts: dict = field(default_factory=dict)


@dataclass
class Comparison:
    fen: str
    mover: chess.Color
    branches: list[Branch]
    alternatives: list[dict]
    attempt: str | None
    order: dict | None

    def branch(self, role: str) -> Branch | None:
        return next((b for b in self.branches if role in b.roles), None)

    def as_dict(self) -> dict:
        """Structured, language-free facts (for logs, tests and other screens)."""
        return {"fen": self.fen, "attempt": self.attempt, "order": self.order, "alternatives": self.alternatives,
                "branches": [{"role": b.role, "roles": b.roles, "uci": b.uci, "san": b.san, "cls": b.cls,
                              "loss": round(b.loss, 4), "line": b.line.as_dict(), "facts": b.facts}
                             for b in self.branches]}


def _boards(board: chess.Board, moves: list[str]) -> list[chess.Board]:
    """The board before every move of ``moves`` and after the last one."""
    out = [board.copy(stack=False)]
    for uci in moves:
        b = out[-1].copy(stack=False)
        b.push_uci(uci)
        out.append(b)
    return out


def _victim(board: chess.Board, move: chess.Move) -> int:
    return chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)


def _targets(after: chess.Board, square: int, pawns: bool = False) -> list[int]:
    """Enemy pieces (not the king) the piece on ``square`` could really win next, most valuable first; with
    ``pawns`` also unprotected pawns it attacks."""
    color = after.color_at(square)
    found = list(insight.threats(after, square))
    if pawns:
        found += [t for t in after.attacks(square) & after.pieces(chess.PAWN, not color)
                  if not after.attackers(not color, t)]
    out = []
    for t in found:
        if after.piece_type_at(t) == chess.KING:
            continue
        if after.is_pinned(color, square) and t not in after.pin(color, square):
            continue
        out.append(t)
    return out


def _move_facts(board: chess.Board, uci: str) -> dict:
    move = chess.Move.from_uci(uci)
    after = board.copy(stack=False)
    after.push(move)
    capture = board.is_capture(move)
    return {"uci": uci, "san": board.san(move), "piece": chess.piece_name(board.piece_type_at(move.from_square)),
            "capture": chess.piece_name(_victim(board, move)) if capture else None,
            "check": after.is_check(), "mate": after.is_checkmate(),
            "targets": [chess.square_name(t) for t in _targets(after, move.to_square)]}


def _lost(board: chess.Board, moves: list[str]) -> tuple[list[int], list[int]]:
    """Piece types the mover and the opponent lose along ``moves``, equal kinds cancelled."""
    mine: list[int] = []
    theirs: list[int] = []
    b = board.copy(stack=False)
    for uci in moves:
        move = chess.Move.from_uci(uci)
        if b.is_capture(move):
            (mine if b.turn != board.turn else theirs).append(_victim(b, move))
        b.push(move)
    for kind in list(mine):
        if kind in theirs:
            mine.remove(kind)
            theirs.remove(kind)
    return mine, theirs


def _dip(board: chess.Board, line: TeachLine) -> dict | None:
    """The deepest loss the opponent's capture causes below the start that the mover wins back later in the shown
    line, with the regaining move, what it attacks and the opponent's answer to that attack."""
    moves = line.moves
    curve = line.curve
    boards = _boards(board, moves)
    best = None
    for i in range(1, len(moves), 2):
        if not boards[i].is_capture(chess.Move.from_uci(moves[i])) or curve[i + 1] >= min(curve[i], line.start):
            continue
        regain = next((j for j in range(i + 1, len(moves), 2)
                       if boards[j].is_capture(chess.Move.from_uci(moves[j])) and curve[j + 1] > curve[j]
                       and curve[j + 1] >= min(curve[i], line.start)), None)
        if regain is None:
            continue
        if best is None or curve[i + 1] <= curve[best[0] + 1]:
            best = (i, regain)
    if best is None:
        return None
    i, j = best
    lost = _victim(boards[i], chess.Move.from_uci(moves[i]))
    won = _victim(boards[j], chess.Move.from_uci(moves[j]))
    kind = "temporary" if VALUES[won] == VALUES[lost] else "payoff" if VALUES[won] > VALUES[lost] else "partial"
    out = {"capture": i, "regain": j, "follow": None, "kind": kind, "lost": lost, "won": won,
           "deflection": _deflection(boards, moves, i, j) if kind != "partial" else None}
    after = boards[j + 1]
    targets = set(_targets(after, chess.Move.from_uci(moves[j]).to_square))
    if j + 1 < len(moves) and chess.Move.from_uci(moves[j + 1]).from_square in targets:
        out["follow"] = j + 1
    return out


def _deflection(boards: list[chess.Board], moves: list[str], i: int, j: int) -> tuple[int, int, int, int] | None:
    """The opponent's piece that captured on ply ``i`` was the only guard of the piece the mover wins on ply ``j``
    (unmoved since, unguarded then): (guard kind, square it left, won kind, its square)."""
    before, regain = boards[i], chess.Move.from_uci(moves[j])
    guard = chess.Move.from_uci(moves[i]).from_square
    target = insight.capture_square(boards[j], regain)
    them = before.turn
    piece = before.piece_at(target)
    if piece is None or piece.color != them or piece.piece_type == chess.KING:
        return None
    if any(b.piece_at(target) != piece for b in boards[i + 1:j + 1]):
        return None
    if list(before.attackers(them, target)) != [guard] or not hints._threatens(before, guard, target) \
            or boards[j].attackers(them, target):
        return None
    return before.piece_type_at(guard), guard, piece.piece_type, target


def _sacrifice(board: chess.Board, line: TeachLine) -> int | None:
    """The mover's piece the opponent takes first in a line, when that drops the material below the start."""
    boards = _boards(board, line.moves)
    for i in range(1, len(line.moves), 2):
        move = chess.Move.from_uci(line.moves[i])
        if boards[i].is_capture(move) and line.curve[i + 1] < line.start:
            return _victim(boards[i], move)
    return None


def _promotions(board: chess.Board, moves: list[str]) -> list[tuple[bool, int, int]]:
    """Promotions along ``moves``: (by the mover, square, new piece)."""
    out = []
    b = board.copy(stack=False)
    for uci in moves:
        move = chess.Move.from_uci(uci)
        if move.promotion:
            out.append((b.turn == board.turn, move.to_square, move.promotion))
        b.push(move)
    return out


def _draw(board: chess.Board, moves: list[str]) -> str | None:
    """A draw on the board at the end of ``moves`` (stalemate, bare kings, too little material to mate)."""
    end = _boards(board, moves)[-1]
    if end.is_stalemate():
        return "stalemate"
    if end.is_insufficient_material():
        return "kings" if len(end.piece_map()) == 2 else "material"
    return None


def _order(best: TeachLine, board: chess.Board, uci: str) -> int | None:
    """Index of ``uci`` among the mover's later moves of the best line, the same piece making the same move, while
    it still belongs to the plan: played before the best line has won anything (after the point it is just a move)."""
    piece = board.piece_at(chess.Move.from_uci(uci).from_square)
    boards = _boards(board, best.full)
    start = balance(board, board.turn)
    for k in range(2, len(best.full), 2):
        if best.full[k] == uci and boards[k].piece_at(chess.Move.from_uci(uci).from_square) == piece:
            return k if balance(boards[k], board.turn) <= start else None
    return None


def _contrast(board: chess.Board, best: TeachLine, k: int, tried: TeachLine) -> dict | None:
    """What the board shows about the move played too early, from the two lines as they are shown: the opponent's
    answer to it in the tried line is not even possible at the same moment of the best line, because their own piece
    already went to its square (or something stands in the way), and what that answer then protects in the tried
    line. Only facts of these lines, never a claim that a move is forced."""
    if len(tried.moves) < 2 or best.n < k + 1:
        return None
    first, answer = (chess.Move.from_uci(u) for u in tried.moves[:2])
    seen = _boards(board, tried.moves)
    piece = seen[1].piece_at(answer.from_square)
    if piece is None:
        return None
    attacked = hints._threatens(seen[1], first.to_square, answer.from_square)
    out: dict = {"piece": chess.piece_name(piece.piece_type), "square": chess.square_name(answer.to_square),
                 "retreat": attacked, "kind": None, "covers": None}
    there = _boards(board, best.moves[:k + 1])[-1]
    if there.piece_at(answer.from_square) == piece and not there.is_pseudo_legal(answer):
        occupant = there.piece_at(answer.to_square)
        if occupant is not None and occupant.color == piece.color:
            arrived = max((j for j in range(1, k + 1, 2)
                           if chess.Move.from_uci(best.full[j]).to_square == answer.to_square), default=None)
            if arrived is not None:
                out.update(kind="occupied", by=chess.piece_name(occupant.piece_type), mine=False,
                           after=(arrived - 1) // 2 + 1)
        elif occupant is None and seen[1].piece_at(answer.to_square) is None:
            wall = next((sq for sq in chess.SquareSet(chess.between(answer.from_square, answer.to_square))
                         if there.piece_at(sq) and not seen[1].piece_at(sq)), None)
            if wall is not None:
                blocker = there.piece_at(wall)
                out.update(kind="blocked", by=chess.piece_name(blocker.piece_type), at=chess.square_name(wall),
                           mine=blocker.color != piece.color)
    if tried.n >= 4:
        later = chess.Move.from_uci(tried.moves[3])
        b4 = seen[4]
        guarded = b4.piece_at(later.to_square)
        attackers = b4.attackers(not piece.color, later.to_square)
        if b4.piece_at(answer.to_square) == piece and guarded is not None and guarded.color == piece.color \
                and hints._threatens(b4, answer.to_square, later.to_square) \
                and any(hints._threatens(b4, sq, later.to_square) for sq in attackers):
            out["covers"] = {"piece": chess.piece_name(guarded.piece_type), "square": chess.square_name(later.to_square)}
    return out if out["kind"] or out["covers"] else None


def _close(lines: list[dict], best: dict, color: str) -> list[dict]:
    """Stored lines almost as good as the best one (never when the best mates and they do not)."""
    best_ep = ep(best, color)
    out = []
    for line in lines[1:]:
        if not line.get("uci") or line["uci"] == best["uci"]:
            continue
        if mate_for(best, color) and not mate_for(line, color):
            continue
        if best_ep - ep(line, color) <= CLOSE_EP:
            out.append({"uci": line["uci"], "san": line["san"]})
    return out


def _line_score(line: dict) -> dict:
    return {"uci": line["uci"], "cp": line.get("cp"), "mate": line.get("mate"), "wdl": line.get("wdl") or [0, 1000, 0]}


OUTCOMES = ("mated", "losing", "worse", "equal", "better", "winning", "mate")
RANK = {name: i - 3 for i, name in enumerate(OUTCOMES)}


def outcome(score: dict | None, color: str) -> str:
    """The engine's verdict for ``color`` in beginner categories, from a White-side score (expected points as in
    the review, or a forced mate)."""
    if not score:
        return "equal"
    if mate_for(score, color):
        return "mate"
    if mate_for(score, "black" if color == "white" else "white"):
        return "mated"
    value = ep(score, color)
    if value >= 0.8:
        return "winning"
    if value >= 0.6:
        return "better"
    if value > 0.4:
        return "equal"
    return "worse" if value > 0.2 else "losing"


async def compare(engines, fen: str, lines: list[dict], *, score: dict | None = None, attempt: dict | None = None,
                  played: dict | None = None, played_cls: str | None = None, tempting: dict | None = None,
                  extend: bool = True, budget_s: float = TOTAL_BUDGET_S, keep: int = 0) -> Comparison:
    """Facts of every compared branch from ``fen``.

    ``lines`` are the stored engine lines of the position, best first (``{uci, san, pv, pvSan, cp, mate, wdl}``);
    ``attempt``, ``played`` and ``tempting`` are line dicts of the same shape for those moves (``None`` when absent).
    A move equal to another role's move is one branch with several roles. ``engines=None`` or ``extend=False`` cut
    the known lines only. ``keep`` is the least number of plies the best line shows (a puzzle's whole solution).
    """
    if not lines:
        raise ValueError("no engine lines")
    board = chess.Board(fen)
    mover = board.turn
    color = "white" if mover == chess.WHITE else "black"
    best_line = lines[0]
    root = score or best_line
    root_ep = ep(root, color)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget_s

    entries: list[tuple[str, dict]] = [("best", best_line)]
    for role, line in (("attempt", attempt), ("played", played), ("tempting", tempting)):
        if line and line.get("uci"):
            entries.append((role, line))
    merged: list[tuple[list[str], dict]] = []
    for role, line in entries:
        same = next((m for m in merged if m[1]["uci"] == line["uci"]), None)
        if same:
            same[0].append(role)
        else:
            merged.append(([role], line))

    known_best = cut(board, best_line.get("pv") or [best_line["uci"]])
    order = None
    keep = min(keep, len(best_line.get("pv") or []), MAX_PLIES)
    for roles, line in merged[1:]:
        k = _order(known_best, board, line["uci"])
        if k is not None:
            keep = max(keep, k + 1)
            if order is None:
                order = {"uci": line["uci"], "index": k, "roles": roles}

    branches: list[Branch] = []
    for roles, line in merged:
        left = deadline - loop.time()
        use = engines if extend and left > 0.1 else None
        teach = await teaching_line(use, board, line.get("pv") or [line["uci"]], score=line,
                                    keep=keep if "best" in roles else 0,
                                    budget_s=min(EXTEND_BUDGET_S, max(0.0, left)))
        if "best" not in roles and RANK[outcome(_line_score(line), color)] < RANK["equal"]:
            teach = no_late_gain(board, teach)
        loss = max(0.0, root_ep - ep(line, color))
        if "best" in roles:
            cls = "best"
        elif "played" in roles and played_cls and "attempt" not in roles:
            cls = played_cls
        else:
            cls = verdict(loss, {**_line_score(line), "uci": line["uci"]}, best_line, color)
        branch = Branch(roles[0], roles, line["uci"], line["san"], _line_score(line), ep(line, color), loss, cls, teach)
        branch.facts = _branch_facts(board, branch)
        branches.append(branch)
    if order is not None:
        best = next(b for b in branches if "best" in b.roles)
        tried = next(b for b in branches if b.uci == order["uci"])
        order["contrast"] = _contrast(board, best.line, order["index"], tried.line)
    return Comparison(fen, mover, branches, _close(lines, best_line, color),
                      attempt["uci"] if attempt else None, order)


def _branch_facts(board: chess.Board, branch: Branch) -> dict:
    line = branch.line
    moves = line.moves
    mine, theirs = _lost(board, moves)
    color = "white" if board.turn == chess.WHITE else "black"
    ends_mate = line.reason == "mate"
    out = {
        "first": _move_facts(board, moves[0]) if moves else None,
        "reply": None,
        "dip": None,
        "lost": {"mine": [chess.piece_name(k) for k in mine], "theirs": [chess.piece_name(k) for k in theirs]},
        "material": {"start": line.start, "end": line.end, "low": line.low, "high": line.high,
                     "change": line.end - line.start, "temporary": False},
        "outcome": ("mate" if len(moves) % 2 else "mated") if ends_mate else outcome(branch.score, color),
        "draw": None if ends_mate else _draw(board, moves),
        "promotions": [{"mine": m, "square": chess.square_name(s), "piece": chess.piece_name(p)}
                       for m, s, p in _promotions(board, moves)],
        "sacrifice": None,
    }
    boards = _boards(board, moves)
    if len(moves) >= 2:
        out["reply"] = _move_facts(boards[1], moves[1])
    dip = None if ends_mate else _dip(board, line)
    if dip:
        out["dip"] = {k: (_move_facts(boards[dip[k]], moves[dip[k]]) if dip[k] is not None else None)
                      for k in ("capture", "regain", "follow")}
        out["dip"]["kind"] = dip["kind"]
        found = dip["deflection"]
        out["dip"]["deflection"] = {"piece": chess.piece_name(found[0]), "from": chess.square_name(found[1]),
                                    "target": chess.piece_name(found[2]), "square": chess.square_name(found[3])} \
            if found else None
        out["material"]["temporary"] = dip["kind"] == "temporary"
    if ends_mate and len(moves) % 2:
        sacrifice = _sacrifice(board, line)
        out["sacrifice"] = chess.piece_name(sacrifice) if sacrifice else None
    if "best" in branch.roles and moves:
        idea = hints.derive(board, line.full)
        out["idea"] = {"motif": idea.motif, "piece": chess.piece_name(idea.piece),
                       "square": chess.square_name(idea.square),
                       "target": chess.piece_name(idea.target) if idea.target else None}
    return out


# ---------------------------------------------------------------------------------------------- words

def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _poss_cs(kind: int, mine: bool) -> str:
    """Accusative possessive: "tvého pěšce", "soupeřovu věž"."""
    male = claims.CS[kind][4] == "m"
    if mine:
        return "tvého" if male else "tvou"
    return "soupeřova" if male else "soupeřovu"


def _piece_acc_cs(kind: int, mine: bool, square: int | None = None) -> str:
    text = f"{_poss_cs(kind, mine)} {claims.CS[kind][1]}"
    return f"{text} na {chess.square_name(square)}" if square is not None else text


def _piece_en(kind: int, mine: bool, square: int | None = None) -> str:
    text = f"{'your' if mine else 'the opponent’s'} {NAMES_EN[kind]}"
    return f"{text} on {chess.square_name(square)}" if square is not None else text


def _count_cs(kinds: list[int]) -> str:
    parts = []
    for kind in claims.ORDER:
        n = kinds.count(kind)
        if not n:
            continue
        nom, acc, few, many, gender = claims.CS[kind]
        if n == 1:
            parts.append(acc)
        else:
            word = {2: "dva" if gender == "m" else "dvě", 3: "tři", 4: "čtyři"}.get(n, str(n))
            parts.append(f"{word} {few if n < 5 else many}")
    return claims._join(parts, "a")


def _count_en(kinds: list[int]) -> str:
    parts = []
    for kind in claims.ORDER:
        n = kinds.count(kind)
        if n:
            word = {1: "a", 2: "two", 3: "three", 4: "four"}.get(n, str(n))
            parts.append(f"{word} {NAMES_EN[kind]}{'s' if n > 1 else ''}")
    return claims._join(parts, "and")


def _disambiguate(board: chess.Board, move: chess.Move) -> bool:
    kind = board.piece_type_at(move.from_square)
    return kind != chess.PAWN and any(m.to_square == move.to_square and m.from_square != move.from_square
                                      and board.piece_type_at(m.from_square) == kind for m in board.legal_moves)


def move_name(board: chess.Board, uci: str, en: bool) -> tuple[str, str]:
    """A move in words and the grammatical gender of the Czech noun: ("tah jezdcem na f3", "m"),
    ("braní pěšcem na d5", "n"), ("krátká rošáda", "f"); English "knight to f3", "pawn takes on d5"."""
    move = chess.Move.from_uci(uci)
    if board.is_castling(move):
        king = board.is_kingside_castling(move)
        return ("castling kingside" if king else "castling queenside", "f") if en else \
            ("krátká rošáda" if king else "dlouhá rošáda", "f")
    kind = board.piece_type_at(move.from_square)
    to = chess.square_name(move.to_square)
    origin = chess.square_name(move.from_square) if _disambiguate(board, move) else None
    capture = board.is_capture(move)
    if en:
        text = NAMES_EN[kind] + (f" from {origin}" if origin else "")
        text += f" takes on {to}" if capture else f" to {to}"
        if move.promotion:
            text += f", promoting to a {NAMES_EN[move.promotion]}"
        return text, "m"
    text = ("braní " if capture else "tah ") + INSTR[kind] + (f" z {origin}" if origin else "") + f" na {to}"
    if move.promotion:
        text += f" s proměnou v {PROMO_CS[move.promotion]}"
    return text, "n" if capture else "m"


def _act(board: chess.Board, uci: str, mine: bool, en: bool, *, threats: bool = True, pawns: bool = False) -> str:
    """The move as an action. Czech: the predicate without its subject ("bereš jezdcem pěšce na a4"); English:
    with its subject ("your opponent takes your pawn on a4 with the knight")."""
    move = chess.Move.from_uci(uci)
    kind = board.piece_type_at(move.from_square)
    after = board.copy(stack=False)
    after.push(move)
    if board.is_castling(move):
        king = board.is_kingside_castling(move)
        if en:
            text = ("you castle " if mine else "your opponent castles ") + ("kingside" if king else "queenside")
        else:
            text = ("uděláš" if mine else "udělá") + f" rošádu na {'krátkou' if king else 'dlouhou'} stranu"
    elif board.is_capture(move):
        victim = _victim(board, move)
        square = insight.capture_square(board, move)
        if en:
            text = (f"{'you take' if mine else 'your opponent takes'} {_piece_en(victim, not mine, square)} "
                    f"with {'your' if mine else 'the'} {NAMES_EN[kind]}")
        else:
            text = f"{'bereš' if mine else 'bere'} {INSTR[kind]} {_piece_acc_cs(victim, not mine, square)}"
    else:
        to = chess.square_name(move.to_square)
        if en:
            text = f"{'you move your' if mine else 'your opponent moves the'} {NAMES_EN[kind]} to {to}"
        else:
            text = f"{'táhneš' if mine else 'táhne'} {INSTR[kind]} na {to}"
    if move.promotion:
        text += (f", promoting to a {NAMES_EN[move.promotion]}" if en else
                 f" a {'měníš' if mine else 'mění'} pěšce v {PROMO_CS[move.promotion]}")
    if after.is_checkmate():
        return text + (", giving checkmate" if en else f" a {'dáváš' if mine else 'dává'} mat")
    targets = _targets(after, move.to_square, pawns) if threats else []
    check = after.is_check()
    if not targets:
        return text + ((", giving check" if en else f" a {'dáváš' if mine else 'dává'} šach") if check else "")
    named = [(_piece_en if en else _piece_acc_cs)(after.piece_type_at(t), not mine, t) for t in targets[:2]]
    if en:
        what = f"both {named[0]} and {named[1]}" if len(named) > 1 else named[0]
        return text + (", giving check and attacking " if check else ", attacking ") + what
    what = f"naráz {named[0]} i {named[1]}" if len(named) > 1 else named[0]
    verb = "napadáš" if mine else "napadá"
    if check:
        return text + f" a {'dáváš' if mine else 'dává'} šach a zároveň {verb} {what}"
    return text + f" a {verb} {what}"


def _sentence(board: chess.Board, uci: str, mine: bool, en: bool, lead: str = "", **kw) -> str:
    """One move as a sentence; ``lead`` (Czech: with its subject, English: an opening clause) comes first."""
    action = _act(board, uci, mine, en, **kw)
    if en:
        return _cap(f"{lead} {action}" if lead else action) + "."
    if lead:
        return f"{lead} {action}."
    return _cap(action) + "."


def _trades(captures: int, en: bool) -> str:
    """One exchange (two captures) or more, as said after "after" / "po"."""
    if en:
        return "trade" if captures <= 2 else "trades"
    return "výměně" if captures <= 2 else "výměnách"


def _captured(mine: list[int], theirs: list[int], captures: int, en: bool) -> str:
    if not mine and not theirs:
        if not captures:
            return "Material stays as it is." if en else "Materiál zůstane stejný."
        if en:
            return f"After the {_trades(captures, en)}, material is the same as now."
        return f"Po {_trades(captures, en)} je materiál stejný jako teď."
    if not mine:
        return f"You win {_count_en(theirs)}." if en else f"Získáš {_count_cs(theirs)}."
    if not theirs:
        return f"You lose {_count_en(mine)}." if en else f"Přijdeš o {_count_cs(mine)}."
    if sum(VALUES[k] for k in theirs) > sum(VALUES[k] for k in mine):
        return f"You win {_count_en(theirs)} for {_count_en(mine)}." if en else \
            f"Získáš {_count_cs(theirs)} za {_count_cs(mine)}."
    return f"You give {_count_en(mine)} for {_count_en(theirs)}." if en else \
        f"Dáš {_count_cs(mine)} za {_count_cs(theirs)}."


def _promoted(mine: bool, square: int, piece: int, en: bool) -> str:
    to = chess.square_name(square)
    if en:
        return f"{'Your' if mine else 'The opponent’s'} pawn runs through to {to} and becomes a {NAMES_EN[piece]}."
    return f"{'Tvůj' if mine else 'Soupeřův'} pěšec doběhne na {to} a promění se v {PROMO_CS[piece]}."


def _material(branch: Branch, board: chess.Board, en: bool) -> str:
    """What the shown line does to the material: its promotions and captures (in points only when they do not add
    up to the balance)."""
    line = branch.line
    mine, theirs = _lost(board, line.moves)
    change = line.end - line.start
    promotions = _promotions(board, line.moves)
    counted = sum(VALUES[k] for k in theirs) - sum(VALUES[k] for k in mine)
    counted += sum((VALUES[p] - 1) * (1 if by_me else -1) for by_me, _, p in promotions)
    captures = sum(b.is_capture(chess.Move.from_uci(u)) for b, u in zip(_boards(board, line.moves), line.moves))
    if counted == change:
        told = [_promoted(by_me, square, piece, en) for by_me, square, piece in promotions]
        if not promotions or mine or theirs:
            told.append(_captured(mine, theirs, captures, en))
        return " ".join(told)
    n = abs(change)
    if not change:
        return "Materially it comes out even." if en else "Materiálně to vyjde nastejno."
    if en:
        unit = "point" if n == 1 else "points"
        return (f"At the end you have {n} {unit} of material more than now (1 point ≈ 1 pawn)." if change > 0 else
                f"At the end you have {n} {unit} of material less than now (1 point ≈ 1 pawn).")
    unit = "bod" if n == 1 else "body" if n < 5 else "bodů"
    return (f"Na konci máš o {n} {unit} materiálu víc než teď (1 bod ≈ 1 pěšec)." if change > 0 else
            f"Na konci máš o {n} {unit} materiálu méně než teď (1 bod ≈ 1 pěšec).")


def _dip_text(board: chess.Board, line: TeachLine, en: bool, best: bool = False) -> list[tuple[int, str]]:
    """A loss the line wins back: the capture, the regaining move and the answer to its attack (less important).
    A trade can deflect a defender even when both pieces are worth the same. A mating line says nothing of it."""
    if line.reason == "mate":
        return []
    dip = _dip(board, line)
    if not dip:
        return []
    boards = _boards(board, line.moves)
    i, j, follow = dip["capture"], dip["regain"], dip["follow"]
    soon = j == i + 1
    when = ("right after that" if soon else "later") if en else ("hned potom" if soon else "později")
    regain = _act(boards[j], line.moves[j], True, en)
    out: list[tuple[int, str]] = []
    if best and dip["kind"] == "temporary" and dip["deflection"]:
        guard, origin, kind, target = dip["deflection"]
        origin, target = chess.square_name(origin), chess.square_name(target)
        square = insight.capture_square(boards[i], chess.Move.from_uci(line.moves[i]))
        if en:
            taken = (f"The {NAMES_EN[guard]} leaves {origin} to take {_piece_en(dip['lost'], True, square)} "
                     f"and no longer guards the {NAMES_EN[kind]} on {target}.")
        else:
            taken = (f"{_cap(claims.CS[guard][0])} z {origin} bere {_piece_acc_cs(dip['lost'], True, square)} "
                     f"a tím přestane krýt {claims.CS[kind][1]} na {target}.")
        out.append((2, f"{taken} {_cap(when)} {regain}."))
    elif dip["kind"] == "temporary":
        if en:
            taken = _cap(_act(boards[i], line.moves[i], False, en, threats=False)) + ", but only for a moment."
        else:
            taken = f"Soupeř sice {_act(boards[i], line.moves[i], False, en, threats=False)}, ale jen na chvíli."
        out.append((2, f"{taken} {_cap(when)} {regain}."))
    elif dip["kind"] == "payoff" and best:
        lost = dip["lost"]
        out.append((2, f"You give up the {NAMES_EN[lost]}, but it pays off: {when} {regain}." if en else
                    f"{_cap(claims.CS[lost][1])} sice obětuješ, ale vyplatí se to: {when} {regain}."))
        if dip["deflection"]:
            out.append((4, _deflection_text(dip["deflection"], en)))
    else:
        taken = _sentence(boards[i], line.moves[i], False, en, "" if en else "Soupeř", threats=False)
        out.append((2, f"{taken} {_cap(when)} {regain}."))
    if follow is not None:
        out.append((5, _sentence(boards[follow], line.moves[follow], False, en, "then" if en else "Soupeř pak",
                                 threats=False)))
    return out


def _deflection_text(found: tuple[int, int, int, int], en: bool) -> str:
    guard, origin, kind, square = found
    origin, square = chess.square_name(origin), chess.square_name(square)
    if en:
        return f"The opponent’s {NAMES_EN[guard]} has left {origin}, where it was guarding the {NAMES_EN[kind]} on {square}."
    male = claims.CS[guard][4] == "m"
    return (f"{'Soupeřův' if male else 'Soupeřova'} {claims.CS[guard][0]} totiž {'odešel' if male else 'odešla'} "
            f"z {origin}, odkud {'hlídal' if male else 'hlídala'} {claims.CS[kind][1]} na {square}.")


def _mate_text(board: chess.Board, line: TeachLine, en: bool) -> str:
    end = _boards(board, line.moves)[-1]
    if end.turn == board.turn:
        return "In this line your opponent checkmates you." if en else "V téhle variantě ti soupeř dá mat."
    return "The line ends with your checkmate." if en else "Varianta končí tvým matem."


def _mating(board: chess.Board, line: TeachLine, en: bool) -> str | None:
    """The mover's mate that ends a line: on which of the mover's moves, and the piece given up for it."""
    m = (len(line.moves) + 1) // 2
    if m < 2:
        return None
    sacrifice = _sacrifice(board, line)
    if en:
        nth = ORDINALS_EN.get(m, f"{m}th")
        if sacrifice:
            return f"You give up the {NAMES_EN[sacrifice]}, but on your {nth} move you give checkmate."
        return f"On your {nth} move you give checkmate."
    nth = ORDINALS_CS.get(m, f"{m}.")
    if sacrifice:
        return f"{_cap(claims.CS[sacrifice][1])} sice obětuješ, ale svým {nth} tahem dáš mat."
    return f"Svým {nth} tahem dáš mat."


# The engine's verdict after a branch: Czech plain, Czech "according to the engine", English plain, English engine.
STATES = {
    "mate": ("máš pak vynucený mat", "podle počítače máš pak vynucený mat",
             "you then have a forced mate", "according to the engine, you then have a forced mate"),
    "winning": ("máš pak vyhranou pozici", "podle počítače máš pak vyhranou pozici",
                "you are then winning", "according to the engine, you are then winning"),
    "better": ("stojíš pak lépe", "podle počítače stojíš pak lépe",
               "you are then better", "according to the engine, you are then better"),
    "equal": ("pozice je pak zhruba vyrovnaná", "podle počítače je pak pozice zhruba vyrovnaná",
              "the position is then about equal", "according to the engine, the position is then about equal"),
    "worse": ("stojíš pak hůř", "podle počítače stojíš pak hůř",
              "you are then worse", "according to the engine, you are then worse"),
    "losing": ("máš pak prohranou pozici", "podle počítače máš pak prohranou pozici",
               "you are then losing", "according to the engine, you are then losing"),
    "mated": ("soupeř ti pak může vynutit mat", "podle počítače ti pak soupeř může vynutit mat",
              "your opponent can then force mate", "according to the engine, your opponent can then force mate"),
}
DRAWS = {"kings": ("zůstanou jen dva králové, takže je to remíza", "only the two kings are left, so it’s a draw"),
         "material": ("na mat už nezbude dost materiálu, takže je to remíza",
                      "there isn’t enough material left to mate, so it’s a draw"),
         "stalemate": ("je to pat, tedy remíza", "it’s stalemate, so a draw")}


def _state(branch: Branch, en: bool, engine: bool = False) -> str:
    """How the branch ends: a draw on the board, else the engine's category (``engine`` says it is its view)."""
    draw = branch.facts.get("draw")
    if draw:
        return DRAWS[draw][1 if en else 0]
    return STATES[branch.facts["outcome"]][(2 if en else 0) + (1 if engine else 0)]


def _dropped(c: Comparison, branch: Branch) -> bool:
    """The branch falls to a lower category than the best move (a mate, a win, an advantage is gone), by more than
    an inaccuracy. A line shown to its mate says so itself."""
    best = c.branch("best")
    if best is None or branch is best or branch.line.reason == "mate":
        return False
    lower = RANK[branch.facts["outcome"]] < RANK[best.facts["outcome"]]
    return lower and (branch.loss >= INACCURACY or branch.cls in BAD)


def _drop_text(c: Comparison, branch: Branch, en: bool, alone: bool) -> str:
    """What the branch gives away against the best move: "výhra se ztratí: pozice je pak zhruba vyrovnaná". A
    sentence of its own (``alone``, the evaluation named as the engine's) or the clause after "ale"."""
    best = c.branch("best")
    cb, cx = best.facts["outcome"], branch.facts["outcome"]
    draw = branch.facts.get("draw")
    state = _state(branch, en, engine=alone)
    sep = ": " if draw or RANK[cx] >= 0 else (", and " if en else " a ")
    if cb == "mate":
        lead = "you miss the checkmate" if en else ("tím propásneš mat" if alone else "propásneš mat")
        if cx in ("winning", "better") and not draw:
            still = {"winning": ("pořád vyhráváš", "you are still winning"),
                     "better": ("stojíš pořád lépe", "you are still better")}[cx][1 if en else 0]
            text = f"{lead}, {'although' if en else 'i když'} {still}"
        else:
            text = lead + sep + state
    elif cb == "winning" and cx == "better" and not draw:
        text = ("the win is no longer so clear: you are then only better" if en else
                f"výhra {'tím ' if alone else ''}už nebude tak jasná: stojíš pak už jen lépe")
    elif cb in ("winning", "better"):
        leads = {"winning": ("výhra se ztratí", "výhra se tím ztratí", "the win slips away"),
                 "better": ("výhoda se ztratí", "výhoda se tím ztratí", "your advantage is gone")}[cb]
        text = (leads[2] if en else leads[1 if alone else 0]) + sep + state
    else:
        text = state
    return _cap(text) + "." if alone else text


def _concede(c: Comparison, board: chess.Board, branch: Branch, en: bool) -> str | None:
    """The material of a branch that looks fine (it wins material, or keeps at least the best line's) although its
    evaluation drops: "Pěšce sice získáš" for "…, ale výhra se ztratí"."""
    line = branch.line
    best = c.branch("best")
    mine, theirs = _lost(board, line.moves)
    change = line.end - line.start
    if change > 0:
        if not mine and theirs and sum(VALUES[k] for k in theirs) == change:
            return f"You do win {_count_en(theirs)}" if en else f"{_cap(_count_cs(theirs))} sice získáš"
        return "You do come out ahead in material" if en else "Materiálně sice vyjdeš lépe"
    if not best.line.settled or best.line.reason == "mate" or change < best.line.end - best.line.start:
        return None
    if change == 0:
        captures = sum(b.is_capture(chess.Move.from_uci(u)) for b, u in zip(_boards(board, line.moves), line.moves))
        if en:
            if not captures:
                return "Material stays the same"
            return "After the trade, material is the same as now" if captures <= 2 else \
                "After the trades, material is the same as now"
        return f"Po {_trades(captures, en)} je sice materiál stejný jako teď" if captures else "Materiál sice zůstane stejný"
    if change > best.line.end - best.line.start:
        return "You do keep more material here than in the best line" if en else \
            "Materiálu ti tu sice zůstane víc než v nejlepší variantě"
    return "Material does end the same as in the best line" if en else \
        "Materiálně to sice dopadne stejně jako v nejlepší variantě"


def _best_text(c: Comparison, board: chess.Board, branch: Branch, en: bool) -> str:
    """What the best move does, the opponent's answer or the loss it wins back, the material it ends with and how
    it ends (the mate last, the engine's verdict when the line is open or the others fall short)."""
    line = branch.line
    if not line.moves:
        return ""
    parts: list[tuple[int, str]] = [(0, _sentence(board, line.moves[0], True, en))]
    motif = (branch.facts.get("idea") or {}).get("motif")
    reply = None
    if len(line.moves) >= 2 and _reply_matters(board, line):
        after = _boards(board, line.moves[:1])[1]
        reply = (5, _sentence(after, line.moves[1], False, en, "in reply," if en else "Soupeř na to"))
    if line.reason == "mate":
        mine = len(line.moves) % 2 == 1
        if reply and not (mine and _sacrifice(board, line)):
            parts.append(reply)
        told = _mating(board, line, en) if mine else _mate_text(board, line, en)
        if told:
            parts.append((1, told))
    else:
        if motif == "defend_mate":
            parts.append((1, "This stops your opponent’s mate threat." if en else
                          "Tím zastavíš soupeřovu hrozbu matu."))
        elif motif == "save_piece":
            move = chess.Move.from_uci(line.moves[0])
            kind = board.piece_type_at(move.from_square)
            square = chess.square_name(move.from_square)
            male = claims.CS[kind][4] == "m"
            parts.append((1, f"Your {NAMES_EN[kind]} on {square} was under attack; this move brings it to safety."
                          if en else f"{'Tvůj' if male else 'Tvoje'} {claims.CS[kind][0]} na {square} "
                                     f"{'byl napadený' if male else 'byla napadená'}, tímhle tahem "
                                     f"{'ho' if male else 'ji'} dostaneš do bezpečí."))
        dip = _dip_text(board, line, en, best=True)
        parts += dip
        if not dip and reply:
            parts.append(reply)
        if line.settled:
            parts.append((3, _material(branch, board, en)))
        comp = _compensation(c, board, branch, en)
        state = _cap(_state(branch, en, engine=True)) + "."
        if comp:
            parts.append((3, comp))
        elif not line.settled:
            parts.append((2, state))
        elif any(_dropped(c, b) for b in c.branches) or _promotions(board, line.moves):
            parts.append((4, state))
    if c.alternatives:
        parts.append((4, _alternatives(c, board, en)))
    return _pick(parts, 4)


def _reply_matters(board: chess.Board, line: TeachLine) -> bool:
    """The opponent's first answer is worth a sentence: it captures, checks or moves away a piece the first move
    attacked."""
    boards = _boards(board, line.moves[:2])
    first = chess.Move.from_uci(line.moves[0])
    reply = chess.Move.from_uci(line.moves[1])
    if boards[1].is_capture(reply) or boards[2].is_check():
        return True
    return reply.from_square in _targets(boards[1], first.to_square)


def _compensation(c: Comparison, board: chess.Board, branch: Branch, en: bool) -> str | None:
    """When the best line ends with less material: why it is still best, by the engine's verdict (compensation),
    or the least loss of the compared lines."""
    line = branch.line
    change = line.end - line.start
    if not line.settled or change >= 0:
        return None
    if branch.facts.get("draw"):
        return f"It’s still the best move: {_state(branch, en)}." if en else \
            f"Přesto je to nejlepší tah: {_state(branch, en)}."
    if RANK[branch.facts["outcome"]] >= 0:
        end = _boards(board, line.moves)[-1]
        effects = [e for e in insight.effects(board, end) if e.side == c.mover]
        told = positional.describe(effects, c.mover, en, limit=1, actual=False)
        state = _state(branch, en, engine=True)
        base = (f"It’s still the best move: {state}, and you have compensation for the material." if en else
                f"Přesto je to nejlepší tah: {state} a za materiál máš náhradu.")
        return f"{base} {told}" if told else base
    others = [b.line.end - b.line.start for b in c.branches
              if b is not branch and b.line.settled and b.line.reason != "mate"]
    if others and all(o < change for o in others):
        return ("You lose material in every line compared here, and the least in this one." if en else
                "Materiál ztratíš ve všech porovnaných variantách, v téhle nejméně.")
    return ("It’s still the best move: according to the engine, the other moves turn out even worse." if en else
            "Přesto je to nejlepší tah: ostatní tahy dopadnou podle počítače ještě hůř.")


def _alternatives(c: Comparison, board: chess.Board, en: bool) -> str:
    names = [move_name(board, a["uci"], en) for a in c.alternatives[:2]]
    if en:
        if len(names) == 1:
            return f"{_cap(names[0][0])} is almost as good."
        return f"{_cap(names[0][0])} and {names[1][0]} are almost as good."
    if len(names) == 1:
        text, gender = names[0]
        adj = {"m": "dobrý", "f": "dobrá", "n": "dobré"}[gender]
        return f"Skoro stejně {adj} je i {text}."
    return f"Skoro stejně dobré jsou i {names[0][0]} a {names[1][0]}."


def _pick(parts: list[tuple[int, str]], limit: int) -> str:
    """The most important parts (a part may hold sentences that only make sense together) that fit in ``limit``
    sentences, in their original order."""
    chosen, used = [], 0
    for i in sorted(range(len(parts)), key=lambda i: (parts[i][0], i)):
        size = len(formulate.sentences(parts[i][1]))
        if used + size <= limit:
            chosen.append(i)
            used += size
    return " ".join(parts[i][1] for i in sorted(chosen))


def _other_text(c: Comparison, board: chess.Board, branch: Branch, en: bool) -> str:
    """The try or the game move: a move of the plan played too early, the opponent's answer, the material and what
    it gives away against the best move (its evaluation when material alone misleads or the line is open)."""
    line = branch.line
    best = c.branch("best")
    parts: list[tuple[int, str]] = []
    ordered = c.order is not None and c.order["uci"] == branch.uci
    if ordered:
        n = c.order["index"] // 2 + 1
        name = move_name(board, branch.uci, en)[0]
        parts.append((0, f"{_cap(name)} is part of the plan, but later: in the best line it is your "
                         f"{ORDINALS_EN.get(n, f'{n}th')} move." if en else
                         f"{_cap(name)} k plánu patří, ale až později: v nejlepší variantě je to tvůj {n}. tah."))
    if "played" in branch.roles and "attempt" not in branch.roles:
        lead = ("Po tahu z partie soupeř", "after your game move,")
    elif "tempting" in branch.roles and "attempt" not in branch.roles:
        lead = ("Po lákavém tahu soupeř", "after the tempting move,")
    elif ordered:
        lead = ("Když ho zahraješ hned, soupeř", "if you play it right away,")
    else:
        lead = ("Po tomhle tahu soupeř", "after this move,")
    if len(line.moves) >= 2:
        after = _boards(board, line.moves[:1])[1]
        parts.append((1, _sentence(after, line.moves[1], False, en, lead[1] if en else lead[0], pawns=True)))
    contrast = (c.order or {}).get("contrast") if ordered else None
    if contrast:
        parts += _contrast_text(contrast, en)
    dropped = _dropped(c, branch)
    reference = best is not None and best.line.settled and best.line.reason != "mate"
    if line.reason == "mate":
        if len(line.moves) != 2:
            parts.append((2, _mate_text(board, line, en)))
    elif line.settled:
        concede = _concede(c, board, branch, en) if dropped else None
        if concede:
            parts.append((2, f"{concede}, {'but' if en else 'ale'} {_drop_text(c, branch, en, alone=False)}."))
        else:
            parts.append((2, _material(branch, board, en)))
            if dropped:
                parts.append((3, _drop_text(c, branch, en, alone=True)))
        if not dropped:
            parts += [(p + 2, s) for p, s in _dip_text(board, line, en)]
        if dropped:
            if reference and best.line.end - best.line.start > line.end - line.start:
                parts.append((4, "In the best line you keep more material." if en else
                              "V nejlepší variantě ti zůstane víc materiálu."))
        elif reference:
            versus = _versus(best, branch, en)
            if versus:
                parts.append((3, versus))
    else:
        parts.append((2, _drop_text(c, branch, en, alone=True) if dropped else
                      _cap(_state(branch, en, engine=True)) + "."))
    return _pick(parts, 5 if contrast else 4)


# Locative of Czech ordinals ("po tvém druhém tahu").
ORDINALS_LOC_CS = {1: "prvním", 2: "druhém", 3: "třetím", 4: "čtvrtém", 5: "pátém", 6: "šestém", 7: "sedmém",
                   8: "osmém"}


def _contrast_text(contrast: dict, en: bool) -> list[tuple[int, str]]:
    """The board facts of a move played too early: the square the opponent's answer goes to is taken (or blocked)
    at that moment of the best line, and what that answer protects in the tried line."""
    parts: list[tuple[int, str]] = []
    kind = chess.PIECE_NAMES.index(contrast["piece"])
    square = contrast["square"]
    covers = contrast.get("covers")
    if covers:
        guarded = chess.PIECE_NAMES.index(covers["piece"])
        parts.append((2, f"From {square}, the {NAMES_EN[kind]} then protects the {NAMES_EN[guarded]} on "
                         f"{covers['square']}." if en else
                      f"{_cap(claims.CS[kind][0])} z {square} pak kryje {claims.CS[guarded][1]} na "
                      f"{covers['square']}."))
    if contrast["kind"] == "occupied":
        by = chess.PIECE_NAMES.index(contrast["by"])
        n = contrast["after"]
        if en:
            go = "retreat" if contrast["retreat"] else "go"
            parts.append((1, f"In the best line, your opponent moves the {NAMES_EN[by]} to {square} after your "
                             f"{ORDINALS_EN.get(n, f'{n}th')} move, so the {NAMES_EN[kind]} can no longer {go} "
                             f"there."))
        else:
            when = f"po tvém {ORDINALS_LOC_CS[n]} tahu" if n in ORDINALS_LOC_CS else f"po tvém {n}. tahu"
            go = "ustoupit nemůže" if contrast["retreat"] else "nemůže"
            parts.append((1, f"V nejlepší variantě soupeř {when} táhne {INSTR[by]} na {square}, takže "
                             f"{claims.CS[kind][0]} tam pak už {go}."))
    elif contrast["kind"] == "blocked":
        by = chess.PIECE_NAMES.index(contrast["by"])
        if en:
            owner = "your" if contrast["mine"] else "the opponent’s"
            parts.append((1, f"In the best line, {owner} {NAMES_EN[by]} on {contrast['at']} is in the way, so the "
                             f"{NAMES_EN[kind]} can no longer get to {square}."))
        else:
            male = claims.CS[by][4] == "m"
            owner = ("tvůj" if male else "tvoje") if contrast["mine"] else ("soupeřův" if male else "soupeřova")
            parts.append((1, f"V nejlepší variantě stojí v cestě {owner} {claims.CS[by][0]} na {contrast['at']}, "
                             f"takže se {claims.CS[kind][0]} na {square} už nedostane."))
    return parts


def _versus(best: Branch, branch: Branch, en: bool) -> str | None:
    mine, theirs = branch.line.end - branch.line.start, best.line.end - best.line.start
    cls = branch.cls or "mistake"
    if mine >= theirs and cls not in BAD:
        return None
    rated = (f"the engine rates the move as {CLS_EN.get(cls, CLS_EN['mistake'])}" if en else
             f"počítač tah hodnotí jako {CLS_CS.get(cls, CLS_CS['mistake'])}")
    if mine < theirs:
        return "In the best line you keep more material." if en else "V nejlepší variantě ti zůstane víc materiálu."
    if mine > theirs:
        return (f"You keep more material here than in the best line, but {rated}." if en else
                f"Materiálu ti tu sice zůstane víc než v nejlepší variantě, ale {rated}.")
    return (f"Material ends the same as in the best line, but {rated}." if en else
            f"Materiálně to dopadne stejně jako v nejlepší variantě, ale {rated}.")


TIPS = {
    "order_forcing": ("Na pořadí tahů záleží: nejdřív hledej tahy, které něco napadají nebo dávají šach, klidné tahy "
                      "zahraj až potom.",
                      "Move order matters: first look for moves that attack something or give check, and play the "
                      "quiet moves after."),
    "order": ("Na pořadí tahů záleží: u každého tahu z plánu si zkontroluj, jak ti soupeř může hned odpovědět.",
              "Move order matters: for every move of your plan, check how your opponent can answer it right away."),
    "order_square": ("Na pořadí tahů záleží: sleduj, kam můžou napadené figury ustoupit – ve správném pořadí si "
                     "soupeřovy figury navzájem zaberou pole.",
                     "Move order matters: watch where attacked pieces can retreat – in the right order, your "
                     "opponent’s pieces take each other’s squares."),
    "missed_mate": ("Před každým tahem projdi všechny šachy a braní – může mezi nimi být mat.",
                    "Before every move, go through all checks and captures – one of them may lead to mate."),
    "greedy": ("Materiál navíc nestojí za ztrátu výhody – než něco sebereš, zkontroluj, co tím dostane soupeř.",
               "Extra material isn’t worth losing your advantage – before you grab something, check what your "
               "opponent gets in return."),
    "stop_pawn": ("Hlídej soupeřovy volné pěšce: před každým tahem spočítej, jestli je ještě stihneš zastavit.",
                  "Watch your opponent’s passed pawns: before every move, count whether you can still stop them."),
    "race": ("V koncovce spočítej, jestli soupeřův král stihne tvého volného pěšce zastavit.",
             "In the endgame, count whether the opponent’s king can still catch your passed pawn."),
    "blunder": ("Před každým tahem se zeptej: co mi soupeř může vzít nebo napadnout?",
                "Before every move, ask yourself: what can my opponent take or attack next?"),
    "deflection": ("Když soupeřova figura hlídá něco cenného, zkus ji odlákat – klidně i obětí.",
                   "When an enemy piece guards something valuable, try to lure it away – even with a sacrifice."),
    "sacrifice": ("Hledej i tahy, kde něco obětuješ: oběť se vyplatí, když hned potom získáš víc.",
                  "Look at moves that give something up too: a sacrifice pays off when you win more right after."),
    "temporary": ("Když v nějaké variantě přijdeš o materiál, dopočítej ji do konce – někdy se ti vrátí.",
                  "When a line loses material, follow it to the end – sometimes the material comes back."),
    "mate": ("Vždycky nejdřív zkontroluj šachy a možný mat.", "Always check the checks and possible mates first."),
    "fork": ("Hledej tahy, které napadnou dvě figury najednou.", "Look for moves that attack two pieces at once."),
    "win": ("Před tahem se podívej, jestli soupeř nenechal nějakou figuru bez ochrany.",
            "Before you move, check whether your opponent left a piece unprotected."),
    "save": ("Před každým tahem zkontroluj, jestli nemáš napadenou figuru.",
             "Before every move, check whether one of your pieces is under attack."),
    "defend": ("Než začneš s vlastním plánem, zjisti, čím ti soupeř hrozí.",
               "Before your own plan, find out what your opponent threatens."),
    "check": ("Prohlédni si všechny šachy, které můžeš dát.", "Look at every check you can give."),
    "threat": ("Hledej tahy s hrozbou – soupeř na ně musí reagovat.",
               "Look for moves with a threat – your opponent has to react to them."),
    "promote": ("Pěšec blízko proměny je silná zbraň – počítej s ním.",
                "A pawn close to promotion is a strong weapon – count on it."),
    "quiet": ("Když nic nevisí, zlepši figuru, která stojí nejhůř.",
              "When nothing is hanging, improve your worst-placed piece."),
}
MOTIF_TIPS = {"mate": "mate", "mate_attack": "mate", "fork": "fork", "fork_check": "fork", "win_piece": "win",
              "capture": "win", "win_material": "win", "save_piece": "save", "defend_mate": "defend",
              "check": "check", "check_win": "check", "discovered_check": "check", "attack_queen": "threat",
              "attack_piece": "threat", "pin": "threat", "promote": "promote"}
FORCING = {"mate", "mate_attack", "fork", "fork_check", "check", "check_win", "discovered_check", "attack_queen",
           "attack_piece", "pin", "win_piece"}


def _greedy(c: Comparison, branch: Branch) -> bool:
    """The branch grabs material with its first move, about as much as the best line wins, yet falls to a lower
    category: the material does not explain the difference, what the opponent gets for it does."""
    if not _dropped(c, branch) or not branch.line.settled or not (branch.facts.get("first") or {}).get("capture"):
        return False
    change = branch.line.end - branch.line.start
    best = c.branch("best").line
    if change <= 0:
        return False
    return best.reason == "mate" or not best.settled or best.end - best.start - change <= 1


def _passed_push(board: chess.Board, uci: str) -> bool:
    """``uci`` moves a pawn that no enemy pawn can block or take on its way to promotion."""
    move = chess.Move.from_uci(uci)
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    file, rank = chess.square_file(move.to_square), chess.square_rank(move.to_square)
    ahead = (lambda r: r > rank) if board.turn == chess.WHITE else (lambda r: r < rank)
    return not any(abs(chess.square_file(sq) - file) <= 1 and ahead(chess.square_rank(sq))
                   for sq in board.pieces(chess.PAWN, not board.turn))


def _tip(c: Comparison) -> str:
    """The tip that follows from the difference the explanation shows, the most specific one first."""
    best = c.branch("best")
    board = chess.Board(c.fen)
    motif = (best.facts.get("idea") or {}).get("motif") if best else None
    if c.order is not None:
        contrast = c.order.get("contrast") or {}
        if contrast.get("kind") == "occupied" and contrast.get("retreat"):
            return "order_square"
        tried = c.branch(c.order["roles"][0])
        forcing = (tried.facts.get("first") or {}) if tried else {}
        return "order_forcing" if motif in FORCING and not (forcing.get("check") or forcing.get("targets")) \
            else "order"
    others = [b for b in c.branches if "best" not in b.roles]
    if best and best.facts["outcome"] == "mate" and any(b.facts["outcome"] != "mate" for b in others):
        return "missed_mate"
    if any(b.facts["outcome"] == "mated" for b in others):
        return "defend"
    dip = (best.facts.get("dip") or {}) if best else {}
    if dip.get("deflection"):
        return "deflection"
    if any(_greedy(c, b) for b in others):
        return "greedy"
    if any(not p["mine"] for b in others for p in b.facts["promotions"]):
        return "stop_pawn"
    pushed = best is not None and any(_dropped(c, b) for b in others) and _passed_push(board, best.uci)
    if best and (pushed or any(p["mine"] for p in best.facts["promotions"])):
        them = not board.turn
        bare = not board.occupied_co[them] & ~(board.pawns | board.kings)
        return "race" if bare else "promote"
    for b in others:
        reply = b.facts.get("reply") or {}
        if reply.get("capture") and b.line.settled and b.line.end < b.line.start:
            return "blunder"
    if dip.get("kind") == "payoff":
        return "sacrifice"
    if best and best.facts.get("material", {}).get("temporary"):
        return "temporary"
    first = (best.facts.get("first") or {}) if best else {}
    if first.get("check") and first.get("targets"):
        return "fork"
    return MOTIF_TIPS.get(motif or "", "quiet")


def _headline(c: Comparison, board: chess.Board, en: bool) -> tuple[str, str]:
    best = c.branch("best")
    name = move_name(board, best.uci, en)[0]
    attempt = c.branch("attempt") if c.attempt else None
    if attempt is None:
        return "reveal", (f"The best move is {name}." if en else f"Nejlepší je {name}.")
    if "best" in attempt.roles:
        return "best", (f"Exactly! {_cap(name)} is the best move." if en else f"Přesně tak! {_cap(name)} je nejlepší.")
    if c.order is not None and c.order["uci"] == attempt.uci and attempt.cls in BAD:
        return "order", (f"Right idea, wrong order: start with {name}." if en else
                         f"Správný nápad, ale ve špatném pořadí: nejdřív {name}.")
    if attempt.cls not in BAD:
        close = any(a["uci"] == attempt.uci for a in c.alternatives)
        if close:
            return "good", ("Well done – almost as good as the best move." if en else
                            "Výborně – skoro stejně dobré jako nejlepší tah.")
        return "good", (f"A good move. Even better is {name}." if en else f"Dobrý tah. Ještě lepší je {name}.")
    if "played" in attempt.roles:
        return "repeat", (f"You repeated the move from your game. The best move is {name}." if en else
                          f"Zopakoval jsi tah z partie. Nejlepší je {name}.")
    return "better", (f"The best move is {name}." if en else f"Nejlepší je {name}.")


LABELS = {"best": ("Nejlepší pokračování", "Best line"), "attempt": ("Po tvém tahu", "After your move"),
          "played": ("Tah z partie", "Your game move"), "tempting": ("Lákavý tah", "Tempting move")}


def good_start(plies: int, lang: str) -> str:
    """The player's correct moves before a wrong one (``plies`` counts the opponent's replies too)."""
    n = max(1, plies // 2)
    if lang == "en":
        if n == 1:
            return "Your first move was right."
        return f"Your first {({2: 'two', 3: 'three', 4: 'four'}).get(n, str(n))} moves were right."
    if n == 1:
        return "První tah máš správně."
    if n <= 4:
        return f"První {({2: 'dva', 3: 'tři', 4: 'čtyři'})[n]} tahy máš správně."
    return f"Prvních {n} tahů máš správně."


def late_headline(c: Comparison, rendered: dict, plies: int, lang: str) -> str:
    """The headline after a good start: the right moves so far, then what was best at the moment it went wrong."""
    en = lang == "en"
    if rendered["kind"] in ("reveal", "better"):
        name = move_name(chess.Board(c.fen), c.branch("best").uci, en)[0]
        rest = f"Then the best move is {name}." if en else f"Pak je nejlepší {name}."
    else:
        rest = rendered["headline"]
    return f"{good_start(plies, lang)} {rest}"


def render(c: Comparison, lang: str, vid: str = "explain") -> dict:
    """The explanation in ``lang``: a headline, one text and one shown line per branch, a tip for next time."""
    en = lang == "en"
    board = chess.Board(c.fen)
    kind, headline = _headline(c, board, en)
    out_branches = []
    for b in c.branches:
        text = _best_text(c, board, b, en) if "best" in b.roles else _other_text(c, board, b, en)
        line = b.line
        out_branches.append({
            "role": b.role, "roles": b.roles, "uci": b.uci, "san": b.san, "cls": b.cls,
            "text": text,
            "line": variant(f"{vid}-{b.role}", LABELS[b.role][1 if en else 0], c.fen, line.full, line.full_san,
                            limit=line.n),
            "material": dict(b.facts["material"]), "outcome": b.facts["outcome"],
            "reason": line.reason, "settled": line.settled, "extended": line.extended,
        })
    tip = TIPS[_tip(c)][1 if en else 0]
    return {"v": VERSION, "lang": "en" if en else "cs", "kind": kind, "headline": headline,
            "branches": out_branches, "alternatives": list(c.alternatives), "tip": tip, "polished": False}


NO_ENGINE = ("Řešení se nepodařilo ověřit počítačem, proto vidíš variantu z databáze úloh bez jeho hodnocení.",
             "The engine hasn’t confirmed this line, so you’re seeing the database solution without an evaluation.")


def plain(fen: str, solution: list[str], lang: str, attempt: str | None = None, vid: str = "explain") -> dict:
    """The explanation without the engines: the puzzle database's own solution told from the board alone (its moves,
    the material, a mate on the board), never an evaluation or a verdict; the player's wrong move is only named,
    since nobody has checked how the opponent would answer it. Same shape as ``render``."""
    en = lang == "en"
    board = chess.Board(fen)
    line = cut(board, solution, keep=len(solution))
    if not line.moves:
        raise ValueError("no legal solution")
    best = Branch("best", ["best"], line.moves[0], line.san[0], {}, 0.5, 0.0, None, line)
    best.facts = _branch_facts(board, best)
    parts: list[tuple[int, str]] = [(0, _sentence(board, line.moves[0], True, en))]
    if line.reason == "mate":
        told = _mating(board, line, en) if len(line.moves) % 2 else _mate_text(board, line, en)
        if told:
            parts.append((1, told))
    else:
        dip = _dip_text(board, line, en, best=True)
        parts += dip
        if not dip and len(line.moves) >= 2 and _reply_matters(board, line):
            after = _boards(board, line.moves[:1])[1]
            parts.append((2, _sentence(after, line.moves[1], False, en, "in reply," if en else "Soupeř na to")))
        if line.settled:
            parts.append((1, _material(best, board, en)))
    parts.append((0, NO_ENGINE[1 if en else 0]))
    name = move_name(board, line.moves[0], en)[0]
    out_branches = [{
        "role": "best", "roles": ["best"], "uci": best.uci, "san": best.san, "cls": None, "text": _pick(parts, 5),
        "line": variant(f"{vid}-solution", "Puzzle solution" if en else "Řešení úlohy", fen, line.full, line.full_san,
                        limit=line.n),
        "material": dict(best.facts["material"]), "outcome": None, "reason": line.reason, "settled": line.settled,
        "extended": 0,
    }]
    tried = chess.Move.from_uci(attempt) if attempt else None
    if tried is not None and tried in board.legal_moves and attempt != line.moves[0]:
        tried_name = move_name(board, attempt, en)[0]
        start = balance(board, board.turn)
        out_branches.append({
            "role": "attempt", "roles": ["attempt"], "uci": attempt, "san": board.san(tried), "cls": None,
            "text": (f"{_cap(tried_name)} wasn’t the puzzle’s solution. There’s no verified reply to show right now."
                     if en else f"{_cap(tried_name)} nebyl řešením úlohy. Ověřenou odpověď soupeře teď nemám."),
            "line": variant(f"{vid}-attempt", LABELS["attempt"][1 if en else 0], fen, [attempt], [board.san(tried)],
                            limit=1),
            "material": {"start": start, "end": start, "low": start, "high": start, "change": 0, "temporary": False},
            "outcome": None, "reason": "end", "settled": False, "extended": 0,
        })
    deflected = (best.facts["dip"] or {}).get("deflection")
    tip = TIPS["deflection" if deflected else MOTIF_TIPS.get(best.facts["idea"]["motif"], "quiet")][1 if en else 0]
    headline = (f"The puzzle’s solution is {name}." if en else f"Řešení úlohy je {name}.")
    return {"v": VERSION, "lang": "en" if en else "cs", "kind": "reveal", "headline": headline,
            "branches": out_branches, "alternatives": [], "tip": tip, "polished": False, "engine": False}


# ---------------------------------------------------------------------------------------------- polishing

def _context(c: Comparison, role: str, en: bool) -> list[str]:
    side = ("You play White." if c.mover == chess.WHITE else "You play Black.") if en else \
        ("Hraješ bílými." if c.mover == chess.WHITE else "Hraješ černými.")
    what = {"best": ("Varianta nejlepšího tahu.", "The line of the best move."),
            "attempt": ("Varianta po tvém tahu.", "The line after your move."),
            "played": ("Varianta po tahu z partie.", "The line after your game move."),
            "tempting": ("Varianta po lákavém tahu.", "The line after the tempting move.")}[role]
    return [side, what[1 if en else 0]]


async def polish(llm, c: Comparison, rendered: dict, lang: str) -> dict:
    """Let the language model join each branch text into smoother sentences, validated against its facts; any text
    it cannot ground stays as built. Bounded by ``POLISH_TIMEOUT_S``."""
    if llm is None or not getattr(llm, "enabled", True):
        return rendered
    en = lang == "en"
    groups = []
    for b in rendered["branches"]:
        parts = formulate.sentences(b["text"])
        if len(parts) < 2:
            continue
        groups.append(formulate.group(b["role"], "move", b["text"], _context(c, b["role"], en), len(parts),
                                      must=list(range(len(parts)))))
    if not groups:
        return rendered
    try:
        async with asyncio.timeout(POLISH_TIMEOUT_S):
            result = await formulate.formulate(llm, groups, lang, tier="fast", max_tokens=1500,
                                               purpose="drill-explain")
    except Exception as exc:  # noqa: BLE001 - the built text is always a valid answer
        log.info("drill explanation not polished: %s", type(exc).__name__)
        return rendered
    if not result.formulated:
        return rendered
    out = {**rendered, "branches": [dict(b) for b in rendered["branches"]]}
    polished = False
    for b in out["branches"]:
        if b["role"] in result.formulated and keeps_roles(b["text"], result.texts[b["role"]]):
            b["text"] = result.texts[b["role"]]
            polished = True
    out["polished"] = polished
    return out


# Words that say whose move a branch text is about; a rewording must keep them so the game move, the tempting move
# and the try are never mixed up.
ROLE_MARKS = ("z partie", "game move", "lákav", "tempting")


def keeps_roles(built: str, text: str) -> bool:
    built, text = built.casefold(), text.casefold()
    return all(mark not in built or mark in text for mark in ROLE_MARKS)
