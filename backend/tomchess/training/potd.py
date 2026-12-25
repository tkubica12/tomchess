"""Position of the day: an optional 2-5 minute mini-lesson over one position of the bundled CC0 Lichess bank.

The pick prefers an instructive surprise: a move that players of the owner's strength are tempted to play (Maia-3)
and that Stockfish refutes, next to a solution that Stockfish confirms. Categories take turns (the player's own
weakness every other day), the rating target follows the player's independent results, and the choice is prepared
in the background: today's plan gets a cheap pick at once, the engines then rank a handful of candidates and the
best one replaces it until the player opens the position. Nothing here is invented: the prompt describes the
opponent's real last move and every explained line comes from the engines.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import date

import chess

from ..analysis.classify import ep, mate_for
from ..analysis.evaluate import line_dict
from . import hints
from .progress import MOTIF_THEMES
from .puzzles import Puzzle, PuzzleBank

log = logging.getLogger(__name__)

VERSION = 1
CANDIDATES = 10
POOL = 80
SPREAD = 150
PLIES_PREFERRED = 2
OFFSET_START = 50
OFFSET_MIN, OFFSET_MAX = 0, 250
OFFSET_SOLO, OFFSET_MISS = 40, -50
RECENT = 5
HISTORY_KEPT = 30
TEXTS_KEPT = 6
DEPTH = 14
STEP_S = 0.7
PREP_BUDGET_S = 25.0
WAIT_S = 6.0
READY_S = 30.0
MAX_LOSS = 0.08
MIN_GAP = 0.1
POISON_GAP = 0.2
ELO_RANGE = (600, 2400)
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}

# Categories and the Lichess themes that mark them; "poisoned" is computed from the position, "weakness" uses the
# player's own weak motif and "endgame" every *Endgame theme.
CATEGORY_THEMES = {
    "sacrifice": frozenset({"sacrifice"}),
    "defence": frozenset({"defensiveMove"}),
    "quiet": frozenset({"quietMove", "zugzwang"}),
    "double": frozenset({"fork", "discoveredAttack", "doubleCheck", "intermezzo", "skewer", "xRayAttack"}),
    "deflection": frozenset({"deflection", "attraction", "clearance", "interference", "capturingDefender"}),
}
VARIETY = ("sacrifice", "poisoned", "double", "defence", "quiet", "deflection", "endgame")
CATEGORIES = ("weakness",) + VARIETY


def is_endgame(themes: frozenset[str]) -> bool:
    return any(t == "endgame" or t.endswith("Endgame") for t in themes)


def start_board(p: Puzzle) -> chess.Board:
    """The position the player solves: the bank's FEN after the opponent's set-up move."""
    board = chess.Board(p.fen)
    board.push_uci(p.moves[0])
    return board


def baits(p: Puzzle) -> list[str]:
    """Captures other than the solution that look like free material (a piece, or an undefended pawn)."""
    board = start_board(p)
    out = []
    for move in board.legal_moves:
        if move.uci() == p.moves[1] or not board.is_capture(move) or board.is_en_passant(move):
            continue
        victim = board.piece_type_at(move.to_square)
        if victim is None:
            continue
        if VALUES[victim] >= 3 or not board.is_attacked_by(not board.turn, move.to_square):
            out.append(move.uci())
    return out


def matches(category: str, p: Puzzle, weak: frozenset[str] = frozenset()) -> bool:
    if p.plies < 1:
        return False
    if category == "weakness":
        return bool(p.themes & weak)
    if category == "endgame":
        return is_endgame(p.themes)
    if category == "poisoned":
        return bool(baits(p))
    return bool(p.themes & CATEGORY_THEMES[category])


def category_of(p: Puzzle) -> str | None:
    """The category a puzzle's own themes support, for a pick made outside its planned category (or a planned
    "poisoned" the engines did not confirm); None when no theme supports one (no theme is then named)."""
    for category in ("sacrifice", "double", "defence", "quiet", "deflection"):
        if p.themes & CATEGORY_THEMES[category]:
            return category
    return "endgame" if is_endgame(p.themes) else None


def shown_category(position: dict, p: Puzzle | None) -> str | None:
    """The theme the player is told: a planned "poisoned" only once Stockfish confirmed the tempting capture loses
    (otherwise what the puzzle's themes support)."""
    category = position.get("category")
    if category == "poisoned" and not (position.get("reason") or {}).get("poisoned"):
        return category_of(p) if p else None
    return category


# ------------------------------------------------------------------ history, rotation and difficulty


def state(doc: dict) -> dict:
    return doc.setdefault("potd", {"history": []})


def history(doc: dict) -> list[dict]:
    return (doc.get("potd") or {}).get("history") or []


def offset(doc: dict) -> int:
    """How far above the puzzle rating today's position aims: independent solutions raise it, a solution after a
    hint keeps it, a miss or a revealed solution lowers it; always a mild stretch."""
    results = [h["result"] for h in history(doc) if h.get("result")][-RECENT:]
    step = {"solved": OFFSET_SOLO, "hinted": 0, "failed": OFFSET_MISS}
    return max(OFFSET_MIN, min(OFFSET_MAX, OFFSET_START + sum(step.get(r, 0) for r in results)))


def target_rating(doc: dict, bank: PuzzleBank) -> int:
    rows = bank.all
    value = round(doc["puzzle"]["rating"] + offset(doc))
    return max(rows[0].rating, min(rows[-1].rating, value))


def rotation(doc: dict, today: str, weakness: bool) -> list[str]:
    """Categories in today's order of preference: the weakness on every other position, variety otherwise, the
    variety category used longest ago first (ties keep turns by the date)."""
    past = history(doc)
    used = {h["category"]: i for i, h in enumerate(past)}
    start = date.fromisoformat(today).toordinal() % len(VARIETY)
    turn = VARIETY[start:] + VARIETY[:start]
    variety = sorted(turn, key=lambda c: used.get(c, -1))
    if not weakness:
        return variety
    last = past[-1]["category"] if past else None
    return variety + ["weakness"] if last == "weakness" else ["weakness"] + variety


def candidates(bank: PuzzleBank, category: str, target: int, exclude: set[str], seed: str,
               weak: frozenset[str] = frozenset()) -> list[Puzzle]:
    """Up to ``CANDIDATES`` unseen puzzles of ``category`` near ``target``; longer solutions first."""
    if category == "weakness":
        themes = weak
    elif category == "endgame":
        themes = endgame_themes(bank)
    elif category == "poisoned":
        themes = None
    else:
        themes = CATEGORY_THEMES[category]
    if category != "poisoned" and not themes:
        return []
    pool = bank.pick(target, themes=themes, exclude=exclude, seed=seed, count=POOL, spread=SPREAD)
    pool.sort(key=lambda p: abs(p.rating - target))
    fit = [p for p in pool if p.id not in exclude and matches(category, p, weak)][:CANDIDATES * 2]
    longer = [p for p in fit if p.plies >= PLIES_PREFERRED]
    chosen = (longer + [p for p in fit if p.plies < PLIES_PREFERRED])[:CANDIDATES]
    return chosen


_ENDGAME: dict[int, frozenset[str]] = {}


def endgame_themes(bank: PuzzleBank) -> frozenset[str]:
    key = id(bank)
    if key not in _ENDGAME:
        _ENDGAME[key] = frozenset(t for p in bank.all for t in p.themes if t == "endgame" or t.endswith("Endgame"))
    return _ENDGAME[key]


def plan_position(bank: PuzzleBank, doc: dict, today: str, user_id: str, exclude: set[str],
                  weakness: str | None) -> dict | None:
    """Today's position chosen cheaply (themes and rating only), with the candidates the engines rank later."""
    weak = frozenset(MOTIF_THEMES.get(weakness, ())) if weakness else frozenset()
    target = target_rating(doc, bank)
    for category in rotation(doc, today, bool(weak)):
        found = candidates(bank, category, target, exclude, f"potd:{today}:{user_id}:{category}", weak)
        if found:
            return _position(found, category, weakness if category == "weakness" else None, target, offset(doc))
    return None


def plain_position(p: Puzzle, doc: dict, bank: PuzzleBank) -> dict:
    """A position outside the categories (when none has a candidate left)."""
    return _position([p], category_of(p), None, target_rating(doc, bank), offset(doc))


def _position(found: list[Puzzle], category: str, weakness: str | None, target: int, shift: int) -> dict:
    return {"v": VERSION, "id": found[0].id, "category": category, "weakness": weakness, "target": target,
            "offset": shift, "candidates": [p.id for p in found], "prepared": False, "opened": False, "result": None,
            "attempt": None, "tempting": None, "lines": None, "reason": None, "texts": {}}


def remember(doc: dict, today: str, position: dict) -> None:
    """Note today's category (once) so tomorrow's rotation moves on."""
    past = state(doc)["history"]
    if past and past[-1].get("day") == today:
        past[-1].update({"id": position["id"], "category": position["category"]})
        return
    past.append({"day": today, "id": position["id"], "category": position["category"], "result": None})
    del past[:-HISTORY_KEPT]


def record_result(doc: dict, today: str, result: str) -> None:
    for item in reversed(history(doc)):
        if item.get("day") == today:
            if item.get("result") is None:
                item["result"] = result
            return


# ------------------------------------------------------------------ the prompt


ACC_CS = {chess.PAWN: "tvého pěšce", chess.KNIGHT: "tvého jezdce", chess.BISHOP: "tvého střelce",
          chess.ROOK: "tvou věž", chess.QUEEN: "tvou dámu", chess.KING: "tvého krále"}
INSTR_CS = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
            chess.QUEEN: "dámou", chess.KING: "králem"}
