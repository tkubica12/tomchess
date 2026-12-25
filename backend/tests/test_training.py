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
    again = player.client.get("/api/training").json()["daily"]
    # Only the position of the day may still change until it is opened (its background preparation).
    assert {k: v for k, v in again.items() if k != "dailyPuzzle"} == {k: v for k, v in daily.items()
                                                                      if k != "dailyPuzzle"}

    gains = finish_daily(player, state)
    assert gains[-1]["reason"] == "daily" and gains[-1]["amount"] == 2 + 25
    state = player.client.get("/api/training").json()
    assert state["daily"]["complete"] and state["progress"]["streak"] == {"current": 1, "best": 1, "today": True}
    hanging = next(m for m in state["motifs"] if m["code"] == "hanging_piece")
    assert hanging["recent"]["of"] == 5 and hanging["recent"]["count"] == 0 and hanging["recent"]["enough"]

    opened = player.client.get("/api/training/position").json()
    assert opened["puzzle"]["id"] == player.client.get("/api/training").json()["daily"]["dailyPuzzle"]
    daily_view = player.client.get(f"/api/puzzles/{opened['puzzle']['id']}", params={"mode": "daily"}).json()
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

# ------------------------------------------------------------------- hints


def test_a_hint_on_a_due_mistake_earns_less_and_keeps_the_card_on_its_step(player):
    card_id = seed_drill(player, player.clock())
    # Not due yet: the hint is free practice and is not remembered.
    early = player.post(f"/api/drills/{card_id}/hint", {"level": 1}).json()
    assert early["level"] == 1 and early["square"] is None and early["text"]
    player.clock.advance(DAY)
    assert player.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a8"}).json()["hinted"] is False

    player.clock.advance(3 * DAY)
    second = player.post(f"/api/drills/{card_id}/hint", {"level": 2}).json()
    assert second["square"] == "a1" and "věží na a1" in second["text"]
    assert player.post(f"/api/drills/{card_id}/hint", {"level": 3}).status_code == 422
    helped = player.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a8"}).json()
    assert helped["success"] and helped["hinted"] and helped["counted"]
    assert helped["xp"]["amount"] == 5 and helped["xp"]["reason"] == "drill_hint"
    assert helped["card"]["step"] == 1 and helped["card"]["due"] == player.clock() + 3 * DAY

    # The hint belonged to that repetition only: the next one solved alone moves the card on.
    player.clock.advance(3 * DAY)
    alone = player.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a8"}).json()
    assert alone["success"] and not alone["hinted"] and alone["xp"]["amount"] == 10 and alone["card"]["step"] == 2
    # Giving up shows the solution and starts the ladder again.
    player.clock.advance(7 * DAY)
    shown = player.post(f"/api/drills/{card_id}/reveal", {}).json()
    assert shown["revealed"] and not shown["success"] and shown["xp"] is None
    assert shown["best"]["uci"] == "a1a8" and shown["bestLine"]["moves"][0] == "a1a8"
    assert shown["card"]["step"] == 0 and shown["card"]["due"] == player.clock() + DAY


def test_a_puzzle_solved_with_a_hint_is_not_rated_and_giving_up_shows_the_solution(player):
    view = player.client.get("/api/puzzles/next", params={"motif": "fork"}).json()
    puzzle = BANK.get(view["id"])
    hint = player.post(f"/api/puzzles/{view['id']}/hint", {"moves": [], "level": 2}).json()
    assert hint["square"] == puzzle.moves[1][:2] and hint["text"].startswith("Zamysli se nad")
    assert player.post(f"/api/puzzles/{view['id']}/hint", {"moves": [], "mode": "rush"}).status_code == 422
    outcome = solve(player, view)["outcome"]
    assert outcome["solved"] and outcome["hinted"] and outcome["firstAttempt"]
    assert outcome["ratingChange"] is None and outcome["puzzleRating"] is None
    assert outcome["xp"]["amount"] == 4 and outcome["xp"]["reason"] == "puzzle_hint"
    progress = player.client.get("/api/training").json()
    assert all(m["recent"]["count"] == 0 for m in progress["motifs"])
    assert any(m["recent"]["of"] == 1 for m in progress["motifs"])

    other = player.client.get("/api/puzzles/next").json()
    given_up = player.post(f"/api/puzzles/{other['id']}/reveal", {"moves": []}).json()
    assert given_up["solution"] == list(BANK.get(other["id"]).moves[1:])
    assert not given_up["outcome"]["solved"] and given_up["outcome"]["ratingChange"] < 0


