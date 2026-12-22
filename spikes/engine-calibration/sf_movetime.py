"""Does a time limit (movetime) weaken Stockfish further than a node limit?

Weakened Stockfish picks its move once at depth 1 + skill level, so a longer or
shorter search should not change its strength. This runs Skill Level 0 and UCI_Elo
1320 with movetime limits on the same positions as bot_positions.py (needs
data/move_tables.jsonl) and writes aggregates to results/sf_movetime.json.
"""

from __future__ import annotations

import argparse

from bot_positions import TABLES_FILE, board_for, by_profile, sf_samples, stats_from_expectations
from common import RESULTS, read_jsonl, write_json

CONFIGS = [
    {"id": "sf_skill0_t10ms", "label": "SF Skill 0, movetime 10 ms", "skill": 0, "movetime": 0.01},
    {"id": "sf_skill0_t100ms", "label": "SF Skill 0, movetime 100 ms", "skill": 0, "movetime": 0.1},
    {"id": "sf_elo1320_t100ms", "label": "SF UCI_Elo 1320, movetime 100 ms", "uci_elo": 1320, "movetime": 0.1},
]
KEEP = ("blunder_per_100", "blunder_per_100_ci90", "mistake_per_100", "acpl", "positions")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=4)
    args = ap.parse_args()
    tables = list(read_jsonl(TABLES_FILE))
    boards = [board_for(t) for t in tables]
    out = {"samples_per_position": args.samples, "settings": {}}
    for cfg in CONFIGS:
        pp, picks, ms = sf_samples(tables, boards, cfg, args.samples)
        s = by_profile(tables, pp, stats_from_expectations)["all"]
        out["settings"][cfg["id"]] = {"config": cfg, "mean_ms_per_move": round(ms, 1),
                                      "mean_distinct_moves": round(sum(len(set(p)) for p in picks) / len(picks), 2),
                                      **{k: s[k] for k in KEEP}}
        print(cfg["label"], {k: s[k] for k in KEEP}, f"{ms:.0f} ms/move", flush=True)
    write_json(RESULTS / "sf_movetime.json", out)


if __name__ == "__main__":
    main()
