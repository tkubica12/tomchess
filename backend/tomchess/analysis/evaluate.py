"""Engine evaluation of a finished game, position by position.

This is the factual base for the review: every number shown to the player and every
line the coach may cite comes from here, never from the language model.
"""

from __future__ import annotations

import copy

import chess

from ..games.rules import build_board

ANALYSIS_VERSION = 5


def analysis_item_id(game_id: str) -> str:
    return f"analysis:{game_id}"


def _terminal(board: chess.Board) -> dict:
    if board.is_checkmate():
        white_won = board.turn == chess.BLACK
        return {"cp": None, "mate": 0, "wdl": [1000, 0, 0] if white_won else [0, 0, 1000]}
    return {"cp": 0, "mate": None, "wdl": [0, 1000, 0]}


def _san_line(board: chess.Board, pv: list[str], limit: int = 10) -> list[str]:
    out = []
    b = board.copy(stack=False)
    for uci in pv[:limit]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        out.append(b.san(move))
        b.push(move)
    return out


def line_dict(board: chess.Board, line) -> dict:
    """Serialise an engine line; ``pv`` is cut to its legal prefix so every move can be replayed."""
    san = _san_line(board, line.pv)
    return {
        "uci": line.pv[0],
        "san": board.san(chess.Move.from_uci(line.pv[0])),
        "pv": line.pv[:len(san)],
        "pvSan": san,
        "cp": line.cp,
        "mate": line.mate,
        "wdl": list(line.wdl),
        "depth": line.depth,
    }


def position_key(ply: int, fen: str) -> str:
    """Key of a searched position: the same FEN at the same index of the game is the same position."""
    return f"{ply}|{fen}"


def search_params(depth: int, max_time_s: float, multipv: int) -> dict:
    return {"depth": depth, "maxTime": float(max_time_s), "multipv": multipv}


def stored_searches(blocks) -> dict[str, dict]:
    """Searches saved during the game (``{"depth", "maxTime", "multipv", "positions": {key: {"eval", "lines"}}}``
    blocks) by position key, each with the parameters it ran with. The first block that has a position wins, so a
    position has one value however often it was saved."""
    out: dict[str, dict] = {}
    for block in blocks:
        if not isinstance(block, dict):
            continue
        params = {k: block.get(k) for k in ("depth", "maxTime", "multipv")}
        for key, value in (block.get("positions") or {}).items():
            if isinstance(value, dict) and "eval" in value and "lines" in value:
                out.setdefault(key, {"eval": value["eval"], "lines": value["lines"], **params})
    return out


def reusable(known: dict[str, dict] | None, ply: int, fen: str, depth: int, max_time_s: float,
              multipv: int) -> dict | None:
    """A saved search of this position made with exactly this depth, time and number of lines."""
    value = (known or {}).get(position_key(ply, fen))
    if not value:
        return None
    try:
        same = (value.get("depth") == depth and float(value.get("maxTime")) == float(max_time_s)
                and value.get("multipv") == multipv)
    except (TypeError, ValueError):
        return None
    return value if same else None


def adopt_known(positions: list[dict], known: dict[str, dict] | None, depth: int, max_time_s: float,
                multipv: int = 3) -> int:
    """Replace this analysis's own search of a position by a saved one with the same parameters; returns how many
    positions changed. Maia's predictions stay: they do not depend on the search."""
    changed = 0
    for entry in positions:
        value = reusable(known, entry["ply"], entry["fen"], depth, max_time_s, multipv)
        if value and (entry.get("eval") != value["eval"] or entry.get("lines") != value["lines"]):
            entry["eval"] = copy.deepcopy(value["eval"])
            entry["lines"] = copy.deepcopy(value["lines"])
            changed += 1
    return changed


async def search_position(engines, board: chess.Board, depth: int, max_time_s: float, multipv: int = 3) -> dict:
    """The review's search of one position: ``eval`` of the first line and every line that has moves."""
    if board.is_game_over(claim_draw=False):
        return {"eval": _terminal(board), "lines": []}
    count = min(multipv, board.legal_moves.count())
    lines = await engines.deep_eval(board, depth=depth, max_time_s=max_time_s, multipv=count)
    if not lines:
        raise RuntimeError("engine returned no line")
    best = lines[0]
    return {"eval": {"cp": best.cp, "mate": best.mate, "wdl": list(best.wdl)},
            "lines": [line_dict(board, line) for line in lines if line.pv]}


async def evaluate_positions(engines, doc: dict, depth: int, max_time_s: float, multipv: int = 3,
                             human_elo: int | None = None, known: dict[str, dict] | None = None) -> list[dict]:
    """Evaluate the start position and the position after every move (scores from White's view).

    Where the player is to move, Maia-3 also predicts the most likely human moves at ``human_elo``;
    when its favourite differs from the played and engine lines, that move gets its own engine line.

    ``known`` (from :func:`stored_searches`) holds searches already made during the game, such as the live coach's
    confirmations: a position with the same ply, FEN, depth, time and number of lines is not searched again, so the
    review grades a move on exactly the values the live grade was confirmed with.
    """
    board = build_board(doc.get("initialFen"), doc.get("setupMoves", []))
    moves = [m["uci"] for m in doc["moves"]]
    human_color = doc.get("humanColor")
    positions: list[dict] = []
    for ply in range(len(moves) + 1):
        entry: dict = {"ply": ply, "fen": board.fen(), "turn": "white" if board.turn == chess.WHITE else "black"}
        saved = reusable(known, ply, entry["fen"], depth, max_time_s, multipv)
        if board.is_game_over(claim_draw=False):
            entry["eval"] = _terminal(board)
            entry["lines"] = []
        else:
            if saved:
                entry["eval"] = copy.deepcopy(saved["eval"])
                entry["lines"] = copy.deepcopy(saved["lines"])
            else:
                try:
                    entry.update(await search_position(engines, board, depth, max_time_s, multipv))
                except RuntimeError as exc:
                    raise RuntimeError(f"{exc} at ply {ply}") from exc
            if human_elo is not None and entry["turn"] == human_color:
                await _human(engines, board, entry, human_elo, moves[ply] if ply < len(moves) else None,
                             depth, max_time_s)
        if ply < len(moves):
            move = chess.Move.from_uci(moves[ply])
            entry["played"] = {"uci": move.uci(), "san": board.san(move), "by": doc["moves"][ply]["by"]}
            board.push(move)
        positions.append(entry)
    return positions


async def _human(engines, board: chess.Board, entry: dict, elo: int, played: str | None, depth: int,
                 max_time_s: float) -> None:
    tops = await engines.human_moves(board, elo, k=3)
    entry["human"] = [{"uci": m.uci(), "san": board.san(m), "p": round(p, 3)} for m, p in tops]
    if not tops:
        return
    favourite = tops[0][0]
    if favourite.uci() == played:
        return
    known = next((line for line in entry["lines"] if line["uci"] == favourite.uci()), None)
    if known is None:
        found = await engines.deep_eval(board, depth=max(8, depth - 4), max_time_s=max_time_s / 2, multipv=1,
                                        root_moves=[favourite])
        if not found or not found[0].pv:
            return
        known = line_dict(board, found[0])
    entry["humanLine"] = {**known, "p": round(tops[0][1], 3)}
