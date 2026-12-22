"""Extra Maia-3 checks: the 79M model and the upstream UCI default without move history.

* ``79m``: move likelihood over all decisions (Elo MLE and move match per profile) and
  expected error rates on the same-position sample, for comparison with 5M/23M.
* ``nohist``: upstream ``maia3`` UCI repeats the current position instead of using the
  previous positions unless started with ``--use_uci_history``. The same metrics for
  5M with that padding show what the flag changes.

Needs data/ from analyze_humans.py and bot_positions.py --build. Writes aggregates only
to results/maia3_extra.json.
"""

from __future__ import annotations

import argparse
import json
import time

import chess

from bot_positions import (
    LIKELIHOOD_FILTERS, TABLES_FILE, board_for, by_profile, likelihood_scan, maia_expectations,
    stats_from_expectations, summarize_likelihood,
)
from common import DECISIONS_FILE, RESULTS, period, read_jsonl, write_json

GRID = list(range(0, 2600, 100))
ELOS = [0, 400, 600, 800, 1000, 1500, 1800]
OPPO = 800
KEEP = ("blunder_per_100", "mistake_per_100", "acpl", "positions")


def encode_all(maia, boards, history: bool):
    # Without history the move stack is dropped, so encode_history repeats the current
    # position: the same input upstream UCI builds when --use_uci_history is off.
    return [maia.encode(b if history else chess.Board(b.fen())) for b in boards]


def evaluate(maia, tables, table_boards, decisions, uid_period, history: bool) -> dict:
    out = {"same_positions": {}, "likelihood": {}}
    enc_t = encode_all(maia, table_boards, history)
    for elo in ELOS:
        pp = maia_expectations(maia, tables, enc_t, elo, OPPO, 1.0, 1.0)
        stats = by_profile(tables, pp, stats_from_expectations, uid_period)
        out["same_positions"][str(elo)] = {g: {k: s[k] for k in KEEP} for g, s in stats.items()}
        print(f"  SelfElo {elo:4d}: blunders/100 {stats['all']['blunder_per_100']:5.2f}", flush=True)
    enc_d = encode_all(maia, [board_for(d) for d in decisions], history)
    logp, top1 = likelihood_scan(maia, decisions, GRID, "same", enc_d)
    for name, f in LIKELIHOOD_FILTERS.items():
        r = summarize_likelihood(decisions, GRID, logp, top1, f)
        if r:
            r.pop("curve")
            out["likelihood"][name] = r
            print(f"  {name:20s} MLE {r['mle_elo']} CI90 {r['mle_elo_ci90']} top1 {r['top1_at_mle']}", flush=True)
    return out


def main():
    from maia3_port import Maia3

    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", nargs="+", default=["79m", "nohist"], choices=["79m", "nohist"])
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    tables = list(read_jsonl(TABLES_FILE))
    table_boards = [board_for(t) for t in tables]
    decisions = list(read_jsonl(DECISIONS_FILE))
    uid_period = {d["uid"]: period(d["end_time"]) for d in decisions}
    path = RESULTS / "maia3_extra.json"
    res = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    res["settings"] = {"oppo_elo_same_positions": OPPO, "temperature": 1.0, "top_p": 1.0,
                       "likelihood": "OppoElo = SelfElo", "grid": [GRID[0], GRID[-1], GRID[1] - GRID[0]]}
    if "79m" in args.parts:
        print("Maia-3 79M, with history")
        t0 = time.time()
        res["79m"] = evaluate(Maia3("79m", threads=args.threads), tables, table_boards, decisions, uid_period, True)
        res["79m"]["seconds"] = round(time.time() - t0)
    if "nohist" in args.parts:
        print("Maia-3 5M, no history (upstream UCI default)")
        res["5m_no_history"] = evaluate(Maia3("5m", threads=args.threads), tables, table_boards, decisions,
                                        uid_period, False)
    write_json(path, res)


if __name__ == "__main__":
    main()
