"""Training API (stage 3b): daily training, own-mistake drills, puzzles, puzzle rush and progress."""

from __future__ import annotations

import logging
import uuid
from collections import OrderedDict

import chess
from types import SimpleNamespace

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field

from ..analysis.grade import grade_move, move_line, parse_move
from ..auth import SessionUser, require_user
from ..coach.study import CoachError
from ..games.service import GameError
from ..i18n import account_lang
from ..learning import stats as gamestats
from ..storage import Conflict, NotFound
from . import drills as drill_cards
from . import explain, hints
from . import potd
from .progress import (MOTIF_THEMES, ProgressStore, motif_training, previous_day, public_progress, public_rating,
                       puzzle_motif)
from .puzzles import PuzzleBank, board_after, check_move, view

DAILY_DRILLS = 5
DAILY_PUZZLES = 5
DUE_LISTED = 20
RUSH_MINUTES = (3, 5)
RUSH_START = 500
RUSH_STEP = 50
RUSH_STRIKES = 3
RUSH_GRACE_MS = 2_000
RUSH_TTL_S = 2 * 86_400
DAY_MS = 86_400_000
PUZZLE_WEAK_RATE = 0.6
DAILY_STRETCH = 50
RECENT_LINES = 128
TEACH_LINES = 8
TEACH_TEXTS = 6
EXPLAIN_READY_S = 5

log = logging.getLogger(__name__)


class AttemptIn(BaseModel):
    uci: str = Field(min_length=4, max_length=5)


class ExplainIn(BaseModel):
    """The tried move to explain; none after "Show solution"."""
    uci: str | None = Field(default=None, min_length=4, max_length=5)


class PuzzleMoveIn(BaseModel):
    moves: list[str] = Field(default_factory=list, max_length=40)
    uci: str = Field(min_length=4, max_length=5)
    mode: str = Field(default="training", pattern="^(training|daily|rush)$")
    rushId: str | None = Field(default=None, max_length=64)


class RushIn(BaseModel):
    minutes: int


class HintIn(BaseModel):
    level: int = Field(default=1, ge=1, le=hints.LEVELS)


class PuzzleHintIn(BaseModel):
    """A hint or the solution for the player's next move; ``moves`` as in ``PuzzleMoveIn``. Never in a rush."""
    moves: list[str] = Field(default_factory=list, max_length=40)
    level: int = Field(default=1, ge=1, le=hints.LEVELS)
    mode: str = Field(default="training", pattern="^(training|daily|lesson)$")


def merge_gains(gains: list[dict | None]) -> dict | None:
    """One toast for everything a single answer earned (e.g. the puzzle and the completed daily training)."""
    gains = [g for g in gains if g]
    if not gains:
        return None
    last = gains[-1]
    return {"amount": sum(g["amount"] for g in gains), "reason": last["reason"], "total": last["total"],
            "level": last["level"], "levelUp": any(g["levelUp"] for g in gains),
            "badges": [b for g in gains for b in g["badges"]]}