PROMO_CS = {chess.QUEEN: "dámu", chess.ROOK: "věž", chess.BISHOP: "střelce", chess.KNIGHT: "jezdce"}
NAME_EN = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
           chess.QUEEN: "queen", chess.KING: "king"}
ASK = {"cs": "Jak odpovíš? Najdi nejlepší pokračování – první nápad nemusí být ten nejlepší.",
       "en": "How do you answer? Find the best continuation – your first idea may not be the best one."}


def _attacked(before: chess.Board, after: chess.Board, move: chess.Move) -> int | None:
    """The most valuable piece of the player (not a pawn or the king) the moved piece newly attacks when that is a
    real threat: a more valuable piece, or one left without a defender. A pinned piece threatens nothing off the line
    of its pin (it could not take without exposing its king)."""
    me = after.turn
    mover = after.piece_at(move.to_square)
    if mover is None:
        return None
    old = before.attacks(move.from_square)
    best = None
    for square in after.attacks(move.to_square):
        piece = after.piece_at(square)
        if piece is None or piece.color != me or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        if square in old and before.piece_at(move.from_square) == mover:
            continue
        if not hints._threatens(after, move.to_square, square):
            continue
        if VALUES[piece.piece_type] > VALUES[mover.piece_type] or not after.is_attacked_by(me, square):
            if best is None or VALUES[piece.piece_type] > VALUES[best]:
                best = piece.piece_type
    return best


