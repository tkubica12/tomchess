"""A confirmed live grade and the review's grade are one value: the worker reuses the live coach's searches."""

import asyncio
from collections import Counter
from types import SimpleNamespace

from tomchess.analysis.evaluate import adopt_known, evaluate_positions, position_key, reusable, stored_searches
from tomchess.coach import live
from tomchess.coach.service import Coach
from tomchess.storage import MemoryRepository
from tomchess.worker import AnalysisWorker

from .conftest import make_settings
from .test_live_coach import PAWNS, SCHOLAR, Lines, fen_after, game_of, pawn_rows
from .test_review import FakeLLM, cp_for


def cp(e):
    return round(cp_for([round(e * 1000), 0, 1000 - round(e * 1000)]))


class Flaky(Lines):
    """Multi-threaded Stockfish with a hash does not answer the same search the same way twice: the review's search
    of a position gets the next of its ``answers`` each time it is asked."""

    def __init__(self, table=None, answers=None, **kw):
        super().__init__(table, **kw)
        self.answers = answers or {}
        self.asked = Counter()
        self.status = SimpleNamespace(details={})

    async def deep_eval(self, board, depth=16, max_time_s=2.0, multipv=1, root_moves=None):
        fen = board.fen()
        self.deep_calls += 1
        self.asked[fen] += 1
        options = self.answers.get(fen)
        if not options:
            rows = self.table.get(fen) or [([m.uci()], 0) for m in sorted(board.legal_moves, key=lambda m: m.uci())]
        else:
            rows = options[(self.asked[fen] - 1) % len(options)]
        return [self._line(*row, depth=self.deep_depth) for row in rows[:multipv]]

    async def ensure_ready(self, timeout=0):
        return True

    async def human_moves(self, board, elo, k=3):
        return []


# 1. a3 Ke7 2. Ke2 from a pawn ending. 1. a3 is first by a hair in one search and second by a hair in the next;
# 2. Ke2 is just past the inaccuracy boundary in one search and merely good in the next.
GAME = ["a3", "Ke7", "Ke2"]
P2 = fen_after(GAME[:2], PAWNS)


def ke2_rows(loss):
    return [(["e1d2", "e7e6"], 0), (["e1e2", "e7e6"], cp(0.5 - loss)), (["a3a4", "e7e6"], cp(0.3))]


def flaky():
    return Flaky(pawn_rows(-0.01, second=0.0) | {P2: ke2_rows(0.03)}, answers={
        PAWNS: [pawn_rows(0.01, second=0.0)[PAWNS], pawn_rows(-0.01, second=0.0)[PAWNS]],
        P2: [ke2_rows(0.052), ke2_rows(0.03)],
    })


def play_and_confirm(engines, game, settings=None):
    coach = Coach(MemoryRepository(), FakeLLM(), engines, settings or make_settings())
    confirmed = {}
    for ply, move in enumerate(game["moves"]):
        if move["by"] == "human":
            asyncio.run(coach.comment("user-1", game, ply, "cs"))
            confirmed[ply] = asyncio.run(coach.comment("user-1", game, ply, "cs", confirm=True))
    return coach, confirmed


def review(coach, engines, game, settings=None):
    finished = {**game, "status": "finished", "revision": 3, "opponent": {"oppoElo": 800}}
    worker = AnalysisWorker(coach.repo, engines, settings or make_settings())
    analysis = asyncio.run(worker._analyse("user-1", finished))
    return {m["ply"]: m["cls"] for m in analysis["moves"]}, analysis


def test_the_review_grades_a_confirmed_move_on_the_confirmations_own_values():
    engines = flaky()
    game = game_of(GAME, PAWNS)
    coach, confirmed = play_and_confirm(engines, game)
    assert {ply: r["cls"] for ply, r in confirmed.items()} == {0: "excellent", 2: "inaccuracy"}
    assert all(r["final"] for r in confirmed.values())
    calls = engines.deep_calls
    graded, _ = review(coach, engines, game)
    assert engines.deep_calls == calls, "every position was already searched with the review's parameters"
    assert {ply: graded[ply] for ply in confirmed} == {0: "excellent", 2: "inaccuracy"}


