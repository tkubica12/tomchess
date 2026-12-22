"""Per-profile calibration summary from aggregated results (no private data needed).

For every human profile, find the Maia-3 SelfElo whose blunder rate / ACPL on the
*same positions* equals the human's (linear interpolation on the T=1, TopP=1 curve),
and put it next to the move-likelihood estimate. Output: results/summary.json.
"""

from __future__ import annotations

import json

import numpy as np

from common import RESULTS, write_json

PROFILES = ["A·chesscom", "A·chesscom·10+5", "B·chesscom", "B·chesscom·10+5", "B·chesscom·2026", "B·chesscom·do 2025",
            "B·lichess"]


def load(name):
    with open(RESULTS / name, encoding="utf-8") as f:
        return json.load(f)


def match_elo(curve: list[tuple[int, float]], target: float):
    """Elo where a decreasing metric curve crosses target; None if outside the grid."""
    elos = np.array([c[0] for c in curve], dtype=float)
    vals = np.array([c[1] for c in curve], dtype=float)
    if target > vals.max() or target < vals.min():
        return None
    # metric decreases with Elo; np.interp needs increasing x
    return int(round(float(np.interp(target, vals[::-1], elos[::-1])), -1))


def main():
    bp = load("bot_positions.json")["settings"]
    lik = load("maia_likelihood.json")
    hp = load("human_profiles.json")["profiles"]
    out = {"method": "Maia-3 5M, OppoElo 800, T=1, TopP=1; same positions as the human moves", "profiles": {}}
    for prof in PROFILES:
        human = bp["human"]["stats"].get(prof)
        if not human:
            continue
        curves = {}
        for metric in ("blunder_per_100", "acpl"):
            curves[metric] = sorted((v["self_elo"], v["stats"][prof][metric]) for v in bp.values()
                                    if v.get("family") == "maia3" and v.get("size") == "5m" and v["oppo_mode"] == "800"
                                    and v["temperature"] == 1.0 and v["top_p"] == 1.0)
        parts = prof.split("·")
        base, sub = "·".join(parts[:2]), (parts[2] if len(parts) > 2 else "all")
        entry = {
            "positions": human["positions"], "games": human["games"],
            "median_own_rating": hp.get(base, {}).get(sub, {}).get("median_rating"),
            "human_blunder_per_100": human["blunder_per_100"], "human_acpl": human["acpl"],
            "maia_elo_matching_blunders": match_elo(curves["blunder_per_100"], human["blunder_per_100"]),
            "maia_elo_matching_acpl": match_elo(curves["acpl"], human["acpl"]),
        }
        for key, model in lik["models"].items():
            r = model.get(prof)
            if r:
                entry[f"likelihood_mle_{key}"] = r["mle_elo"]
                entry[f"likelihood_ci90_{key}"] = r["mle_elo_ci90"]
        out["profiles"][prof] = entry
        print(prof, entry)
    write_json(RESULTS / "summary.json", out)


if __name__ == "__main__":
    main()
