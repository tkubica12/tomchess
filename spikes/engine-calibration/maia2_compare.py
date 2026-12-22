"""Optional comparison with Maia-2 (MIT, rapid model) on the same data.

Run with the separate interpreter that has ``maia2`` installed (it pins torch 2.8
and chess 1.11, so it cannot share the main environment):

    tools/venv-maia2/Scripts/python maia2_compare.py

Maia-2 sees only the current position (no history) and maps Elo to buckets:
everything below 1100 is a single "<1100" bucket, then 100-point buckets up to 2000.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parent
DATA, RESULTS = ROOT / "data", ROOT / "results"
JUDGEMENTS = ("inaccuracy", "mistake", "blunder")


def read_jsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def main():
    from maia2 import inference, model

    torch.set_num_threads(8)
    m = model.from_pretrained(type="rapid", device="cpu", save_root=str(ROOT / "models" / "maia2"))
    prepared = inference.prepare()

    def policy(fen, elo):
        probs, _ = inference.inference_each(m, prepared, fen, elo, elo)
        return probs

    tables = read_jsonl(DATA / "move_tables.jsonl")
    decisions = read_jsonl(DATA / "decisions.jsonl")
    out = {"model": "Maia-2 rapid (maia2 0.11.0)", "positions": len(tables), "settings": {}, "likelihood": {}}

    for elo in (900, 1100, 1300, 1500, 1800):
        e = defaultdict(float)
        for t in tables:
            p = policy(t["fen_before"], elo)
            z = sum(p.values())
            for u, pm in p.items():
                o = t["moves"][u]
                for j in JUDGEMENTS:
                    e[j] += pm / z * (o["j"] == j)
                e["cp"] += pm / z * o["cp"]
        n = len(tables)
        out["settings"][str(elo)] = {f"{j}_per_100": round(100 * e[j] / n, 2) for j in JUDGEMENTS} | {"acpl": round(e["cp"] / n, 1)}
        print("maia2 elo", elo, out["settings"][str(elo)], flush=True)

    grid = [900, 1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 1900, 2000]
    groups = {
        "A·chesscom": lambda d: d["label"] == "A" and d["platform"] == "chesscom",
        "B·chesscom": lambda d: d["label"] == "B" and d["platform"] == "chesscom",
        "B·lichess": lambda d: d["label"] == "B" and d["platform"] == "lichess",
    }
    ll = {g: defaultdict(float) for g in groups}
    top1 = {g: defaultdict(float) for g in groups}
    cnt = defaultdict(int)
    for d in decisions:
        gs = [g for g, f in groups.items() if f(d)]
        for g in gs:
            cnt[g] += 1
        for elo in grid:
            p = policy(d["fen_before"], elo)
            best = max(p, key=p.get)
            for g in gs:
                ll[g][elo] += math.log(max(p.get(d["move"], 0.0), 1e-5))
                top1[g][elo] += float(best == d["move"])
    for g in groups:
        curve = {str(e): {"loglik": round(ll[g][e] / cnt[g], 4), "top1": round(top1[g][e] / cnt[g], 4)} for e in grid}
        best = max(grid, key=lambda e: ll[g][e])
        out["likelihood"][g] = {"moves": cnt[g], "mle_bucket_elo": best, "top1_at_mle": curve[str(best)]["top1"], "curve": curve}
        print(g, out["likelihood"][g]["mle_bucket_elo"], out["likelihood"][g]["top1_at_mle"], flush=True)

    with open(RESULTS / "maia2_compare.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
