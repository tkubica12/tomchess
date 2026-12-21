"""Stage 3a: rating, weakness profile, chess.com import and live training comments."""

import time

import chess
import httpx
import pytest

from tomchess.analysis.classify import phase_of, summarise
from tomchess.learning import imports, rating, stats
from tomchess.learning.imports import ChessCom

from .conftest import Harness, make_settings
from .test_coach_claims import cited
from .test_review import DRAW, FakeLLM, chain, finished_game, pos

# --------------------------------------------------------------------- rating


def test_glicko2_matches_glickmans_worked_example():
    r, rd, vol = rating.glicko2(1500, 200, 0.06, [(1400, 30, 1), (1550, 100, 0), (1700, 300, 0)])
    assert r == pytest.approx(1464.06, abs=0.01)
    assert rd == pytest.approx(151.52, abs=0.01)
    assert vol == pytest.approx(0.05999, abs=1e-5)


def resign(h, mode="rated", time_control="10+5"):
    game = h.new_game(mode=mode, timeControl=time_control)
    h.wait_bot(h.move(game, "e2e4").json())
    assert h.post(f"/api/games/{game['id']}/resign", {"requestId": f"resign-{game['id'][:8]}"}).status_code == 200
    return game["id"]


def test_only_finished_rated_games_change_the_rating_once(player):
    gid = resign(player)
    resign(player, mode="training", time_control="untimed")
    ratings = player.client.get("/api/profile").json()["ratings"]
    assert [(r["timeClass"], r["games"], r["provisional"]) for r in ratings] == [("rapid", 1, True)]
    assert ratings[0]["rating"] < rating.START_RATING
    assert ratings[0]["history"][0]["gameId"] == gid and ratings[0]["history"][0]["result"] == "loss"

    import asyncio
    doc, _ = asyncio.run(player.repo.get("sub-player", f"game:{gid}"))
    assert asyncio.run(rating.record_game(player.repo, "sub-player", doc)) is False
    assert player.client.get("/api/profile").json()["ratings"][0]["games"] == 1


def test_time_classes_follow_chess_com_buckets():
    assert rating.time_class({"initialMs": 600_000, "incrementMs": 5_000}) == "rapid"
    assert rating.time_class({"initialMs": 180_000, "incrementMs": 2_000}) == "blitz"
    assert rating.time_class({"initialMs": 60_000, "incrementMs": 0}) == "bullet"
    assert rating.time_class(None) == "untimed"


# ------------------------------------------------------------- weaknesses


def test_phase_and_real_chances_are_recorded_per_move():
    assert phase_of(chess.Board(), 0) == "opening"
    free_rook = "4k3/8/8/3r4/8/8/8/3RK3 w - - 0 1"
    positions = chain(
        pos(free_rook, [950, 50, 0], [(["d1d5", "e8e7"], [950, 50, 0])], played="e1e2"),
        pos("4k3/8/8/3r4/8/8/4K3/3R4 b - - 1 1", DRAW, [(["d5d1", "e2d1"], DRAW)]),
    )
    move = summarise(positions, "white")["moves"][0]
    assert move["phase"] == "endgame"
    assert "material" in move["chances"]
    assert move["cls"] in ("mistake", "blunder", "miss")


def stat(game_id, at, records, source="tomchess", accuracy=80.0):
    return {"gameId": game_id, "at": at, "source": source, "humanColor": "white", "result": "loss",
            "accuracy": accuracy, "opening": None, "moves": records}


def rec(ply, cls="good", loss=0.0, reasons=(), chances=(), phase="middlegame", trouble=False):
    return {"ply": ply, "phase": phase, "cls": cls, "loss": loss, "reasons": list(reasons),
            "chances": list(chances), "trouble": trouble}


