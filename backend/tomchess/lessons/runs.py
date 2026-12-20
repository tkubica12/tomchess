"""Lesson runs: playing out a goal against the tablebase defender, or practising a repertoire line (VYU-3…5).

A run is one attempt, stored as ``lessonrun:{id}``. Goal runs judge every player move by the endgame tablebase:
a move that spoils the promised result ends the run and shows the move that would have kept it. The opponent plays
the toughest tablebase move. Only an exact tablebase verdict or a fact on the board ends a run: mate, stalemate, the
move limit, an attacker left without mating material, a pawn the lone defending king can no longer catch (the rule
of the square) or a new queen or rook it cannot take. A bound from 8-piece tables or a Stockfish estimate
(tablebase unavailable) only steers the defender: a win in the evaluation is no proof of the result, and a loss is
no proof the player spoiled it. A promotion or the end of a hold therefore counts as success only on an exact
tablebase verdict; without one the run ends ``undecided`` and earns nothing.

``verifiedBy`` says what judged the attempt so far: "tablebase" only when every verdict was an exact tablebase
answer, "engine" once Stockfish stood in, None before the first verdict or when the tables gave only a bound.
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
            "verifiedBy": None, "judgedBy": [], "promoted": None, "createdAt": now, "last": None, "ttl": RUN_TTL_S}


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
            "verifiedBy": run["verifiedBy"], "promoted": run.get("promoted")}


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


def evidence(judged: Judged) -> str:
    if judged.source == "engine":
        return "engine"
    return "tablebase" if judged.exact else "bound"


def _note(run: dict, judged: Judged) -> str:
    kind = evidence(judged)
    seen = set(run.get("judgedBy") or ()) | {kind}
    run["judgedBy"] = sorted(seen)
    run["verifiedBy"] = "engine" if "engine" in seen else "tablebase" if seen == {"tablebase"} else None
    return kind


def _lone_king(board: chess.Board, color: chess.Color) -> bool:
    return chess.popcount(board.occupied_co[color]) == 1


def runaway_pawn(board: chess.Board, attacker: chess.Color) -> bool:
    """A pawn on a free file that the lone defending king can no longer catch (the rule of the square)."""
    defender = not attacker
    if not _lone_king(board, defender):
        return False
    king = board.king(defender)
    forward = 1 if attacker == chess.WHITE else -1
    last_rank, start_rank = (7, 1) if attacker == chess.WHITE else (0, 6)
    tempo = 1 if board.turn == defender else 0
    for pawn in board.pieces(chess.PAWN, attacker):
        file, rank = chess.square_file(pawn), chess.square_rank(pawn)
        path = [chess.square(file, r) for r in range(rank + forward, last_rank + forward, forward)]
        if any(board.piece_at(square) for square in path):
            continue
        moves = len(path) - (1 if rank == start_rank else 0)
        if chess.square_distance(king, path[-1]) > moves + tempo:
            return True
    return False


def heavy_piece_kept(board: chess.Board, attacker: chess.Color) -> bool:
    """The lone defending king, on move, cannot take away every queen and rook: queen or rook against a bare
    king wins."""
    defender = not attacker
    if board.turn != defender or not _lone_king(board, defender):
        return False
    heavy = board.pieces(chess.QUEEN, attacker) | board.pieces(chess.ROOK, attacker)
    if not heavy:
        return False
    takes = any(move.to_square in heavy for move in board.legal_moves)
    return len(heavy) - (1 if takes else 0) >= 1


async def goal_move(run: dict, move: chess.Move, tablebase, engines) -> dict:
    board = chess.Board(run["fen"])
    goal = run["goal"]
    required = GOAL_RESULT[goal]
    player_color = board.turn
    attacker = not player_color if goal == "hold" else player_color
    before = await judge(board, tablebase, engines)
    _note(run, before)
    player = _record(run, board, move, "player")
    run["playerMoves"] += 1
    result = {"ok": True, "reason": None, "player": {"uci": player["uci"], "san": player["san"]}, "reply": None,
              "best": None, "promoted": None}

    def fail(reason: str) -> None:
        _finish(run, "failed", reason)
        result["ok"], result["reason"] = False, reason
        best = before.moves[0]
        if evidence(before) == "tablebase" and best.uci != move.uci():
            result["best"] = {"uci": best.uci, "san": best.san}

    def win(reason: str) -> None:
        _finish(run, "won", reason)
        result["reason"] = reason

    def undecided() -> None:
        _finish(run, "undecided", "unverified")
        result["reason"] = "unverified"

    def board_over() -> None:
        if goal == "hold":
            win("held")
        else:
            fail("stalemate" if board.is_stalemate() else "lost_win")

    if move.promotion:
        run["promoted"] = result["promoted"] = chess.piece_symbol(move.promotion)
    if board.is_checkmate():
        win("mate")
    elif board.is_game_over(claim_draw=False):
        board_over()
    elif goal == "hold" and board.has_insufficient_material(attacker):
        win("held")
    elif goal == "hold" and runaway_pawn(board, attacker):
        fail("unstoppable")
    else:
        after = await judge(board, tablebase, engines)
        exact = _note(run, after) == "tablebase"
        spoiled = -after.wdl < required
        if spoiled and exact:
            fail("lost_win" if required == 1 else "lost_draw")
        elif goal == "promote" and move.promotion:
            if exact:
                win("promoted")
            else:
                undecided()
        elif goal != "hold" and run["playerMoves"] >= run["maxMoves"]:
            fail("too_slow")
        else:
            reply = await choose_reply(board, after, engines)
            result["reply"] = _record(run, board, reply, "opponent")
            run["opponentMoves"] += 1
            if board.is_checkmate():
                fail("mated")
            elif board.is_game_over(claim_draw=False):
                board_over()
            elif goal == "hold":
                if board.has_insufficient_material(attacker):
                    win("held")
                elif heavy_piece_kept(board, attacker):
                    fail("lost_promotion")
                elif runaway_pawn(board, attacker):
                    fail("unstoppable")
                elif run["opponentMoves"] >= run["holdMoves"]:
                    # The exact verdict before the reply proves the draw; the reply cannot improve on it.
                    if exact:
                        win("held")
                    else:
                        undecided()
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
        return {"uci": node.uci, "san": node.san, "purpose": node.purpose, "source": "repertoire"}
    judged = await judge(chess.Board(run["fen"]), tablebase, engines)
    source = _note(run, judged)
    best = judged.moves[0]
    return {"uci": best.uci, "san": best.san, "purpose": None, "source": source}


def player_to_move(run: dict) -> bool:
    return color_name(chess.Board(run["fen"]).turn) == run["side"]
