"""Same-position screen of candidate settings for a steeper ladder (v2).

For every Maia-3 5M setting (SelfElo x Temperature x TopP, OppoElo 800) this computes, on the
756 positions of bot_positions.py --build, the exact expected error rates, how human the moves
look and how varied the bot stays (mean probability of its single most likely move; 1.0 means it
always plays the same move). Stockfish candidates are sampled. Player A's own rate on his
positions is included for orientation. Aggregates only: results/ladder_v2_positions.json.
"""

from __future__ import annotations

import argparse
import itertools

import numpy as np

from bot_positions import (
    TABLES_FILE, board_for, by_profile, human_outcomes, maia_expectations, sf_samples, stats_from_expectations,
)
from common import RESULTS, read_jsonl, write_json

KEEP = ("blunder_per_100", "mistake_per_100", "acpl", "mean_maia_prob_of_move", "positions")
ELOS = [1000, 1300, 1500, 1800, 2000, 2200, 2500]
TEMPS = [1.0, 0.7, 0.5, 0.3, 0.0]
TOPS = [1.0, 0.9]
SF = [
    {"id": "sf_skill0_n2000", "skill": 0, "nodes": 2000},
    {"id": "sf_skill2_n5000", "skill": 2, "nodes": 5000},
    {"id": "sf_skill4_n10000", "skill": 4, "nodes": 10000},
    {"id": "sf_skill6_n20000", "skill": 6, "nodes": 20000},
]


def top_share(maia, enc, elo, temperature, top_p):
    """Mean probability of the most likely move after temperature/top-p."""
    import torch

    shares = []
    for i in range(0, len(enc), 256):
        for _, lg in maia.legal_logits_encoded(enc[i:i + 256], [elo] * len(enc[i:i + 256]), [800] * len(enc[i:i + 256])):
            if temperature <= 0:
                shares.append(1.0)
                continue
            p = torch.softmax(lg / temperature, dim=-1).double().numpy()
            if top_p < 1.0:
                order = np.argsort(-p, kind="stable")
                keep = np.cumsum(p[order]) <= top_p
                keep[0] = True
                p = p[order[keep]] / p[order[keep]].sum()
            shares.append(float(p.max()))
    return round(float(np.mean(shares)), 3)


def main():
    from maia3_port import Maia3

    ap = argparse.ArgumentParser()
    ap.add_argument("--sf-samples", type=int, default=4)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    tables = list(read_jsonl(TABLES_FILE))
    boards = [board_for(t) for t in tables]
    maia = Maia3("5m", threads=args.threads)
    enc = [maia.encode(b) for b in boards]
    ref = maia.policies(None, [1000] * len(enc), [1000] * len(enc), encoded=enc)
    ref_probs = [{m.uci(): float(p) for m, p in zip(moves, pr)} for moves, pr in ref]

    def pick(stats):
        return {g: {k: s.get(k) for k in KEEP} for g, s in stats.items() if g in ("all", "A·chesscom")}

    out = {"oppo_elo": 800, "humanness_reference": "Maia-3 5M SelfElo=OppoElo=1000", "settings": {}}
    out["settings"]["human"] = pick(by_profile(tables, human_outcomes(tables, ref_probs), stats_from_expectations))
    for elo, t, p in itertools.product(ELOS, TEMPS, TOPS):
        if t == 0 and p < 1:
            continue
        key = f"maia_e{elo}_t{t}_p{p}"
        pp = maia_expectations(maia, tables, enc, elo, 800, t, p, ref_probs)
        out["settings"][key] = pick(by_profile(tables, pp, stats_from_expectations))
        out["settings"][key]["all"]["top_move_share"] = top_share(maia, enc, elo, t, p)
        s = out["settings"][key]["all"]
        print(f"{key:24s} blund {s['blunder_per_100']:5.2f} acpl {s['acpl']:6.1f} human {s['mean_maia_prob_of_move']:.3f} "
              f"top {s['top_move_share']:.3f}", flush=True)
    for cfg in SF:
        pp, picks, _ = sf_samples(tables, boards, cfg, args.sf_samples, ref_probs)
        out["settings"][cfg["id"]] = pick(by_profile(tables, pp, stats_from_expectations))
        out["settings"][cfg["id"]]["all"]["distinct_moves"] = round(float(np.mean([len(set(x)) for x in picks])), 2)
        s = out["settings"][cfg["id"]]["all"]
        print(f"{cfg['id']:24s} blund {s['blunder_per_100']:5.2f} acpl {s['acpl']:6.1f} human {s['mean_maia_prob_of_move']:.3f}",
              flush=True)
    write_json(RESULTS / "ladder_v2_positions.json", out)


if __name__ == "__main__":
    main()
