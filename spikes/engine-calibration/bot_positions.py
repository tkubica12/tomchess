"""Same-position test: how do bot settings play in the players' own positions?

1. ``--build`` picks a game-stratified set of the players' decision positions and
   scores *every* legal move there with the reference Stockfish budget
   (data/move_tables.jsonl, private).
2. ``--analyze`` then computes, without further engine analysis,
   * exact expected error rates of Maia-3 for any SelfElo/OppoElo/Temperature/TopP
     (expectation over the policy instead of a single random sample),
   * sampled error rates of weakened Stockfish settings (several samples per position),
   * the same numbers for the human moves on the same positions,
   * how "human" each setting's moves look (Maia probability of the chosen move),
   and the Maia move-likelihood scan over all decisions (move match, Elo MLE).
   Aggregates go to results/bot_positions.json and results/maia_likelihood.json.
"""

from __future__ import annotations

import argparse
import random
import time
from collections import defaultdict

import chess
import chess.engine
import numpy as np

from common import (
    DATA, DECISIONS_FILE, PERIOD_CURRENT, PERIOD_OLDER, RESULTS, REF_NODES, Score, cp_loss, evaluate_fens, judge, period,
    read_jsonl, stockfish_path, win_percent_loss, write_json, write_jsonl,
)

TABLES_FILE = DATA / "move_tables.jsonl"
JUDGEMENTS = ("inaccuracy", "mistake", "blunder")


def board_for(d: dict) -> chess.Board:
    b = chess.Board()
    for u in d["moves_before"]:
        b.push_uci(u)
    assert b.fen() == d["fen_before"], "history replay mismatch"
    return b


def select_positions(decisions: list[dict], per_profile_max: int, seed: int = 11) -> list[dict]:
    rng = random.Random(seed)
    by_prof = defaultdict(lambda: defaultdict(list))
    for d in decisions:
        by_prof[f"{d['label']}·{d['platform']}"][d["uid"]].append(d)
    chosen = []
    for prof, games in sorted(by_prof.items()):
        total = sum(len(v) for v in games.values())
        if total <= per_profile_max:
            chosen += [d for v in games.values() for d in v]
            continue
        # Same share of every game, so long games do not dominate.
        frac = per_profile_max / total
        for uid in sorted(games):
            rows = games[uid]
            k = max(1, round(len(rows) * frac))
            chosen += rng.sample(rows, min(k, len(rows)))
    return chosen


def build(args):
    decisions = list(read_jsonl(DECISIONS_FILE))
    chosen = select_positions(decisions, args.per_profile_max)
    print(f"{len(chosen)} positions selected from {len(decisions)} decisions")
    fens, layout = [], []
    for d in chosen:
        b = board_for(d)
        mv = []
        for m in b.legal_moves:
            b.push(m)
            mv.append((m.uci(), b.fen()))
            fens.append(b.fen())
            b.pop()
        layout.append((d, mv))
    print(f"{len(fens)} positions after legal moves to evaluate (cached ones are skipped)")
    t0 = time.time()
    evals = evaluate_fens(fens + [d["fen_before"] for d in chosen], workers=args.workers)
    print(f"evaluation done in {time.time() - t0:.0f} s")
    rows = []
    for d, mv in layout:
        before = Score.from_json(d["eval_before"])
        moves = {}
        for u, fen in mv:
            after = evals[fen][0].negate()
            moves[u] = {"j": judge(before, after), "wp": round(win_percent_loss(before, after), 2),
                        "cp": cp_loss(before, after)}
        rows.append({k: d[k] for k in ("uid", "label", "platform", "time_control", "ply", "phase", "move",
                                        "moves_before", "fen_before", "rating", "opp_rating")} | {"moves": moves})
    write_jsonl(TABLES_FILE, rows)
    print(f"wrote {len(rows)} move tables")


# --- analysis ----------------------------------------------------------------

