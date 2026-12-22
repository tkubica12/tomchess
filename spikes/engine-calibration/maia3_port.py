"""Minimal Maia-3 inference used by the calibration spike.

License: this file is a derivative of CSSLab/maia3 and is therefore distributed under
the GNU Affero General Public License v3 of the upstream project
(https://github.com/CSSLab/maia3/blob/1e13597c42d4858b7cfd7cfdae01e297263364b2/LICENSE),
NOT under the MIT license of the rest of this repository. Original work: the CSSLab
Maia-3 authors. Modifications: inference-only subset, no training code, batched
policy helper, temperature/top-p sampling helper.

Derived from CSSLab/maia3 at commit 1e13597c42d4858b7cfd7cfdae01e297263364b2
(maia3/models.py, dataset.py, utils.py, uci.py, model_registry.py). The module and
parameter names are kept identical so the published checkpoints load with
``strict=True``. Maia-3 is not published on a package index; this file lets the spike
run it without installing code from GitHub. Weights are downloaded from Hugging Face
at pinned revisions and loaded with ``weights_only=True``.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

import chess
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.nn import RMSNorm

MODELS_DIR = Path(__file__).resolve().parent / "models"

BASE = dict(history=8, dim_emb=128, num_blocks=8, mlp_ratio=2.0, dropout=0.0, use_rms_norm=True,
            omit_qkv_biases=True, activation="gelu")
SPECS = {
    "5m": dict(repo="UofTCSSLab/Maia3-5M", file="maia3-5m.pt", revision="b6559de2398d7140b985f28fd2c19fb5e47ddabe",
               cfg=dict(BASE, dim_vit=256, head_hid_dim=256, num_heads=8, gab_gen_size=64,
                        gab_per_square_dim=0, gab_intermediate_dim=64)),
    "23m": dict(repo="UofTCSSLab/Maia3-23M", file="maia3-23m.pt", revision="51a0145a8178046f7de23119160b136672deeb2b",
                cfg=dict(BASE, dim_vit=512, head_hid_dim=512, num_heads=16, gab_gen_size=128,
                         gab_per_square_dim=32, gab_intermediate_dim=128)),
    "79m": dict(repo="UofTCSSLab/Maia3-79M", file="maia3-79m.pt", revision="a107d6ceb7b298cb04ae1da4edffe2939858b894",
                cfg=dict(BASE, dim_vit=1024, head_hid_dim=1024, num_heads=32, gab_gen_size=128,
                         gab_per_square_dim=32, gab_intermediate_dim=128)),
}
ELO_MIN, ELO_MAX = 0, 5000


@dataclass
class Cfg:
    history: int
    dim_emb: int
    num_blocks: int
    mlp_ratio: float
    dropout: float
    use_rms_norm: bool
    omit_qkv_biases: bool
    activation: str
    dim_vit: int
    head_hid_dim: int
    num_heads: int
    gab_gen_size: int
    gab_per_square_dim: int
    gab_intermediate_dim: int


# --- model (same structure as maia3/models.py with use_gab=True) ---------------

class MHA(nn.Module):
    def __init__(self, cfg: Cfg, gab_weight: nn.Parameter):
        super().__init__()
        d = cfg.dim_vit
        self.mha = nn.MultiheadAttention(embed_dim=d, num_heads=cfg.num_heads, dropout=cfg.dropout,
                                         batch_first=True, bias=not cfg.omit_qkv_biases)
        self.num_heads = cfg.num_heads
        self.gen_size = cfg.gab_gen_size
        self.gab_weight = gab_weight
        if cfg.gab_per_square_dim == 0:
            self.sm1 = None
            self.sm2 = nn.Linear(d, cfg.gab_intermediate_dim)
        else:
            self.sm1 = nn.Linear(d, cfg.gab_per_square_dim)
            self.sm2 = nn.Linear(64 * cfg.gab_per_square_dim, cfg.gab_intermediate_dim)
        self.ln1 = nn.LayerNorm(cfg.gab_intermediate_dim)
        self.sm3 = nn.Linear(cfg.gab_intermediate_dim, cfg.num_heads * cfg.gab_gen_size)
        self.ln2 = nn.LayerNorm(cfg.num_heads * cfg.gab_gen_size)
        self.sm_act = nn.GELU()

    def _sq_bias(self, x):
        b = x.size(0)
        if self.sm1 is not None:
            y = self.sm_act(self.sm2(self.sm1(x).reshape(b, -1)))
        else:
            y = self.sm_act(self.sm2(torch.mean(x, dim=1)))
        y = self.ln1(y)
        y = self.sm_act(self.sm3(y))
        y = self.ln2(y).view(b, self.num_heads, self.gen_size)
        bias = torch.einsum("bhi,oi->bho", y, self.gab_weight)
        return bias.view(b, self.num_heads, 64, 64)

    def forward(self, x):
        bias = self._sq_bias(x).reshape(-1, 64, 64)
        return self.mha(x, x, x, need_weights=False, attn_mask=bias)


class EncoderOnlyBlock(nn.Module):
    def __init__(self, cfg: Cfg, gab_weight):
        super().__init__()
        d, ff = cfg.dim_vit, int(cfg.dim_vit * cfg.mlp_ratio)
        self.self_attn = MHA(cfg, gab_weight)
        self.linear1 = nn.Linear(d, ff)
        self.linear2 = nn.Linear(ff, d)
        norm = RMSNorm if cfg.use_rms_norm else nn.LayerNorm
        self.norm1 = norm(d)
        self.norm2 = norm(d)
        self.act = F.gelu if cfg.activation == "gelu" else F.relu

    def forward(self, x):
        sa, _ = self.self_attn(x)
        x = self.norm1(x + sa)
        x = self.norm2(x + self.linear2(self.act(self.linear1(x))))
        return x


class Encoder(nn.Module):
    def __init__(self, cfg: Cfg, gab_weight):
        super().__init__()
        self.layers = nn.ModuleList([EncoderOnlyBlock(cfg, gab_weight) for _ in range(cfg.num_blocks)])
        self.norm = nn.LayerNorm(cfg.dim_vit)

    def forward(self, x):
        for blk in self.layers:
            x = blk(x)
        return self.norm(x)


RANK7 = [chess.square(f, 6) for f in range(8)]
RANK8 = [chess.square(f, 7) for f in range(8)]
_PROMO_FROM = torch.tensor([RANK7[ff] for ff in range(8) for tf in range(8) for _ in range(4)])
_PROMO_TO = torch.tensor([RANK8[tf] for ff in range(8) for tf in range(8) for _ in range(4)])
_PROMO_TOFILE = torch.tensor([tf for ff in range(8) for tf in range(8) for _ in range(4)])
_PROMO_PIECE = torch.tensor([p for ff in range(8) for tf in range(8) for p in range(4)])


class MAIA3Model(nn.Module):
    def __init__(self, cfg: Cfg):
        super().__init__()
        self.cfg = cfg
        self.elo_embedding_low = nn.Embedding(1, cfg.dim_emb)
        self.elo_embedding_high = nn.Embedding(1, cfg.dim_emb)
        self.token_projection = nn.Linear(12 * cfg.history + 2 * cfg.dim_emb, cfg.dim_vit)
        self.gab_shared_weight = nn.Parameter(torch.empty(64 * 64, cfg.gab_gen_size))
        self.transformer = Encoder(cfg, self.gab_shared_weight)
        self.last_ln = nn.LayerNorm(cfg.dim_vit)
        self.fc_value_hid = nn.Linear(cfg.dim_vit, cfg.head_hid_dim)
        self.fc_value = nn.Linear(cfg.head_hid_dim, 3)
        self.fc_ponder_hid = nn.Linear(cfg.dim_vit, cfg.head_hid_dim)
        self.fc_ponder = nn.Linear(cfg.head_hid_dim, 1)
        self.proj_sq_from = nn.Linear(cfg.dim_vit, cfg.head_hid_dim, bias=False)
        self.proj_sq_to = nn.Linear(cfg.dim_vit, cfg.head_hid_dim, bias=False)
        self.promo_bias_proj = nn.Linear(cfg.head_hid_dim, 4, bias=False)

    def interpolate_elo(self, elos):
        # Linear blend of two learned vectors over [0, 5000] (maia3/models.py).
        w_low = torch.clamp(elos.float(), ELO_MIN, ELO_MAX) / ELO_MAX
        idx = torch.zeros_like(elos, dtype=torch.long)
        return w_low.unsqueeze(1) * self.elo_embedding_low(idx) + (1 - w_low).unsqueeze(1) * self.elo_embedding_high(idx)

    def forward(self, tokens, self_elos, oppo_elos):
        """tokens: (B, 64, 12*history); elos: (B,). Returns move logits (B, 4352) and value logits (B, 3)."""
        b = tokens.size(0)
        se = self.interpolate_elo(self_elos).unsqueeze(1).expand(-1, 64, -1)
        oe = self.interpolate_elo(oppo_elos).unsqueeze(1).expand(-1, 64, -1)
        x = self.token_projection(torch.cat([tokens, se, oe], dim=-1))
        x = self.transformer(x)
        sq_from = self.proj_sq_from(x)
        sq_to = self.proj_sq_to(x)
        scale = math.sqrt(self.cfg.head_hid_dim)
        scores = torch.einsum("bid,bjd->bij", sq_from, sq_to) / scale
        promo_bias = self.promo_bias_proj(sq_to[:, RANK8, :]) * scale  # (B, 8, 4)
        promo = scores[:, _PROMO_FROM, _PROMO_TO] + promo_bias[:, _PROMO_TOFILE, _PROMO_PIECE]
        logits_move = torch.cat([scores.reshape(b, 4096), promo], dim=1)
        v = self.last_ln(x.mean(dim=1))
        logits_value = self.fc_value(F.relu(self.fc_value_hid(v)))
        return logits_move, logits_value


# --- encoding (maia3/dataset.py, utils.py) -------------------------------------

from maia3_encoding import ALL_MOVES, MOVE_INDEX, encode_history, legal_index, tokenize_board  # noqa: E402,F401


# --- loading -------------------------------------------------------------------

def checkpoint_path(size: str) -> Path:
    from huggingface_hub import hf_hub_download

    spec = SPECS[size]
    return Path(hf_hub_download(repo_id=spec["repo"], filename=spec["file"], revision=spec["revision"],
                                cache_dir=str(MODELS_DIR)))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_model(size: str = "5m", path: Path | None = None) -> MAIA3Model:
    cfg = Cfg(**SPECS[size]["cfg"])
    model = MAIA3Model(cfg)
    ckpt = torch.load(path or checkpoint_path(size), map_location="cpu", weights_only=True)
    state = ckpt["model_state_dict"] if isinstance(ckpt, dict) and "model_state_dict" in ckpt else ckpt
    state = {k.replace("smolgen", "gab"): v for k, v in state.items()}
    model.load_state_dict(state, strict=True)
    model.eval()
    return model


class Maia3:
    """Batched policy evaluation and move sampling with UCI-equivalent options."""

    def __init__(self, size: str = "5m", threads: int | None = None):
        if threads:
            torch.set_num_threads(threads)
        self.size = size
        self.model = load_model(size)
        self.history = self.model.cfg.history

    @torch.inference_mode()
    def legal_logits(self, boards: list[chess.Board], self_elos, oppo_elos):
        """Returns per board (legal moves, logits over them)."""
        if not boards:
            return []
        enc = [self.encode(b) for b in boards]
        return self.legal_logits_encoded(enc, self_elos, oppo_elos)

    def encode(self, board: chess.Board):
        moves, idx = legal_index(board)
        return encode_history(board, self.history), moves, idx

    @torch.inference_mode()
    def legal_logits_encoded(self, enc, self_elos, oppo_elos):
        """Like legal_logits for precomputed ``encode()`` results (reused across Elo values)."""
        toks = torch.from_numpy(np.stack([e[0] for e in enc]))
        se = torch.as_tensor(np.broadcast_to(np.asarray(self_elos), (len(enc),)).copy(), dtype=torch.long)
        oe = torch.as_tensor(np.broadcast_to(np.asarray(oppo_elos), (len(enc),)).copy(), dtype=torch.long)
        logits, _ = self.model(toks, se, oe)
        return [(moves, row[torch.from_numpy(idx)].float()) for (_, moves, idx), row in zip(enc, logits)]

    def policies(self, boards, self_elos, oppo_elos, batch: int = 256, encoded=None):
        res = []
        n = len(encoded) if encoded is not None else len(boards)
        se = np.broadcast_to(np.asarray(self_elos), (n,))
        oe = np.broadcast_to(np.asarray(oppo_elos), (n,))
        for i in range(0, n, batch):
            enc = encoded[i:i + batch] if encoded is not None else [self.encode(b) for b in boards[i:i + batch]]
            for moves, lg in self.legal_logits_encoded(enc, se[i:i + batch], oe[i:i + batch]):
                res.append((moves, torch.softmax(lg, dim=-1).numpy()))
        return res

    @staticmethod
    def sample(moves, logits: torch.Tensor, temperature: float, top_p: float, rng: np.random.Generator) -> chess.Move:
        """Same rule as maia3/uci.py sample_from_logits."""
        if temperature <= 0:
            return moves[int(torch.argmax(logits))]
        probs = torch.softmax(logits / temperature, dim=-1).double().numpy()
        if top_p < 1.0:
            order = np.argsort(-probs, kind="stable")
            cum = np.cumsum(probs[order])
            keep = cum <= top_p
            keep[0] = True
            kept = order[keep]
            p = probs[kept] / probs[kept].sum()
            return moves[int(rng.choice(kept, p=p))]
        probs = probs / probs.sum()
        return moves[int(rng.choice(len(moves), p=probs))]

    def choose(self, board: chess.Board, self_elo: int, oppo_elo: int, temperature: float = 1.0,
               top_p: float = 1.0, rng: np.random.Generator | None = None) -> chess.Move:
        rng = rng or np.random.default_rng()
        moves, lg = self.legal_logits([board], [self_elo], [oppo_elo])[0]
        return self.sample(moves, lg, temperature, top_p, rng)