def test_weaknesses_are_rates_over_real_opportunities_with_minimum_samples():
    now = 1_800_000_000_000
    few = stats.aggregate([stat("g1", now, [rec(0, "blunder", 0.4, ["hanging_piece"]),
                                            rec(1, "good", 0.01, chances=["material"])])], 1, now)
    hanging = next(m for m in few["motifs"] if m["code"] == "hanging_piece")
    assert hanging["rate"] == {"count": 1, "of": 2, "rate": 0.5, "enough": False}
    assert hanging["examples"] == [{"gameId": "g1", "ply": 0, "san": None}]
    missed = next(m for m in few["motifs"] if m["code"] == "missed_material")
    assert missed["rate"]["count"] == 0 and missed["rate"]["of"] == 1

    records = [rec(i, "mistake" if i % 3 == 0 else "good", 0.2 if i % 3 == 0 else 0.0,
                   chances=["material"] if i % 4 == 0 else [], trouble=i >= 20) for i in range(40)]
    records.append(rec(40, "book"))
    many = stats.aggregate([stat("g2", now, records)], 1, now)
    middle = next(p for p in many["phases"] if p["phase"] == "middlegame")
    assert middle["mistakes"]["of"] == 40 and middle["mistakes"]["enough"]
    missed = next(m for m in many["motifs"] if m["code"] == "missed_material")
    assert missed["rate"]["of"] == 10 and missed["rate"]["count"] == 4 and missed["rate"]["enough"]
    assert many["timeTrouble"]["inTrouble"]["of"] == 20 and many["timeTrouble"]["inTrouble"]["enough"]


def test_analysed_games_feed_the_profile(coached):
    gid = finished_game(coached)["game"]["id"]
    profile = coached.client.get("/api/profile").json()
    assert profile["sample"]["analysed"] == 1 and profile["sample"]["tomchess"] == 1
    assert profile["accuracy"]["trend"][0]["gameId"] == gid
    import asyncio
    found = asyncio.run(coached.repo.get("sub-player", f"gamestat:{gid}"))
    assert found is not None and (found[0]["moves"][0]["ply"], found[0]["moves"][0]["san"]) == (0, "e4")


# -------------------------------------------------------------- chess.com

ME = "tester_cc"
PGN_WIN = ('[Event "Live Chess"]\n\n1. e4 {[%clk 0:10:00]} 1... e5 {[%clk 0:09:58]} 2. Qh5 {[%clk 0:09:50]} '
           '2... Nc6 {[%clk 0:09:55]} 3. Bc4 {[%clk 0:09:45]} 3... Nf6 {[%clk 0:09:50]} 4. Qxf7# {[%clk 0:09:40]} 1-0\n')
PGN_DRAW = '[Event "Live Chess"]\n\n1. d4 {[%clk 0:03:00]} 1... d5 {[%clk 0:02:59]} 1/2-1/2\n'


def raw_game(n, end, pgn, white, black, tc="600+5", tclass="rapid", rules="chess"):
    return {"url": f"https://www.chess.com/game/live/{n}", "uuid": f"0000-test-{n:04d}", "pgn": pgn,
            "time_control": tc, "time_class": tclass, "end_time": end, "rated": True, "rules": rules,
            "white": white, "black": black}


def fake_chesscom(calls):
    def handler(request: httpx.Request):
        calls.append(request.url.path)
        base = f"/pub/player/{ME}/games"
        path = request.url.path
        if path == f"{base}/archives":
            return httpx.Response(200, json={"archives": [f"https://api.chess.com{base}/2026/09",
                                                          f"https://api.chess.com{base}/2026/12",
                                                          f"https://api.chess.com{base}/2027/01"]})
        if path == f"{base}/2027/01":
            return httpx.Response(200, json={"games": [
                raw_game(1, 1_799_000_000, PGN_WIN, {"username": ME, "rating": 700, "result": "win"},
                         {"username": "opp1", "rating": 650, "result": "checkmated"}),
                raw_game(2, 1_799_100_000, PGN_DRAW, {"username": "opp2", "rating": 690, "result": "agreed"},
                         {"username": ME, "rating": 610, "result": "agreed"}, tc="180+2", tclass="blitz"),
                raw_game(3, 1_799_200_000, PGN_DRAW, {"username": ME, "rating": 700, "result": "agreed"},
                         {"username": "opp3", "rating": 700, "result": "agreed"}, rules="chess960"),
            ]})
        if path == f"{base}/2026/12":
            return httpx.Response(200, json={"games": [
                raw_game(4, 1_797_000_000, PGN_DRAW, {"username": ME, "rating": 700, "result": "agreed"},
                         {"username": "opp4", "rating": 700, "result": "agreed"}, tc="1/86400", tclass="daily"),
            ]})
        if path == f"{base}/2026/09":
            raise AssertionError("archives older than the requested months must not be fetched")
        return httpx.Response(404, json={"message": "not found"})

    return ChessCom(transport=httpx.MockTransport(handler))


@pytest.fixture
def importing():
    calls: list[str] = []
    h = Harness(settings=make_settings(llm_daily_limit=3), llm=FakeLLM(), chesscom=fake_chesscom(calls))
    h.calls = calls
    h.login()
    yield h
    h.close()


