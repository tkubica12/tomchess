"""Difficulty ladder loaded from ``opponents.json`` (the single place for presets)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).with_name("opponents.json")


@lru_cache(maxsize=1)
def ladder() -> dict:
    return json.loads(_PATH.read_text(encoding="utf-8"))


def enabled_levels() -> list[dict]:
    return [level for level in ladder()["levels"] if level.get("enabled", True)]


def get_level(level_id: str | None) -> dict | None:
    """An enabled level; a retired id (e.g. from an older game or saved setup) resolves to its replacement."""
    wanted = level_id or ladder()["default"]
    for _ in range(3):
        level = next((lv for lv in ladder()["levels"] if lv["id"] == wanted), None)
        if level is None:
            return None
        if level.get("enabled", True):
            return level
        wanted = level.get("replacedBy")
        if not wanted:
            return None
    return None


def nearest_maia(rating: int | float | None) -> dict:
    """The enabled Maia level whose ladder rating (``provisionalRating``) is nearest to ``rating``; the default level
    without one. The ladder's scale is TomChess's own, so for another site's rating it is the nearest match there is."""
    if not isinstance(rating, (int, float)) or isinstance(rating, bool):
        return get_level(None)
    maia = [lv for lv in enabled_levels() if lv["engine"] == "maia" and "provisionalRating" in lv]
    return min(maia, key=lambda lv: (abs(lv["provisionalRating"] - rating), lv["provisionalRating"]))


def sampling(level: dict, ply: int) -> tuple[float, float]:
    """Temperature and topP for a Maia move. Before ``openingPlies`` the plain model (1, 1) keeps openings varied,
    as in the calibration tournament, whose games began with four plies sampled at temperature 1."""
    if ply < int(level.get("openingPlies", 0)):
        return 1.0, 1.0
    return float(level.get("temperature", 1.0)), float(level.get("topP", 1.0))


def replaced_levels() -> dict[str, str]:
    """Retired id -> the enabled level it resolves to, so a client can map an older saved setup."""
    out = {}
    for level in ladder()["levels"]:
        if not level.get("enabled", True):
            target = get_level(level["id"])
            if target is not None:
                out[level["id"]] = target["id"]
    return out


def public_level(level: dict) -> dict:
    return {
        "id": level["id"],
        "engine": level["engine"],
        "label": level["label"],
        "description": level.get("description", ""),
    }


def neighbour(level_id: str, step: int) -> dict | None:
    levels = enabled_levels()
    ids = [level["id"] for level in levels]
    if level_id not in ids:
        return None
    idx = ids.index(level_id) + step
    if 0 <= idx < len(levels):
        return levels[idx]
    return None
