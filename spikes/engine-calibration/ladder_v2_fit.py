"""Joint Elo fit of both bot tournaments and the v2 difficulty ladder derived from it.

The v1 tournament (data/bot_games.jsonl) has many weak bots, the v2 tournament
(data/bot_games_ladder_v2.jsonl) the strong candidates; six configurations are in both.
One Bradley-Terry fit over all games puts every bot on one scale (anchor Maia 1000, T 1).

provisionalRating follows the app's scale: 600 + Elo difference to Maia 800 (T 1).

Outputs: results/ladder_v2.json and results/ladder_v2.png.
"""

from __future__ import annotations

import argparse
import random
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from bot_games import ANCHOR, PLAYERS, fit_elo  # noqa: E402
from common import DATA, RESULTS, read_jsonl, write_json  # noqa: E402

BASE = "maia_e800"
BASE_RATING = 600

# Ladder before (v0.2.0) and the proposed v2 ladder: (app id, bot key or None when not in a tournament).
OLD = [("maia-400", "maia_e400"), ("maia-500", None), ("maia-600", "maia_e600"), ("maia-700", None),
       ("maia-800", "maia_e800"), ("maia-1000", "maia_e1000"), ("maia-1500", "maia_e1500"),
       ("maia-1800", "maia_e1800")]
NEW = [("maia-400", "maia_e400"), ("maia-800", "maia_e800"), ("maia-1500", "maia_e1500"),
       ("maia-1300-t07", "maia_e1300_t07_p09"), ("maia-1500-t05", "maia_e1500_t05_p09"),
       ("maia-2000-t05", "maia_e2000_t05_p09"), ("maia-2500-t03", "maia_e2500_t03_p09"),
       ("stockfish-skill6", "sf_skill6_n20000")]
OLD_RATINGS = {"maia-400": 277, "maia-500": 361, "maia-600": 445, "maia-700": 522, "maia-800": 600,
               "maia-1000": 664, "maia-1500": 752, "maia-1800": 832}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bootstrap", type=int, default=200)
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    sources = {"v1": list(read_jsonl(DATA / "bot_games.jsonl")),
               "v2": list(read_jsonl(DATA / "bot_games_ladder_v2.jsonl"))}
    games = [g for rows in sources.values() for g in rows]
    names = sorted({g["white"] for g in games} | {g["black"] for g in games})
    ratings = fit_elo(games, names, ANCHOR)
    # CI of the difference to Maia 800 (the app anchor) from bootstrap resamples of all games.
    diff = defaultdict(list)
    rng = random.Random(args.seed)
    for _ in range(args.bootstrap):
        sample = [rng.choice(games) for _ in games]
        r = fit_elo(sample, names, ANCHOR)
        for n in names:
            diff[n].append(r[n] - r[BASE])

    per_source = {s: defaultdict(lambda: [0.0, 0]) for s in sources}
    for s, rows in sources.items():
        for g in rows:
            per_source[s][g["white"]][0] += g["score_white"]
            per_source[s][g["white"]][1] += 1
            per_source[s][g["black"]][0] += 1 - g["score_white"]
            per_source[s][g["black"]][1] += 1

    def ci(n):
        b = sorted(diff[n])
        return [round(BASE_RATING + b[int(0.05 * len(b))]), round(BASE_RATING + b[int(0.95 * len(b)) - 1])]

    players = {}
    for n in sorted(names, key=lambda x: ratings[x]):
        players[n] = {
            "label": PLAYERS[n]["label"], "elo_vs_anchor": round(ratings[n]),
            "provisionalRating": round(BASE_RATING + ratings[n] - ratings[BASE]), "ci90": ci(n),
            "games": {s: per_source[s][n][1] for s in sources if per_source[s][n][1]},
        }
        print(f"{n:22s} {ratings[n]:6.0f}  rating {players[n]['provisionalRating']:5d}  CI90 {players[n]['ci90']}"
              f"  games {players[n]['games']}")

    ladder = []
    prev = None
    for i, (level_id, key) in enumerate(NEW, 1):
        p = players[key]
        step = None if prev is None else p["provisionalRating"] - prev
        ladder.append({"level": i, "id": level_id, "bot": key, "label": p["label"],
                       "provisionalRating": p["provisionalRating"], "ci90": p["ci90"], "step": step})
        prev = p["provisionalRating"]
    print("\nLadder v2")
    for row in ladder:
        print(f"  {row['level']}  {row['id']:18s} {row['provisionalRating']:5d}  CI90 {row['ci90']}  step {row['step']}")

    out = {"anchor": ANCHOR, "base": BASE, "base_rating": BASE_RATING,
           "games": {s: len(rows) for s, rows in sources.items()}, "players": players,
           "ladder_old": [{"level": i, "id": lid, "provisionalRating": OLD_RATINGS[lid],
                           "refit": players[key]["provisionalRating"] if key else None}
                          for i, (lid, key) in enumerate(OLD, 1)],
           "ladder_new": ladder}
    write_json(RESULTS / "ladder_v2.json", out)

    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=130)
    levels = np.arange(1, 9)
    old = [OLD_RATINGS[lid] for lid, _ in OLD]
    new = [row["provisionalRating"] for row in ladder]
    err = np.array([[row["provisionalRating"] - row["ci90"][0], row["ci90"][1] - row["provisionalRating"]]
                    for row in ladder]).T
    ax.plot(levels, old, "o--", color="#8a8a8a", label="v0.2.0 (Maia T 1, SelfElo 400–1800)")
    ax.errorbar(levels, new, yerr=err, fmt="o-", color="#1f6feb", capsize=3, label="v2 (90% CI)")
    for x, row in zip(levels, ladder):
        ax.annotate(row["id"], (x, row["provisionalRating"]), textcoords="offset points", xytext=(6, -12),
                    fontsize=7, color="#1f6feb")
    # Player A from the calibration: 65-80 % against Maia 800 -> +110 to +240 above it.
    ax.axhspan(BASE_RATING + 110, BASE_RATING + 240, color="#f0b429", alpha=0.18, label="hráč A (odhad z kalibrace)")
    ax.set_xticks(levels)
    ax.set_xlabel("Úroveň v aplikaci")
    ax.set_ylabel("provisionalRating (Maia 800 = 600)")
    ax.set_title("Žebříček obtížnosti před a po (turnaje botů, společný fit)")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(RESULTS / "ladder_v2.png")


if __name__ == "__main__":
    main()
