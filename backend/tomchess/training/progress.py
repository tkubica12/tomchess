"""Gamification and training progress: XP, levels, streak, badges, puzzle rating (GAM-1…6, PROF-3, VYU-6).

Everything lives in one ``progress`` item per player, updated with optimistic concurrency. Every award has an
event id; an event that was already counted never adds XP again, so repeating the same answer earns nothing.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from ..learning import rating as glicko
from ..storage import Conflict, NotFound

PROGRESS_ID = "progress"
TIMEZONE = ZoneInfo("Europe/Prague")
LEVEL_STEP = 50
EVENTS_KEPT = 2000
SEEN_KEPT = 4000
MOTIF_ATTEMPTS_KEPT = 60
MOTIF_WINDOW = 20
MOTIF_MIN = 5
HINTS_KEPT = 300
PUZZLE_START, PUZZLE_RD = 800.0, 350.0
PUZZLE_PROVISIONAL_GAMES = 10

XP = {"game": 10, "win": 5, "training_game": 5, "review": 15, "fix": 10, "drill": 10, "drill_try": 2,
      "puzzle": 8, "puzzle_fail": 2, "drill_hint": 5, "puzzle_hint": 4, "fix_hint": 5, "daily": 25, "dailyPuzzle": 10, "lesson_step": 5, "lesson": 20, "opening": 30}

BADGES = (
    ("first_review", lambda d: d["counters"].get("reviews", 0) >= 1),
    ("first_puzzle", lambda d: d["counters"].get("puzzlesSolved", 0) >= 1),
    ("first_mate", lambda d: d["counters"].get("mates", 0) >= 1),
    ("drills_10", lambda d: d["counters"].get("drillsFixed", 0) >= 10),
    ("puzzles_50", lambda d: d["counters"].get("puzzlesSolved", 0) >= 50),
    ("streak_7", lambda d: d["streak"].get("best", 0) >= 7),
    ("daily_10", lambda d: d["counters"].get("dailies", 0) >= 10),
    ("rush_10", lambda d: max(d.get("rush", {}).values(), default=0) >= 10),
    ("first_lesson", lambda d: d["counters"].get("lessonsDone", 0) >= 1),
    ("opening_mastered", lambda d: d["counters"].get("openingsMastered", 0) >= 1),
)

# Puzzle motifs and the Lichess themes that train them. A theme such as "fork" does not say who missed or allowed
# the tactic, so a motif has no direction and the themes of different motifs do not overlap: a puzzle counts once
# per motif it matches.
MOTIF_THEMES = {
    "hanging_piece": ("hangingPiece",),
    "fork": ("fork",),
    "mate": ("mateIn1", "mateIn2", "mateIn3", "backRankMate"),
    "material": ("trappedPiece", "pin", "skewer", "discoveredAttack"),
}
# A weakness found in the games trains the puzzle motif of its kind.
WEAKNESS_MOTIF = {"hanging_piece": "hanging_piece", "allowed_fork": "fork", "missed_fork": "fork",
                  "allowed_mate": "mate", "missed_mate": "mate", "lost_material": "material",
                  "missed_material": "material"}


def puzzle_motif(code: str | None) -> str | None:
    """The puzzle motif for a motif or a weakness code (plans and progress before 3d stored weakness codes)."""
    if code is None:
        return None
    return code if code in MOTIF_THEMES else WEAKNESS_MOTIF.get(code)


def _motif_rows(doc: dict, motif: str) -> list[dict]:
    rows = doc["motifs"].get(motif)
    if rows is not None:
        return rows
    # Older progress kept a puzzle under both directions; one copy is the motif's history.
    legacy = [doc["motifs"].get(code, []) for code, m in WEAKNESS_MOTIF.items() if m == motif and code != motif]
    return list(max(legacy, key=len, default=[]))


def level_for(xp: int) -> tuple[int, int, int]:
    """Level L needs 50·L·(L−1) XP in total: 0, 100, 300, 600, 1000, …"""
    level = 1
    while LEVEL_STEP * (level + 1) * level <= xp:
        level += 1
    return level, LEVEL_STEP * level * (level - 1), LEVEL_STEP * (level + 1) * level


def day_of(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, TIMEZONE).date().isoformat()


def previous_day(day: str) -> str:
    return (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()


def empty(user_id: str) -> dict:
    return {"id": PROGRESS_ID, "type": "progress", "userId": user_id, "xp": 0, "events": [], "counters": {},
            "badges": {}, "streak": {"current": 0, "best": 0, "lastDay": None},
            "puzzle": {"rating": PUZZLE_START, "rd": PUZZLE_RD, "vol": glicko.START_VOL, "games": 0, "history": []},
            "seen": [], "motifs": {}, "rush": {}, "daily": None, "drillsBackfilled": 0}


def public_rating(doc: dict) -> dict | None:
    p = doc["puzzle"]
    if not p["games"]:
        return None
    return {"rating": round(p["rating"]), "rd": round(p["rd"]),
            "provisional": p["rd"] > glicko.PROVISIONAL_RD or p["games"] < PUZZLE_PROVISIONAL_GAMES,
            "games": p["games"], "history": p["history"]}


def public_progress(doc: dict, today: str) -> dict:
    level, level_xp, next_xp = level_for(doc["xp"])
    streak = doc["streak"]
    alive = streak.get("lastDay") in (today, previous_day(today))
    return {"xp": doc["xp"], "level": level, "levelXp": level_xp, "nextLevelXp": next_xp,
            "streak": {"current": streak["current"] if alive else 0, "best": streak.get("best", 0),
                       "today": streak.get("lastDay") == today},
            "badges": [{"code": code, "at": at} for code, at in sorted(doc["badges"].items(), key=lambda kv: kv[1])]}


def _rate(rows: list[dict]) -> dict:
    ok = sum(1 for r in rows if r["ok"])
    return {"count": ok, "of": len(rows), "rate": round(ok / len(rows), 4) if rows else None,
            "enough": len(rows) >= MOTIF_MIN}


def motif_training(doc: dict) -> list[dict]:
    """First-try success on never-seen puzzles per motif: recent window against the one before (VYU-6)."""
    out = []
    for code in MOTIF_THEMES:
        rows = _motif_rows(doc, code)
        out.append({"code": code, "recent": _rate(rows[-MOTIF_WINDOW:]),
                    "previous": _rate(rows[-2 * MOTIF_WINDOW:-MOTIF_WINDOW])})
    return out


class ProgressStore:
    def __init__(self, repo, now):
        self.repo = repo
        self.now = now

    def today(self) -> str:
        return day_of(self.now())

    async def load(self, user_id: str) -> dict:
        found = await self.repo.get(user_id, PROGRESS_ID)
        return found[0] if found else empty(user_id)

    async def update(self, user_id: str, fn):
        """Read-modify-write; ``fn(doc)`` returns ``(changed, result)`` and may be called more than once."""
        for _ in range(8):
            found = await self.repo.get(user_id, PROGRESS_ID)
            doc, etag = found if found else (empty(user_id), None)
            changed, result = fn(doc)
            if not changed:
                return doc, result
            try:
                if etag is None:
                    await self.repo.create(doc)
                else:
                    await self.repo.replace(doc, etag)
                return doc, result
            except (Conflict, NotFound):
                continue
        raise Conflict("progress")

    def apply(self, doc: dict, event_id: str, reason: str, amount: int | None = None,
              counters: dict | None = None) -> dict | None:
        """Add one event to ``doc`` in place; None when it was already counted."""
        if event_id in doc["events"]:
            return None
        before = level_for(doc["xp"])[0]
        gained = XP.get(reason, 0) if amount is None else amount
        doc["xp"] += gained
        doc["events"] = (doc["events"] + [event_id])[-EVENTS_KEPT:]
        for key, inc in (counters or {}).items():
            doc["counters"][key] = doc["counters"].get(key, 0) + inc
        return self._gain(doc, gained, reason, before)

    def _gain(self, doc: dict, gained: int, reason: str, level_before: int) -> dict:
        new_badges = []
        for code, rule in BADGES:
            if code not in doc["badges"] and rule(doc):
                doc["badges"][code] = self.now()
                new_badges.append(code)
        level = level_for(doc["xp"])[0]
        return {"amount": gained, "reason": reason, "total": doc["xp"], "level": level,
                "levelUp": level > level_before, "badges": new_badges}

    async def award(self, user_id: str, event_id: str, reason: str, amount: int | None = None,
                    counters: dict | None = None) -> dict | None:
        def fn(doc: dict):
            gain = self.apply(doc, event_id, reason, amount, counters)
            return gain is not None, gain

        _doc, gain = await self.update(user_id, fn)
        return gain

    def complete_day(self, doc: dict, day: str) -> None:
        streak = doc["streak"]
        if streak.get("lastDay") == day:
            return
        streak["current"] = streak["current"] + 1 if streak.get("lastDay") == previous_day(day) else 1
        streak["best"] = max(streak.get("best", 0), streak["current"])
        streak["lastDay"] = day

    def rate_puzzle(self, doc: dict, puzzle, solved: bool) -> int:
        """Glicko-2 update of the puzzle rating against the puzzle's own rating; returns the change."""
        p = doc["puzzle"]
        old = round(p["rating"])
        r, rd, vol = glicko.glicko2(p["rating"], p["rd"], p["vol"],
                                    [(float(puzzle.rating), float(puzzle.rd), 1.0 if solved else 0.0)])
        p["rating"], p["rd"], p["vol"] = r, max(glicko.MIN_RD, rd), vol
        p["games"] += 1
        p["history"] = (p["history"] + [{"at": self.now(), "rating": round(r)}])[-glicko.HISTORY:]
        return round(r) - old

    def record_motifs(self, doc: dict, puzzle, ok: bool) -> None:
        motifs = doc["motifs"]
        for code in MOTIF_THEMES:
            motifs[code] = _motif_rows(doc, code)
        for code, motif in WEAKNESS_MOTIF.items():
            if code != motif:
                motifs.pop(code, None)
        for code, themes in MOTIF_THEMES.items():
            if any(t in puzzle.themes for t in themes):
                motifs[code] = (motifs[code] + [{"at": self.now(), "ok": ok}])[-MOTIF_ATTEMPTS_KEPT:]

    @staticmethod
    def note_hint(doc: dict, key: str, level: int) -> bool:
        """Remember the highest hint level taken for one exercise (``key``); True when it changed."""
        hints = doc.setdefault("hints", {})
        if hints.get(key, 0) >= level:
            return False
        hints.pop(key, None)
        hints[key] = level
        while len(hints) > HINTS_KEPT:
            hints.pop(next(iter(hints)))
        return True

    @staticmethod
    def hint_level(doc: dict, key: str) -> int:
        return (doc.get("hints") or {}).get(key, 0)

    @staticmethod
    def mark_seen(doc: dict, puzzle_id: str) -> None:
        doc["seen"] = (doc["seen"] + [puzzle_id])[-SEEN_KEPT:]
