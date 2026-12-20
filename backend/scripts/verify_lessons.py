"""Verify the lesson content against Stockfish and the endgame tablebase (run before changing data/lessons.json).

    STOCKFISH_PATH=... python scripts/verify_lessons.py [--depth 20]

Checks that every repertoire move of the player loses less than an inaccuracy, lists the moves each "find" step
will accept (for a step that asks for mate, exactly the checkmating moves, as in the app), and confirms with the
Lichess tablebase that every goal starts from the promised exact result and that a mate fits the move limit by the
distance to mate. A result without DTM never verifies a mate limit. A start the 8-piece tables only bound
(maybe-win) is reported as "bound", not as verified: the app then counts the attempt only on an exact verdict later.
Prints one line per item and exits non-zero on any failure. Needs network access.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import chess
import chess.engine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tomchess.analysis.classify import INACCURACY, ep  # noqa: E402
from tomchess.lessons.catalog import catalog  # noqa: E402
from tomchess.lessons.tablebase import CATEGORY, DEFAULT_URL, UNCERTAIN, USER_AGENT  # noqa: E402


def score_dict(score: chess.engine.PovScore) -> dict:
    white = score.white()
    return {"cp": white.score(), "mate": white.mate(), "wdl": [0, 1000, 0]}


def lines(engine, board: chess.Board, depth: int, multipv: int) -> list[tuple[str, dict]]:
    infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=multipv)
    return [(info["pv"][0].uci(), score_dict(info["score"])) for info in infos if info.get("pv")]


def move_loss(engine, board: chess.Board, uci: str, depth: int) -> tuple[float, dict, dict]:
    mover = "white" if board.turn == chess.WHITE else "black"
    best = lines(engine, board, depth, 1)[0][1]
    own = engine.analyse(board, chess.engine.Limit(depth=depth), root_moves=[chess.Move.from_uci(uci)])
    own_score = score_dict(own["score"])
    return max(0.0, ep(best, mover) - ep(own_score, mover)), best, own_score


def _mates(board: chess.Board, move: chess.Move) -> bool:
    board.push(move)
    try:
        return board.is_checkmate()
    finally:
        board.pop()


def tablebase(board: chess.Board) -> dict:
    url = DEFAULT_URL + "?" + urllib.parse.urlencode({"fen": board.fen()})
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except Exception:  # noqa: BLE001 - retried, then reported
            time.sleep(2 + 2 * attempt)
    raise RuntimeError("tablebase unavailable")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--depth", type=int, default=20)
    args = parser.parse_args()
    engine = chess.engine.SimpleEngine.popen_uci(os.environ.get("STOCKFISH_PATH", "stockfish"))
    engine.configure({"Threads": max(1, (os.cpu_count() or 2) // 2), "Hash": 256})
    failures = bounded = 0
    try:
        for lesson in catalog().lessons.values():
            if lesson.kind == "repertoire":
                worst = (0.0, "")
                for node in lesson.nodes.values():
                    if node.mover != lesson.side:
                        continue
                    before = chess.Board(lesson.nodes[node.parent].fen) if node.parent else chess.Board()
                    loss, _best, _own = move_loss(engine, before, node.uci, args.depth)
                    if loss >= INACCURACY:
                        failures += 1
                        print(f"FAIL {lesson.id} {node.san} after {before.fen()} loses {loss:.3f}")
                    worst = max(worst, (loss, node.san))
                print(f"ok   {lesson.id}: {sum(n.mover == lesson.side for n in lesson.nodes.values())} own moves, "
                      f"largest loss {worst[0]:.3f} ({worst[1]})")
                continue
            for step in lesson.steps:
                name = f"{lesson.id}/{step['id']}"
                if step["type"] == "puzzles":
                    print(f"ok   {name}: puzzles {step['themes']} x{step['count']}")
                    continue
                board = chess.Board(step["fen"])
                if step["type"] == "find" and step.get("mate"):
                    mates = [board.san(m) for m in board.legal_moves if board.gives_check(m) and _mates(board, m)]
                    ok = bool(mates)
                    print(f"{'ok  ' if ok else 'FAIL'} {name}: accepted only checkmate {mates}")
                    failures += 0 if ok else 1
                    continue
                if step["type"] == "find":
                    mover = step["side"]
                    found = lines(engine, board, args.depth, 6)
                    best = found[0][1]
                    accepted = [board.san(chess.Move.from_uci(u)) for u, s in found
                                if ep(best, mover) - ep(s, mover) < INACCURACY]
                    print(f"ok   {name}: accepted {accepted} (best {board.san(chess.Move.from_uci(found[0][0]))}, "
                          f"score {best})")
                    continue
                data = tablebase(board)
                wdl = CATEGORY.get(data["category"])
                want = 0 if step["goal"] == "hold" else 1
                keep = [m["san"] for m in data["moves"] if CATEGORY.get(m["category"]) is not None
                        and -CATEGORY[m["category"]] >= want]
                ok = wdl == want
                bound = data["category"] in UNCERTAIN
                detail = f"result {data['category']}, dtz {data.get('dtz')}, dtm {data.get('dtm')}, keep {len(keep)}/" \
                         f"{len(data['moves'])} {keep[:8]}"
                if step["goal"] == "mate":
                    # The game counts only a mate within the limit; WDL alone says nothing about how fast.
                    ok = ok and not bound and data.get("dtm") is not None \
                        and abs(data["dtm"]) <= 2 * step["maxMoves"] - 1
                status = "FAIL" if not ok else "bound" if bound else "ok  "
                print(f"{status} {name}: {step['goal']} {detail}")
                failures += 0 if ok else 1
                bounded += 1 if ok and bound else 0
                time.sleep(0.5)
    finally:
        engine.quit()
    note = f" ({bounded} only bounded by the 8-piece tables)" if bounded else ""
    print(f"{'all lesson content verified' if not failures else f'{failures} failures'}{note}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
