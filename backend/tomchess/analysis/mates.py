"""Proof of short forced mates by exhaustive defence, independent of engine depth.

The attacker tries the engine's move first, then checks, then captures. That ordering can miss a
quiet mating idea, so a failed search proves nothing; a successful one is checked against every legal
defence and is therefore a proof.
"""

from __future__ import annotations

import chess

BUDGET = 40_000


class _Budget:
    def __init__(self, nodes: int):
        self.left = nodes

    def spend(self) -> bool:
        self.left -= 1
        return self.left >= 0


def _candidates(board: chess.Board, hint: str | None, quiet: bool) -> list[chess.Move]:
    first = []
    if hint:
        move = chess.Move.from_uci(hint)
        if move in board.legal_moves:
            first.append(move)
    checks, captures, rest = [], [], []
    for move in board.legal_moves:
        if move in first:
            continue
        if board.gives_check(move):
            checks.append(move)
        elif board.is_capture(move) or move.promotion:
            captures.append(move)
        elif quiet:
            rest.append(move)
    return first + checks + captures + rest


def _mate(board: chess.Board, n: int, hints: list[str], budget: _Budget) -> list[chess.Move] | None:
    """A move sequence (attacker first) that mates in at most ``n`` attacker moves against any defence."""
    if n <= 0:
        return None
    hint = hints[0] if hints else None
    # Every mating move gives check, so the last move only needs checks.
    for move in _candidates(board, hint, quiet=n > 1):
        if n == 1 and not board.gives_check(move):
            continue
        if not budget.spend():
            return None
        board.push(move)
        try:
            if board.is_checkmate():
                return [move]
            if n == 1 or board.is_game_over():
                continue
            proof = _defend(board, n - 1, hints[1:] if move.uci() == hint else [], budget)
            if proof is not None:
                return [move] + proof
        finally:
            board.pop()
        if budget.left < 0:
            return None
    return None


def _defend(board: chess.Board, n: int, hints: list[str], budget: _Budget) -> list[chess.Move] | None:
    """Every defence still allows mate in ``n``; returns the main line after the engine's defence."""
    replies = list(board.legal_moves)
    if not replies:
        return None
    hint = hints[0] if hints else None
    replies.sort(key=lambda m: m.uci() != hint)
    main = None
    for reply in replies:
        if not budget.spend():
            return None
        board.push(reply)
        try:
            proof = _mate(board, n, hints[1:] if reply.uci() == hint else [], budget)
        finally:
            board.pop()
        if proof is None:
            return None
        if main is None:
            main = [reply] + proof
    return main


def mate_in(board: chess.Board, n: int, pv: list[str] | None = None, budget: int = BUDGET) -> list[chess.Move] | None:
    """Proven mate for the side to move within ``n`` of its moves, or ``None`` if not proven."""
    b = board.copy(stack=False)
    for depth in range(1, n + 1):
        proof = _mate(b, depth, list(pv or []), _Budget(budget))
        if proof:
            return proof
    return None


def mated_within(board: chess.Board, n: int, pv: list[str] | None = None, budget: int = BUDGET) -> bool:
    """The side to move is checkmated now or cannot avoid mate within ``n`` opponent moves."""
    if board.is_checkmate():
        return True
    if n <= 0:
        return False
    return _defend(board.copy(stack=False), n, list(pv or []), _Budget(budget)) is not None
