"""Verify the lesson content against Stockfish and the endgame tablebase (run before changing data/lessons.json).

    STOCKFISH_PATH=... python scripts/verify_lessons.py [--depth 20]

Checks that every repertoire move of the player loses less than an inaccuracy, lists the moves each "find" step
will accept (for a step that asks for mate, exactly the checkmating moves, as in the app), and confirms with the
Lichess tablebase that every goal starts from the promised exact result and that a mate fits the move limit by the
distance to mate. A result without DTM never verifies a mate limit. A start the 8-piece tables only bound
(maybe-win) is reported as "bound", not as verified: the app then counts the attempt only on an exact verdict later.
Prints one line per item and exits non-zero on any failure. Use --offline in CI to skip tablebase requests.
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

from tomchess.analysis.classify import INACCURACY, MISTAKE, ep  # noqa: E402
from tomchess.lessons.catalog import catalog  # noqa: E402
from tomchess.lessons.tablebase import CATEGORY, DEFAULT_URL, UNCERTAIN, USER_AGENT  # noqa: E402
from tomchess.training.puzzles import PuzzleBank  # noqa: E402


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


def check_choice(engine, name: str, step: dict, depth: int) -> int:
    """Check tactical soundness, not a ranking of two possible strategic goals."""
    board = chess.Board(step["fen"])
    loss, best, own = move_loss(engine, board, step["target"][0]["uci"], depth)
    other = engine.analyse(board, chess.engine.Limit(depth=depth),
                           root_moves=[chess.Move.from_uci(step["alternative"][0]["uci"])])
    ok = loss < MISTAKE
    if name == "mate-in-3/defence":
        ok = own["mate"] == 2 and other["score"].white().mate() == 1
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {step['target'][0]['san']} {own}, best {best}, "
          f"other {other['score'].white()}")
    return int(not ok)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--depth", type=int, default=20)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    engine = chess.engine.SimpleEngine.popen_uci(os.environ.get("STOCKFISH_PATH", "stockfish"))
    engine.configure({"Threads": 1, "Hash": 128})
    bank = PuzzleBank()
    checked = set()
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
                for line in lesson.lines:
                    for plan in line.plans:
                        failures += check_choice(engine, f"{lesson.id}/{line.id}/{plan['id']}", plan, args.depth)
                continue
            for step in lesson.steps:
                name = f"{lesson.id}/{step['id']}"
                if step["type"] == "puzzles":
                    for pid in step.get("examples", []):
                        if pid in checked:
                            continue
                        puzzle = bank.get(pid)
                        board = chess.Board(puzzle.fen)
                        board.push_uci(puzzle.moves[0])
                        verdict = engine.analyse(board, chess.engine.Limit(depth=args.depth))
                        if verdict["score"].relative.mate() != 3:
                            failures += 1
                            print(f"FAIL {name}/{pid}: {verdict['score']}")
                        checked.add(pid)
                    print(f"ok   {name}: puzzles {step['themes']} x{step['count']}")
                    continue
                if step["type"] == "choice":
                    failures += check_choice(engine, name, step, args.depth)
                    continue
                if args.offline and step["type"] == "goal":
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
    note = " (tablebases skipped)" if args.offline else f" ({bounded} bounded by the 8-piece tables)"
    print(f"{len(checked)} mate examples; {'checks passed' if not failures else f'{failures} failures'}{note}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