def prompt_facts(p: Puzzle) -> dict:
    board = chess.Board(p.fen)
    move = chess.Move.from_uci(p.moves[0])
    piece = board.piece_type_at(move.from_square)
    victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    castle = board.is_castling(move)
    after = board.copy()
    after.push(move)
    facts = {"piece": chess.piece_symbol(piece), "to": chess.square_name(move.to_square),
             "from": chess.square_name(move.from_square), "castle": castle,
             "capture": None if castle or victim is None else chess.piece_symbol(victim),
             "promotion": chess.piece_symbol(move.promotion) if move.promotion else None,
             "check": after.is_check(), "attacks": None}
    if not facts["check"] and not castle:
        attacked = _attacked(board, after, move)
        facts["attacks"] = chess.piece_symbol(attacked) if attacked else None
    return facts


def prompt(p: Puzzle, lang: str) -> dict:
    """What just happened and the question, never the solution, its motif or the category."""
    f = prompt_facts(p)
    kind = lambda s: chess.PIECE_SYMBOLS.index(s) if s else None  # noqa: E731
    piece, victim, promo, attacks = kind(f["piece"]), kind(f["capture"]), kind(f["promotion"]), kind(f["attacks"])
    if lang == "en":
        if f["castle"]:
            lead = "Your opponent just castled"
        elif promo:
            lead = f"Your opponent just promoted a pawn on {f['to']} to a {NAME_EN[promo]}"
        elif victim:
            lead = f"Your opponent just took your {NAME_EN[victim]} on {f['to']} with their {NAME_EN[piece]}"
        else:
            lead = f"Your opponent just moved their {NAME_EN[piece]} to {f['to']}"
        if f["check"]:
            lead += ", giving check"
        elif attacks:
            lead += f", attacking your {NAME_EN[attacks]}"
    else:
        if f["castle"]:
            lead = "Soupeř právě udělal rošádu"
        elif promo:
            lead = f"Soupeř právě proměnil pěšce na {f['to']} v {PROMO_CS[promo]}"
        elif victim:
            lead = f"Soupeř právě vzal {ACC_CS[victim]} na {f['to']} {INSTR_CS[piece]}"
        else:
            lead = f"Soupeř právě táhl {INSTR_CS[piece]} na {f['to']}"
        if f["check"]:
            lead += " a dává ti šach"
        elif attacks:
            lead += f" a napadá {ACC_CS[attacks]}"
    return {"lead": lead + ".", "ask": ASK["en" if lang == "en" else "cs"]}


