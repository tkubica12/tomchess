import logging
import uuid

import chess
import pytest

from tomchess.games.rules import timeout_result

from .conftest import Harness


def test_first_move_after_12_seconds_leaves_9_53(player):
    game = player.new_game()
    assert game["clock"]["whiteMs"] == 600_000
    player.clock.advance(12_000)
    state = player.move(game, "e2e4").json()
    assert state["moves"][0]["clockMs"] == 593_000
    assert state["clock"]["whiteMs"] == 593_000
    assert state["clock"]["running"] == "black"


@pytest.mark.parametrize("saved", [False, True], ids=["before-save", "after-save"])
def test_retry_during_20_second_stall_commits_one_move_increment_and_reply(player, monkeypatch, caplog, saved):
    game = player.new_game()
    player.clock.advance(12_000)
    rid = uuid.uuid4().hex
    games = player.app.state.games
    replace = player.repo.replace
    retries = []

    async def stall(doc, etag):
        # Let the retry and the bot finish before the original write/ack resumes.
        monkeypatch.setattr(player.repo, "replace", replace)
        if saved:
            new_etag = await replace(doc, etag)
        player.clock.advance(2_250)
        retry = await games.submit_move(doc["userId"], game["id"], rid, game["revision"], "d2d4")
        retries.append(await games.get_state(doc["userId"], game["id"], retry["revision"], wait_s=5))
        player.clock.advance(17_750)
        return new_etag if saved else await replace(doc, etag)

    monkeypatch.setattr(player.repo, "replace", stall)
    caplog.set_level(logging.INFO, logger="tomchess.games.service")
    response = player.move(game, "d2d4", request_id=rid)
    assert response.status_code == 200
    assert len(retries) == 1
    final = player.client.get(f"/api/games/{game['id']}").json()
    assert final["revision"] == retries[0]["revision"] == game["revision"] + 2
    assert [m["by"] for m in final["moves"]] == ["human", "bot"]
    assert final["moves"][0]["spentMs"] == 12_000
    assert final["moves"][0]["clockMs"] == 593_000
    timings = [r.message for r in caplog.records if r.name == "tomchess.games.service"]
    assert sum("move outcome=duplicate" in line for line in timings) == 1
    assert sum("bot_turn outcome=completed" in line for line in timings) == 1
    assert all(game["id"] not in line and rid not in line and "d2d4" not in line for line in timings)


def test_server_read_delay_cannot_flag_an_on_time_move(player, monkeypatch):
    game = player.new_game()
    player.clock.advance(599_000)
    get = player.repo.get

    async def delayed_read(*args):
        monkeypatch.setattr(player.repo, "get", get)
        player.clock.advance(20_000)
        return await get(*args)

    monkeypatch.setattr(player.repo, "get", delayed_read)
    state = player.move(game, "d2d4").json()
    assert state["moves"][0]["clockMs"] == 6_000
    assert state["clock"]["blackMs"] == 600_000


@pytest.mark.parametrize("elapsed", [600_000, 600_001])
def test_move_received_at_or_just_after_flag_fall_gets_no_increment(player, elapsed):
    game = player.new_game()
    player.clock.advance(elapsed)
    response = player.move(game, "d2d4")
    assert response.status_code == 409
    assert response.json()["state"]["result"]["reason"] == "timeout"
    assert response.json()["state"]["clock"]["whiteMs"] == 0
    assert response.json()["state"]["moves"] == []


def test_duplicate_request_does_not_add_time_twice(player):
    game = player.new_game()
    player.clock.advance(12_000)
    rid = uuid.uuid4().hex
    first = player.move(game, "e2e4", request_id=rid)
    assert first.status_code == 200
    player.wait_bot(first.json())
    again = player.move(game, "e2e4", request_id=rid)
    assert again.status_code == 200
    state = again.json()
    assert [m["by"] for m in state["moves"]] == ["human", "bot"]
    assert state["moves"][0]["clockMs"] == 593_000


