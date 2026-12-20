"""Training API (stage 3b): daily training, own-mistake drills, puzzles, puzzle rush and progress."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field

from ..analysis.grade import grade_move
from ..auth import SessionUser, require_user
from ..games.service import GameError
from ..learning import stats as gamestats
from ..storage import Conflict, NotFound
from . import drills as drill_cards
from .progress import MOTIF_THEMES, ProgressStore, motif_training, public_progress, public_rating, puzzle_motif
from .puzzles import PuzzleBank, check_move, view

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


class AttemptIn(BaseModel):
    uci: str = Field(min_length=4, max_length=5)


class PuzzleMoveIn(BaseModel):
    moves: list[str] = Field(default_factory=list, max_length=40)
    uci: str = Field(min_length=4, max_length=5)
    mode: str = Field(default="training", pattern="^(training|daily|rush)$")
    rushId: str | None = Field(default=None, max_length=64)


class RushIn(BaseModel):
    minutes: int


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
                      bank: PuzzleBank | None = None) -> SimpleNamespace:
    """Registers the routes; returns the puzzle bank and ``finish_puzzle`` for lesson puzzles."""
    bank = bank or PuzzleBank()

    # ------------------------------------------------------------ daily plan

    def plan_public(plan: dict | None) -> dict | None:
        if not plan:
            return None
        public = {k: plan[k] for k in ("drills", "puzzles", "done", "complete", "dailyPuzzle", "dailyPuzzleDone")}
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

    async def weakest_motif(user_id: str) -> str | None:
        stats, games = await gamestats.ensure_stats(repo, user_id)
        if not stats:
            return None
        summary = gamestats.aggregate(stats, len(games), now())
        for row in summary["topMistakes"]:
            if puzzle_motif(row["code"]):
                return puzzle_motif(row["code"])
        for row in summary["motifs"]:
            if row["rate"]["count"] and puzzle_motif(row["code"]):
                return puzzle_motif(row["code"])
        return None

    async def ensure_plan(user_id: str, due: list[dict]) -> dict:
        today = store.today()
        doc = await store.load(user_id)
        if doc.get("daily") and doc["daily"]["day"] == today:
            return doc
        motif = await weakest_motif(user_id)
        rating = doc["puzzle"]["rating"]
        seen = set(doc["seen"])
        themes = MOTIF_THEMES.get(motif) if motif else None
        puzzles = bank.pick(rating - 100, themes=themes, exclude=seen, seed=f"plan:{today}:{user_id}",
                            count=DAILY_PUZZLES)
        daily = bank.pick(rating, exclude=seen | {p.id for p in puzzles}, seed=f"daily:{today}:{user_id}")
        plan = {"day": today, "drills": [c["id"] for c in due[:DAILY_DRILLS]], "puzzles": [p.id for p in puzzles],
                "motif": motif, "done": [], "complete": False, "dailyPuzzle": daily[0].id if daily else None,
                "dailyPuzzleDone": False}

        def fn(fresh: dict):
            if fresh.get("daily") and fresh["daily"]["day"] == today:
                return False, None
            fresh["daily"] = plan
            return True, None

        doc, _ = await store.update(user_id, fn)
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

    @app.post("/api/drills/{card_id}/attempt")
    async def drill_attempt(card_id: str, body: AttemptIn, user: SessionUser = Depends(require_user)):
        card, etag = await load_card(user.user_id, card_id)
        result = await grade_move(engines, card["fen"], card["eval"], card["lines"], body.uci, f"drill-{card['ply']}")
        success = result["accepted"]
        due_before = card["due"]
        for _ in range(5):
            counted = drill_cards.schedule(card, success, now())
            if not counted:
                break
            try:
                await repo.replace(card, etag)
                break
            except (Conflict, NotFound):
                card, etag = await load_card(user.user_id, card_id)
                due_before = card["due"]
        today = store.today()

        def fn(doc: dict):
            gains = []
            if counted and success:
                gains.append(store.apply(doc, f"drill:{card_id}:{due_before}", "drill", counters={"drillsFixed": 1}))
            plan_changed, plan_gains = finish_plan_item(doc, card_id, today)
            gains += plan_gains
            return plan_changed or any(g is not None for g in gains), merge_gains(gains)

        _doc, xp = await store.update(user.user_id, fn)
        return {"success": success, "cls": result["cls"], "loss": result["loss"], "san": result["san"],
                "best": result["best"], "line": result["line"], "bestLine": result["bestLine"],
                "card": drill_cards.public(card), "counted": counted, "xp": xp}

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

    async def finish_puzzle(user_id: str, p, solved: bool, mode: str, extra=None) -> dict:
        """Rating, XP and plan for a finished puzzle; ``extra(doc)`` adds ``(changed, gains, info)`` in the same write."""
        today = store.today()

        def fn(doc: dict):
            gains: list[dict | None] = []
            first = p.id not in doc["seen"]
            change = None
            if first:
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
                done_now, plan_gains = finish_plan_item(doc, p.id, today)
                plan_changed = plan_changed or done_now
                gains += plan_gains
            info = None
            if extra is not None:
                extra_changed, extra_gains, info = extra(doc)
                plan_changed = plan_changed or extra_changed
                gains += extra_gains
            outcome = {"solved": solved, "firstAttempt": first, "ratingChange": change,
                       "puzzleRating": public_rating(doc), "xp": merge_gains(gains), "rating": p.rating,
                       "themes": sorted(p.themes)}
            if info is not None:
                outcome["lesson"] = info
            return first or plan_changed, outcome

        _doc, outcome = await store.update(user_id, fn)
        return outcome

    @app.post("/api/puzzles/{puzzle_id}/move")
    async def puzzle_move(puzzle_id: str, body: PuzzleMoveIn, user: SessionUser = Depends(require_user)):
        p = get_puzzle(puzzle_id)
        if body.mode == "rush":
            return await rush_move(user.user_id, p, body)
        result = check_move(p, body.moves, body.uci)
        result["outcome"] = None
        if result["done"]:
            result["outcome"] = await finish_puzzle(user.user_id, p, result["correct"], body.mode)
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

    return SimpleNamespace(bank=bank, finish_puzzle=finish_puzzle)
