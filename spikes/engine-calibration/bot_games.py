"""Bot-vs-bot round robin: is the ladder monotonic and where does weak Stockfish sit?

Each pair plays the same set of short openings with both colours. Openings are the
first plies sampled from Maia-3 5M at Elo 1500, so games start from human-like but
varied positions. Results are fitted with a Bradley-Terry (Elo) model; ratings are
relative to the anchor setting and carry bootstrap intervals over games.

Outputs: results/bot_games.json (aggregates) and data/bot_games.jsonl (move lists).
"""

from __future__ import annotations

import argparse
import itertools
import multiprocessing as mp
import random
import time
from collections import defaultdict

import chess
import chess.engine
import numpy as np

from common import DATA, RESULTS, read_jsonl, stockfish_path, write_json, write_jsonl

PLAYERS = {
    "random": {"kind": "random", "label": "Náhodný legální tah"},
    "maia_e0": {"kind": "maia", "elo": 0, "label": "Maia-3 5M Elo 0"},
    "maia_e200": {"kind": "maia", "elo": 200, "label": "Maia-3 5M Elo 200"},
    "maia_e400": {"kind": "maia", "elo": 400, "label": "Maia-3 5M Elo 400"},
    "maia_e600": {"kind": "maia", "elo": 600, "label": "Maia-3 5M Elo 600"},
    "maia_e800": {"kind": "maia", "elo": 800, "label": "Maia-3 5M Elo 800"},
    "maia_e1000": {"kind": "maia", "elo": 1000, "label": "Maia-3 5M Elo 1000"},
    "maia_e1200": {"kind": "maia", "elo": 1200, "label": "Maia-3 5M Elo 1200"},
    "maia_e1500": {"kind": "maia", "elo": 1500, "label": "Maia-3 5M Elo 1500"},
    "maia_e1800": {"kind": "maia", "elo": 1800, "label": "Maia-3 5M Elo 1800"},
    "maia_e800_t0": {"kind": "maia", "elo": 800, "temperature": 0.0, "label": "Maia-3 5M Elo 800, T=0"},
    "sf_elo1320": {"kind": "sf", "opts": {"UCI_LimitStrength": True, "UCI_Elo": 1320}, "limit": {"nodes": 2000},
                   "label": "SF UCI_Elo 1320 (= Skill 0)"},
    "sf_full_n1": {"kind": "sf", "opts": {"Skill Level": 20}, "limit": {"nodes": 1}, "label": "SF plná síla, 1 uzel"},
    "sf_full_d1": {"kind": "sf", "opts": {"Skill Level": 20}, "limit": {"depth": 1}, "label": "SF plná síla, hloubka 1"},
}
V1_PLAYERS = list(PLAYERS)

