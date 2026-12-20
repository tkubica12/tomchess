"""CPU latency, memory and footprint benchmark for sizing Azure Container Apps.

Every measurement runs in a fresh Python subprocess so cold-start time and RSS are
not polluted by earlier work. Results: results/bench.json.

Measured on the machine that runs the script; see README for the hardware used.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from common import MODELS, RESULTS, stockfish_path, write_json  # noqa: E402

N_POSITIONS = 120


def _positions():
    """Deterministic varied positions from Maia self-play (no player data)."""
    import chess
    import numpy as np
    from maia3_port import Maia3

    maia = Maia3("5m")
    rng = np.random.default_rng(1)
    boards = []
    while len(boards) < N_POSITIONS:
        b = chess.Board()
        target = int(rng.integers(6, 80))
        while b.ply() < target and not b.is_game_over():
            b.push(maia.choose(b, 1100, 1100, 1.0, 1.0, rng))
        if not b.is_game_over():
            boards.append(b)
    return boards


def _pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 2)


def child_torch(size: str, threads: int) -> dict:
    t0 = time.perf_counter()
    import psutil
    import torch

    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    t_import = time.perf_counter() - t0
    from maia3_port import Maia3, checkpoint_path

    checkpoint_path(size)  # already cached; measure only load
    t1 = time.perf_counter()
    maia = Maia3(size)
    import chess
    import numpy as np

    b = chess.Board()
    maia.choose(b, 800, 800, 1.0, 1.0, np.random.default_rng(0))
    t_first = time.perf_counter() - t1
    rss_loaded = psutil.Process().memory_info().rss
    boards = _positions_light()
    rng = np.random.default_rng(0)
    lat = []
    for bd in boards:
        s = time.perf_counter()
        maia.choose(bd, 800, 800, 1.0, 1.0, rng)
        lat.append(1000 * (time.perf_counter() - s))
    return {"import_s": round(t_import, 2), "load_and_first_move_s": round(t_first, 2),
            "rss_mb_after_load": round(rss_loaded / 2**20), "rss_mb_after_moves": round(psutil.Process().memory_info().rss / 2**20),
            "ms_p50": _pct(lat, 0.5), "ms_p95": _pct(lat, 0.95), "positions": len(lat)}


def export_onnx(size: str) -> Path:
    import torch
    import torch.nn as nn
    from maia3_port import Maia3

    class RMSNormExport(nn.Module):
        def __init__(self, src):
            super().__init__()
            self.weight = src.weight
            self.eps = src.eps

        def forward(self, x):
            eps = self.eps if self.eps is not None else torch.finfo(x.dtype).eps
            return x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + eps) * self.weight

    model = Maia3(size).model
    for blk in model.transformer.layers:
        blk.norm1 = RMSNormExport(blk.norm1)
        blk.norm2 = RMSNormExport(blk.norm2)
    path = MODELS / f"maia3-{size}.onnx"
    toks = torch.zeros(2, 64, 96)
    elos = torch.tensor([800, 800], dtype=torch.long)
    with torch.no_grad():
        torch.onnx.export(model, (toks, elos, elos), str(path), input_names=["tokens", "self_elo", "oppo_elo"],
                          output_names=["move_logits", "value_logits"], opset_version=17, dynamo=False,
                          dynamic_axes={"tokens": {0: "b"}, "self_elo": {0: "b"}, "oppo_elo": {0: "b"},
                                        "move_logits": {0: "b"}, "value_logits": {0: "b"}})
    return path


def check_onnx(size: str) -> dict:
    """Max absolute difference of ONNX Runtime vs PyTorch logits on real encodings."""
    import numpy as np
    import onnxruntime as ort
    import torch
    from maia3_port import Maia3, encode_history

    maia = Maia3(size)
    boards = _positions_light()[:64]
    toks = np.stack([encode_history(b) for b in boards])
    elos = np.array([300 + 25 * i for i in range(len(boards))], dtype=np.int64)
    with torch.no_grad():
        ref = maia.model(torch.from_numpy(toks), torch.from_numpy(elos), torch.from_numpy(elos[::-1].copy()))[0].numpy()
    sess = ort.InferenceSession(str(MODELS / f"maia3-{size}.onnx"), providers=["CPUExecutionProvider"])
    out = sess.run(None, {"tokens": toks, "self_elo": elos, "oppo_elo": elos[::-1].copy()})[0]
    same_argmax = float(np.mean(out.argmax(1) == ref.argmax(1)))
    return {"max_abs_logit_diff": float(np.abs(out - ref).max()), "same_argmax_share": same_argmax}


def child_onnx(size: str, threads: int) -> dict:
    t0 = time.perf_counter()
    import chess
    import numpy as np
    import onnxruntime as ort
    import psutil

    from maia3_encoding import encode_history, legal_index

    t_import = time.perf_counter() - t0
    torch_loaded = "torch" in sys.modules

    t1 = time.perf_counter()
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(str(MODELS / f"maia3-{size}.onnx"), so, providers=["CPUExecutionProvider"])

    def choose(b):
        toks = encode_history(b)[None]
        e = np.array([800], dtype=np.int64)
        logits = sess.run(["move_logits"], {"tokens": toks, "self_elo": e, "oppo_elo": e})[0][0]
        moves, idx = legal_index(b)
        lg = logits[idx]
        p = np.exp(lg - lg.max())
        p /= p.sum()
        return moves[int(np.random.default_rng().choice(len(moves), p=p))]

    choose(chess.Board())
    t_first = time.perf_counter() - t1
    rss_loaded = psutil.Process().memory_info().rss
    boards = _positions_light()
    lat = []
    for bd in boards:
        s = time.perf_counter()
        choose(bd)
        lat.append(1000 * (time.perf_counter() - s))
    return {"import_s": round(t_import, 2), "load_and_first_move_s": round(t_first, 2),
            "rss_mb_after_load": round(rss_loaded / 2**20), "ms_p50": _pct(lat, 0.5), "ms_p95": _pct(lat, 0.95),
            "positions": len(lat), "torch_loaded": torch_loaded}


def _positions_light():
    """Positions without importing torch (replays stored self-play move lists)."""
    import chess

    path = MODELS / "bench_positions.json"
    out = []
    for moves in json.loads(path.read_text()):
        b = chess.Board()
        for u in moves:
            b.push_uci(u)
        out.append(b)
    return out


def child_stockfish(opts: dict, limit: dict) -> dict:
    import chess
    import chess.engine
    import psutil

    boards = _positions_light()
    t0 = time.perf_counter()
    eng = chess.engine.SimpleEngine.popen_uci(stockfish_path())
    eng.configure({"Threads": 1, "Hash": 16, **opts})
    t_start = time.perf_counter() - t0
    lat = []
    for b in boards:
        s = time.perf_counter()
        eng.play(b, chess.engine.Limit(**limit), game=object())
        lat.append(1000 * (time.perf_counter() - s))
    rss = psutil.Process(eng.transport.get_pid()).memory_info().rss
    eng.quit()
    return {"start_s": round(t_start, 2), "rss_mb": round(rss / 2**20), "ms_p50": _pct(lat, 0.5),
            "ms_p95": _pct(lat, 0.95), "positions": len(lat)}


def run_child(fn: str, *a) -> dict:
    code = f"import json,sys; sys.path.insert(0, r'{ROOT}'); import bench; print('RESULT'+json.dumps(bench.{fn}(*{a!r})))"
    env = dict(os.environ, HF_HUB_DISABLE_SYMLINKS_WARNING="1", HF_HUB_OFFLINE="1")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT)
    for line in p.stdout.splitlines():
        if line.startswith("RESULT"):
            return json.loads(line[6:])
    raise RuntimeError(p.stderr[-2000:])


def dir_size_mb(path: Path) -> float:
    return round(sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 2**20, 1)


def install_sizes() -> dict:
    import site

    sp = Path([p for p in site.getsitepackages() if p.endswith("site-packages")][0])
    groups = {"torch (Windows CPU wheel)": ["torch", "torch-*.dist-info", "functorch", "torchgen"],
              "onnxruntime": ["onnxruntime", "onnxruntime-*.dist-info"],
              "numpy": ["numpy", "numpy.libs", "numpy-*.dist-info"],
              "chess": ["chess", "chess-*.dist-info"],
              "sympy+networkx+mpmath (torch deps)": ["sympy", "networkx", "mpmath"]}
    out = {}
    for name, pats in groups.items():
        total = 0.0
        for pat in pats:
            for p in sp.glob(pat):
                total += dir_size_mb(p) if p.is_dir() else p.stat().st_size / 2**20
        out[name] = round(total, 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", nargs="+", default=["5m", "23m"])
    ap.add_argument("--threads", nargs="+", type=int, default=[1, 2])
    ap.add_argument("--maia-only", action="store_true",
                    help="Measure only the given Maia sizes and merge them into an existing results/bench.json")
    args = ap.parse_args()

    import platform as _pf

    import psutil

    # Store benchmark positions once so non-torch children can replay them.
    if not (MODELS / "bench_positions.json").exists():
        boards = _positions()
        (MODELS / "bench_positions.json").write_text(json.dumps([[m.uci() for m in b.move_stack] for b in boards]))

    res = {"machine": {"cpu": _cpu_name(), "logical_cpus": os.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30),
                       "os": f"{platform.system()} {platform.release()}", "python": _pf.python_version()},
           "positions": N_POSITIONS, "maia_torch": {}, "maia_onnx": {}, "stockfish": {}}
    if args.maia_only:
        res = json.loads((RESULTS / "bench.json").read_text(encoding="utf-8"))
    for size in args.sizes:
        for th in args.threads:
            r = run_child("child_torch", size, th)
            res["maia_torch"][f"{size}_threads{th}"] = r
            print("torch", size, th, r, flush=True)
        export_onnx(size)
        res["maia_onnx"][f"{size}_file_mb"] = round((MODELS / f"maia3-{size}.onnx").stat().st_size / 2**20, 1)
        res["maia_onnx"][f"{size}_equivalence"] = run_child("check_onnx", size)
        print("onnx check", size, res["maia_onnx"][f"{size}_equivalence"], flush=True)
        for th in args.threads:
            r = run_child("child_onnx", size, th)
            res["maia_onnx"][f"{size}_threads{th}"] = r
            print("onnx", size, th, r, flush=True)
    if args.maia_only:
        res["checkpoint_mb"] |= {s: _checkpoint_mb(s) for s in args.sizes}
        write_json(RESULTS / "bench.json", res)
        return
    sf_cfgs = {
        "UCI_Elo 1320, 2000 uzlů": ({"UCI_LimitStrength": True, "UCI_Elo": 1320}, {"nodes": 2000}),
        "plná síla, 1 uzel": ({}, {"nodes": 1}),
        "plná síla, hloubka 1": ({}, {"depth": 1}),
        "rozbor 200k uzlů": ({}, {"nodes": 200_000}),
        "rozbor 1M uzlů": ({}, {"nodes": 1_000_000}),
    }
    for name, (opts, limit) in sf_cfgs.items():
        r = run_child("child_stockfish", opts, limit)
        res["stockfish"][name] = r
        print("sf", name, r, flush=True)
    res["stockfish_binary_mb"] = round(Path(stockfish_path()).stat().st_size / 2**20, 1)
    res["install_sizes_mb"] = install_sizes()
    res["checkpoint_mb"] = {s: _checkpoint_mb(s) for s in args.sizes}
    write_json(RESULTS / "bench.json", res)


def _checkpoint_mb(size: str) -> float:
    files = list(MODELS.rglob(f"maia3-{size}.pt"))
    return round(sum(f.stat().st_size for f in files) / 2**20 / max(1, len(files)), 1)


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                                 capture_output=True, text=True).stdout.strip()
            if out:
                return out
        except OSError:
            pass
    return platform.processor()


if __name__ == "__main__":
    main()
