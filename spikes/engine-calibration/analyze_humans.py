"""Reference analysis of the players' own moves and their error profiles.

Reads data/games.jsonl (see fetch_games.py), evaluates every decision of the
analysed player with Stockfish at the shared reference budget and writes

* data/decisions.jsonl - private per-move records (positions, moves, clocks)
* results/human_profiles.json - aggregated statistics only (committed)

Forced moves (a single legal move) are excluded everywhere, so human and bot
numbers are computed on the same kind of decisions.
"""

from __future__ import annotations

import argparse
import io
import random
from collections import defaultdict

import chess
import chess.pgn

from common import (
    DECISIONS_FILE, GAMES_FILE, RESULTS, REF_NODES, cp_loss, evaluate_fens, judge, period, phase, read_jsonl,
    win_percent_loss, write_json, write_jsonl,
)

TIME_TROUBLE_S = 60


def extract_decisions(game_row: dict) -> list[dict]:
    game = chess.pgn.read_game(io.StringIO(game_row["pgn"]))
    base_s, inc_s = (int(x) for x in game_row["time_control"].split("+"))
    base_s *= 60
    me = chess.WHITE if game_row["color"] == "white" else chess.BLACK
    board = game.board()
    moves: list[str] = []
    last_clock = {chess.WHITE: float(base_s), chess.BLACK: float(base_s)}
    out = []
    for ply, node in enumerate(game.mainline()):
        mover = board.turn
        clock_after = node.clock()
        if mover == me and board.legal_moves.count() > 1:
            before = board.fen()
            board_after = board.copy(stack=False)
            board_after.push(node.move)
            spent = None
            if clock_after is not None:
                spent = max(0.0, last_clock[mover] - clock_after + inc_s)
            out.append({
                "uid": game_row["uid"],
                "label": game_row["label"],
                "platform": game_row["platform"],
                "time_control": game_row["time_control"],
                "rating": game_row["rating"],
                "opp_rating": game_row["opp_rating"],
                "end_time": game_row["end_time"],
                "ply": ply,
                "phase": phase(board, ply),
                "moves_before": list(moves),
                "fen_before": before,
                "move": node.move.uci(),
                "fen_after": board_after.fen(),
                "clock_before": last_clock[mover] if clock_after is not None else None,
                "time_spent": spent,
                "n_legal": board.legal_moves.count(),
            })
        if clock_after is not None:
            last_clock[mover] = clock_after
        moves.append(node.move.uci())
        board.push(node.move)
    return out


def score_decisions(decisions: list[dict], workers: int | None) -> list[dict]:
    fens = [d["fen_before"] for d in decisions] + [d["fen_after"] for d in decisions]
    evals = evaluate_fens(fens, workers=workers)
    for d in decisions:
        before, best = evals[d["fen_before"]]
        after = evals[d["fen_after"]][0].negate()
        d["eval_before"] = before.to_json()
        d["eval_after"] = after.to_json()
        d["best"] = best
        d["is_best"] = best == d["move"]
        d["cp_loss"] = cp_loss(before, after)
        d["wp_loss"] = round(win_percent_loss(before, after), 3)
        d["judgement"] = judge(before, after)
    return decisions


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    if n == 0:
        return {"moves": 0}
    games = {r["uid"] for r in rows}
    cnt = defaultdict(int)
    for r in rows:
        if r["judgement"]:
            cnt[r["judgement"]] += 1
    tt = [r for r in rows if r.get("clock_before") is not None and r["clock_before"] < TIME_TROUBLE_S]
    return {
        "games": len(games),
        "moves": n,
        "acpl": round(sum(r["cp_loss"] for r in rows) / n, 1),
        "mean_wp_loss": round(sum(r["wp_loss"] for r in rows) / n, 2),
        "inaccuracies_per_100": round(100 * cnt["inaccuracy"] / n, 1),
        "mistakes_per_100": round(100 * cnt["mistake"] / n, 1),
        "blunders_per_100": round(100 * cnt["blunder"] / n, 1),
        "best_move_share": round(sum(1 for r in rows if r["is_best"]) / n, 3),
        "time_trouble_moves": len(tt),
        "blunders_per_100_in_time_trouble": round(100 * sum(1 for r in tt if r["judgement"] == "blunder") / len(tt), 1) if tt else None,
    }


def bootstrap_by_game(rows: list[dict], stat, iters: int = 1000, seed: int = 7) -> list[float] | None:
    by_game = defaultdict(list)
    for r in rows:
        by_game[r["uid"]].append(r)
    keys = list(by_game)
    if len(keys) < 3:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(iters):
        sample = [r for k in (rng.choice(keys) for _ in keys) for r in by_game[k]]
        vals.append(stat(sample))
    vals.sort()
    return [round(vals[int(0.05 * iters)], 1), round(vals[int(0.95 * iters) - 1], 1)]


def blunders_per_100(rows):
    return 100 * sum(1 for r in rows if r["judgement"] == "blunder") / len(rows)


def acpl(rows):
    return sum(r["cp_loss"] for r in rows) / len(rows)


def profile_table(decisions: list[dict]) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for d in decisions:
        prof = f"{d['label']}·{d['platform']}"
        groups[(prof, "all")].append(d)
        groups[(prof, d["time_control"])].append(d)
        if d["time_control"] != "10+5":
            groups[(prof, "jiné tempo")].append(d)
        groups[(prof, period(d["end_time"]))].append(d)
    out = {}
    for (prof, tc), rows in sorted(groups.items()):
        s = summarize(rows)
        s["blunders_per_100_ci90"] = bootstrap_by_game(rows, blunders_per_100)
        s["acpl_ci90"] = bootstrap_by_game(rows, acpl)
        s["by_phase"] = {ph: summarize([r for r in rows if r["phase"] == ph]) for ph in ("opening", "middlegame", "endgame")}
        ratings = sorted(r["rating"] for r in rows if r.get("rating"))
        s["median_rating"] = ratings[len(ratings) // 2] if ratings else None
        out.setdefault(prof, {})[tc] = s
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()

    games = list(read_jsonl(GAMES_FILE))
    decisions = [d for g in games for d in extract_decisions(g)]
    print(f"{len(games)} game records, {len(decisions)} non-forced decisions of the analysed players")
    decisions = score_decisions(decisions, args.workers)
    write_jsonl(DECISIONS_FILE, decisions)
    profiles = profile_table(decisions)
    write_json(RESULTS / "human_profiles.json", {
        "reference": {"engine": "Stockfish 19", "nodes": REF_NODES, "threads": 1},
        "time_trouble_threshold_s": TIME_TROUBLE_S,
        "shared_games": len({g["uid"] for g in games if g["shared"]}),
        "profiles": profiles,
    })
    for prof, tcs in profiles.items():
        for tc, s in tcs.items():
            print(f"{prof:14s} {tc:10s} games={s['games']:3d} moves={s['moves']:5d} ACPL={s['acpl']:6.1f} "
                  f"inacc/mist/blund per100={s['inaccuracies_per_100']}/{s['mistakes_per_100']}/{s['blunders_per_100']} "
                  f"CI90 blund={s['blunders_per_100_ci90']}")


if __name__ == "__main__":
    main()
