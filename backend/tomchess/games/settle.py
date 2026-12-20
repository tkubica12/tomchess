"""Rating and XP for a finished game: each part runs on its own and is safe to repeat.

The API settles a game when it ends. The analysis worker settles it again for recently finished games, so a
crash between the final move and the rating or XP write is repaired by the queued analysis. Both writes are
idempotent per game (the rating keeps applied game ids, progress keeps event ids).
"""

from __future__ import annotations

import logging

from ..learning import rating as ratings

log = logging.getLogger("tomchess.settle")

# Beyond this the worker does not touch the rating or XP again (a re-analysis after an upgrade is not an end).
SETTLE_WINDOW_MS = 2 * 24 * 3600 * 1000


async def award_game(progress_store, user_id: str, doc: dict) -> dict | None:
    result = ratings.outcome(doc)
    if result is None or doc.get("mode") not in ("rated", "training"):
        return None
    won = result == "win"
    amount = (10 if doc["mode"] == "rated" else 5) + (5 if won else 0)
    counters = {"games": 1}
    if won and (doc.get("result") or {}).get("reason") == "checkmate":
        counters["mates"] = 1
    return await progress_store.award(user_id, f"game:{doc['gameId']}", "game", amount=amount, counters=counters)


async def settle_game(repo, progress_store, user_id: str, doc: dict) -> None:
    try:
        await ratings.record_game(repo, user_id, doc)
    except Exception:  # noqa: BLE001 - repeated by the worker; never fail the game
        log.exception("rating update failed")
    try:
        await award_game(progress_store, user_id, doc)
    except Exception:  # noqa: BLE001 - repeated by the worker; never fail the game
        log.exception("game XP failed")