def stats_from_expectations(rows: list[dict], per_pos: list[dict]) -> dict:
    """per_pos: list of dicts with expected 'inaccuracy','mistake','blunder','cp','wp' per position."""
    n = len(per_pos)
    out = {"positions": n, "games": len({r["uid"] for r in rows})}
    for j in JUDGEMENTS:
        out[f"{j}_per_100"] = round(100 * sum(p[j] for p in per_pos) / n, 2)
    out["acpl"] = round(sum(p["cp"] for p in per_pos) / n, 1)
    out["mean_wp_loss"] = round(sum(p["wp"] for p in per_pos) / n, 2)
    if "human_p" in per_pos[0]:
        out["mean_maia_prob_of_move"] = round(sum(p["human_p"] for p in per_pos) / n, 3)
    # Bootstrap over games for blunder rate.
    by_game = defaultdict(list)
    for r, p in zip(rows, per_pos):
        by_game[r["uid"]].append(p["blunder"])
    keys = list(by_game)
    rng = random.Random(3)
    vals = []
    for _ in range(500):
        s = [x for k in (rng.choice(keys) for _ in keys) for x in by_game[k]]
        vals.append(100 * sum(s) / len(s))
    vals.sort()
    out["blunder_per_100_ci90"] = [round(vals[25], 1), round(vals[474], 1)]
    return out


def move_outcome(table: dict, u: str) -> dict:
    m = table["moves"][u]
    return {j: float(m["j"] == j) for j in JUDGEMENTS} | {"cp": m["cp"], "wp": m["wp"]}


def maia_expectations(maia, tables, enc, self_elo, oppo_elo, temperature, top_p, ref_probs=None):
    import torch

    res = []
    batch = 256
    for i in range(0, len(tables), batch):
        tb, eb = tables[i:i + batch], enc[i:i + batch]
        for k, (t, (moves, lg)) in enumerate(zip(tb, maia.legal_logits_encoded(eb, [self_elo] * len(eb), [oppo_elo] * len(eb)))):
            if temperature <= 0:
                p = np.zeros(len(moves))
                p[int(torch.argmax(lg))] = 1.0
            else:
                p = torch.softmax(lg / temperature, dim=-1).double().numpy()
                if top_p < 1.0:
                    order = np.argsort(-p, kind="stable")
                    keep = np.cumsum(p[order]) <= top_p
                    keep[0] = True
                    q = np.zeros_like(p)
                    q[order[keep]] = p[order[keep]]
                    p = q / q.sum()
            e = {j: 0.0 for j in JUDGEMENTS} | {"cp": 0.0, "wp": 0.0}
            hp = 0.0
            ref = ref_probs[i + k] if ref_probs is not None else None
            for mv, pm in zip(moves, p):
                if pm == 0:
                    continue
                o = move_outcome(t, mv.uci())
                for key in e:
                    e[key] += pm * o[key]
                if ref is not None:
                    hp += pm * ref.get(mv.uci(), 0.0)
            if ref is not None:
                e["human_p"] = hp
            res.append(e)
    return res


def sf_samples(tables, boards, cfg: dict, samples: int, ref_probs=None):
    eng = chess.engine.SimpleEngine.popen_uci(stockfish_path())
    opts = {"Threads": 1, "Hash": 16}
    if cfg.get("uci_elo"):
        opts |= {"UCI_LimitStrength": True, "UCI_Elo": cfg["uci_elo"]}
    else:
        opts |= {"UCI_LimitStrength": False, "Skill Level": cfg.get("skill", 20)}
    eng.configure(opts)
    limit = chess.engine.Limit(nodes=cfg.get("nodes"), depth=cfg.get("depth"))
    res, chosen_moves, t_total, n_total = [], [], 0.0, 0
    for k, (t, b) in enumerate(zip(tables, boards)):
        acc = {j: 0.0 for j in JUDGEMENTS} | {"cp": 0.0, "wp": 0.0, "human_p": 0.0}
        picks = []
        for _ in range(samples):
            t0 = time.perf_counter()
            # A fresh game object sends ucinewgame, so samples do not share the hash table.
            mv = eng.play(b, limit, game=object()).move.uci()
            t_total += time.perf_counter() - t0
            n_total += 1
            picks.append(mv)
            o = move_outcome(t, mv)
            for key in JUDGEMENTS + ("cp", "wp"):
                acc[key] += o[key] / samples
            if ref_probs is not None:
                acc["human_p"] += ref_probs[k].get(mv, 0.0) / samples
        res.append(acc)
        chosen_moves.append(picks)
    eng.quit()
    return res, chosen_moves, 1000 * t_total / max(1, n_total)


