"""Stage 3b: puzzles, own-mistake drills, daily training, puzzle rush and XP."""

import asyncio

import chess
import pytest

from tomchess.analysis.classify import summarise
from tomchess.games.service import GameError
from tomchess.training import drills
from tomchess.training.progress import MOTIF_THEMES, ProgressStore, empty, level_for, motif_training
from tomchess.training.puzzles import Puzzle, PuzzleBank, check_move

from .test_review import DRAW, chain, coached, finished_game, pos  # noqa: F401 - fixture

DAY = 86_400_000
BANK = PuzzleBank()
BACK_RANK = Puzzle("t-back", "6k1/1p3ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", ("b7b6", "d1d8"), 600, 80,
                   frozenset({"mateIn1", "backRankMate"}))


def solve(h, view, mode="training", rush_id=None):
    puzzle = BANK.get(view["id"])
    played: list[str] = []
    while True:
        body = {"moves": played, "uci": puzzle.moves[1 + len(played)], "mode": mode}
        if rush_id:
            body["rushId"] = rush_id
        result = h.post(f"/api/puzzles/{view['id']}/move", body)
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["correct"]
        if result["done"]:
            return result
        played += [puzzle.moves[1 + len(played)], result["reply"]]


def wrong_move(puzzle_id: str) -> str:
    puzzle = BANK.get(puzzle_id)
    board = chess.Board(puzzle.fen)
    board.push_uci(puzzle.moves[0])
    for move in board.legal_moves:
        if move.uci() == puzzle.moves[1]:
            continue
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if not mate:
            return move.uci()
    raise AssertionError("no wrong move")


def fail(h, view, mode="training", rush_id=None):
    body = {"moves": [], "uci": wrong_move(view["id"]), "mode": mode}
    if rush_id:
        body["rushId"] = rush_id
    result = h.post(f"/api/puzzles/{view['id']}/move", body)
    assert result.status_code == 200, result.text
    return result.json()


# ----------------------------------------------------------------- puzzles


def test_bundled_puzzles_replay_legally_and_cover_every_motif():
    rows = BANK.all
    assert len(rows) > 5000
    assert [p.rating for p in rows] == sorted(p.rating for p in rows)
    for p in rows:
        board = chess.Board(p.fen)
        assert (board.turn == chess.WHITE) == (p.color == "black"), p.id
        for uci in p.moves:
            move = chess.Move.from_uci(uci)
            assert move in board.legal_moves, p.id
            board.push(move)
    for code, themes in MOTIF_THEMES.items():
        assert sum(1 for p in rows if p.themes.intersection(themes) and 400 <= p.rating <= 1200) >= 100, code


def test_a_puzzle_accepts_the_solution_or_any_mate_and_shows_the_solution_after_a_miss():
    assert check_move(BACK_RANK, [], "d1d8") == {"correct": True, "done": True, "reply": None, "solution": None}
    assert check_move(BACK_RANK, [], "e1e8")["correct"]
    assert check_move(BACK_RANK, [], "g1f1") == {"correct": False, "done": True, "reply": None,
                                                 "solution": ["d1d8"]}
    with pytest.raises(GameError) as err:
        check_move(BACK_RANK, [], "d1d9")
    assert err.value.code == "illegal_move"
    with pytest.raises(GameError) as err:
        check_move(BACK_RANK, ["d1d8", "g8f8"], "e1e8")
    assert err.value.code == "invalid_sequence"

    longer = next(p for p in BANK.all if len(p.moves) == 4)
    first = check_move(longer, [], longer.moves[1])
    assert first == {"correct": True, "done": False, "reply": longer.moves[2], "solution": None}
    assert check_move(longer, list(longer.moves[1:3]), longer.moves[3])["done"]
    with pytest.raises(GameError):
        check_move(longer, [longer.moves[2], longer.moves[1]], longer.moves[3])