def test_stale_revision_and_illegal_move_change_nothing(player):
    game = player.new_game()
    player.clock.advance(5_000)
    illegal = player.move(game, "e2e5")
    assert illegal.status_code == 422
    assert illegal.json()["error"] == "illegal_move"
    stale = player.post(f"/api/games/{game['id']}/moves",
                        {"requestId": uuid.uuid4().hex, "expectedRevision": game["revision"] - 1, "uci": "e2e4"})
    assert stale.status_code == 409
    assert stale.json()["error"] == "stale_revision"
    current = player.client.get(f"/api/games/{game['id']}").json()
    assert current["moves"] == []
    assert current["revision"] == game["revision"]
    player.clock.advance(7_000)
    ok = player.move(game, "e2e4").json()
    assert ok["moves"][0]["clockMs"] == 593_000


def test_concurrent_moves_for_same_revision_only_one_wins(player):
    game = player.new_game()
    first = player.move(game, "e2e4")
    second = player.move(game, "d2d4")
    assert first.status_code == 200
    assert second.status_code == 409
    state = player.client.get(f"/api/games/{game['id']}").json()
    assert state["moves"][0]["uci"] == "e2e4"


def test_bot_replies_and_clock_counts_bot_time(player):
    game = player.new_game()
    state = player.move(game, "e2e4").json()
    state = player.wait_bot(state)
    assert len(state["moves"]) == 2
    assert state["moves"][1]["by"] == "bot"
    assert state["turn"] == "white"
    assert state["clock"]["running"] == "white"


def test_human_flag_falls_lazily_while_server_idle(player):
    game = player.new_game()
    state = player.wait_bot(player.move(game, "e2e4").json())
    player.clock.advance(606_000)
    after = player.client.get(f"/api/games/{game['id']}").json()
    assert after["status"] == "finished"
    assert after["result"]["reason"] == "timeout"
    assert after["result"]["winner"] == "black"
    late = player.move(state, "d2d4")
    assert late.status_code == 409
    assert late.json()["error"] == "game_over"
    assert player.queue.sent and player.queue.sent[0]["gameId"] == game["id"]


def test_a_flag_fall_ends_the_game_for_home_a_new_game_and_the_review_alike(player):
    game = player.new_game()
    player.wait_bot(player.move(game, "e2e4").json())
    player.clock.advance(606_000)
    assert player.client.get("/api/games/active").json() == {"game": None}
    evaluated = player.post(f"/api/games/{game['id']}/evaluate", {"ply": 1, "moves": []})
    assert evaluated.status_code == 200, evaluated.text
    fresh = player.post("/api/games", {"mode": "rated", "levelId": "maia-800", "timeControl": "10+5", "color": "white"})
    assert fresh.status_code == 201, fresh.text
    ended = player.client.get(f"/api/games/{game['id']}").json()
    assert ended["status"] == "finished" and ended["result"]["reason"] == "timeout"
    assert [m["gameId"] for m in player.queue.sent] == [game["id"]], "the finished game is reviewed once"


