"""Lesson runs: playing out a goal against the tablebase defender, or practising a repertoire line (VYU-3…5).

A run is one attempt, stored as ``lessonrun:{id}``. Goal runs judge every player move by the endgame tablebase:
a move that spoils the promised result ends the run and shows the move that would have kept it. The opponent plays
the toughest tablebase move. Only an exact tablebase verdict or a fact on the board (mate, stalemate, the move limit)
ends a run as failed. A bound from 8-piece tables or a Stockfish estimate (tablebase unavailable, ``verifiedBy``
"engine") only steers the defender: a win in the evaluation is no proof of mate within the limit, and a loss in the
evaluation is no proof the player spoiled the result.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..games.service import GameError
from .catalog import Lesson, color_name
from .tablebase import TBMove

GOAL_RESULT = {"mate": 1, "promote": 1, "hold": 0}
ENGINE_WIN, ENGINE_LOSS = 0.75, 0.25
RUN_TTL_S = 2 * 86_400


@dataclass
class Judged:
    wdl: int  # for the side to move
    moves: list[TBMove]  # best first
    source: str
    exact: bool


async def judge(board: chess.Board, tablebase, engines) -> Judged:
    probe = await tablebase.probe(board) if tablebase is not None else None
    if probe is not None:
        return Judged(probe.wdl, list(probe.moves), probe.source, probe.exact)
    if not await engines.ensure_ready(timeout=30):
        raise GameError(503, "engines_not_ready")
    found = await engines.quick_eval(board, multipv=1, time_s=0.4)
    if not found or not found[0].pv:
        raise GameError(503, "engines_not_ready")
    expected = found[0].expected(board.turn)
    wdl = 1 if expected >= ENGINE_WIN else -1 if expected <= ENGINE_LOSS else 0
    move = chess.Move.from_uci(found[0].pv[0])
    return Judged(wdl, [TBMove(move.uci(), board.san(move), wdl)], "engine", False)


async def choose_reply(board: chess.Board, judged: Judged, engines) -> chess.Move:
    """Toughest answer: the tablebase orders moves best first; among equal draws Stockfish picks the most testing."""
    best = judged.moves[0]
    if judged.source == "tablebase" and judged.exact and best.wdl == 0:
        draws = [chess.Move.from_uci(m.uci) for m in judged.moves if m.wdl == 0]
        if len(draws) > 1 and await engines.ensure_ready(timeout=10):
            found = await engines.quick_eval(board, multipv=1, time_s=0.2, root_moves=draws)
            if found and found[0].pv:
                return chess.Move.from_uci(found[0].pv[0])
    return chess.Move.from_uci(best.uci)


def new_goal_run(run_id: str, user_id: str, lesson: Lesson, step: dict, now: int) -> dict:
    return {"id": f"lessonrun:{run_id}", "type": "lessonrun", "userId": user_id, "kind": "goal",
            "lessonId": lesson.id, "stepId": step["id"], "startFen": step["fen"], "fen": step["fen"],
            "side": step["side"], "moves": [], "status": "running", "reason": None, "goal": step["goal"],
            "maxMoves": step.get("maxMoves"), "holdMoves": step.get("holdMoves"), "playerMoves": 0,
            "opponentMoves": 0, "lineId": None, "lineTitle": None, "mistakes": 0, "hints": 0,
            "verifiedBy": "tablebase", "createdAt": now, "last": None, "ttl": RUN_TTL_S}


def new_practice_run(run_id: str, user_id: str, lesson: Lesson, line_id: str, now: int) -> dict:
    line = lesson.line(line_id)
    run = {"id": f"lessonrun:{run_id}", "type": "lessonrun", "userId": user_id, "kind": "practice",
           "lessonId": lesson.id, "stepId": None, "startFen": chess.STARTING_FEN, "fen": chess.STARTING_FEN,
           "side": lesson.side, "moves": [], "status": "running", "reason": None, "goal": None, "maxMoves": None,
           "holdMoves": None, "playerMoves": 0, "opponentMoves": 0, "lineId": line.id, "lineTitle": line.title,
           "mistakes": 0, "hints": 0, "verifiedBy": "repertoire", "createdAt": now, "last": None, "ttl": RUN_TTL_S}
    _play_opponent(run, lesson)
    return run


def public(run: dict) -> dict:
    left = None
    if run["kind"] == "goal":
        left = (run["holdMoves"] - run["opponentMoves"]) if run["goal"] == "hold" \
            else (run["maxMoves"] - run["playerMoves"])
    return {"id": run["id"].removeprefix("lessonrun:"), "lessonId": run["lessonId"], "stepId": run["stepId"],
            "kind": run["kind"], "startFen": run["startFen"], "fen": run["fen"], "side": run["side"],
            "moves": run["moves"], "status": run["status"], "reason": run["reason"], "goal": run["goal"],
            "maxMoves": run["maxMoves"], "holdMoves": run["holdMoves"], "movesLeft": left, "lineId": run["lineId"],
            "lineTitle": run["lineTitle"], "mistakes": run["mistakes"], "hints": run["hints"],
            "verifiedBy": run["verifiedBy"]}


def _record(run: dict, board: chess.Board, move: chess.Move, by: str, purpose: str | None = None) -> dict:
    entry = {"uci": move.uci(), "san": board.san(move), "by": by}
    if purpose is not None:
        entry["purpose"] = purpose
    board.push(move)
    run["moves"].append(entry)
    run["fen"] = board.fen()
    return entry


def _finish(run: dict, status: str, reason: str) -> None:
    run["status"], run["reason"] = status, reason


async def goal_move(run: dict, move: chess.Move, tablebase, engines) -> dict:
    board = chess.Board(run["fen"])
    required = GOAL_RESULT[run["goal"]]
    player_color = board.turn
    before = await judge(board, tablebase, engines)
    sources = {before.source}
    player = _record(run, board, move, "player")
    run["playerMoves"] += 1
    result = {"ok": True, "reason": None, "player": {"uci": player["uci"], "san": player["san"]}, "reply": None,
              "best": None}

    def fail(reason: str) -> None:
        _finish(run, "failed", reason)
        result["ok"], result["reason"] = False, reason
        best = before.moves[0]
        if best.uci != move.uci():
            result["best"] = {"uci": best.uci, "san": best.san}

    def win(reason: str) -> None:
        _finish(run, "won", reason)
        result["reason"] = reason

    if board.is_checkmate():
        win("mate")
    elif board.is_game_over(claim_draw=False):
        if run["goal"] == "hold":
            win("held")
        else:
            fail("stalemate" if board.is_stalemate() else "lost_win")
    else:
        after = await judge(board, tablebase, engines)
        sources.add(after.source)
        spoiled = -after.wdl < required
        if spoiled and after.exact:
            fail("lost_win" if required == 1 else "lost_draw")
        elif run["goal"] == "promote" and move.promotion and not spoiled:
            win("promoted")
        elif run["goal"] != "hold" and run["playerMoves"] >= run["maxMoves"]:
            fail("too_slow")
        else:
            reply = await choose_reply(board, after, engines)
            result["reply"] = _record(run, board, reply, "opponent")
            run["opponentMoves"] += 1
            attacker = not player_color
            if board.is_checkmate():
                fail("mated")
            elif board.is_game_over(claim_draw=False):
                if run["goal"] == "hold":
                    win("held")
                else:
                    fail("stalemate" if board.is_stalemate() else "lost_win")
            elif run["goal"] == "hold" and (run["opponentMoves"] >= run["holdMoves"]
                                             or not board.pieces(chess.PAWN, attacker)):
                win("held")
    run["verifiedBy"] = "engine" if "engine" in sources else "tablebase"
    return result


def _line_nodes(run: dict, lesson: Lesson) -> list:
    return [lesson.nodes[n] for n in lesson.line(run["lineId"]).nodes]


def _play_opponent(run: dict, lesson: Lesson) -> dict | None:
    nodes = _line_nodes(run, lesson)
    ply = len(run["moves"])
    if ply >= len(nodes) or nodes[ply].mover == lesson.side:
        return None
    board = chess.Board(run["fen"])
    entry = _record(run, board, chess.Move.from_uci(nodes[ply].uci), "opponent", nodes[ply].purpose)
    run["opponentMoves"] += 1
    return entry


def practice_move(run: dict, move: chess.Move, lesson: Lesson) -> dict:
    nodes = _line_nodes(run, lesson)
    expected = nodes[len(run["moves"])]
    board = chess.Board(run["fen"])
    if move.uci() != expected.uci:
        run["mistakes"] += 1
        return {"ok": False, "reason": "wrong_move", "player": None, "reply": None, "purpose": None,
                "expected": {"uci": expected.uci, "san": expected.san, "purpose": expected.purpose}}
    player = _record(run, board, move, "player")
    run["playerMoves"] += 1
    reply = _play_opponent(run, lesson)
    reason = None
    if len(run["moves"]) >= len(nodes):
        _finish(run, "won", "line_done")
        reason = "line_done"
    return {"ok": True, "reason": reason, "player": {"uci": player["uci"], "san": player["san"]}, "reply": reply,
            "purpose": expected.purpose, "expected": None}


async def hint(run: dict, lesson: Lesson, tablebase, engines) -> dict:
    if run["kind"] == "practice":
        node = _line_nodes(run, lesson)[len(run["moves"])]
        return {"uci": node.uci, "san": node.san, "purpose": node.purpose}
    best = (await judge(chess.Board(run["fen"]), tablebase, engines)).moves[0]
    return {"uci": best.uci, "san": best.san, "purpose": None}


def player_to_move(run: dict) -> bool:
    return color_name(chess.Board(run["fen"]).turn) == run["side"]