def test_only_the_first_attempt_changes_the_puzzle_rating_and_earns_xp(player):
    view = player.client.get("/api/puzzles/next", params={"motif": "hanging_piece"}).json()
    assert view["rating"] is None and view["themes"] is None and view["motif"] == "hanging_piece"
    assert set(BANK.get(view["id"]).themes) & set(MOTIF_THEMES["hanging_piece"])
    outcome = solve(player, view)["outcome"]
    assert outcome["solved"] and outcome["firstAttempt"] and outcome["ratingChange"] > 0
    assert outcome["xp"]["amount"] == 8 and outcome["xp"]["badges"] == ["first_puzzle"]
    assert outcome["rating"] == BANK.get(view["id"]).rating and outcome["themes"]

    again = solve(player, view)["outcome"]
    assert not again["firstAttempt"] and again["ratingChange"] is None and again["xp"] is None
    assert again["puzzleRating"] == outcome["puzzleRating"]

    other = player.client.get("/api/puzzles/next").json()
    assert other["id"] != view["id"]
    missed = fail(player, other)
    assert missed["correct"] is False and missed["solution"][0] == BANK.get(other["id"]).moves[1]
    assert missed["outcome"]["ratingChange"] < 0 and missed["outcome"]["xp"]["amount"] == 2
    assert player.client.get("/api/progress").json()["xp"] == 10
    assert player.client.get("/api/puzzles/next", params={"motif": "nonsense"}).status_code == 422


# ------------------------------------------------------------------ drills

ROOKS_W = "4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1"
LOST = [0, 0, 1000]


def seed_drill(h, ended_at):
    positions = chain(
        pos(ROOKS_W, DRAW, [(["a1a8", "e8e7"], DRAW), (["a1b1", "d5d1"], DRAW), (["a1a5", "d5a5"], LOST)],
            played="a1a5"),
        pos("4k3/8/8/R2r4/8/8/8/4K3 b - - 1 1", LOST, [(["d5a5", "e1d2"], LOST)]),
    )
    analysis = {"positions": positions, **summarise(positions, "white")}
    game = {"gameId": "g-drill", "userId": "sub-player", "humanColor": "white", "endedAt": ended_at, "mode": "rated"}
    cards = drills.cards_for(game, analysis, ended_at)
    assert [(c["id"], c["cls"], c["played"]["san"]) for c in cards] == [("drill:g-drill:0", "blunder", "Ra5")]
    assert "hanging_piece" in cards[0]["motifs"]
    assert asyncio.run(drills.create_for_game(h.repo, game, analysis, ended_at)) == 1
    assert asyncio.run(drills.create_for_game(h.repo, game, analysis, ended_at)) == 0
    return cards[0]["id"]


def test_own_mistakes_come_back_after_1_3_7_and_14_days(player):
    card_id = seed_drill(player, player.clock())
    assert player.client.get("/api/training").json()["dueDrills"] == []
    attempt = lambda uci: player.post(f"/api/drills/{card_id}/attempt", {"uci": uci}).json()  # noqa: E731

    early = attempt("a1a8")
    assert early["success"] and not early["counted"] and early["xp"] is None and early["card"]["step"] == 0

    player.clock.advance(DAY)
    due = player.client.get("/api/training").json()
    assert [c["id"] for c in due["dueDrills"]] == [card_id] and due["drillCounts"]["due"] == 1
    assert "eval" not in due["dueDrills"][0] and "lines" not in due["dueDrills"][0]
    ok = attempt("a1a8")
    assert ok["success"] and ok["counted"] and ok["cls"] == "best" and ok["xp"]["amount"] == 10
    assert ok["card"]["step"] == 1 and ok["card"]["due"] == player.clock() + 3 * DAY
    assert ok["bestLine"]["moves"][0] == "a1a8"
    repeat = attempt("a1a8")
    assert not repeat["counted"] and repeat["xp"] is None and repeat["card"]["step"] == 1

    player.clock.advance(3 * DAY)
    missed = attempt("a1a5")
    assert not missed["success"] and missed["cls"] == "blunder" and missed["xp"] is None
    assert missed["card"]["step"] == 0 and missed["card"]["due"] == player.clock() + DAY

    for days in (1, 3, 7, 14):
        player.clock.advance(days * DAY)
        assert attempt("a1a8")["counted"]
    final = player.client.get(f"/api/drills/{card_id}").json()
    assert final["status"] == "mastered"
    counts = player.client.get("/api/training").json()["drillCounts"]
    assert counts == {"due": 0, "learning": 0, "mastered": 1}
    assert player.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a9"}).status_code == 422
    assert player.client.get("/api/drills/drill:nope:1").status_code == 404


# ------------------------------------------------------------ daily training