def test_timeout_is_draw_when_opponent_cannot_mate(player):
    game = player.new_game(initialFen="4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    player.clock.advance(700_000)
    after = player.client.get(f"/api/games/{game['id']}").json()
    assert after["result"]["reason"] == "timeout_insufficient"
    assert after["result"]["winner"] is None


def test_timeout_is_draw_when_every_legal_sequence_removes_the_mating_material():
    forced = chess.Board("8/8/8/8/8/8/r1k5/K7 w - - 0 1")
    assert timeout_result(forced, "white", 0)["score"] == "1/2-1/2"
    free = chess.Board("8/8/8/8/8/8/8/K1k4r w - - 0 1")
    assert timeout_result(free, "white", 0)["winner"] == "black"
    assert timeout_result(chess.Board(), "white", 0)["winner"] == "black"


def test_bot_is_not_charged_for_server_downtime(player):
    game = player.new_game()
    player.fake.fail_count = 2
    state = player.move(game, "e2e4").json()
    errored = player.wait_bot(state)
    assert errored["bot"]["status"] == "error"
    assert errored["canAbort"] is True
    assert errored["status"] == "active"
    player.clock.advance(15 * 60_000)
    recovered = errored
    for _ in range(3):
        recovered = player.wait_bot(recovered)
        if len(recovered["moves"]) == 2:
            break
    assert recovered["status"] == "active"
    assert len(recovered["moves"]) == 2
    assert recovered["bot"]["status"] == "idle"
    assert recovered["moves"][1]["spentMs"] <= 1_000


def test_pending_bot_move_is_recovered_by_a_new_replica():
    h = Harness()
    try:
        h.login()
        game = h.new_game()
        h.fake.fail_count = 10
        state = h.wait_bot(h.move(game, "e2e4").json())
        assert len(state["moves"]) == 1
        cookie = h.client.cookies.get("tc_session")
        repo = h.repo
    finally:
        h.close()
    h2 = Harness(repo=repo)
    try:
        h2.client.cookies.set("tc_session", cookie)
        recovered = h2.wait_bot(state)
        assert len(recovered["moves"]) == 2
    finally:
        h2.close()


def test_scholars_mate_ends_with_checkmate(player):
    game = player.new_game()
    player.fake.scripted = ["e7e5", "b8c6", "g8f6"]
    state = game
    for uci in ["e2e4", "f1c4", "d1h5"]:
        state = player.wait_bot(player.move(state, uci).json())
    final = player.move(state, "h5f7").json()
    assert final["status"] == "finished"
    assert final["result"] == {**final["result"], "winner": "white", "reason": "checkmate", "score": "1-0"}


def test_castling_and_en_passant(player):
    game = player.new_game(initialFen="4k3/8/8/3p4/8/8/4P3/4K2R w K - 0 1", timeControl="untimed")
    player.fake.scripted = ["e8d8"]
    state = player.wait_bot(player.move(game, "e1g1").json())
    assert state["moves"][0]["san"] == "O-O"
    player.repo  # noqa: B018
    game2_fen = "4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1"
    player.post(f"/api/games/{state['id']}/resign", {})
    game2 = player.new_game(initialFen=game2_fen, timeControl="untimed")
    player.fake.scripted = ["d4e3"]
    after = player.wait_bot(player.move(game2, "e2e4").json())
    assert after["moves"][1]["san"] == "dxe3"


def test_all_four_promotions(player):
    for piece, san in [("q", "a8=Q"), ("r", "a8=R"), ("b", "a8=B"), ("n", "a8=N")]:
        game = player.new_game(initialFen="7k/P7/8/8/8/8/8/K7 w - - 0 1", timeControl="untimed")
        missing = player.move(game, "a7a8")
        assert missing.status_code == 422
        state = player.move(game, "a7a8" + piece).json()
        assert state["moves"][0]["san"].startswith(san)
        player.post(f"/api/games/{game['id']}/resign", {})


def test_stalemate_insufficient_material_and_seventy_five_moves(player):
    stalemate = player.new_game(initialFen="k7/8/8/1Q6/8/8/8/7K w - - 0 1", timeControl="untimed")
    res = player.move(stalemate, "b5b6").json()
    assert res["result"]["reason"] == "stalemate"

    bare = player.new_game(initialFen="4k3/8/8/8/8/8/3r4/4K3 w - - 0 1", timeControl="untimed")
    res = player.move(bare, "e1d2").json()
    assert res["result"]["reason"] == "insufficient_material"

    seventy_five = player.new_game(initialFen="4k3/8/8/8/8/8/8/R3K3 w - - 149 120", timeControl="untimed")
    res = player.move(seventy_five, "a1a2").json()
    assert res["result"]["reason"] == "seventyfive_moves"


def test_threefold_repetition_can_be_claimed(player):
    game = player.new_game(initialFen="4k3/8/8/8/8/8/8/R3K3 w - - 0 1", timeControl="untimed")
    player.fake.scripted = ["e8d8", "d8e8", "e8d8", "d8e8"]
    state = game
    for uci in ["a1a2", "a2a1", "a1a2", "a2a1"]:
        state = player.wait_bot(player.move(state, uci).json())
    assert state["drawClaim"] == "threefold_repetition"
    claimed = player.post(f"/api/games/{game['id']}/draw").json()
    assert claimed["result"]["reason"] == "threefold_repetition"
    assert claimed["result"]["winner"] is None


def test_fifty_move_claim(player):
    game = player.new_game(initialFen="4k3/8/8/8/8/8/8/R3K3 w - - 99 80", timeControl="untimed")
    player.fake.scripted = ["e8d8"]
    state = player.wait_bot(player.move(game, "a1a2").json())
    assert state["drawClaim"] == "fifty_moves"


def test_resign_and_abort(player):
    game = player.new_game()
    aborted = player.post(f"/api/games/{game['id']}/abort").json()
    assert aborted["status"] == "aborted"
    assert not player.queue.sent
    game = player.new_game()
    state = player.wait_bot(player.move(game, "e2e4").json())
    assert player.post(f"/api/games/{game['id']}/abort").status_code == 409
    resigned = player.post(f"/api/games/{game['id']}/resign", {"requestId": uuid.uuid4().hex}).json()
    assert resigned["result"]["reason"] == "resign"
    assert resigned["result"]["winner"] == "black"
    assert state["revision"] < resigned["revision"]


def test_only_one_active_game(player):
    game = player.new_game()
    second = player.post("/api/games", {"mode": "rated", "color": "white", "levelId": "maia-800", "timeControl": "10+5"})
    assert second.status_code == 409
    assert second.json()["gameId"] == game["id"]
    active = player.client.get("/api/games/active").json()["game"]
    assert active["id"] == game["id"]


def test_black_side_bot_moves_first(player):
    game = player.new_game(color="black")
    state = player.wait_bot(game)
    assert len(state["moves"]) == 1
    assert state["turn"] == "black"


def test_training_takeback_pause_and_heartbeat(player):
    game = player.new_game(mode="training")
    assert game["timeControl"] is None
    assert game["coachComments"] is True
    state = player.wait_bot(player.move(game, "e2e4").json())
    back = player.post(f"/api/games/{game['id']}/takeback", {"expectedRevision": state["revision"]}).json()
    assert back["moves"] == []
    assert player.post("/api/heartbeat", {"kind": "game", "id": game["id"]}).json()["continue"] is True
    paused = player.post(f"/api/games/{game['id']}/pause").json()
    assert paused["paused"] is True
    assert player.post("/api/heartbeat", {"kind": "game", "id": game["id"]}).json()["continue"] is False
    toggled = player.post(f"/api/games/{game['id']}/coach", {"enabled": False}).json()
    assert toggled["coachComments"] is False


def test_rated_game_has_no_takeback(player):
    game = player.new_game()
    state = player.wait_bot(player.move(game, "e2e4").json())
    assert state["canTakeback"] is False
    resp = player.post(f"/api/games/{game['id']}/takeback", {"expectedRevision": state["revision"]})
    assert resp.status_code == 409


def test_pgn_contains_clock_after_each_move(player):
    game = player.new_game()
    player.clock.advance(12_000)
    state = player.wait_bot(player.move(game, "e2e4").json())
    pgn = player.client.get(f"/api/games/{state['id']}/pgn").text
    assert '[TimeControl "600+5"]' in pgn
    assert "[%clk 0:09:53]" in pgn


def test_calibrated_ladder_is_ordered_and_retired_levels_still_resolve(player):
    from tomchess.engines import opponents

    config = player.client.get("/api/config").json()
    ids = [level["id"] for level in config["levels"]]
    assert ids == ["maia-400", "maia-800", "maia-1500", "maia-1300-t07", "maia-1500-t05", "maia-2000-t05",
                   "maia-2500-t03", "stockfish-skill6"]
    assert config["defaultLevel"] == "maia-800"
    ratings = [opponents.get_level(i)["provisionalRating"] for i in ids]
    assert ratings == sorted(ratings) and opponents.get_level("maia-800")["provisionalRating"] == 600
    replaced = config["replacedLevels"]
    assert replaced["maia-0"] == "maia-400" and replaced["maia-1000"] == "maia-800"
    assert replaced["maia-1200"] == "maia-1500" and replaced["maia-1800"] == "maia-1300-t07"
    assert set(replaced.values()) <= set(ids) and "stockfish-sparring" not in replaced
    assert opponents.get_level("stockfish-sparring") is None and opponents.get_level("nope") is None
    game = player.new_game(levelId="maia-1000")
    assert game["opponent"]["id"] == "maia-800"


def test_sharpened_levels_open_with_the_plain_model():
    from tomchess.engines import opponents

    level = opponents.get_level("maia-1500-t05")
    assert opponents.sampling(level, 0) == (1.0, 1.0) and opponents.sampling(level, 3) == (1.0, 1.0)
    assert opponents.sampling(level, 4) == (0.5, 0.9)
