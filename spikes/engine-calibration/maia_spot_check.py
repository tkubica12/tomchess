"""Spot check of Maia-3 behaviour at low Elo on generic (non-player) positions.

Writes results/maia_spot_check.json: probability of the mate in one in the
Scholar's mate trap and the top first moves from the initial position.
"""

from __future__ import annotations

import chess

from common import RESULTS, write_json
from maia3_port import Maia3

ELOS = (0, 200, 400, 600, 800, 1000, 1500)


def main():
    m = Maia3("5m", threads=2)
    trap = chess.Board()
    for u in "e2e4 e7e5 f1c4 b8c6 d1h5 g8f6".split():
        trap.push_uci(u)
    start = chess.Board()
    out = {"model": "Maia-3 5M, SelfElo = OppoElo", "mate_in_one": "1.e4 e5 2.Bc4 Nc6 3.Qh5 Nf6?? 4.Qxf7#", "elo": {}}
    for elo in ELOS:
        (mv, p), = m.policies([trap], [elo], [elo])
        mate = float(dict(zip([x.uci() for x in mv], p))["h5f7"])
        (mv0, p0), = m.policies([start], [elo], [elo])
        top = sorted(zip([x.uci() for x in mv0], p0), key=lambda t: -t[1])[:3]
        out["elo"][str(elo)] = {"p_mate_in_one": round(mate, 3),
                                "start_top3": [[u, round(float(q), 3)] for u, q in top]}
        print(elo, out["elo"][str(elo)])
    write_json(RESULTS / "maia_spot_check.json", out)


if __name__ == "__main__":
    main()
