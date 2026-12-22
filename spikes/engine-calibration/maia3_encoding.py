"""Torch-free Maia-3 input/output encoding (board history tokens, move vocabulary).

License: derivative of CSSLab/maia3 (maia3/dataset.py, utils.py) at commit
1e13597c42d4858b7cfd7cfdae01e297263364b2 and therefore distributed under the GNU
Affero General Public License v3 of the upstream project, NOT under the MIT license
of the rest of this repository. Kept separate from maia3_port.py so an ONNX Runtime
deployment can encode positions without importing PyTorch.
"""

from __future__ import annotations

import chess
import numpy as np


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
    """(64, 12*history) tokens of the last ``history`` positions, oldest first.

    Matches ``--use-uci-history``: each past position is tokenised from its own side
    to move and the earliest available position pads a short history.
    """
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