# ------------------------------------------------------------------ engine ranking


def _san_line(board: chess.Board, ucis: list[str]) -> list[str]:
    b = board.copy(stack=False)
    out = []
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        out.append(b.san(move))
        b.push(move)
    return out


def solution_line(board: chess.Board, own: list[str], sf: dict) -> dict:
    """The puzzle's own solution ``own`` from ``board`` as a line dict with Stockfish's score for its first move and,
    where Stockfish's line agrees with the puzzle, its continuation (the puzzle's moves otherwise)."""
    pv = own
    if sf.get("pv") and sf["pv"][:len(own)] == own:
        pv = sf["pv"]
    sans = _san_line(board, pv)
    pv = pv[:len(sans)]
    return {"uci": own[0], "san": sans[0], "pv": pv, "pvSan": sans, "cp": sf.get("cp"), "mate": sf.get("mate"),
            "wdl": list(sf.get("wdl") or [0, 1000, 0])}


async def verified_lines(engines, board: chess.Board, own: list[str]) -> list[dict] | None:
    """Stockfish's lines from ``board`` with the puzzle's solution ``own`` first, scored by Stockfish itself; None
    when Stockfish gives no line for the solution (it is then never presented as its verdict)."""
    top = await engines.deep_eval(board, depth=DEPTH, max_time_s=STEP_S, multipv=3)
    lines = [line_dict(board, t) for t in top if t.pv]
    if not lines or not own:
        return None
    sf = await _line_for(engines, board, lines, chess.Move.from_uci(own[0]))
    if sf is None:
        return None
    sol = solution_line(board, own, sf)
    return [sol] + [ln for ln in lines if ln["uci"] != sol["uci"]]


def maia_elo(rating: float) -> int:
    return int(max(ELO_RANGE[0], min(ELO_RANGE[1], round(rating / 100) * 100)))


def _gives_mate(board: chess.Board, move: chess.Move) -> bool:
    board.push(move)
    mate = board.is_checkmate()
    board.pop()
    return mate


