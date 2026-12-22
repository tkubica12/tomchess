"""Player profile: compact per-game statistics and their aggregation into weaknesses (PROF-4, PROF-6).

The worker stores one ``gamestat`` item per analysed game (TomChess or imported). The profile is computed
from those items on request, always as a share of mistakes among real opportunities, with a minimum
sample below which the UI shows "zatím málo příkladů".
"""

from __future__ import annotations

import chess

from ..analysis.classify import INACCURACY, phase_of
from ..analysis.evaluate import analysis_item_id
from ..analysis.opening_names import localize
from . import rating as ratings

STATS_VERSION = 2
DAY_MS = 86_400_000
MISTAKES = ("mistake", "blunder", "miss")
ALLOWED = ("hanging_piece", "allowed_fork", "allowed_mate", "lost_material")
MISSED = {"missed_mate": "mate", "missed_material": "material", "missed_fork": "fork"}
MIN_MOVES = 30
MIN_CHANCES = 5
MIN_TROUBLE_MOVES = 15
BACKFILL_LIMIT = 30
RECENT_TIP_GAMES = 3


def gamestat_id(game_id: str) -> str:
    return f"gamestat:{game_id}"


def _clock_before(game: dict, colors: list[str]) -> list[int | None]:
    """Remaining clock of the side to move before each move (None when unknown)."""
    tc = game.get("timeControl")
    initial = tc["initialMs"] if tc else None
    remaining: dict[str, int | None] = {"white": initial, "black": initial}
    out = []
    for i, move in enumerate(game["moves"]):
        color = colors[i] if i < len(colors) else None
        out.append(remaining.get(color) if color else None)
        if color:
            remaining[color] = move.get("clockMs")
    return out