# Steeper ladder (v2): higher SelfElo with lower temperature / top-p, and weakened Stockfish in the form the app uses
# (Skill Level + node limit). The v1 bots stay in the field so the new scale is tied to the old one.
PLAYERS |= {
    "maia_e1000_t07": {"kind": "maia", "elo": 1000, "temperature": 0.7, "label": "Maia-3 5M Elo 1000, T 0,7"},
    "maia_e1300_t07_p09": {"kind": "maia", "elo": 1300, "temperature": 0.7, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 1300, T 0,7, TopP 0,9"},
    "maia_e1500_t05_p09": {"kind": "maia", "elo": 1500, "temperature": 0.5, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 1500, T 0,5, TopP 0,9"},
    "maia_e1800_t05_p09": {"kind": "maia", "elo": 1800, "temperature": 0.5, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 1800, T 0,5, TopP 0,9"},
    "maia_e2000_t05_p09": {"kind": "maia", "elo": 2000, "temperature": 0.5, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 2000, T 0,5, TopP 0,9"},
    "maia_e2200_t05_p09": {"kind": "maia", "elo": 2200, "temperature": 0.5, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 2200, T 0,5, TopP 0,9"},
    "maia_e2500_t03_p09": {"kind": "maia", "elo": 2500, "temperature": 0.3, "top_p": 0.9,
                           "label": "Maia-3 5M Elo 2500, T 0,3, TopP 0,9"},
    "sf_skill2_n5000": {"kind": "sf", "opts": {"Skill Level": 2}, "limit": {"nodes": 5000}, "label": "SF Skill 2, 5 000 uzlů"},
    "sf_skill4_n10000": {"kind": "sf", "opts": {"Skill Level": 4}, "limit": {"nodes": 10000},
                         "label": "SF Skill 4, 10 000 uzlů"},
    "sf_skill6_n20000": {"kind": "sf", "opts": {"Skill Level": 6}, "limit": {"nodes": 20000},
                         "label": "SF Skill 6, 20 000 uzlů"},
}
V2_PLAYERS = ["maia_e400", "maia_e800", "maia_e1000", "maia_e1500", "maia_e1800", "sf_elo1320",
              "maia_e1000_t07", "maia_e1300_t07_p09", "maia_e1500_t05_p09", "maia_e1800_t05_p09", "maia_e2000_t05_p09",
              "maia_e2200_t05_p09", "maia_e2500_t03_p09", "sf_skill2_n5000", "sf_skill4_n10000", "sf_skill6_n20000"]
PRESETS = {"v1": V1_PLAYERS, "v2": V2_PLAYERS}
ANCHOR = "maia_e1000"
OPPO_ELO = 800
MAX_PLIES = 400

_maia = None
_engines: dict = {}
_rng = None


def _init(seed):
    global _rng
    import torch

    torch.set_num_threads(1)
    _rng = np.random.default_rng(seed + mp.current_process()._identity[0] if mp.current_process()._identity else seed)


def _get_maia():
    global _maia
    if _maia is None:
        from maia3_port import Maia3

        _maia = Maia3("5m")
    return _maia


def _get_sf(name):
    if name not in _engines:
        e = chess.engine.SimpleEngine.popen_uci(stockfish_path())
        e.configure({"Threads": 1, "Hash": 16, **PLAYERS[name]["opts"]})
        _engines[name] = e
    return _engines[name]


def pick(name: str, board: chess.Board, game_id) -> chess.Move:
    p = PLAYERS[name]
    if p["kind"] == "random":
        return list(board.legal_moves)[int(_rng.integers(board.legal_moves.count()))]
    if p["kind"] == "maia":
        return _get_maia().choose(board, p["elo"], p.get("oppo", OPPO_ELO), p.get("temperature", 1.0),
                                  p.get("top_p", 1.0), _rng)
    eng = _get_sf(name)
    return eng.play(board, chess.engine.Limit(**p["limit"]), game=game_id).move


def play_game(task):
    white, black, opening, gid = task
    board = chess.Board()
    for u in opening:
        board.push_uci(u)
    game_key = object()
    while not board.is_game_over(claim_draw=True) and board.ply() < MAX_PLIES:
        name = white if board.turn == chess.WHITE else black
        board.push(pick(name, board, game_key))
    outcome = board.outcome(claim_draw=True)
    if outcome is None:
        score, term = 0.5, "max_plies"
    else:
        score = 1.0 if outcome.winner == chess.WHITE else 0.0 if outcome.winner == chess.BLACK else 0.5
        term = outcome.termination.name.lower()
    return {"white": white, "black": black, "gid": gid, "score_white": score, "termination": term,
            "plies": board.ply(), "moves": [m.uci() for m in board.move_stack]}


def make_openings(n: int, plies: int, seed: int) -> list[list[str]]:
    from maia3_port import Maia3

    maia = Maia3("5m", threads=4)
    rng = np.random.default_rng(seed)
    out, seen = [], set()
    while len(out) < n:
        b = chess.Board()
        for _ in range(plies):
            b.push(maia.choose(b, 1500, 1500, 1.0, 1.0, rng))
        key = tuple(m.uci() for m in b.move_stack)
        if key not in seen:
            seen.add(key)
            out.append(list(key))
    return out


def fit_elo(games: list[dict], names: list[str], anchor: str, prior_draws: float = 1.0) -> dict[str, float]:
    """Bradley-Terry MLE with a weak prior of virtual draws between every played pair."""
    idx = {n: i for i, n in enumerate(names)}
    w = defaultdict(float)
    cnt = defaultdict(float)
    for g in games:
        a, b = idx[g["white"]], idx[g["black"]]
        w[(a, b)] += g["score_white"]
        w[(b, a)] += 1 - g["score_white"]
        cnt[(a, b)] += 1
        cnt[(b, a)] += 1
    pairs = {(min(a, b), max(a, b)) for a, b in cnt}
    for a, b in pairs:
        for x, y in ((a, b), (b, a)):
            w[(x, y)] += 0.5 * prior_draws
            cnt[(x, y)] += prior_draws
    r = np.zeros(len(names))
    k = np.log(10) / 400
    for _ in range(3000):
        grad = np.zeros(len(names))
        hess = np.zeros(len(names))
        for (a, b), n in cnt.items():
            e = 1 / (1 + np.exp(-k * (r[a] - r[b])))
            grad[a] += k * (w[(a, b)] - n * e)
            hess[a] += k * k * n * e * (1 - e)
        step = grad / np.maximum(hess, 1e-9)
        r += np.clip(step, -100, 100)
        r -= r[idx[anchor]]
        if np.abs(step).max() < 1e-4:
            break
    return {n: float(r[idx[n]]) for n in names}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--openings", type=int, default=10)
    ap.add_argument("--opening-plies", type=int, default=4)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--players", nargs="+", default=None, help="Player keys; default is the --preset field")
    ap.add_argument("--preset", choices=list(PRESETS), default="v1")
    ap.add_argument("--anchor", default=ANCHOR)
    ap.add_argument("--tag", default="", help="Suffix of the output files, e.g. 'ladder_v2' -> results/bot_games_ladder_v2.json")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--bootstrap", type=int, default=300)
    args = ap.parse_args()
    args.players = args.players or PRESETS[args.preset]
    suffix = f"_{args.tag}" if args.tag else ""

    openings = make_openings(args.openings, args.opening_plies, args.seed)
    tasks = []
    for a, b in itertools.combinations(args.players, 2):
        for oi, op in enumerate(openings):
            tasks.append((a, b, op, f"{a}|{b}|{oi}|w"))
            tasks.append((b, a, op, f"{a}|{b}|{oi}|b"))
    random.Random(args.seed).shuffle(tasks)
    print(f"{len(tasks)} games, {len(args.players)} players, {len(openings)} openings x 2 colours per pair", flush=True)

    t0 = time.time()
    games = []
    with mp.Pool(args.workers, initializer=_init, initargs=(args.seed,)) as pool:
        for i, g in enumerate(pool.imap_unordered(play_game, tasks, chunksize=2), 1):
            games.append(g)
            if i % 200 == 0 or i == len(tasks):
                print(f"  {i}/{len(tasks)} games ({time.time() - t0:.0f} s)", flush=True)
    write_jsonl(DATA / f"bot_games{suffix}.jsonl", games)

    names = list(args.players)
    ratings = fit_elo(games, names, args.anchor)
    rng = random.Random(args.seed)
    boot = defaultdict(list)
    for _ in range(args.bootstrap):
        sample = [rng.choice(games) for _ in games]
        for n, v in fit_elo(sample, names, args.anchor).items():
            boot[n].append(v)

    score = defaultdict(lambda: [0.0, 0])
    pair = defaultdict(lambda: [0.0, 0])
    terms = defaultdict(lambda: defaultdict(int))
    plies = defaultdict(list)
    for g in games:
        for side, other, s in ((g["white"], g["black"], g["score_white"]), (g["black"], g["white"], 1 - g["score_white"])):
            score[side][0] += s
            score[side][1] += 1
            pair[(side, other)][0] += s
            pair[(side, other)][1] += 1
            terms[side][g["termination"]] += 1
            plies[side].append(g["plies"])

    out = {"anchor": args.anchor, "oppo_elo_for_maia": OPPO_ELO, "openings": len(openings),
           "opening_plies": args.opening_plies, "games": len(games), "players": {}}
    for n in sorted(names, key=lambda x: ratings[x]):
        b = sorted(boot[n])
        lo, hi = b[int(0.05 * len(b))], b[int(0.95 * len(b)) - 1]
        out["players"][n] = {
            "label": PLAYERS[n]["label"], "elo_vs_anchor": round(ratings[n]), "ci90": [round(lo), round(hi)],
            "score": round(score[n][0] / score[n][1], 3), "games": score[n][1],
            "terminations": dict(terms[n]), "median_plies": int(np.median(plies[n])),
            "vs": {o: round(pair[(n, o)][0] / pair[(n, o)][1], 3) for o in names if pair[(n, o)][1]},
        }
        print(f"{n:14s} {ratings[n]:7.0f}  CI90 [{lo:6.0f}, {hi:6.0f}]  score={score[n][0] / score[n][1]:.3f}")
    write_json(RESULTS / f"bot_games{suffix}.json", out)


if __name__ == "__main__":
    main()