async def _line_for(engines, board: chess.Board, lines: list[dict], move: chess.Move) -> dict | None:
    known = next((ln for ln in lines if ln["uci"] == move.uci()), None)
    if known:
        return known
    found = await engines.deep_eval(board, depth=DEPTH, max_time_s=STEP_S, multipv=1, root_moves=[move])
    return line_dict(board, found[0]) if found and found[0].pv else None


async def rank(engines, p: Puzzle, elo: int, category: str | None = None) -> dict | None:
    """How instructive ``p`` is for a player of ``elo``; None when Stockfish does not confirm the solution.

    The tempting move is the most likely move of players of that strength (Maia-3) other than the solution that
    Stockfish shows to be clearly worse; the score grows with that gap, with the tempting move's probability and
    with how unlikely the solution is for them, and a little with a longer solution.
    """
    board = start_board(p)
    color = "white" if board.turn == chess.WHITE else "black"
    solution = chess.Move.from_uci(p.moves[1])
    stored = await verified_lines(engines, board, list(p.moves[1:]))
    if stored is None:
        return None
    sol = stored[0]
    best_ep = max(ep(ln, color) for ln in stored)
    sol_ep = ep(sol, color)
    if best_ep - sol_ep > MAX_LOSS and not mate_for(sol, color):
        return None
    lines = stored[1:]
    human = await engines.human_moves(board, elo, k=5)
    probs = {m.uci(): float(pr) for m, pr in human}
    p_sol = probs.get(solution.uci(), 0.0)
    tempting = None
    checked = 0
    for move, prob in human:
        if move == solution or _gives_mate(board, move):
            continue
        if checked >= 2:
            break
        checked += 1
        line = await _line_for(engines, board, lines, move)
        if line is None:
            continue
        gap = sol_ep - ep(line, color)
        if gap >= MIN_GAP:
            tempting = {"uci": move.uci(), "san": board.san(move), "prob": round(prob, 3), "line": line,
                        "gap": round(gap, 3), "capture": board.is_capture(move)}
            break
    extra = 0.05 * min(2, max(0, p.plies - 1))
    if tempting is None:
        return {"id": p.id, "score": round(0.01 + extra * 0.2, 4), "tempting": None, "lines": stored,
                "poisoned": False, "reason": {"solutionProb": round(p_sol, 3), "temptingProb": None, "gap": None}}
    poisoned = tempting["capture"] and tempting["gap"] >= POISON_GAP
    score = tempting["gap"] * (0.5 + tempting["prob"]) * (1 - 0.5 * p_sol) + extra
    if poisoned:
        score += 0.2 if category == "poisoned" else 0.05
    elif category == "poisoned":
        score *= 0.3
    return {"id": p.id, "score": round(score, 4), "tempting": tempting, "lines": stored, "poisoned": poisoned,
            "reason": {"solutionProb": round(p_sol, 3), "temptingProb": tempting["prob"], "gap": tempting["gap"],
                       "tempting": tempting["san"]}}


def apply_rank(position: dict, ranked: dict, category: str | None = None) -> None:
    position.update({"id": ranked["id"], "prepared": True, "tempting": ranked["tempting"], "lines": ranked["lines"],
                     "reason": {**ranked["reason"], "score": ranked["score"], "poisoned": ranked["poisoned"]},
                     "texts": {}})
    if category:
        position["category"] = category


