"""Repetition of the player's own mistakes (VYU-1): the position before a mistake comes back after 1, 3, 7 and
14 days; a failed attempt starts the ladder again from one day.
"""

from __future__ import annotations

from ..analysis.evaluate import ANALYSIS_VERSION, analysis_item_id
from ..learning.stats import ALLOWED, MISSED
from ..storage import Conflict, NotFound

DAY_MS = 86_400_000
INTERVALS_DAYS = (1, 3, 7, 14)
MASTERED_STEP = len(INTERVALS_DAYS)
DRILL_CLASSES = ("mistake", "blunder", "miss")
PER_GAME = 3
BACKFILL_LIMIT = 20
PUBLIC = ("id", "gameId", "ply", "fen", "color", "played", "cls", "motifs", "step", "status", "due", "source",
          "gameAt")


def drill_id(game_id: str, ply: int) -> str:
    return f"drill:{game_id}:{ply}"


def public(card: dict) -> dict:
    return {k: card.get(k) for k in PUBLIC}


def cards_for(game: dict, analysis: dict, now: int) -> list[dict]:
    """Up to three of the player's worst non-forced mistakes in one analysed game."""
    human = game["humanColor"]
    picks = [m for m in analysis["moves"]
             if m["color"] == human and m["by"] == "human" and m["cls"] in DRILL_CLASSES and not m.get("forced")]
    picks.sort(key=lambda m: -m["loss"])
    ended = game.get("endedAt") or now
    cards = []
    for m in picks[:PER_GAME]:
        pos = analysis["positions"][m["ply"]]
        if not pos.get("lines"):
            continue
        cards.append({
            "id": drill_id(game["gameId"], m["ply"]),
            "type": "drill",
            "userId": game["userId"],
            "gameId": game["gameId"],
            "ply": m["ply"],
            "fen": pos["fen"],
            "color": m["color"],
            "played": {"uci": m["uci"], "san": m["san"]},
            "cls": m["cls"],
            "motifs": [r for r in m["reasons"] if r in ALLOWED or r in MISSED],
            "eval": pos["eval"],
            "lines": pos["lines"][:3],
            "step": 0,
            "status": "learning",
            "due": ended + DAY_MS,
            "source": "chesscom" if game.get("mode") == "imported" else "tomchess",
            "gameAt": ended,
            "createdAt": now,
        })
    return cards


async def create_for_game(repo, game: dict, analysis: dict, now: int) -> int:
    """Create missing cards; an existing card keeps its schedule when the game is analysed again."""
    created = 0
    for card in cards_for(game, analysis, now):
        try:
            await repo.create(card)
            created += 1
        except Conflict:
            continue
    return created


async def backfill(repo, progress_store, user_id: str, now: int) -> int:
    """Cards for analysed games that finished before drills existed (bounded per request).

    Analyses graded by an older version are skipped; the worker creates their cards when they are analysed again.
    """
    state = await progress_store.load(user_id)
    done = set(state.get("drillGames", []))
    games = await repo.query(user_id, "game", {"status": "finished"})
    todo = [g for g in sorted(games, key=lambda g: -(g.get("endedAt") or 0))
            if g["gameId"] not in done and (g.get("analysis") or {}).get("status") == "done"][:BACKFILL_LIMIT]
    created = 0
    processed = []
    for game in todo:
        loaded = await repo.get(user_id, analysis_item_id(game["gameId"]))
        if loaded and loaded[0].get("status") == "done" and "moves" in loaded[0] \
                and loaded[0].get("version") == ANALYSIS_VERSION:
            created += await create_for_game(repo, game, loaded[0], now)
        processed.append(game["gameId"])
    if processed:
        await mark_games(progress_store, user_id, processed)
    return created


async def mark_games(progress_store, user_id: str, game_ids: list[str]) -> None:
    def fn(doc: dict):
        have = doc.setdefault("drillGames", [])
        new = [g for g in game_ids if g not in have]
        if not new:
            return False, None
        doc["drillGames"] = (have + new)[-5000:]
        return True, None

    await progress_store.update(user_id, fn)


def schedule(card: dict, success: bool, now: int, hinted: bool = False) -> bool:
    """Move a due card along the ladder; returns True when the attempt counted (the card was due).

    Solved with a hint, the card stays on its step and comes back after the same interval: helped is not yet
    mastered, but it is not a failure either.
    """
    if card["status"] != "learning" or card["due"] > now:
        return False
    if success and hinted:
        card["due"] = now + INTERVALS_DAYS[card["step"]] * DAY_MS
    elif success:
        card["step"] += 1
        if card["step"] >= MASTERED_STEP:
            card["status"] = "mastered"
        else:
            card["due"] = now + INTERVALS_DAYS[card["step"]] * DAY_MS
    else:
        card["step"] = 0
        card["due"] = now + INTERVALS_DAYS[0] * DAY_MS
    card["lastAttempt"] = {"at": now, "success": success, "hinted": hinted}
    return True


def hint_key(card: dict) -> str:
    """Hints count for the current repetition of the card only."""
    return f"{card['id']}:{card['due']}"


async def load(repo, user_id: str, card_id: str) -> tuple[dict, str]:
    found = await repo.get(user_id, card_id) if card_id.startswith("drill:") else None
    if not found or found[0].get("type") != "drill":
        raise NotFound(card_id)
    return found