def game_stat(game: dict, analysis: dict, tips: list[str] | None = None) -> dict:
    """``tips`` are the "next time" themes the review showed, so later reviews can avoid repeating them."""
    human = game["humanColor"]
    tc = game.get("timeControl")
    threshold = max(20_000, tc["initialMs"] // 10) if tc else None
    colors = [m["color"] for m in analysis["moves"]]
    clocks = _clock_before(game, colors)
    records = []
    for m in analysis["moves"]:
        if m["color"] != human or m["by"] != "human":
            continue
        ply = m["ply"]
        phase = m.get("phase") or phase_of(chess.Board(analysis["positions"][ply]["fen"]), ply)
        clock = clocks[ply] if ply < len(clocks) else None
        records.append({
            "ply": ply, "san": m["san"], "phase": phase, "cls": m["cls"], "loss": m["loss"],
            "reasons": [r for r in m["reasons"] if r in ALLOWED or r in MISSED or r == "forced"],
            "chances": m.get("chances", []),
            "trouble": None if clock is None or threshold is None else clock < threshold,
        })
    imported = game.get("mode") == "imported"
    stat = {
        "id": gamestat_id(game["gameId"]),
        "type": "gamestat",
        "userId": game["userId"],
        "gameId": game["gameId"],
        "version": STATS_VERSION,
        "source": "chesscom" if imported else "tomchess",
        "mode": game.get("mode"),
        "at": game.get("endedAt") or game.get("createdAt"),
        "timeClass": ratings.time_class(tc),
        "humanColor": human,
        "result": ratings.outcome(game),
        "accuracy": analysis.get("accuracy", {}).get(human),
        "opening": analysis.get("opening"),
        "moves": records,
    }
    if tips is not None:
        stat["tips"] = list(tips)
    return stat


def recent_tips(stats: list[dict], game_id: str, before: int | None, limit: int = RECENT_TIP_GAMES) -> list[list[str]]:
    """Tip themes shown in the player's previous analysed games, newest first (one list per game).

    Games analysed before tips were recorded count as games without tips, so the window stays "the last
    ``limit`` games" rather than reaching further back.
    """
    earlier = [s for s in stats if s.get("gameId") != game_id and (before is None or (s.get("at") or 0) < before)]
    earlier.sort(key=lambda s: -(s.get("at") or 0))
    return [list(s.get("tips") or []) for s in earlier[:limit]]


async def ensure_stats(repo, user_id: str) -> tuple[list[dict], list[dict]]:
    """Stats for all analysed games, creating missing or outdated ones from stored analyses (bounded per request)."""
    stats = await repo.query(user_id, "gamestat")
    have = {s["gameId"] for s in stats if s.get("version") == STATS_VERSION}
    games = await repo.query(user_id, "game", {"status": "finished"})
    created = 0
    for game in sorted(games, key=lambda g: -(g.get("endedAt") or 0)):
        if created >= BACKFILL_LIMIT:
            break
        if game["gameId"] in have or (game.get("analysis") or {}).get("status") != "done":
            continue
        loaded = await repo.get(user_id, analysis_item_id(game["gameId"]))
        if not loaded or loaded[0].get("status") != "done" or "moves" not in loaded[0]:
            continue
        stat = game_stat(game, loaded[0])
        await repo.upsert(stat)
        stats = [s for s in stats if s["gameId"] != stat["gameId"]] + [stat]
        created += 1
    return stats, games


def _rate(count: int, of: int, minimum: int) -> dict:
    return {"count": count, "of": of, "rate": None if of == 0 else round(count / of, 4), "enough": of >= minimum}


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _example(stat: dict, record: dict) -> dict:
    return {"gameId": stat["gameId"], "ply": record["ply"], "san": record.get("san")}


def _counted(record: dict) -> bool:
    return record["cls"] != "book" and "forced" not in record["reasons"]


def aggregate(stats: list[dict], finished_games: int, now: int, lang: str = "cs") -> dict:
    stats = sorted(stats, key=lambda s: s.get("at") or 0)
    moves = [(s, r) for s in stats for r in s["moves"] if _counted(r)]

    phases = []
    for phase in ("opening", "middlegame", "endgame"):
        rows = [r for _, r in moves if r["phase"] == phase]
        phases.append({"phase": phase,
                       "mistakes": _rate(sum(r["cls"] in MISTAKES for r in rows), len(rows), MIN_MOVES),
                       "avgLoss": None if not rows else round(sum(r["loss"] for r in rows) / len(rows), 4)})

    motifs = []
    for code in ALLOWED:
        hits = [(s, r) for s, r in moves if code in r["reasons"]]
        motifs.append({"code": code, "kind": "allowed", "rate": _rate(len(hits), len(moves), MIN_MOVES),
                       "examples": [_example(s, r) for s, r in reversed(hits[-5:])]})
    for code, chance in MISSED.items():
        chances = [(s, r) for s, r in moves if chance in r["chances"]]
        missed = [(s, r) for s, r in chances if r["loss"] >= INACCURACY]
        motifs.append({"code": code, "kind": "missed", "rate": _rate(len(missed), len(chances), MIN_CHANCES),
                       "examples": [_example(s, r) for s, r in reversed(missed[-5:])]})
    motifs.sort(key=lambda m: (not m["rate"]["enough"], -m["rate"]["count"],
                               -(m["rate"]["rate"] or 0)))

    timed = [r for _, r in moves if r["trouble"] is not None]
    time_trouble = None
    if timed:
        hot = [r for r in timed if r["trouble"]]
        calm = [r for r in timed if not r["trouble"]]
        time_trouble = {"inTrouble": _rate(sum(r["cls"] in MISTAKES for r in hot), len(hot), MIN_TROUBLE_MOVES),
                        "normal": _rate(sum(r["cls"] in MISTAKES for r in calm), len(calm), MIN_MOVES)}

    groups: dict[tuple[str, str], list[dict]] = {}
    for s in stats:
        opening = s.get("opening")
        if opening and opening.get("name") and s.get("result"):
            groups.setdefault((opening["name"].split(":")[0], s["humanColor"]), []).append(s)
    openings = []
    for (name, color), rows in groups.items():
        score = sum({"win": 1.0, "draw": 0.5}.get(r["result"], 0.0) for r in rows) / len(rows)
        openings.append({"name": localize(name, lang), "eco": rows[-1]["opening"].get("eco", ""), "color": color, "games": len(rows),
                         "score": round(score, 3), "accuracy": _mean([r["accuracy"] for r in rows
                                                                      if r.get("accuracy") is not None])})
    openings.sort(key=lambda o: (-o["games"], o["name"]))

    accurate = [s for s in stats if s.get("accuracy") is not None]
    recent, previous = accurate[-10:], accurate[-20:-10]
    trend = [{"at": s["at"], "value": round(s["accuracy"], 1), "gameId": s["gameId"],
              "source": s["source"]} for s in accurate[-50:]]

    top = []
    for code in list(ALLOWED) + list(MISSED):
        def hits_between(lo: int, hi: int, code: str = code) -> int:
            return sum(1 for s, r in moves if lo <= (s.get("at") or 0) < hi and r["cls"] in MISTAKES
                       and code in r["reasons"])
        rec, prev = hits_between(now - 30 * DAY_MS, now + 1), hits_between(now - 60 * DAY_MS, now - 30 * DAY_MS)
        if rec or prev:
            top.append({"code": code, "recent": rec, "previous": prev})
    top.sort(key=lambda t: (-t["recent"], -t["previous"]))

    return {
        "sample": {"games": finished_games, "analysed": len(stats),
                   "tomchess": sum(s["source"] == "tomchess" for s in stats),
                   "imported": sum(s["source"] == "chesscom" for s in stats),
                   "since": stats[0]["at"] if stats else None},
        "accuracy": {"recent": _mean([s["accuracy"] for s in recent]) if len(recent) >= 3 else None,
                     "previous": _mean([s["accuracy"] for s in previous]) if len(previous) >= 3 else None,
                     "trend": trend},
        "phases": phases,
        "motifs": motifs,
        "timeTrouble": time_trouble,
        "openings": openings[:8],
        "topMistakes": top,
    }