def register_training(app: FastAPI, repo, engines, store: ProgressStore, now,
                      bank: PuzzleBank | None = None, coach=None) -> SimpleNamespace:
    """Registers the routes; returns the puzzle bank, ``finish_puzzle`` for lesson puzzles and the position of the
    day (``position``, ``today_plan``) for its routes."""
    bank = bank or PuzzleBank()
    position_of_day = potd.PositionOfDay(store, engines, bank)
    # Lines of tried moves computed by Stockfish, so the explanation right after a try does not compute them again.
    recent: OrderedDict[tuple[str, str, str], dict] = OrderedDict()

    # ------------------------------------------------------------ daily plan

    def plan_public(plan: dict | None) -> dict | None:
        if not plan:
            return None
        public = {k: plan[k] for k in ("drills", "puzzles", "done", "complete", "dailyPuzzle", "dailyPuzzleDone")}
        # Position of the day: its category only once it is played (the prompt never gives it away).
        position = plan.get("position")
        done = plan["dailyPuzzleDone"]
        public["position"] = None if not position else {
            "category": potd.shown_category(position, bank.get(position["id"])) if done else None,
            "weakness": puzzle_motif(position.get("weakness")) if done else None,
            "result": position.get("result")}
        return {**public, "motif": puzzle_motif(plan["motif"])}

    def finish_plan_item(doc: dict, item_id: str, today: str) -> tuple[bool, list[dict | None]]:
        """Mark a daily-plan item done; completing the plan extends the streak and awards the daily XP."""
        plan = doc.get("daily")
        if not plan or plan["day"] != today or item_id not in plan["drills"] + plan["puzzles"] \
                or item_id in plan["done"]:
            return False, []
        plan["done"].append(item_id)
        if plan["complete"] or any(i not in plan["done"] for i in plan["drills"] + plan["puzzles"]):
            return True, []
        plan["complete"] = True
        store.complete_day(doc, today)
        return True, [store.apply(doc, f"daily:{today}", "daily", counters={"dailies": 1})]

    async def weak_motifs(user_id: str, doc: dict) -> list[tuple[str, float]]:
        """Puzzle motifs to train, weakest first.

        Recent mistakes in the player's own games weigh most (last 30 days twice the 30 days before); motifs of
        older games count a little, and a motif whose puzzles the player keeps failing on the first try is a
        weakness too, even before it shows in a game.
        """
        scores: dict[str, float] = {}
        stats, games = await gamestats.ensure_stats(repo, user_id)
        if stats:
            summary = gamestats.aggregate(stats, len(games), now())
            for row in summary["topMistakes"]:
                code = puzzle_motif(row["code"])
                if code:
                    scores[code] = scores.get(code, 0) + 2 * row["recent"] + row["previous"]
            for row in summary["motifs"]:
                code = puzzle_motif(row["code"])
                if code and row["rate"]["count"]:
                    scores[code] = scores.get(code, 0) + 0.25 * row["rate"]["count"]
        for row in motif_training(doc):
            recent = row["recent"]
            if recent["enough"] and recent["rate"] is not None and recent["rate"] < PUZZLE_WEAK_RATE:
                scores[row["code"]] = scores.get(row["code"], 0) + (PUZZLE_WEAK_RATE - recent["rate"]) * 10
        return sorted(scores.items(), key=lambda item: -item[1])

    def day_motif(doc: dict, ranked: list[tuple[str, float]], today: str) -> str | None:
        """The weakest motif; a close second (at least half as weak) takes turns with it day by day, so one
        weakness does not crowd out another real one."""
        if not ranked:
            return None
        before = doc.get("daily") or {}
        (top, score), second = ranked[0], ranked[1] if len(ranked) > 1 else None
        if second and second[1] * 2 >= score and before.get("day") == previous_day(today) \
                and puzzle_motif(before.get("motif")) == top:
            return second[0]
        return top

    async def upgrade_plan(user_id: str, doc: dict) -> dict:
        """Today's plan made before the position of the day (0.5): its daily puzzle becomes today's position under the
        same ID, so hints, the done mark, XP, streak and rating stay as they are. A day already played keeps an unknown
        result (nobody knows how it went); its lesson is told afresh. Safe to repeat."""
        plan = doc.get("daily") or {}
        p = bank.get(plan.get("dailyPuzzle") or "")
        if plan.get("position") or p is None:
            return doc
        today = plan["day"]

        def fn(fresh: dict):
            current = fresh.get("daily") or {}
            if current.get("day") != today or current.get("position") or current.get("dailyPuzzle") != p.id:
                return False, None
            position = potd.plain_position(p, fresh, bank)
            position["opened"] = bool(current.get("dailyPuzzleDone"))
            current["position"] = position
            potd.remember(fresh, today, position)
            return True, None

        doc, _ = await store.update(user_id, fn)
        if not (doc.get("daily") or {}).get("dailyPuzzleDone"):
            position_of_day.schedule(user_id, today)
        return doc

    async def ensure_plan(user_id: str, due: list[dict]) -> dict:
        today = store.today()
        doc = await store.load(user_id)
        if doc.get("daily") and doc["daily"]["day"] == today:
            return await upgrade_plan(user_id, doc)
        ranked = await weak_motifs(user_id, doc)
        motif = day_motif(doc, ranked, today)
        rating = doc["puzzle"]["rating"]
        seen = set(doc["seen"])
        themes = MOTIF_THEMES.get(motif) if motif else None
        puzzles = bank.pick(rating - 100, themes=themes, exclude=seen, seed=f"plan:{today}:{user_id}",
                            count=DAILY_PUZZLES)
        # The position of the day: a mini-lesson on another weakness or a rotating theme, prepared by the engines in
        # the background (a cheap pick right away, so the plan never waits for them).
        other = next((m for m, _ in ranked if m != motif), motif)
        position = potd.plan_position(bank, doc, today, user_id, seen | {p.id for p in puzzles}, other)
        if position is None:
            fallback = bank.pick(rating + DAILY_STRETCH, exclude=seen | {p.id for p in puzzles},
                                 seed=f"daily:{today}:{user_id}")
            position = potd.plain_position(fallback[0], doc, bank) if fallback else None
        # Own mistakes of today's weakness come first, then the longest waiting ones.
        drills = sorted(due, key=lambda c: (motif is None or motif not in {puzzle_motif(m) for m in c["motifs"]},
                                            c["due"]))
        plan = {"day": today, "drills": [c["id"] for c in drills[:DAILY_DRILLS]], "puzzles": [p.id for p in puzzles],
                "motif": motif, "done": [], "complete": False, "dailyPuzzle": position["id"] if position else None,
                "dailyPuzzleDone": False, "position": position}

        def fn(fresh: dict):
            if fresh.get("daily") and fresh["daily"]["day"] == today:
                return False, None
            fresh["daily"] = plan
            if position:
                potd.remember(fresh, today, position)
            return True, None

        doc, _ = await store.update(user_id, fn)
        if position:
            position_of_day.schedule(user_id, today)
        return doc

    # ------------------------------------------------------------ overview

    @app.get("/api/progress")
    async def progress(user: SessionUser = Depends(require_user)):
        return public_progress(await store.load(user.user_id), store.today())

    @app.get("/api/training")
    async def training(user: SessionUser = Depends(require_user)):
        await drill_cards.backfill(repo, store, user.user_id, now())
        cards = await repo.query(user.user_id, "drill")
        t = now()
        learning = [c for c in cards if c["status"] == "learning"]
        due = sorted((c for c in learning if c["due"] <= t), key=lambda c: c["due"])
        doc = await ensure_plan(user.user_id, due)
        today = store.today()
        return {
            "day": today,
            "daily": plan_public(doc.get("daily")),
            "dueDrills": [drill_cards.public(c) for c in due[:DUE_LISTED]],
            "drillCounts": {"due": len(due), "learning": len(learning),
                            "mastered": sum(1 for c in cards if c["status"] == "mastered")},
            "puzzleRating": public_rating(doc),
            "progress": public_progress(doc, today),
            "motifs": motif_training(doc),
            "rush": {"best3": doc["rush"].get("3"), "best5": doc["rush"].get("5")},
        }

    # ------------------------------------------------------------ drills

    async def load_card(user_id: str, card_id: str) -> tuple[dict, str]:
        try:
            return await drill_cards.load(repo, user_id, card_id)
        except NotFound:
            raise GameError(404, "not_found") from None

    @app.get("/api/drills/{card_id}")
    async def drill(card_id: str, user: SessionUser = Depends(require_user)):
        card, _ = await load_card(user.user_id, card_id)
        return drill_cards.public(card)

    def teach_of(card: dict) -> dict:
        """What the explanation stored on the card: lines extended or computed for it and its texts."""
        teach = card.get("teach")
        if not isinstance(teach, dict) or teach.get("v") != explain.VERSION:
            return {"v": explain.VERSION, "lines": {}, "texts": {}}
        return teach

    def drill_lines(card: dict) -> list[dict]:
        """The card's engine lines, best first, with the longer lines the explanation found for them."""
        extended = teach_of(card)["lines"]
        return [extended.get(ln["uci"], ln) for ln in card.get("lines") or []]

    def known_line(user_id: str, card: dict, uci: str) -> dict | None:
        found = next((ln for ln in drill_lines(card) if ln["uci"] == uci), None)
        return found or teach_of(card)["lines"].get(uci) or recent.get((user_id, card["id"], uci))

    def remember(user_id: str, card_id: str, line: dict) -> None:
        key = (user_id, card_id, line["uci"])
        recent[key] = line
        recent.move_to_end(key)
        while len(recent) > RECENT_LINES:
            recent.popitem(last=False)

    def drill_cut(board: chess.Board, pv: list[str]) -> int:
        return explain.plies(board, pv)

    @app.post("/api/drills/{card_id}/attempt")
    async def drill_attempt(card_id: str, body: AttemptIn, user: SessionUser = Depends(require_user)):
        card, etag = await load_card(user.user_id, card_id)
        board, move = parse_move(card["fen"], body.uci)
        lines = drill_lines(card)
        if not lines:
            raise GameError(503, "engines_not_ready")
        line = known_line(user.user_id, card, move.uci()) or await move_line(engines, board, lines, move)
        remember(user.user_id, card_id, line)
        result = await grade_move(engines, card["fen"], card["eval"], lines + [line], body.uci,
                                  f"drill-{card['ply']}", cut=drill_cut)
        return await finish_drill(user.user_id, card_id, card, etag, result, result["accepted"])

    async def finish_drill(user_id: str, card_id: str, card: dict, etag: str, result: dict, success: bool,
                           revealed: bool = False) -> dict:
        """Schedule the card and award XP; solved with a hint earns less and keeps the card on its step."""
        hinted = store.hint_level(await store.load(user_id), drill_cards.hint_key(card)) > 0
        due_before = card["due"]
        for _ in range(5):
            counted = drill_cards.schedule(card, success, now(), hinted=hinted)
            if not counted:
                break
            try:
                await repo.replace(card, etag)
                break
            except (Conflict, NotFound):
                card, etag = await load_card(user_id, card_id)
                due_before = card["due"]
        today = store.today()

        def fn(doc: dict):
            gains = []
            if counted and success:
                gains.append(store.apply(doc, f"drill:{card_id}:{due_before}", "drill_hint" if hinted else "drill",
                                         counters={"drillsHinted" if hinted else "drillsFixed": 1}))
            plan_changed, plan_gains = finish_plan_item(doc, card_id, today)
            gains += plan_gains
            return plan_changed or any(g is not None for g in gains), merge_gains(gains)

        _doc, xp = await store.update(user_id, fn)
        return {"success": success, "cls": result["cls"], "loss": result["loss"], "san": result["san"],
                "best": result["best"], "line": result["line"], "bestLine": result["bestLine"],
                "card": drill_cards.public(card), "counted": counted, "xp": xp, "hinted": hinted and success,
                "revealed": revealed}

    @app.post("/api/drills/{card_id}/hint")
    async def drill_hint(card_id: str, body: HintIn, user: SessionUser = Depends(require_user)):
        card, _ = await load_card(user.user_id, card_id)
        if not card.get("lines"):
            raise GameError(503, "engines_not_ready")
        out = hints.hint(chess.Board(card["fen"]), card["lines"][0]["pv"], body.level,
                         await account_lang(repo, user.user_id))
        if card["status"] == "learning" and card["due"] <= now():
            key = drill_cards.hint_key(card)
            await store.update(user.user_id, lambda doc: (store.note_hint(doc, key, body.level), None))
        return out

    @app.post("/api/drills/{card_id}/reveal")
    async def drill_reveal(card_id: str, user: SessionUser = Depends(require_user)):
        """The solution: the engine's best move and line; a due card counts it as not solved."""
        card, etag = await load_card(user.user_id, card_id)
        if not card.get("lines"):
            raise GameError(503, "engines_not_ready")
        lines = drill_lines(card)
        result = await grade_move(engines, card["fen"], card["eval"], lines, lines[0]["uci"], f"drill-{card['ply']}",
                                  cut=drill_cut)
        return await finish_drill(user.user_id, card_id, card, etag, result, False, revealed=True)

    @app.post("/api/drills/{card_id}/explain")
    async def drill_explain(card_id: str, body: ExplainIn, user: SessionUser = Depends(require_user)):
        """Why the best move works and what goes wrong after the try (``uci``) and after the move from the game,
        each with a line cut by its teaching value (VYU-8). Only once the card was tried or is not due; computed
        once per language and try, then served from the card."""
        card, etag = await load_card(user.user_id, card_id)
        lines = drill_lines(card)
        if not lines:
            raise GameError(503, "engines_not_ready")
        board, move = parse_move(card["fen"], body.uci) if body.uci else (chess.Board(card["fen"]), None)
        if card["status"] == "learning" and card["due"] <= now():
            raise GameError(409, "not_attempted")
        lang = await account_lang(repo, user.user_id)
        key = f"{lang}:{move.uci() if move else '-'}"
        cached = teach_of(card)["texts"].get(key)
        if cached:
            return cached
        ready = await engines.ensure_ready(timeout=EXPLAIN_READY_S)
        attempt = None
        if move is not None:
            attempt = known_line(user.user_id, card, move.uci())
            if attempt is None:
                if not ready:
                    raise GameError(503, "engines_not_ready")
                attempt = await move_line(engines, board, lines, move, wait=EXPLAIN_READY_S)
                remember(user.user_id, card_id, attempt)
        played = None
        played_uci = (card.get("played") or {}).get("uci")
        if played_uci:
            played = known_line(user.user_id, card, played_uci)
            if played is None and ready:
                try:
                    played = await move_line(engines, board, lines, chess.Move.from_uci(played_uci),
                                             wait=EXPLAIN_READY_S)
                except GameError:
                    played = None
        comparison = await explain.compare(engines if ready else None, card["fen"], lines, score=card["eval"],
                                           attempt=attempt, played=played, played_cls=card.get("cls"))
        out = explain.render(comparison, lang, vid=f"drill-{card['ply']}-x")
        out = await polished(user.user_id, comparison, out, lang)
        if played is not None or not played_uci:
            used = {ln["uci"]: ln for ln in (lines[0], attempt, played) if ln}
            await save_teach(user.user_id, card_id, card, etag, comparison, used, key, out)
        return out

    async def polished(user_id: str, comparison: explain.Comparison, out: dict, lang: str) -> dict:
        if coach is None or not coach.enabled:
            return out
        try:
            await coach._spend(user_id)
        except CoachError:
            return out
        return await explain.polish(coach.llm, comparison, out, lang)

    async def save_teach(user_id: str, card_id: str, card: dict, etag: str, comparison: explain.Comparison,
                         used: dict[str, dict], key: str, out: dict) -> None:
        """Keep the lines as shown (extended by Stockfish) and the text on the card; best effort."""
        found = {}
        for branch in comparison.branches:
            line = used.get(branch.uci)
            if line is not None:
                found[branch.uci] = {**line, "pv": branch.line.full, "pvSan": branch.line.full_san}
        for _ in range(3):
            teach = teach_of(card)
            for uci, line in found.items():
                teach["lines"].pop(uci, None)
                teach["lines"][uci] = line
            teach["texts"][key] = out
            for name, bound in (("lines", TEACH_LINES), ("texts", TEACH_TEXTS)):
                while len(teach[name]) > bound:
                    teach[name].pop(next(iter(teach[name])))
            card["teach"] = teach
            try:
                await repo.replace(card, etag)
                return
            except Conflict:
                try:
                    card, etag = await drill_cards.load(repo, user_id, card_id)
                except NotFound:
                    return
            except NotFound:
                return
        log.info("drill explanation not stored after conflicts")

    # ------------------------------------------------------------ puzzles

    def get_puzzle(puzzle_id: str):
        puzzle = bank.get(puzzle_id)
        if puzzle is None:
            raise GameError(404, "not_found")
        return puzzle

    def plan_motif(doc: dict, puzzle_id: str) -> str | None:
        plan = doc.get("daily")
        if plan and plan["day"] == store.today() and puzzle_id in plan["puzzles"]:
            return puzzle_motif(plan["motif"])
        return None

    @app.get("/api/puzzles/next")
    async def next_puzzle(motif: str | None = Query(default=None), user: SessionUser = Depends(require_user)):
        if motif is not None:
            motif = puzzle_motif(motif)
            if motif is None:
                raise GameError(422, "invalid_motif")
        doc = await store.load(user.user_id)
        picked = bank.pick(doc["puzzle"]["rating"], themes=MOTIF_THEMES.get(motif) if motif else None,
                           exclude=doc["seen"], seed=f"next:{user.user_id}:{len(doc['seen'])}:{now()}")
        return view(picked[0], "training", motif)

    @app.get("/api/puzzles/{puzzle_id}")
    async def puzzle(puzzle_id: str, mode: str = Query(default="training", pattern="^(training|daily|rush)$"),
                     user: SessionUser = Depends(require_user)):
        p = get_puzzle(puzzle_id)
        doc = await store.load(user.user_id)
        return view(p, mode, plan_motif(doc, puzzle_id))

    async def finish_puzzle(user_id: str, p, solved: bool, mode: str, extra=None, attempt: str | None = None,
                            prefix: list[str] | None = None) -> dict:
        """Rating, XP and plan; ``extra(doc, first=..., hinted=...)`` adds ``(changed, gains, info)`` in the same write.
        ``attempt`` is the player's wrong move and ``prefix`` the correct moves before it (or before a revealed
        solution): the position of the day explains it where it happened."""
        today = store.today()

        def fn(doc: dict):
            gains: list[dict | None] = []
            first = p.id not in doc["seen"]
            helped = store.hint_level(doc, puzzle_hint_key(p.id)) > 0
            # Only a first attempt counts the help: a hint noted for the puzzle earlier says nothing about a repeat.
            hinted = solved and helped and first
            change = None
            if first and helped:
                # With help the rating stays as it is either way; a success still earns a fair few XP.
                store.record_motifs(doc, p, False)
                store.mark_seen(doc, p.id)
                gains.append(store.apply(doc, f"puzzle:{p.id}", "puzzle_hint" if solved else "puzzle_fail",
                                         counters={"puzzlesHinted" if solved else "puzzlesFailed": 1}))
            elif first:
                change = store.rate_puzzle(doc, p, solved)
                store.record_motifs(doc, p, solved)
                store.mark_seen(doc, p.id)
                gains.append(store.apply(doc, f"puzzle:{p.id}", "puzzle" if solved else "puzzle_fail",
                                         counters={"puzzlesSolved" if solved else "puzzlesFailed": 1}))
            plan = doc.get("daily")
            plan_changed = False
            if plan and plan["day"] == today:
                if mode == "daily" and p.id == plan["dailyPuzzle"] and not plan["dailyPuzzleDone"]:
                    plan["dailyPuzzleDone"] = plan_changed = True
                    if solved:
                        gains.append(store.apply(doc, f"dailyPuzzle:{today}", "dailyPuzzle"))
                    if plan.get("position"):
                        # The position of the day remembers how it went: the lesson and tomorrow's difficulty use it.
                        result = "failed" if not solved else "hinted" if helped else "solved"
                        plan["position"].update({"result": result, "attempt": attempt, "prefix": list(prefix or []),
                                                 "opened": True})
                        potd.record_result(doc, today, result)
                done_now, plan_gains = finish_plan_item(doc, p.id, today)
                plan_changed = plan_changed or done_now
                gains += plan_gains
            info = None
            if extra is not None:
                extra_changed, extra_gains, info = extra(doc, first=first, hinted=hinted)
                plan_changed = plan_changed or extra_changed
                gains += extra_gains
            outcome = {"solved": solved, "hinted": hinted, "firstAttempt": first, "ratingChange": change,
                       "puzzleRating": public_rating(doc), "xp": merge_gains(gains), "rating": p.rating,
                       "themes": sorted(p.themes)}
            if info is not None:
                outcome["lesson"] = info
            return first or plan_changed, outcome

        _doc, outcome = await store.update(user_id, fn)
        return outcome

    def puzzle_hint_key(puzzle_id: str) -> str:
        return f"puzzle:{puzzle_id}"

    @app.post("/api/puzzles/{puzzle_id}/hint")
    async def puzzle_hint(puzzle_id: str, body: PuzzleHintIn, user: SessionUser = Depends(require_user)):
        p = get_puzzle(puzzle_id)
        board = board_after(p, body.moves)
        out = hints.hint(board, list(p.moves[1 + len(body.moves):]), body.level,
                         await account_lang(repo, user.user_id))
        key = puzzle_hint_key(p.id)
        await store.update(user.user_id, lambda doc: (store.note_hint(doc, key, body.level), None))
        return out

    @app.post("/api/puzzles/{puzzle_id}/reveal")
    async def puzzle_reveal(puzzle_id: str, body: PuzzleHintIn, user: SessionUser = Depends(require_user)):
        """Give up and see the solution from the current move: the puzzle ends as not solved."""
        p = get_puzzle(puzzle_id)
        board_after(p, body.moves)
        outcome = await finish_puzzle(user.user_id, p, False, body.mode, prefix=body.moves)
        return {"correct": False, "done": True, "reply": None, "solution": list(p.moves[1 + len(body.moves):]),
                "outcome": outcome}

    @app.post("/api/puzzles/{puzzle_id}/move")
    async def puzzle_move(puzzle_id: str, body: PuzzleMoveIn, user: SessionUser = Depends(require_user)):
        p = get_puzzle(puzzle_id)
        if body.mode == "rush":
            return await rush_move(user.user_id, p, body)
        result = check_move(p, body.moves, body.uci)
        result["outcome"] = None
        if result["done"]:
            missed = None if result["correct"] else body.uci
            result["outcome"] = await finish_puzzle(user.user_id, p, result["correct"], body.mode, attempt=missed,
                                                    prefix=None if result["correct"] else body.moves)
        return result

    # ------------------------------------------------------------ puzzle rush

    def rush_id(raw: str) -> str:
        return f"rush:{raw}"

    def rush_public(rush: dict) -> dict:
        return {"id": rush["id"].removeprefix("rush:"), "minutes": rush["minutes"], "endsAt": rush["endsAt"],
                "serverNow": now(), "score": rush["score"], "strikes": rush["strikes"], "finished": rush["finished"],
                "best": rush.get("best"), "xp": rush.get("xp")}

    async def load_rush(user_id: str, raw: str) -> tuple[dict, str]:
        found = await repo.get(user_id, rush_id(raw))
        if not found or found[0].get("type") != "rush":
            raise GameError(404, "not_found")
        return found

    def next_rush_puzzle(rush: dict):
        picked = bank.pick(rush["target"], exclude=rush["used"], seed=f"{rush['id']}:{len(rush['used'])}",
                           spread=100)[0]
        rush["current"] = picked.id
        rush["used"].append(picked.id)
        return picked

    async def mark_rush_seen(user_id: str, puzzle_id: str) -> None:
        """A rush attempt reveals the puzzle, so it can no longer be a rated first attempt (GAM-6)."""

        def fn(doc: dict):
            if puzzle_id in doc["seen"]:
                return False, None
            store.mark_seen(doc, puzzle_id)
            return True, None

        await store.update(user_id, fn)

    async def award_rush(user_id: str, rush: dict) -> dict:
        """Best score and XP for a finished rush; safe to repeat."""
        key = str(rush["minutes"])

        def fn(doc: dict):
            best = max(doc["rush"].get(key) or 0, rush["score"])
            changed = doc["rush"].get(key) != best
            doc["rush"][key] = best
            gain = None
            if rush["score"] > 0:
                gain = store.apply(doc, rush["id"], "rush", amount=min(30, 2 * rush["score"]))
            return changed or gain is not None, (best, gain)

        _doc, (best, gain) = await store.update(user_id, fn)
        rush["best"], rush["xp"] = best, gain
        await repo.upsert(rush)
        return rush

    async def expire_if_due(user_id: str, rush: dict, etag: str) -> dict | None:
        """Finish a rush whose time is up; returns the finished rush, or None when it is still running."""
        if rush["finished"] or now() <= rush["endsAt"] + RUSH_GRACE_MS:
            return None
        rush["finished"] = True
        try:
            await repo.replace(rush, etag)
        except (Conflict, NotFound):
            rush, _ = await load_rush(user_id, rush["id"].removeprefix("rush:"))
            return rush
        return await award_rush(user_id, rush)

    @app.post("/api/rush")
    async def start_rush(body: RushIn, user: SessionUser = Depends(require_user)):
        if body.minutes not in RUSH_MINUTES:
            raise GameError(422, "invalid_minutes")
        t = now()
        rush = {"id": rush_id(uuid.uuid4().hex), "type": "rush", "userId": user.user_id, "minutes": body.minutes,
                "startedAt": t, "endsAt": t + body.minutes * 60_000, "score": 0, "strikes": 0, "finished": False,
                "target": RUSH_START, "used": [], "current": None, "ttl": RUSH_TTL_S}
        first = next_rush_puzzle(rush)
        await repo.create(rush)
        return {"rush": rush_public(rush), "puzzle": view(first, "rush", rush_id=rush_public(rush)["id"])}

    @app.get("/api/rush/{raw_id}")
    async def rush_state(raw_id: str, user: SessionUser = Depends(require_user)):
        """State of a rush; while it runs it includes the current puzzle, so a reloaded page resumes the same run."""
        rush, etag = await load_rush(user.user_id, raw_id)
        rush = await expire_if_due(user.user_id, rush, etag) or rush
        out = rush_public(rush)
        if not rush["finished"] and rush.get("current"):
            out["puzzle"] = view(get_puzzle(rush["current"]), "rush", rush_id=out["id"])
        return out

    async def rush_move(user_id: str, p, body: PuzzleMoveIn) -> dict:
        if not body.rushId:
            raise GameError(422, "rush_required")
        for _ in range(5):
            rush, etag = await load_rush(user_id, body.rushId)
            expired = await expire_if_due(user_id, rush, etag)
            if expired is not None:
                return {"correct": False, "done": True, "reply": None, "solution": None, "outcome": None,
                        "rush": rush_public(expired), "next": None}
            if rush["finished"]:
                raise GameError(409, "rush_finished", detail={"rush": rush_public(rush)})
            if rush["current"] != p.id:
                raise GameError(409, "stale_puzzle", detail={"rush": rush_public(rush)})
            result = check_move(p, body.moves, body.uci)
            result["outcome"] = None
            if not result["done"]:
                return {**result, "rush": rush_public(rush), "next": None}
            if result["correct"]:
                rush["score"] += 1
                rush["target"] += RUSH_STEP
            else:
                rush["strikes"] += 1
            nxt = None
            if rush["strikes"] >= RUSH_STRIKES:
                rush["finished"] = True
            else:
                nxt = next_rush_puzzle(rush)
            try:
                await repo.replace(rush, etag)
            except (Conflict, NotFound):
                continue
            await mark_rush_seen(user_id, p.id)
            if rush["finished"]:
                rush = await award_rush(user_id, rush)
            raw = rush["id"].removeprefix("rush:")
            return {**result, "rush": rush_public(rush),
                    "next": None if nxt is None else view(nxt, "rush", rush_id=raw)}
        raise GameError(409, "conflict")

    # ------------------------------------------------------------ position of the day (routes: position_api.py)

    async def today_plan(user_id: str) -> dict:
        """The player's progress document with today's plan, made as ``GET /api/training`` makes it."""
        doc = await store.load(user_id)
        plan = doc.get("daily")
        if plan and plan["day"] == store.today():
            return await upgrade_plan(user_id, doc)
        await drill_cards.backfill(repo, store, user_id, now())
        t = now()
        due = sorted((c for c in await repo.query(user_id, "drill") if c["status"] == "learning" and c["due"] <= t),
                     key=lambda c: c["due"])
        return await ensure_plan(user_id, due)

    return SimpleNamespace(bank=bank, finish_puzzle=finish_puzzle, position=position_of_day, today_plan=today_plan)