def finish_daily(h, state):
    gains = []
    for card_id in state["daily"]["drills"]:
        gains.append(h.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a8"}).json()["xp"])
    for puzzle_id in state["daily"]["puzzles"]:
        view = h.client.get(f"/api/puzzles/{puzzle_id}").json()
        assert view["motif"] == state["daily"]["motif"]
        gains.append(fail(h, view)["outcome"]["xp"])
    return gains


def test_daily_training_repeats_first_then_trains_a_weak_motif_and_builds_a_streak(player):
    seed_drill(player, player.clock() - 2 * DAY)
    asyncio.run(player.repo.upsert({
        "id": "gamestat:g-drill", "type": "gamestat", "userId": "sub-player", "gameId": "g-drill", "version": 2,
        "source": "tomchess", "at": player.clock() - 2 * DAY, "humanColor": "white", "result": "loss",
        "accuracy": 50.0, "opening": None,
        "moves": [{"ply": 0, "san": "Ra5", "phase": "endgame", "cls": "blunder", "loss": 0.5,
                   "reasons": ["hanging_piece"], "chances": [], "trouble": None}]}))
    state = player.client.get("/api/training").json()
    daily = state["daily"]
    assert daily["drills"] == ["drill:g-drill:0"] and len(daily["puzzles"]) == 5
    assert daily["motif"] == "hanging_piece"
    assert all(BANK.get(p).themes & set(MOTIF_THEMES["hanging_piece"]) for p in daily["puzzles"])
    assert daily["dailyPuzzle"] not in daily["puzzles"] and not daily["complete"]
    assert player.client.get("/api/training").json()["daily"] == daily

    gains = finish_daily(player, state)
    assert gains[-1]["reason"] == "daily" and gains[-1]["amount"] == 2 + 25
    state = player.client.get("/api/training").json()
    assert state["daily"]["complete"] and state["progress"]["streak"] == {"current": 1, "best": 1, "today": True}
    hanging = next(m for m in state["motifs"] if m["code"] == "hanging_piece")
    assert hanging["recent"]["of"] == 5 and hanging["recent"]["count"] == 0 and hanging["recent"]["enough"]

    daily_view = player.client.get(f"/api/puzzles/{state['daily']['dailyPuzzle']}", params={"mode": "daily"}).json()
    assert daily_view["mode"] == "daily"
    outcome = solve(player, daily_view, mode="daily")["outcome"]
    assert outcome["xp"]["amount"] == 8 + 10
    assert player.client.get("/api/training").json()["daily"]["dailyPuzzleDone"]

    player.clock.advance(DAY)
    finish_daily(player, player.client.get("/api/training").json())
    assert player.client.get("/api/progress").json()["streak"] == {"current": 2, "best": 2, "today": True}

    player.clock.advance(2 * DAY)
    progress = player.client.get("/api/progress").json()
    assert progress["streak"] == {"current": 0, "best": 2, "today": False}
    assert progress["xp"] > 0 and player.client.get("/api/training").json()["drillCounts"]["learning"] == 1


# -------------------------------------------------------------------- rush


def test_puzzle_rush_counts_solutions_ends_on_three_misses_or_time(player):
    assert player.post("/api/rush", {"minutes": 4}).status_code == 422
    started = player.post("/api/rush", {"minutes": 3}).json()
    rush, view = started["rush"], started["puzzle"]
    assert rush["endsAt"] == player.clock() + 180_000 and rush["score"] == 0 and view["mode"] == "rush"

    solved = solve(player, view, mode="rush", rush_id=rush["id"])
    assert solved["outcome"] is None and solved["rush"]["score"] == 1
    nxt = solved["next"]
    assert nxt["id"] != view["id"] and nxt["rushId"] == rush["id"]
    stale = player.post(f"/api/puzzles/{view['id']}/move",
                        {"moves": [], "uci": BANK.get(view["id"]).moves[1], "mode": "rush", "rushId": rush["id"]})
    assert stale.status_code == 409 and stale.json()["error"] == "stale_puzzle"

    for strike in range(1, 4):
        result = fail(player, nxt, mode="rush", rush_id=rush["id"])
        assert result["rush"]["strikes"] == strike and result["solution"]
        nxt = result["next"]
    assert nxt is None and result["rush"]["finished"]
    assert result["rush"]["best"] == 1 and result["rush"]["xp"]["amount"] == 2
    assert player.client.get(f"/api/rush/{rush['id']}").json()["finished"]
    seen = player.client.get("/api/training").json()
    assert seen["rush"] == {"best3": 1, "best5": None} and seen["puzzleRating"] is None
    # A rush reveals its puzzles: replaying one later is not a rated first attempt.
    replay = solve(player, view)["outcome"]
    assert not replay["firstAttempt"] and replay["ratingChange"] is None and replay["xp"] is None
    assert player.client.get("/api/training").json()["puzzleRating"] is None

    timed = player.post("/api/rush", {"minutes": 5}).json()
    player.clock.advance(5 * 60_000 + 3_000)
    late = player.post(f"/api/puzzles/{timed['puzzle']['id']}/move",
                       {"moves": [], "uci": BANK.get(timed["puzzle"]["id"]).moves[1], "mode": "rush",
                        "rushId": timed["rush"]["id"]}).json()
    assert late["rush"]["finished"] and late["rush"]["score"] == 0 and late["next"] is None
    again = player.post(f"/api/puzzles/{timed['puzzle']['id']}/move",
                        {"moves": [], "uci": BANK.get(timed["puzzle"]["id"]).moves[1], "mode": "rush",
                         "rushId": timed["rush"]["id"]})
    assert again.status_code == 409 and again.json()["error"] == "rush_finished"


def test_a_reloaded_rush_resumes_the_same_run_and_shows_the_result_once_time_is_up(player):
    started = player.post("/api/rush", {"minutes": 3}).json()
    rush = started["rush"]
    solved = solve(player, started["puzzle"], mode="rush", rush_id=rush["id"])
    player.clock.advance(40_000)
    back = player.client.get(f"/api/rush/{rush['id']}").json()
    assert back["endsAt"] == rush["endsAt"] and back["score"] == 1 and not back["finished"]
    assert back["puzzle"]["id"] == solved["next"]["id"] and back["puzzle"]["rushId"] == rush["id"]
    player.clock.advance(180_000)
    over = player.client.get(f"/api/rush/{rush['id']}").json()
    assert over["finished"] and over["score"] == 1 and "puzzle" not in over


# ---------------------------------------------------------------------- XP


def test_levels_need_growing_xp():
    assert [level_for(x)[0] for x in (0, 99, 100, 299, 300, 600, 1000)] == [1, 1, 2, 2, 3, 4, 5]
    assert level_for(150) == (2, 100, 300)


def test_games_reviews_and_own_fixes_earn_xp_once(coached):
    body = finished_game(coached)
    gid = body["game"]["id"]
    progress = coached.client.get("/api/progress").json()
    assert progress["xp"] == 10 + 15 and {b["code"] for b in progress["badges"]} == {"first_review"}
    assert coached.client.get(f"/api/games/{gid}/analysis").json()["xp"] is None
    state = asyncio.run(coached.repo.get("sub-player", "progress"))[0]
    assert gid in state["drillGames"]

    analysis, etag = asyncio.run(coached.repo.get("sub-player", f"analysis:{gid}"))
    analysis["moves"][0]["cls"] = "mistake"
    asyncio.run(coached.repo.replace(analysis, etag))
    best = analysis["positions"][0]["lines"][0]["uci"]
    fixed = coached.post(f"/api/games/{gid}/try", {"ply": 0, "uci": best}).json()
    assert fixed["accepted"] and fixed["xp"]["amount"] == 10 and fixed["xp"]["reason"] == "fix"
    assert coached.post(f"/api/games/{gid}/try", {"ply": 0, "uci": best}).json()["xp"] is None
    assert coached.client.get("/api/progress").json()["xp"] == 35
    assert coached.post("/api/heartbeat", {"kind": "training", "id": "daily"}).json() == {"continue": True}


def test_a_fork_puzzle_trains_one_fork_motif_and_older_progress_is_folded_in():
    class Tagged:
        themes = frozenset({"fork", "middlegame"})

    store = ProgressStore(repo=None, now=lambda: 1_000)
    doc = empty("u")
    older = [{"at": 1, "ok": True}, {"at": 2, "ok": False}]
    doc["motifs"] = {"allowed_fork": list(older), "missed_fork": list(older), "missed_mate": [{"at": 3, "ok": True}]}
    store.record_motifs(doc, Tagged(), True)
    assert set(doc["motifs"]) == set(MOTIF_THEMES), "no motif is kept twice under a direction"
    assert doc["motifs"]["fork"] == [*older, {"at": 1_000, "ok": True}]
    assert doc["motifs"]["mate"] == [{"at": 3, "ok": True}] and doc["motifs"]["material"] == []
    rows = {m["code"]: m["recent"]["of"] for m in motif_training(doc)}
    assert rows == {"hanging_piece": 0, "fork": 3, "mate": 1, "material": 0}
    themes = [t for ts in MOTIF_THEMES.values() for t in ts]
    assert len(themes) == len(set(themes)), "a puzzle theme belongs to one motif"