def wait_analysis(h, gid):
    deadline = time.time() + 10
    while time.time() < deadline:
        state = h.client.get(f"/api/games/{gid}").json()
        if state["analysis"]["status"] in ("done", "error"):
            return state
        time.sleep(0.05)
    raise AssertionError("imported game was not analysed")


def test_chesscom_import_preview_dedup_and_analysis(importing):
    h = importing
    assert h.post("/api/imports/preview", {"source": "chesscom", "months": 3}).json()["error"] == "username_required"
    linked = h.client.put("/api/me/settings", json={"chesscomUsername": ME},
                          headers={"X-CSRF-Token": h.csrf, "Origin": "http://localhost:5173"})
    assert linked.status_code == 200

    preview = h.post("/api/imports/preview", {"source": "chesscom", "months": 2}).json()
    assert (preview["total"], preview["newCount"]) == (2, 2)
    assert preview["timeClasses"] == {"rapid": 1, "blitz": 1}
    assert preview["skipped"] == {"variant": 1, "other": 1}

    done = h.post("/api/imports", {"source": "chesscom", "months": 2, "timeClasses": ["rapid", "blitz"],
                                   "analyse": 1}).json()
    assert (done["imported"], done["duplicates"], done["queued"]) == (2, 0, 1)
    assert done["status"]["username"] == ME and done["status"]["games"] == 2

    again = h.post("/api/imports", {"source": "chesscom", "months": 2, "timeClasses": ["rapid", "blitz"],
                                    "analyse": 5}).json()
    assert (again["imported"], again["queued"]) == (0, 0)

    games = {g["id"]: g for g in h.client.get("/api/games").json()["games"]}
    blitz, rapid = games["cc-0000-test-0002"], games["cc-0000-test-0001"]
    assert blitz["mode"] == "imported" and blitz["source"] == {"kind": "chesscom",
                                                               "url": "https://www.chess.com/game/live/2"}
    assert blitz["result"]["reason"] == "draw_agreed" and blitz["humanColor"] == "black"
    assert blitz["analysis"]["status"] in ("queued", "running", "done")
    assert rapid["analysis"]["status"] == "none" and rapid["result"]["reason"] == "checkmate"

    state = h.client.get("/api/games/cc-0000-test-0001").json()
    assert [m["uci"] for m in state["moves"]][:2] == ["e2e4", "e7e5"]
    assert state["moves"][2]["clockMs"] == 590_000 and state["moves"][2]["spentMs"] == 15_000
    assert h.post("/api/games/cc-0000-test-0001/analyse").json()["status"]["status"] == "queued"
    wait_analysis(h, "cc-0000-test-0001")
    wait_analysis(h, "cc-0000-test-0002")

    profile = h.client.get("/api/profile").json()
    assert profile["ratings"] == []
    assert profile["external"]["ratings"] == {"rapid": 700, "blitz": 610}
    assert profile["sample"]["imported"] == 2


def test_chesscom_errors_and_limits(importing, monkeypatch):
    h = importing
    missing = h.post("/api/imports/preview", {"source": "chesscom", "username": "nobody_here", "months": 1})
    assert missing.status_code == 404 and missing.json()["error"] == "chesscom_user_not_found"
    bad = h.post("/api/imports/preview", {"source": "chesscom", "username": "bad name!", "months": 1})
    assert bad.status_code == 422
    monkeypatch.setattr(imports, "MAX_GAMES", 1)
    too_many = h.post("/api/imports", {"source": "chesscom", "username": ME, "months": 2,
                                       "timeClasses": ["rapid", "blitz"], "analyse": 0})
    assert too_many.status_code == 422 and too_many.json()["error"] == "import_too_large"


def test_active_games_cannot_be_queued_for_analysis(player):
    game = player.new_game()
    assert player.post(f"/api/games/{game['id']}/analyse").status_code == 409


# ---------------------------------------------------------- live comments


@pytest.fixture
def coached():
    llm = FakeLLM()
    h = Harness(settings=make_settings(llm_daily_limit=3), llm=llm)
    h.llm = llm
    h.login()
    yield h
    h.close()


