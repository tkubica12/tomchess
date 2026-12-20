"""Maia-3 inference (in-process, CPU).

Derived from CSSLab/maia3 at commit 1e13597c42d4858b7cfd7cfdae01e297263364b2
(maia3/models.py, dataset.py, utils.py, uci.py, model_registry.py), licensed
under AGPL-3.0, via the TomChess engine-calibration spike so that production
uses exactly the encoding and sampling that were calibrated. Module and
parameter names match the original so the published checkpoints load with
``strict=True``. Weights come from Hugging Face at a pinned revision and are
loaded with ``weights_only=True``.

Behaviour matches ``maia3-uci --use-uci-history``: the model sees up to eight
real previous positions, ``SelfElo``/``OppoElo`` condition the policy and moves
are sampled from the legal-move softmax with temperature and top-p.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import chess
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.nn import RMSNorm

BASE = dict(history=8, dim_emb=128, num_blocks=8, mlp_ratio=2.0, dropout=0.0, use_rms_norm=True,
            omit_qkv_biases=True, activation="gelu")
SPECS = {
    "maia3-5m": dict(repo="UofTCSSLab/Maia3-5M", file="maia3-5m.pt", revision="b6559de2398d7140b985f28fd2c19fb5e47ddabe",
                     cfg=dict(BASE, dim_vit=256, head_hid_dim=256, num_heads=8, gab_gen_size=64,
                              gab_per_square_dim=0, gab_intermediate_dim=64)),
    "maia3-23m": dict(repo="UofTCSSLab/Maia3-23M", file="maia3-23m.pt", revision="51a0145a8178046f7de23119160b136672deeb2b",
                      cfg=dict(BASE, dim_vit=512, head_hid_dim=512, num_heads=16, gab_gen_size=128,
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


RANK8 = [chess.square(f, 7) for f in range(8)]
_RANK7 = [chess.square(f, 6) for f in range(8)]
_PROMO_FROM = torch.tensor([_RANK7[ff] for ff in range(8) for tf in range(8) for _ in range(4)])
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
        promo_bias = self.promo_bias_proj(sq_to[:, RANK8, :]) * scale
        promo = scores[:, _PROMO_FROM, _PROMO_TO] + promo_bias[:, _PROMO_TOFILE, _PROMO_PIECE]
        logits_move = torch.cat([scores.reshape(b, 4096), promo], dim=1)
        v = self.last_ln(x.mean(dim=1))
        logits_value = self.fc_value(F.relu(self.fc_value_hid(v)))
        return logits_move, logits_value


def _all_moves() -> list[str]:
    moves = [chess.square_name(a) + chess.square_name(b) for a in range(64) for b in range(64)]
    moves += [f"{ff}7{tf}8{p}" for ff in "abcdefgh" for tf in "abcdefgh" for p in "qrbn"]
    return moves


ALL_MOVES = _all_moves()
MOVE_INDEX = {m: i for i, m in enumerate(ALL_MOVES)}
_PIECE_OFFSET = {chess.PAWN: 0, chess.KNIGHT: 1, chess.BISHOP: 2, chess.ROOK: 3, chess.QUEEN: 4, chess.KING: 5}


def _mirror_uci(uci: str) -> str:
    return uci[0] + str(9 - int(uci[1])) + uci[2] + str(9 - int(uci[3])) + uci[4:]


def tokenize_board(board: chess.Board) -> np.ndarray:
    t = np.zeros((64, 12), dtype=np.float32)
    if board.turn == chess.BLACK:
        board = board.mirror()
    for sq, piece in board.piece_map().items():
        t[sq, _PIECE_OFFSET[piece.piece_type] + (6 if piece.color == chess.BLACK else 0)] = 1.0
    return t


def encode_history(board: chess.Board, history: int = 8) -> np.ndarray:
    """(64, 12*history) tokens of the last ``history`` positions, oldest first."""
    b = board.copy()
    toks = [tokenize_board(b)]
    while len(toks) < history and b.move_stack:
        b.pop()
        toks.append(tokenize_board(b))
    toks.reverse()
    while len(toks) < history:
        toks.insert(0, toks[0])
    return np.concatenate(toks, axis=1)


def legal_index(board: chess.Board) -> tuple[list[chess.Move], np.ndarray]:
    moves = list(board.legal_moves)
    flip = board.turn == chess.BLACK
    idx = np.array([MOVE_INDEX[_mirror_uci(m.uci()) if flip else m.uci()] for m in moves], dtype=np.int64)
    return moves, idx


def download_checkpoint(model: str, cache_dir: str | None = None) -> Path:
    from huggingface_hub import hf_hub_download

    spec = SPECS[model]
    return Path(hf_hub_download(repo_id=spec["repo"], filename=spec["file"], revision=spec["revision"],
                                cache_dir=cache_dir))


def load_model(model: str, path: Path) -> MAIA3Model:
    cfg = Cfg(**SPECS[model]["cfg"])
    net = MAIA3Model(cfg)
    ckpt = torch.load(path, map_location="cpu", weights_only=True)
    state = ckpt["model_state_dict"] if isinstance(ckpt, dict) and "model_state_dict" in ckpt else ckpt
    state = {k.replace("smolgen", "gab"): v for k, v in state.items()}
    net.load_state_dict(state, strict=True)
    net.eval()
    return net


class Maia3:
    """Policy evaluation and move sampling with UCI-equivalent options."""

    def __init__(self, model: str, checkpoint: Path, threads: int | None = None):
        if threads:
            torch.set_num_threads(threads)
        self.model_name = model
        self.net = load_model(model, checkpoint)
        self.history = self.net.cfg.history

    @torch.inference_mode()
    def policy(self, board: chess.Board, self_elo: int, oppo_elo: int) -> tuple[list[chess.Move], torch.Tensor, list[float]]:
        """Legal moves, their logits and the value head WDL for the side to move."""
        moves, idx = legal_index(board)
        toks = torch.from_numpy(encode_history(board, self.history)).unsqueeze(0)
        logits, value = self.net(toks, torch.tensor([self_elo]), torch.tensor([oppo_elo]))
        loss, draw, win = torch.softmax(value[0].float(), dim=-1).tolist()
        return moves, logits[0][torch.from_numpy(idx)].float(), [win, draw, loss]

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
        moves, logits, _ = self.policy(board, self_elo, oppo_elo)
        return self.sample(moves, logits, temperature, top_p, rng or np.random.default_rng())

    def top_moves(self, board: chess.Board, self_elo: int, oppo_elo: int, k: int = 3) -> list[tuple[chess.Move, float]]:
        moves, logits, _ = self.policy(board, self_elo, oppo_elo)
        probs = torch.softmax(logits, dim=-1)
        order = torch.argsort(probs, descending=True)[:k].tolist()
        return [(moves[i], float(probs[i])) for i in order]
