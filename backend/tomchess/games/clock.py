"""Server-side chess clocks computed lazily from stored timestamps.

A game stores the remaining time of both sides at ``turnStartedAt`` and which
side is to move. Nothing ticks on the server: the current balance is derived
on every read and write, so a sleeping phone or a replica scaled to zero
cannot break the game.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClockMove:
    flagged: bool
    remaining_ms: int
    spent_ms: int


def side_remaining(clock: dict, side: str, running: str | None, now_ms: int) -> int:
    base = clock[f"{side}Ms"]
    if side != running or clock.get("turnStartedAt") is None:
        return base
    return base - (now_ms - clock["turnStartedAt"])


def snapshot(clock: dict | None, side_to_move: str, now_ms: int, active: bool) -> dict | None:
    if clock is None:
        return None
    running = side_to_move if active and clock.get("turnStartedAt") is not None else None
    return {
        "whiteMs": max(0, side_remaining(clock, "white", running, now_ms)),
        "blackMs": max(0, side_remaining(clock, "black", running, now_ms)),
        "running": running,
        "serverNow": now_ms,
    }


def is_flagged(clock: dict | None, side_to_move: str, now_ms: int) -> bool:
    if clock is None or clock.get("turnStartedAt") is None:
        return False
    return side_remaining(clock, side_to_move, side_to_move, now_ms) <= 0


def apply_move(clock: dict, side: str, now_ms: int, increment_ms: int, charge_ms: int | None = None) -> ClockMove:
    """Charge the mover, add the increment exactly once and start the opponent's clock.

    ``charge_ms`` excludes storage waits after the server received the human
    move, or server downtime when recovering a bot move.
    """
    spent = now_ms - clock["turnStartedAt"] if charge_ms is None else charge_ms
    remaining = clock[f"{side}Ms"] - spent
    if remaining <= 0:
        clock[f"{side}Ms"] = 0
        return ClockMove(flagged=True, remaining_ms=0, spent_ms=spent)
    clock[f"{side}Ms"] = remaining + increment_ms
    clock["turnStartedAt"] = now_ms
    return ClockMove(flagged=False, remaining_ms=clock[f"{side}Ms"], spent_ms=spent)


def flag(clock: dict, side: str) -> None:
    clock[f"{side}Ms"] = 0