def human_outcomes(tables, ref_probs=None):
    res = []
    for k, t in enumerate(tables):
        o = move_outcome(t, t["move"])
        if ref_probs is not None:
            o["human_p"] = ref_probs[k].get(t["move"], 0.0)
        res.append(o)
    return res


def by_profile(tables, per_pos, fn, uid_period=None):
    out = {"all": fn(tables, per_pos)}
    groups = defaultdict(list)
    for t, p in zip(tables, per_pos):
        groups[f"{t['label']}·{t['platform']}"].append((t, p))
        if t["time_control"] == "10+5":
            groups[f"{t['label']}·{t['platform']}·10+5"].append((t, p))
        if uid_period and t["label"] == "B" and t["platform"] == "chesscom":
            groups[f"B·chesscom·{uid_period[t['uid']]}"].append((t, p))
    for g, items in sorted(groups.items()):
        out[g] = fn([a for a, _ in items], [b for _, b in items])
    return out


def likelihood_scan(maia, decisions, grid, oppo_mode: str, enc):
    """Probability Maia assigns to the human's actual move for each Elo in grid."""
    human_idx = [[m.uci() for m in e[1]].index(d["move"]) for d, e in zip(decisions, enc)]
    logp = np.zeros((len(grid), len(decisions)))
    top1 = np.zeros((len(grid), len(decisions)))
    for gi, elo in enumerate(grid):
        oppo = elo if oppo_mode == "same" else int(oppo_mode)
        pols = maia.policies(None, [elo] * len(enc), [oppo] * len(enc), encoded=enc)
        for k, (j, (moves, p)) in enumerate(zip(human_idx, pols)):
            logp[gi, k] = np.log(max(p[j], 1e-12))
            top1[gi, k] = float(np.argmax(p) == j)
    return logp, top1


def summarize_likelihood(decisions, grid, logp, top1, label_filter=None):
    idx = [k for k, d in enumerate(decisions) if label_filter is None or label_filter(d)]
    if not idx:
        return None
    games = sorted({decisions[k]["uid"] for k in idx})
    ll = logp[:, idx].mean(axis=1)
    acc = top1[:, idx].mean(axis=1)
    best = int(np.argmax(ll))
    # Bootstrap MLE over games.
    by_game = defaultdict(list)
    for k in idx:
        by_game[decisions[k]["uid"]].append(k)
    rng = np.random.default_rng(5)
    mles = []
    for _ in range(400):
        pick = [k for g in rng.choice(games, size=len(games)) for k in by_game[g]]
        mles.append(grid[int(np.argmax(logp[:, pick].mean(axis=1)))])
    mles.sort()
    # Older vs newer games (time-ordered split, newest ~30% held out).
    order = sorted(games, key=lambda g: min(decisions[k]["end_time"] or 0 for k in by_game[g]))
    cut = max(1, int(round(0.7 * len(order))))
    old = [k for g in order[:cut] for k in by_game[g]]
    new = [k for g in order[cut:] for k in by_game[g]]
    return {
        "games": len(games), "moves": len(idx),
        "mle_elo": grid[best], "mle_elo_ci90": [mles[int(0.05 * len(mles))], mles[int(0.95 * len(mles)) - 1]],
        "mle_elo_older_games": grid[int(np.argmax(logp[:, old].mean(axis=1)))] if old else None,
        "mle_elo_newer_games": grid[int(np.argmax(logp[:, new].mean(axis=1)))] if new else None,
        "top1_at_mle": round(float(acc[best]), 3),
        "top1_max": round(float(acc.max()), 3), "top1_max_elo": grid[int(np.argmax(acc))],
        "curve": {str(e): {"loglik": round(float(l), 4), "top1": round(float(a), 4)} for e, l, a in zip(grid, ll, acc)},
    }