def test_a_position_between_two_moves_has_one_value():
    engines = flaky()
    game = game_of(GAME, PAWNS)
    coach, _ = play_and_confirm(engines, game)
    shared = fen_after(GAME[:1], PAWNS)
    assert engines.asked[shared] == 1, "the next confirmation reuses the position after the previous move"
    doc, _ = asyncio.run(coach.repo.get("user-1", live.comments_item_id(game["gameId"])))
    key = position_key(1, shared)
    assert doc["items"]["0"]["deep"]["positions"][key] == doc["items"]["2"]["deep"]["positions"][key]
    assert set(doc["items"]["0"]["deep"]) == {"depth", "maxTime", "multipv", "positions"}
    assert doc["items"]["0"]["deep"]["positions"][position_key(0, PAWNS)]["lines"][0]["pv"], "full lines are kept"


def test_values_searched_with_other_parameters_are_not_reused():
    engines = flaky()
    game = game_of(GAME, PAWNS)
    coach, confirmed = play_and_confirm(engines, game)
    calls = engines.deep_calls
    graded, _ = review(coach, engines, game, make_settings(analysis_depth=18))
    assert engines.deep_calls == calls + 4, "another depth: the review searches every position itself"
    assert (graded[0], graded[2]) == ("best", "good"), "and with a fresh search it may well disagree"

    known = stored_searches([{"depth": 16, "maxTime": 2.0, "multipv": 3,
                              "positions": {position_key(0, PAWNS): {"eval": {"cp": 5}, "lines": []}}}])
    assert reusable(known, 0, PAWNS, 16, 2.0, 3)["eval"] == {"cp": 5}
    assert reusable(known, 1, PAWNS, 16, 2.0, 3) is None, "another ply"
    assert reusable(known, 0, PAWNS, 16, 1.0, 3) is None and reusable(known, 0, PAWNS, 16, 2.0, 2) is None


def test_evaluate_positions_reuses_known_searches_and_a_late_one_is_adopted():
    engines = flaky()
    game = game_of(["a3"], PAWNS)
    after = fen_after(["a3"], PAWNS)
    stored = {"eval": {"cp": 7, "mate": None, "wdl": [0, 1000, 0]},
              "lines": [{"uci": "e8e7", "san": "Ke7", "pv": ["e8e7"], "pvSan": ["Ke7"], "cp": 7, "mate": None,
                         "wdl": [0, 1000, 0], "depth": 16}]}
    known = stored_searches([{"depth": 16, "maxTime": 2.0, "multipv": 3, "positions": {position_key(1, after): stored}}])
    positions = asyncio.run(evaluate_positions(engines, game, depth=16, max_time_s=2.0, human_elo=800, known=known))
    assert (positions[1]["eval"], positions[1]["lines"]) == (stored["eval"], stored["lines"])
    assert engines.asked[after] == 0 and engines.asked[PAWNS] == 1
    late = stored_searches([{"depth": 16, "maxTime": 2.0, "multipv": 3,
                             "positions": {position_key(0, PAWNS): {**stored, "eval": {"cp": 9}}}}])
    assert adopt_known(positions, late, 16, 2.0) == 1 and positions[0]["eval"] == {"cp": 9}
    assert adopt_known(positions, late, 16, 2.0) == 0


def test_the_live_grade_and_the_review_agree_on_book_and_a_missed_mate():
    # Book needs the review's unbroken book line; the missed mate needs the position before the move.
    scholar = Flaky({
        fen_after(SCHOLAR[:6]): [(["h5f7"], None, 1), (["h5f3", "f8c5"], 30), (["h5e2", "f8c5"], 20)],
        fen_after(SCHOLAR): [(["f8c5", "b1c3"], 30)],
    })
    game = game_of(SCHOLAR)
    coach, confirmed = play_and_confirm(scholar, game)
    graded, _ = review(coach, scholar, game)
    live_cls = {ply: r["cls"] for ply, r in confirmed.items()}
    assert live_cls == {ply: graded[ply] for ply in confirmed}
    assert live_cls[0] == "book" and live_cls[6] == "miss"


def test_the_last_move_without_a_confirmation_is_searched_by_the_review():
    engines = flaky()
    game = game_of(GAME, PAWNS)
    coach = Coach(MemoryRepository(), FakeLLM(), engines, make_settings())
    asyncio.run(coach.comment("user-1", game, 0, "cs", confirm=True))
    asyncio.run(coach.comment("user-1", game, 2, "cs"))  # the game ended before this move was confirmed
    calls = engines.deep_calls
    graded, _ = review(coach, engines, game)
    assert engines.deep_calls == calls + 2, "the positions of the unconfirmed last move only"
    assert graded[0] == "excellent"
