"""Download the players' rated standard rapid games into the git-ignored data/ folder.

Usernames are read from CLI arguments or environment variables so that they never
end up in the repository:

    TOMCHESS_PLAYER_A=<chess.com user> TOMCHESS_PLAYER_B=<chess.com user> \
    TOMCHESS_LICHESS_B=<lichess user> python fetch_games.py

Output: data/games.jsonl with one record per (game, analysed player). A game played
between A and B appears once for each of them and is flagged ``shared``.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import time
from collections import Counter

import chess.pgn
import requests

from common import DATA, GAMES_FILE, write_jsonl

UA = {"User-Agent": "TomChess engine-calibration spike (research script)"}


def get(url: str, **kw) -> requests.Response:
    for attempt in range(4):
        r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=60, **kw)
        if r.status_code == 429:
            time.sleep(30 * (attempt + 1))
            continue
        r.raise_for_status()
        return r
    r.raise_for_status()
    return r


def fetch_chesscom(user: str, label: str) -> list[dict]:
    raw_dir = DATA / "raw" / "chesscom" / label
    raw_dir.mkdir(parents=True, exist_ok=True)
    archives = get(f"https://api.chess.com/pub/player/{user.lower()}/games/archives").json()["archives"]
    games = []
    for url in archives:
        month = "-".join(url.rstrip("/").split("/")[-2:])
        path = raw_dir / f"{month}.json"
        if not path.exists() or month >= time.strftime("%Y-%m"):
            path.write_text(get(url).text, encoding="utf-8")
            time.sleep(0.5)
        games.extend(json.loads(path.read_text(encoding="utf-8")).get("games", []))
    print(f"chess.com {label}: {len(archives)} monthly archives, {len(games)} games of any kind")
    out = []
    for g in games:
        if g.get("rules") != "chess" or not g.get("rated") or g.get("time_class") != "rapid" or not g.get("pgn"):
            continue
        color = "white" if g["white"]["username"].lower() == user.lower() else "black"
        opp = "black" if color == "white" else "white"
        tc = g.get("time_control", "")
        base, _, inc = tc.partition("+")
        out.append({
            "uid": "cc:" + g["url"].rstrip("/").split("/")[-1],
            "platform": "chesscom",
            "label": label,
            "color": color,
            "rating": g[color].get("rating"),
            "opp_rating": g[opp].get("rating"),
            "time_control": f"{int(base) // 60}+{int(inc or 0)}",
            "end_time": g.get("end_time"),
            "pgn": g["pgn"],
            "opp_key": g[opp]["username"].lower(),
        })
    return out


def fetch_lichess(user: str, label: str) -> list[dict]:
    raw = DATA / "raw" / "lichess" / f"{label}.ndjson"
    raw.parent.mkdir(parents=True, exist_ok=True)
    if not raw.exists():
        r = get(
            f"https://lichess.org/api/games/user/{user}",
            params={"perfType": "rapid", "rated": "true", "clocks": "true", "evals": "false",
                    "opening": "false", "pgnInJson": "true"},
            headers={"Accept": "application/x-ndjson"},
        )
        raw.write_text(r.text, encoding="utf-8")
    out = []
    for line in raw.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        g = json.loads(line)
        if g.get("variant") != "standard" or not g.get("rated") or g.get("speed") != "rapid" or not g.get("pgn"):
            continue
        players = g["players"]
        color = "white" if players["white"].get("user", {}).get("id", "") == user.lower() else "black"
        opp = "black" if color == "white" else "white"
        clock = g.get("clock") or {}
        out.append({
            "uid": "li:" + g["id"],
            "platform": "lichess",
            "label": label,
            "color": color,
            "rating": players[color].get("rating"),
            "opp_rating": players[opp].get("rating"),
            "time_control": f"{clock.get('initial', 0) // 60}+{clock.get('increment', 0)}",
            "end_time": (g.get("lastMoveAt") or g.get("createdAt") or 0) // 1000,
            "pgn": g["pgn"],
            "opp_key": players[opp].get("user", {}).get("id", "anon"),
        })
    print(f"lichess {label}: {len(out)} rated standard rapid games")
    return out


def valid_pgn(pgn: str) -> bool:
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None or game.errors:
        return False
    if game.headers.get("SetUp") == "1" or "FEN" in game.headers:
        return False
    return len(list(game.mainline_moves())) >= 2


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--player-a", default=os.environ.get("TOMCHESS_PLAYER_A"))
    ap.add_argument("--player-b", default=os.environ.get("TOMCHESS_PLAYER_B"))
    ap.add_argument("--lichess-b", default=os.environ.get("TOMCHESS_LICHESS_B"))
    args = ap.parse_args()
    if not args.player_a or not args.player_b:
        ap.error("set TOMCHESS_PLAYER_A and TOMCHESS_PLAYER_B (or pass --player-a/--player-b)")

    rows = fetch_chesscom(args.player_a, "A") + fetch_chesscom(args.player_b, "B")
    if args.lichess_b:
        rows += fetch_lichess(args.lichess_b, "B")

    # The same (game, player) record can only be counted once.
    seen, unique = set(), []
    for r in rows:
        key = (r["uid"], r["label"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)
    dropped_dupes = len(rows) - len(unique)

    valid = [r for r in unique if valid_pgn(r["pgn"])]
    by_uid = Counter(r["uid"] for r in valid)
    known = {args.player_a.lower(), args.player_b.lower()} | ({args.lichess_b.lower()} if args.lichess_b else set())
    for r in valid:
        r["shared"] = by_uid[r["uid"]] > 1
        r["opp_is_other_player"] = r.pop("opp_key") in known
    write_jsonl(GAMES_FILE, sorted(valid, key=lambda r: (r["label"], r["platform"], r["end_time"] or 0)))

    summary = Counter((r["label"], r["platform"], r["time_control"]) for r in valid)
    print(f"duplicates removed: {dropped_dupes}; invalid/non-standard PGN removed: {len(unique) - len(valid)}")
    print(f"unique games: {len(by_uid)}; games shared by A and B: {sum(1 for v in by_uid.values() if v > 1)}")
    for k, v in sorted(summary.items()):
        print("  ", *k, v)


if __name__ == "__main__":
    main()
