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
    wanted = level_id or ladder()["default"]
    for level in enabled_levels():
        if level["id"] == wanted:
            return level
    return None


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