@pytest.mark.parametrize("first_try", ["solved", "failed"])
def test_a_repeat_solved_alone_is_not_reported_as_hinted(player, first_try):
    view = player.client.get("/api/puzzles/next").json()
    player.post(f"/api/puzzles/{view['id']}/hint", {"moves": [], "level": 2})
    first = (solve if first_try == "solved" else fail)(player, view)["outcome"]
    assert first["firstAttempt"] and first["hinted"] == (first_try == "solved")
    again = solve(player, player.client.get(f"/api/puzzles/{view['id']}").json())["outcome"]
    assert again["solved"] and not again["hinted"] and not again["firstAttempt"]
    assert again["ratingChange"] is None


def test_after_a_hint_neither_a_wrong_move_nor_giving_up_changes_the_rating(player):
    wrong = player.client.get("/api/puzzles/next").json()
    player.post(f"/api/puzzles/{wrong['id']}/hint", {"moves": [], "level": 1})
    outcome = fail(player, wrong)["outcome"]
    assert not outcome["solved"] and not outcome["hinted"] and outcome["firstAttempt"]
    assert outcome["ratingChange"] is None and outcome["puzzleRating"] is None
    assert outcome["xp"]["reason"] == "puzzle_fail"

    shown = player.client.get("/api/puzzles/next").json()
    player.post(f"/api/puzzles/{shown['id']}/hint", {"moves": [], "level": 2})
    given_up = player.post(f"/api/puzzles/{shown['id']}/reveal", {"moves": []}).json()["outcome"]
    assert not given_up["solved"] and given_up["ratingChange"] is None and given_up["puzzleRating"] is None
    assert given_up["xp"]["reason"] == "puzzle_fail"


def gamestat(h, game_id, at, reasons):
    asyncio.run(h.repo.upsert({
        "id": f"gamestat:{game_id}", "type": "gamestat", "userId": "sub-player", "gameId": game_id, "version": 2,
        "source": "tomchess", "at": at, "humanColor": "white", "result": "loss", "accuracy": 60.0, "opening": None,
        "moves": [{"ply": i, "san": "a3", "phase": "middlegame", "cls": "blunder", "loss": 0.4, "reasons": [r],
                   "chances": [], "trouble": None} for i, r in enumerate(reasons)]}))


def test_daily_training_takes_turns_between_two_real_weaknesses_and_the_position_trains_the_other(player):
    gamestat(player, "g1", player.clock() - DAY, ["hanging_piece", "hanging_piece", "allowed_fork"])
    gamestat(player, "g2", player.clock() - DAY, ["allowed_fork"])
    motifs, categories = [], []
    for _ in range(4):
        daily = player.client.get("/api/training").json()["daily"]
        motifs.append(daily["motif"])
        other = "fork" if daily["motif"] == "hanging_piece" else "hanging_piece"
        position = player.client.get("/api/training/position").json()
        assert position["puzzle"]["id"] == player.client.get("/api/training").json()["daily"]["dailyPuzzle"]
        doc = asyncio.run(player.app.state.position_of_day.store.load("sub-player"))
        categories.append(doc["daily"]["position"]["category"])
        if categories[-1] == "weakness":
            assert BANK.get(position["puzzle"]["id"]).themes & set(MOTIF_THEMES[other])
        player.clock.advance(DAY)
    assert motifs == ["hanging_piece", "fork", "hanging_piece", "fork"]
    # The player's weakness every other day, a different theme in between.
    assert categories[0::2] == ["weakness", "weakness"] and "weakness" not in categories[1::2]
    assert categories[1] != categories[3]


def test_puzzles_failed_again_and_again_make_a_weakness_before_it_shows_in_a_game(player):
    assert player.client.get("/api/training").json()["daily"]["motif"] is None
    for _ in range(5):
        fail(player, player.client.get("/api/puzzles/next", params={"motif": "mate"}).json())
    player.clock.advance(DAY)
    assert player.client.get("/api/training").json()["daily"]["motif"] == "mate"