SF_CONFIGS = [
    {"id": "sf_elo1320_n2000", "label": "SF UCI_Elo 1320, 2000 uzlů", "uci_elo": 1320, "nodes": 2000},
    {"id": "sf_skill0_n100", "label": "SF Skill 0, 100 uzlů", "skill": 0, "nodes": 100},
    {"id": "sf_skill0_n500", "label": "SF Skill 0, 500 uzlů", "skill": 0, "nodes": 500},
    {"id": "sf_skill0_n2000", "label": "SF Skill 0, 2000 uzlů", "skill": 0, "nodes": 2000},
    {"id": "sf_skill0_n20000", "label": "SF Skill 0, 20000 uzlů", "skill": 0, "nodes": 20000},
    {"id": "sf_skill3_n2000", "label": "SF Skill 3, 2000 uzlů", "skill": 3, "nodes": 2000},
    {"id": "sf_skill6_n5000", "label": "SF Skill 6, 5000 uzlů", "skill": 6, "nodes": 5000},
    {"id": "sf_full_n1", "label": "SF plná síla, 1 uzel", "skill": 20, "nodes": 1},
    {"id": "sf_full_n10", "label": "SF plná síla, 10 uzlů", "skill": 20, "nodes": 10},
    {"id": "sf_full_n100", "label": "SF plná síla, 100 uzlů", "skill": 20, "nodes": 100},
    {"id": "sf_full_d1", "label": "SF plná síla, hloubka 1", "skill": 20, "depth": 1},
]