def test_live_comments_only_in_training_and_validated(coached):
    h = coached
    rated = h.new_game()
    h.wait_bot(h.move(rated, "e2e4").json())
    assert h.post(f"/api/games/{rated['id']}/coach/comment", {"ply": 0}).json()["error"] == "not_training"
    assert h.post(f"/api/games/{rated['id']}/resign", {"requestId": "resign-rated-1"}).status_code == 200

    game = h.new_game(mode="training", timeControl="untimed")
    assert game["coachComments"] is True
    state = h.wait_bot(h.move(game, "e2e4").json())
    h.llm.replies = ["Tah e4 obsazuje střed. Lepší bylo Dh5.", "Tah e4 obsazuje střed."]
    first = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 0})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["text"] == "Tah e4 obsazuje střed." and (body["ply"], body["uci"], body["san"]) == (0, "e2e4", "e4")
    assert h.llm.calls[-1]["tier"] == "fast"
    retry = h.llm.calls[-1]["prompt"]
    assert "neprošla kontrolou faktů" in retry and "Lepší bylo Dh5" in retry, "a rejected text is written again"
    calls = len(h.llm.calls)
    assert h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 0}).json() == body
    assert len(h.llm.calls) == calls

    assert h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 1}).json()["error"] == "invalid_ply"
    assert h.post(f"/api/games/{game['id']}/coach", {"enabled": False}).status_code == 200
    off = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 0})
    assert off.status_code == 409 and off.json()["error"] == "coach_comments_off"
    assert state["coachComments"] is True


def test_live_comment_offers_an_equally_good_move_as_an_example(coached):
    h = coached
    game = h.new_game(mode="training", timeControl="untimed")
    h.fake.scripted = ["d7d5", "f7f5"]
    state = game
    for uci in ["e2e4", "b1c3", "a2a3"]:
        state = h.wait_bot(h.move(state, uci).json())
    h.llm.replies = [cited("šlo brát pěšce, například 3.\u00a0Jxd5 nebo 3.\u00a0exd5")]
    body = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 4}).json()
    prompt = h.llm.calls[-1]["prompt"]
    assert "lepšíTah" in prompt and "stejněDobrýJeTaké" in prompt and "například" in prompt
    assert body["cls"] in ("inaccuracy", "mistake", "blunder")
    assert body["text"].replace("\u00a0", " ") == "Šlo brát pěšce, například 3. Jxd5 nebo 3. exd5."

    english = h.client.put("/api/me/settings", json={"language": "en"},
                           headers={"X-CSRF-Token": h.csrf, "Origin": "http://localhost:5173"})
    assert english.status_code == 200
    h.llm.replies = ["You could take a pawn, for example 3. Jxd5 or 3. exd5. That wins the queen.",
                     cited("you could take the pawn, for example 3.\u00a0Nxd5 or 3.\u00a0exd5")]
    body = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 4}).json()
    prompt = h.llm.calls[-1]["prompt"]
    assert "That wins the queen" in prompt, "the rejected sentence goes back to the model with its reason"
    assert "betterMove" in prompt and "equallyGoodIs" in prompt and "for example" in prompt
    assert body["text"].replace("\u00a0", " ") == "You could take the pawn, for example 3. Nxd5 or 3. exd5.", \
        "a comment is cached per language and checked like a Czech one"


def test_live_comment_after_a_takeback_belongs_to_the_new_position(coached):
    h = coached
    game = h.new_game(mode="training", timeControl="untimed")
    h.fake.scripted = ["e7e5", "b8c6", "c7c5", "d7d6"]
    state = game
    for uci in ["e2e4", "g1f3"]:
        state = h.wait_bot(h.move(state, uci).json())
    h.llm.replies = [cited("tahem 2.\u00a0Jf3 se tvůj jezdec poprvé zapojuje do hry")]
    first = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 2}).json()
    assert first["text"] == "Tahem 2.\u00a0Jf3 se tvůj jezdec poprvé zapojuje do hry."
    for _ in range(2):
        state = h.post(f"/api/games/{game['id']}/takeback", {"expectedRevision": state["revision"]}).json()
    assert state["moves"] == []
    for uci in ["e2e4", "g1f3"]:
        state = h.wait_bot(h.move(state, uci).json())
    assert [m["uci"] for m in state["moves"]][:3] == ["e2e4", "c7c5", "g1f3"]
    calls = len(h.llm.calls)
    h.llm.replies = [cited("tahem 2.\u00a0Jf3 se tvůj jezdec přibližuje ke středu")]
    again = h.post(f"/api/games/{game['id']}/coach/comment", {"ply": 2}).json()
    assert len(h.llm.calls) == calls + 1 and again["text"] == "Tahem 2.\u00a0Jf3 se tvůj jezdec přibližuje ke středu."
