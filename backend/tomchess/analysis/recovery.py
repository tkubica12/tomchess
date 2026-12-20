"""Re-enqueue an analysis whose queue message was lost (failed send, deleted message, crashed job)."""

from __future__ import annotations

import logging

log = logging.getLogger("tomchess.analysis")

# A healthy job starts within a minute or two; a crashed one returns its message after the visibility timeout.
QUEUED_STALE_MS = 10 * 60 * 1000
RUNNING_STALE_MS = 30 * 60 * 1000


def is_lost(state: dict, now: int) -> bool:
    status = state.get("status")
    if status == "queued":
        return now - (state.get("requestedAt") or 0) >= QUEUED_STALE_MS
    if status == "running":
        return now - (state.get("startedAt") or 0) >= RUNNING_STALE_MS
    return False


async def requeue_if_lost(games, enqueue, user_id: str, doc: dict) -> dict:
    """Send a new message once per stale period; concurrent callers race on the game ETag, one wins."""
    now = games.now()
    if doc.get("status") != "finished" or not is_lost(doc.get("analysis") or {}, now):
        return doc
    applied = False

    def fn(d: dict) -> bool:
        nonlocal applied
        applied = is_lost(d.get("analysis") or {}, now)
        if applied:
            d["analysis"] = {"status": "queued", "requestedAt": now, "reason": "retry"}
        return applied

    doc, _ = await games._mutate(user_id, doc["gameId"], fn)
    if applied:
        try:
            await enqueue(user_id, doc)
        except Exception:  # noqa: BLE001 - stays queued and is retried after the next stale period
            log.exception("could not re-enqueue analysis")
    return doc