class PositionOfDay:
    """Background preparation of today's position: one task per player and day, the best candidate so far kept so
    an early visit can still use it."""

    def __init__(self, store, engines, bank: PuzzleBank, clock: Callable[[], float] = time.monotonic):
        self.store = store
        self.engines = engines
        self.bank = bank
        self.clock = clock
        self._tasks: dict[str, asyncio.Task] = {}
        self._best: dict[str, dict] = {}

    def _key(self, user_id: str, day: str) -> str:
        return f"{user_id}:{day}"

    def schedule(self, user_id: str, day: str) -> None:
        key = self._key(user_id, day)
        task = self._tasks.get(key)
        if task is not None and not task.done():
            return
        for old in [k for k, t in self._tasks.items() if t.done()]:
            self._tasks.pop(old, None)
            self._best.pop(old, None)
        try:
            self._tasks[key] = asyncio.get_running_loop().create_task(self._prepare(user_id, day))
        except RuntimeError:
            return

    async def _prepare(self, user_id: str, day: str) -> None:
        key = self._key(user_id, day)
        try:
            doc = await self.store.load(user_id)
            plan = doc.get("daily") or {}
            position = plan.get("position")
            if plan.get("day") != day or not position or position.get("prepared") or position.get("opened"):
                return
            if not await self.engines.ensure_ready(timeout=READY_S):
                return
            elo = maia_elo(doc["puzzle"]["rating"])
            deadline = self.clock() + PREP_BUDGET_S
            best: dict | None = None
            for pid in position["candidates"]:
                if self.clock() > deadline:
                    break
                p = self.bank.get(pid)
                if p is None:
                    continue
                try:
                    ranked = await rank(self.engines, p, elo, position["category"])
                except Exception:  # noqa: BLE001 - one bad candidate never stops the others
                    log.warning("position of the day: ranking %s failed", pid, exc_info=True)
                    continue
                if ranked and (best is None or ranked["score"] > best["score"]):
                    best = ranked
                    self._best[key] = best
                await asyncio.sleep(0)
            if best is not None:
                await self.commit(user_id, day, best)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the cheap pick stays
            log.warning("position of the day: preparation failed", exc_info=True)

    async def commit(self, user_id: str, day: str, ranked: dict, opened: bool = False) -> dict:
        """Store a ranked candidate unless the player already started today's position."""

        def fn(doc: dict):
            plan = doc.get("daily")
            position = (plan or {}).get("position")
            if not plan or plan["day"] != day or not position:
                return False, None
            changed = False
            started = position.get("opened") or plan.get("dailyPuzzleDone") \
                or self.store.hint_level(doc, f"puzzle:{position['id']}") > 0
            if not started and not position.get("prepared"):
                category = position["category"]
                if category == "poisoned" and not ranked["poisoned"]:
                    p = self.bank.get(ranked["id"])
                    category = category_of(p) if p else category
                apply_rank(position, ranked, category if category != position["category"] else None)
                plan["dailyPuzzle"] = position["id"]
                remember(doc, day, position)
                changed = True
            if opened and not position.get("opened"):
                position["opened"] = changed = True
            return changed, None

        doc, _ = await self.store.update(user_id, fn)
        return doc

    async def open(self, user_id: str, day: str, wait_s: float = WAIT_S) -> dict:
        """Today's position, fixed from now on: waits a little for the preparation, then takes the best candidate
        ranked so far (or the cheap pick)."""
        key = self._key(user_id, day)
        doc = await self.store.load(user_id)
        position = ((doc.get("daily") or {}).get("position")) or {}
        if position.get("opened"):
            return doc
        task = self._tasks.get(key)
        if task is None and not position.get("prepared"):
            self.schedule(user_id, day)
            task = self._tasks.get(key)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), wait_s)
            except asyncio.TimeoutError:
                task.cancel()
            except Exception:  # noqa: BLE001 - the cheap pick stays
                pass
        best = self._best.get(key)
        if best is not None:
            return await self.commit(user_id, day, best, opened=True)

        def fn(fresh: dict):
            pos = ((fresh.get("daily") or {}).get("position"))
            if not pos or pos.get("opened") or fresh["daily"]["day"] != day:
                return False, None
            pos["opened"] = True
            return True, None

        doc, _ = await self.store.update(user_id, fn)
        return doc

    async def close(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        for task in self._tasks.values():
            try:
                await task
            except BaseException:  # noqa: BLE001 - shutting down
                pass
        self._tasks.clear()