def analyze(args):
    from maia3_port import Maia3

    tables = list(read_jsonl(TABLES_FILE))
    boards = [board_for(t) for t in tables]
    decisions = list(read_jsonl(DECISIONS_FILE))
    uid_period = {d["uid"]: period(d["end_time"]) for d in decisions}
    maia5 = Maia3("5m", threads=args.threads)
    out = {"reference": {"engine": "Stockfish 19", "nodes": REF_NODES},
           "positions": len(tables), "settings": {}}

    # Reference "humanness" probabilities: Maia-3 5M at the players' typical level.
    ref_elo = args.ref_elo
    enc_tables = [maia5.encode(b) for b in boards]
    ref_pols = maia5.policies(None, [ref_elo] * len(boards), [ref_elo] * len(boards), encoded=enc_tables)
    ref_probs = [{m.uci(): float(p) for m, p in zip(moves, pr)} for moves, pr in ref_pols]
    out["humanness_reference"] = f"Maia-3 5M, SelfElo=OppoElo={ref_elo}"

    def record(key, label, family, per_pos, extra=None):
        entry = {"label": label, "family": family, **(extra or {})}
        entry["stats"] = by_profile(tables, per_pos, stats_from_expectations, uid_period)
        out["settings"][key] = entry
        s = entry["stats"]["all"]
        print(f"{key:28s} blund/100={s['blunder_per_100']:5.1f} mist/100={s['mistake_per_100']:5.1f} "
              f"ACPL={s['acpl']:6.1f} maiaP={s.get('mean_maia_prob_of_move', 0):.3f}", flush=True)

    record("human", "Lidé (skutečné tahy)", "human", human_outcomes(tables, ref_probs))

    t0 = time.time()
    settings = []
    for elo in args.elo_grid:
        for oppo in args.oppo:
            settings.append(("5m", elo, oppo, 1.0, 1.0))
    for elo in args.temp_elos:
        settings += [("5m", elo, args.oppo[0], t, 1.0) for t in args.temps if t != 1.0]
        settings += [("5m", elo, args.oppo[0], 1.0, p) for p in args.top_ps if p != 1.0]
    if "23m" in args.maia_sizes:
        settings += [("23m", elo, args.oppo[0], 1.0, 1.0) for elo in args.elo_grid_23m]
    models = {"5m": maia5}
    for size, elo, oppo, temp, tp in settings:
        if size not in models:
            models[size] = Maia3(size, threads=args.threads)
        o = elo if oppo == "same" else int(oppo)
        key = f"maia3_{size}_e{elo}_o{oppo}_t{temp}_p{tp}"
        pp = maia_expectations(models[size], tables, enc_tables, elo, o, temp, tp, ref_probs)
        record(key, f"Maia-3 {size.upper()} SelfElo {elo}, OppoElo {o}, T {temp}, TopP {tp}", "maia3",
               pp, {"size": size, "self_elo": elo, "oppo_elo": o, "oppo_mode": oppo, "temperature": temp, "top_p": tp})
    print(f"Maia expectations: {time.time() - t0:.0f} s")

    for cfg in SF_CONFIGS:
        pp, picks, ms = sf_samples(tables, boards, cfg, args.sf_samples, ref_probs)
        distinct = float(np.mean([len(set(p)) for p in picks]))
        record(cfg["id"], cfg["label"], "stockfish", pp, {"config": cfg, "samples_per_position": args.sf_samples,
                                                          "mean_distinct_moves": round(distinct, 2),
                                                          "mean_ms_per_move": round(ms, 2)})

    write_json(RESULTS / "bot_positions.json", out)

    # Likelihood scan over all decisions.
    grid = list(range(0, 2600, 100))
    lik = {"grid": grid, "models": {}}
    enc_decisions = [maia5.encode(board_for(d)) for d in decisions]
    for size in args.maia_sizes:
        maia = models.get(size) or Maia3(size, threads=args.threads)
        for oppo_mode in (["same", "800"] if size == "5m" else ["same"]):
            logp, top1 = likelihood_scan(maia, decisions, grid, oppo_mode, enc_decisions)
            res = {}
            filters = {
                "A·chesscom": lambda d: d["label"] == "A" and d["platform"] == "chesscom",
                "A·chesscom·10+5": lambda d: d["label"] == "A" and d["platform"] == "chesscom" and d["time_control"] == "10+5",
                "B·chesscom": lambda d: d["label"] == "B" and d["platform"] == "chesscom",
                "B·chesscom·10+5": lambda d: d["label"] == "B" and d["platform"] == "chesscom" and d["time_control"] == "10+5",
                "B·chesscom·10+0": lambda d: d["label"] == "B" and d["platform"] == "chesscom" and d["time_control"] == "10+0",
                f"B·chesscom·{PERIOD_CURRENT}": lambda d: d["label"] == "B" and d["platform"] == "chesscom" and period(d["end_time"]) == PERIOD_CURRENT,
                f"B·chesscom·{PERIOD_OLDER}": lambda d: d["label"] == "B" and d["platform"] == "chesscom" and period(d["end_time"]) == PERIOD_OLDER,
                "B·lichess": lambda d: d["label"] == "B" and d["platform"] == "lichess",
            }
            for name, f in filters.items():
                res[name] = summarize_likelihood(decisions, grid, logp, top1, f)
                if res[name]:
                    r = res[name]
                    print(f"{size} oppo={oppo_mode:4s} {name:18s} moves={r['moves']:5d} MLE={r['mle_elo']} "
                          f"CI90={r['mle_elo_ci90']} old/new={r['mle_elo_older_games']}/{r['mle_elo_newer_games']} "
                          f"top1@MLE={r['top1_at_mle']}", flush=True)
            lik["models"][f"{size}_oppo_{oppo_mode}"] = res
    write_json(RESULTS / "maia_likelihood.json", lik)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--per-profile-max", type=int, default=350)
    ap.add_argument("--ref-elo", type=int, default=1000)
    ap.add_argument("--maia-sizes", nargs="+", default=["5m", "23m"])
    ap.add_argument("--elo-grid", nargs="+", type=int, default=[0, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500, 1600, 1800, 2000])
    ap.add_argument("--elo-grid-23m", nargs="+", type=int, default=[400, 600, 800, 1000, 1200, 1500])
    ap.add_argument("--oppo", nargs="+", default=["800", "same"])
    ap.add_argument("--temps", nargs="+", type=float, default=[0.0, 0.85, 1.0, 1.15, 1.3])
    ap.add_argument("--top-ps", nargs="+", type=float, default=[1.0, 0.95, 0.8])
    ap.add_argument("--temp-elos", nargs="+", type=int, default=[400, 600, 800, 1000, 1200])
    ap.add_argument("--sf-samples", type=int, default=4)
    args = ap.parse_args()
    if args.build:
        build(args)
    if args.analyze:
        analyze(args)


if __name__ == "__main__":
    main()
