"""Shared helpers for the engine-calibration spike.

Player identities never appear in code or committed outputs: usernames come from
environment variables (TOMCHESS_PLAYER_A, TOMCHESS_PLAYER_B, TOMCHESS_LICHESS_B)
or CLI arguments, and every downloaded file lives in the git-ignored data/ folder.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

import chess
import chess.engine

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RESULTS = ROOT / "results"
TOOLS = ROOT / "tools"
MODELS = ROOT / "models"

for _p in (DATA, RESULTS):
    _p.mkdir(exist_ok=True)

GAMES_FILE = DATA / "games.jsonl"
DECISIONS_FILE = DATA / "decisions.jsonl"
EVAL_DB = DATA / "evalcache.sqlite"

# Reference analysis budget. Every compared move (human or bot) is scored with the
# same single-threaded node budget so that differences come from the move, not the
# analysis depth.
REF_NODES = int(os.environ.get("REF_NODES", "200000"))
REF_HASH_MB = 32


def stockfish_path() -> str:
    env = os.environ.get("STOCKFISH_PATH")
    if env:
        return env
    candidates = sorted(TOOLS.glob("stockfish/**/stockfish*.exe")) + sorted(TOOLS.glob("stockfish/**/stockfish*"))
    for c in candidates:
        if c.is_file() and c.suffix in {".exe", ""}:
            return str(c)
    raise FileNotFoundError("Stockfish not found: set STOCKFISH_PATH or extract it into tools/stockfish/")


# --- Lichess conventions -------------------------------------------------------
# scalachess core/src/main/scala/eval.scala and lila modules/tree/src/main/Advice.scala
WC_MULTIPLIER = 0.00368208
CP_CEILING = 1000


def winning_chances(cp: float) -> float:
    """Lichess winning chances in [-1, 1] for a side-to-move centipawn score."""
    return max(-1.0, min(1.0, 2.0 / (1.0 + math.exp(-WC_MULTIPLIER * cp)) - 1.0))


def win_percent(cp: float) -> float:
    return 50.0 + 50.0 * winning_chances(max(-CP_CEILING, min(CP_CEILING, cp)))


@dataclass(frozen=True)
class Score:
    """Score from the point of view of the side to move."""

    kind: str  # "cp" or "mate"
    value: int

    def negate(self) -> "Score":
        return Score(self.kind, -self.value)

    @property
    def is_mate(self) -> bool:
        return self.kind == "mate"

    def ceiled_cp(self) -> int:
        if self.kind == "mate":
            return CP_CEILING if self.value > 0 else -CP_CEILING
        return max(-CP_CEILING, min(CP_CEILING, self.value))

    def win_percent(self) -> float:
        return win_percent(self.ceiled_cp())

    def to_json(self) -> list:
        return [self.kind, self.value]

    @staticmethod
    def from_json(v) -> "Score":
        return Score(v[0], int(v[1]))


# A position where the side to move is already checkmated. Mate distances are only
# used for their sign, and "-1" keeps the sign when the score is negated.
MATED = Score("mate", -1)


def terminal_score(board: chess.Board) -> Score | None:
    """Score for a finished position from the side-to-move point of view."""
    if board.is_checkmate():
        return MATED
    if board.is_stalemate() or board.is_insufficient_material():
        return Score("cp", 0)
    return None


def judge(before: Score, after: Score) -> str | None:
    """Lichess move judgement for the mover.

    ``before`` is the evaluation of the position before the move and ``after`` the
    evaluation after the move, both from the mover's point of view.
    Returns "inaccuracy", "mistake", "blunder" or None.
    """
    if not before.is_mate and not after.is_mate:
        delta = winning_chances(before.value) - winning_chances(after.value)
        if delta >= 0.3:
            return "blunder"
        if delta >= 0.2:
            return "mistake"
        if delta >= 0.1:
            return "inaccuracy"
        return None
    # Mate sequences (lila MateSequence/MateAdvice)
    before_mate_for_me = before.is_mate and before.value > 0
    after_mated = after.is_mate and after.value <= 0
    if not before.is_mate and after_mated:  # MateCreated
        prev_cp = before.value
        if prev_cp < -999:
            return "inaccuracy"
        if prev_cp < -700:
            return "mistake"
        return "blunder"
    if before_mate_for_me and not after.is_mate:  # MateLost
        cp = after.value
        if cp > 999:
            return "inaccuracy"
        if cp > 700:
            return "mistake"
        return "blunder"
    if before_mate_for_me and after_mated:  # mate lost and now being mated
        return "blunder"
    return None


def cp_loss(before: Score, after: Score) -> int:
    return max(0, before.ceiled_cp() - after.ceiled_cp())


def win_percent_loss(before: Score, after: Score) -> float:
    return max(0.0, before.win_percent() - after.win_percent())


# --- Positions -----------------------------------------------------------------
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def phase(board: chess.Board, ply: int) -> str:
    """Simplified version of the lila Divider: endgame by piece count, opening by move number."""
    majors_minors = sum(
        len(board.pieces(pt, c)) for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) for c in chess.COLORS
    )
    if majors_minors <= 6:
        return "endgame"
    if ply < 20:
        return "opening"
    return "middlegame"


def material_balance(board: chess.Board, color: chess.Color) -> int:
    s = 0
    for pt, v in PIECE_VALUES.items():
        s += v * (len(board.pieces(pt, color)) - len(board.pieces(pt, not color)))
    return s


# --- IO helpers ----------------------------------------------------------------

def read_jsonl(path: Path) -> Iterator[dict]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def write_jsonl(path: Path, rows: Iterable[dict]) -> int:
    n = 0
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    tmp.replace(path)
    return n


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


# --- Reference evaluation with a persistent cache -----------------------------

class EvalCache:
    def __init__(self, path: Path = EVAL_DB, nodes: int = REF_NODES):
        self.nodes = nodes
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=60)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS evals (fen TEXT, nodes INTEGER, kind TEXT, value INTEGER, best TEXT, "
            "PRIMARY KEY (fen, nodes))"
        )
        self.conn.commit()

    def get_many(self, fens: Iterable[str]) -> dict[str, tuple[Score, str | None]]:
        out = {}
        fens = list(set(fens))
        with self.lock:
            for i in range(0, len(fens), 500):
                chunk = fens[i:i + 500]
                q = "SELECT fen, kind, value, best FROM evals WHERE nodes=? AND fen IN (%s)" % ",".join("?" * len(chunk))
                for fen, kind, value, best in self.conn.execute(q, [self.nodes, *chunk]):
                    out[fen] = (Score(kind, value), best)
        return out

    def put_many(self, rows: list[tuple[str, Score, str | None]]) -> None:
        with self.lock:
            self.conn.executemany(
                "INSERT OR REPLACE INTO evals VALUES (?,?,?,?,?)",
                [(fen, self.nodes, s.kind, s.value, best) for fen, s, best in rows],
            )
            self.conn.commit()


def eval_key(board: chess.Board) -> str:
    return board.fen()


_worker_engine: chess.engine.SimpleEngine | None = None
_worker_nodes = REF_NODES


def _init_eval_worker(nodes: int):
    global _worker_engine, _worker_nodes
    _worker_nodes = nodes
    _worker_engine = chess.engine.SimpleEngine.popen_uci(stockfish_path())
    _worker_engine.configure({"Threads": 1, "Hash": REF_HASH_MB})


def _eval_fen(fen: str) -> tuple[str, Score, str | None]:
    board = chess.Board(fen)
    t = terminal_score(board)
    if t is not None:
        return fen, t, None
    info = _worker_engine.analyse(board, chess.engine.Limit(nodes=_worker_nodes))
    pov = info["score"].pov(board.turn)
    if pov.is_mate():
        m = pov.mate()
        s = Score("mate", m) if m != 0 else MATED
    else:
        s = Score("cp", int(pov.score()))
    pv = info.get("pv") or []
    return fen, s, (pv[0].uci() if pv else None)


def evaluate_fens(fens: Iterable[str], workers: int | None = None, cache: EvalCache | None = None,
                  progress: bool = True) -> dict[str, tuple[Score, str | None]]:
    """Evaluate positions with the reference Stockfish budget, using the cache."""
    import multiprocessing as mp
    import time

    cache = cache or EvalCache()
    fens = list(dict.fromkeys(fens))
    have = cache.get_many(fens)
    todo = [f for f in fens if f not in have]
    if todo:
        workers = workers or max(1, (os.cpu_count() or 4) - 4)
        t0 = time.time()
        batch: list = []
        with mp.Pool(workers, initializer=_init_eval_worker, initargs=(cache.nodes,)) as pool:
            for i, (fen, s, best) in enumerate(pool.imap_unordered(_eval_fen, todo, chunksize=4), 1):
                have[fen] = (s, best)
                batch.append((fen, s, best))
                if len(batch) >= 200:
                    cache.put_many(batch)
                    batch = []
                if progress and (i % 500 == 0 or i == len(todo)):
                    el = time.time() - t0
                    print(f"  evaluated {i}/{len(todo)} positions ({el:.0f} s)", flush=True)
        if batch:
            cache.put_many(batch)
    return have


def profile_key(row: dict) -> str:
    return f"{row['label']}·{row['platform']}"


# Games before this date were played at a clearly different rating (player B rose
# from ~150 to ~450 chess.com rapid), so profiles are also split by period.
CURRENT_SINCE_UNIX = 1767225600  # 2026-01-01 00:00 UTC
PERIOD_CURRENT, PERIOD_OLDER = "2026", "do 2025"


def period(end_time: int | None) -> str:
    return PERIOD_CURRENT if (end_time or 0) >= CURRENT_SINCE_UNIX else PERIOD_OLDER
