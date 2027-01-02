"""Stage 3c: lessons – catalog integrity, tablebase client, goal and practice runs, find steps, lesson puzzles."""

import asyncio
import re

import chess
import httpx
import pytest

from tomchess.analysis import mates
from tomchess.engines.core import EngineManager, FakeEngines
from tomchess.lessons import runs
from tomchess.lessons.catalog import STEP_TEXT, Lesson, build, catalog
from tomchess.lessons.tablebase import FakeTablebase, LichessTablebase
from tomchess.lessons.tablebase import parse as tablebase_parse
from tomchess.training.puzzles import PuzzleBank

from .conftest import make_settings

BANK = PuzzleBank()


def run_async(coro):
    return asyncio.run(coro)


def fake_engines():
    return EngineManager(make_settings(), fake=FakeEngines())


# ----------------------------------------------------------------- catalog


def test_catalog_content_is_complete_and_playable():
    c = catalog()
    assert {x["id"] for x in c.courses} == {"openings", "mates", "endgames", "decisions"}
    for lesson in c.lessons.values():
        assert lesson.title and lesson.summary and lesson.intro
        if lesson.kind == "repertoire":
            for line in lesson.lines:
                assert line.plans and line.chapters and line.chapters[0]["start"] == 0
                assert [i for ch in line.chapters for i in range(ch["start"], ch["end"])] == list(range(len(line.decisions)))
                assert all(0 < ch["end"] - ch["start"] <= 5 for ch in line.chapters)
                assert line.decisions[:-len(line.plans)] == [n for n in line.nodes if lesson.nodes[n].mover == lesson.side]
                assert lesson.nodes[line.nodes[-1]].opening, (lesson.id, line.id)
                board = chess.Board()
                for node_id in line.nodes:
                    node = lesson.nodes[node_id]
                    assert node.purpose and board.san(chess.Move.from_uci(node.uci)) == node.san
                    board.push_uci(node.uci)
                    assert board.fen() == node.fen
            continue
        for step in lesson.steps:
            if step["type"] == "puzzles":
                usable = [p for p in BANK.all if p.themes.intersection(step["themes"]) and 400 <= p.rating <= 1400]
                assert len(usable) >= 10 * step["count"], (lesson.id, step["id"])
                continue
            board = chess.Board(step["fen"])
            assert board.is_valid() and not board.is_game_over()
            assert step["side"] == ("white" if board.turn else "black")
            if step["type"] == "goal" and step["goal"] == "promote":
                assert board.pieces(chess.PAWN, board.turn), (lesson.id, step["id"])


def test_english_catalog_teaches_the_same_chess_in_english():
    czech, english = catalog(), catalog("en")
    czech_only = re.compile(r"(?i:[čďěňřšťůž])|\b[DVSJ]x?[a-h][1-8]")
    assert [c["id"] for c in english.courses] == [c["id"] for c in czech.courses]
    for lesson_id, lesson in czech.lessons.items():
        other = english.lessons[lesson_id]
        assert (other.kind, other.side, other.total) == (lesson.kind, lesson.side, lesson.total)
        assert [(n.uci, n.fen) for n in other.nodes.values()] == [(n.uci, n.fen) for n in lesson.nodes.values()]
        for line, en in zip(lesson.lines, other.lines, strict=True):
            assert en.decisions == line.decisions
            for plan, translated in zip(line.plans, en.plans, strict=True):
                assert {k: v for k, v in plan.items() if k not in STEP_TEXT} == \
                    {k: v for k, v in translated.items() if k not in STEP_TEXT}
                assert all(not czech_only.search(translated[k]) for k in STEP_TEXT)
        assert [{k: v for k, v in s.items() if k not in STEP_TEXT} for s in other.steps] == \
            [{k: v for k, v in s.items() if k not in STEP_TEXT} for s in lesson.steps]
        texts = [other.title, other.summary, *other.intro, *(n.purpose for n in other.nodes.values()),
                 *(ln.title for ln in other.lines), *(str(s[k]) for s in other.steps for k in STEP_TEXT if k in s)]
        for text in texts:
            assert text and not czech_only.search(text), (lesson_id, text)


@pytest.mark.parametrize("moves, error", [
    ([["e4", "ok"], ["e4", "illegal"]], "illegal move"),
    ([["e4", "ok"], "e5"], "missing purpose"),
])
def test_catalog_rejects_broken_content(moves, error):
    raw = {"courses": [{"id": "openings", "title": "t", "summary": "s"}],
           "lessons": [{"id": "x", "course": "openings", "kind": "repertoire", "side": "white", "title": "t",
                        "summary": "s", "intro": ["i"], "lines": [{"id": "a", "title": "a", "moves": moves}]}]}
    with pytest.raises(ValueError, match=error):
        build(raw)


def test_catalog_rejects_two_answers_for_the_player():
    raw = {"courses": [{"id": "openings", "title": "t", "summary": "s"}],
           "lessons": [{"id": "x", "course": "openings", "kind": "repertoire", "side": "white", "title": "t",
                        "summary": "s", "intro": ["i"], "lines": [
                            {"id": "a", "title": "a", "moves": [["e4", "p"]]},
                            {"id": "b", "title": "b", "moves": [["d4", "p"]]}]}]}
    with pytest.raises(ValueError, match="two repertoire moves"):
        build(raw)


# ----------------------------------------------------------------- tablebase client

SAMPLE = {"category": "win", "dtz": 1, "moves": [
    {"uci": "e2e3", "san": "e3", "category": "loss"},
    {"uci": "e4d4", "san": "Kd4", "category": "maybe-loss"},
    {"uci": "e4d3", "san": "Kd3", "category": "draw"},
    {"uci": "e4f3", "san": "Kf3", "category": "cursed-win"},
]}
KPK = "8/8/4k3/8/4K3/8/4P3/8 w - - 0 1"


def test_tablebase_client_maps_categories_caches_and_degrades():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["fen"])
        if "4P3" in request.url.params["fen"]:
            return httpx.Response(200, json=SAMPLE)
        return httpx.Response(503)

    tb = LichessTablebase("https://tb.test/standard", transport=httpx.MockTransport(handler))

    async def scenario():
        board = chess.Board(KPK)
        first = await tb.probe(board)
        again = await tb.probe(board)
        failed = await tb.probe(chess.Board("8/8/4k3/8/4K3/8/3P4/8 w - - 0 1"))
        too_big = await tb.probe(chess.Board())
        await tb.close()
        return first, again, failed, too_big

    first, again, failed, too_big = run_async(scenario())
    assert first.wdl == 1 and [(m.san, m.wdl) for m in first.moves] == [("e3", 1), ("Kd4", 1), ("Kd3", 0), ("Kf3", 0)]
    assert again is first and failed is None and too_big is None
    assert calls == [KPK, "8/8/4k3/8/4K3/8/3P4/8 w - - 0 1"]


# ----------------------------------------------------------------- goal runs (unit)


def goal_run(fen: str, goal: str, **limits) -> dict:
    board = chess.Board(fen)
    side = "white" if board.turn else "black"
    step = {"id": "s", "fen": fen, "side": side, "goal": goal, **limits}
    return runs.new_goal_run("r1", "u", Lesson("l", "mates", "steps", "t", "s", ["i"]), step, 0)


def test_goal_run_fails_on_stalemate_and_shows_the_mate():
    run = goal_run("k7/8/1K6/8/8/8/8/2Q5 w - - 0 1", "mate", maxMoves=3)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("c1c7"), FakeTablebase(), fake_engines()))
    assert run["status"] == "failed" and result["reason"] == "stalemate" and not result["ok"]
    assert result["best"] == {"uci": "c1c8", "san": "Qc8#"}


def test_goal_run_fails_when_the_tablebase_says_the_win_is_gone():
    fen = "8/8/8/8/8/2k5/8/R3K3 w - - 0 1"
    after = chess.Board(fen)
    after.push_uci("a1a2")
    tb = FakeTablebase(overrides={after.epd(): 0})
    run = goal_run(fen, "mate", maxMoves=30)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("a1a2"), tb, fake_engines()))
    assert result["reason"] == "lost_win" and result["best"]["uci"] != "a1a2"
    assert run["verifiedBy"] == "tablebase"


def test_goal_run_does_not_fail_on_a_bound_or_an_engine_estimate():
    fen = "8/8/8/8/8/2k5/8/R3K3 w - - 0 1"
    after = chess.Board(fen)
    after.push_uci("a1a2")
    assert not tablebase_parse(after, {"category": "maybe-win", "moves": [
        {"uci": "c3b3", "category": "maybe-loss"}]}).exact
    bound = FakeTablebase(overrides={after.epd(): 0}, uncertain={after.epd()})
    run = goal_run(fen, "mate", maxMoves=30)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("a1a2"), bound, fake_engines()))
    assert result["ok"] and run["status"] == "running" and result["reply"]["by"] == "opponent"

    down = FakeTablebase()
    down.down = True
    hang = goal_run("8/p7/8/8/8/2k5/7P/1R2K3 w - - 0 1", "mate", maxMoves=30)
    result = run_async(runs.goal_move(hang, chess.Move.from_uci("b1b2"), down, fake_engines()))
    assert result["ok"] and hang["status"] == "running" and hang["verifiedBy"] == "engine"
    assert result["reply"]["san"] == "Kxb2"


def test_goal_run_hold_counts_opponent_moves_and_ends_when_the_pawn_falls():
    run = goal_run("4k3/8/r7/3PK3/8/8/8/7R b - - 0 1", "hold", holdMoves=2)
    engines = fake_engines()
    tb = FakeTablebase()
    first = run_async(runs.goal_move(run, chess.Move.from_uci("a6b6"), tb, engines))
    assert first["ok"] and first["reply"]["by"] == "opponent" and run["status"] == "running"
    assert runs.public(run)["movesLeft"] == 1
    board = chess.Board(run["fen"])
    quiet = next(m for m in board.legal_moves if board.piece_at(m.from_square).piece_type == chess.KING
                 and not board.is_capture(m))
    second = run_async(runs.goal_move(run, quiet, tb, engines))
    assert second["ok"] and run["status"] == "won" and second["reason"] == "held"


def test_goal_run_falls_back_to_stockfish_when_the_tablebase_is_down():
    tb = FakeTablebase()
    tb.down = True
    run = goal_run("3k4/8/3K4/8/8/8/8/7R w - - 0 1", "mate", maxMoves=2)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("h1h8"), tb, fake_engines()))
    assert result["reason"] == "mate" and run["verifiedBy"] == "engine"


def test_goal_run_promote_needs_the_promotion_within_the_limit():
    run = goal_run("8/4P3/8/8/8/2k5/8/K7 w - - 0 1", "promote", maxMoves=1)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("e7e8q"), FakeTablebase(), fake_engines()))
    assert result["reason"] == "promoted" and run["status"] == "won"
    slow = goal_run("8/4P3/8/8/8/2k5/8/K7 w - - 0 1", "promote", maxMoves=1)
    after = chess.Board(slow["fen"])
    after.push_uci("a1a2")
    tb = FakeTablebase(overrides={after.epd(): -1})
    result = run_async(runs.goal_move(slow, chess.Move.from_uci("a1a2"), tb, fake_engines()))
    assert result["reason"] == "too_slow" and slow["status"] == "failed"


def test_goal_run_promote_names_the_piece_and_counts_only_on_an_exact_verdict():
    fen = "8/4P3/8/8/8/2k5/8/K7 w - - 0 1"
    rook = goal_run(fen, "promote", maxMoves=1)
    assert rook["verifiedBy"] is None, "nothing has been judged before the first move"
    result = run_async(runs.goal_move(rook, chess.Move.from_uci("e7e8r"), FakeTablebase(), fake_engines()))
    assert result["reason"] == "promoted" and result["promoted"] == "r" and rook["status"] == "won"
    assert runs.public(rook)["promoted"] == "r" and rook["verifiedBy"] == "tablebase"

    down = FakeTablebase()
    down.down = True
    guess = goal_run(fen, "promote", maxMoves=1)
    result = run_async(runs.goal_move(guess, chess.Move.from_uci("e7e8q"), down, fake_engines()))
    assert guess["status"] == "undecided" and result["reason"] == "unverified" and result["promoted"] == "q"
    assert guess["verifiedBy"] == "engine" and result["best"] is None


def test_goal_run_hold_fails_on_a_runaway_pawn_or_a_new_queen_without_any_verdict():
    assert runs.runaway_pawn(chess.Board("8/4P3/k2K4/8/8/8/8/8 b - - 0 7"), chess.WHITE)
    assert not runs.runaway_pawn(chess.Board("3k4/4P3/3K4/8/8/8/8/8 b - - 0 1"), chess.WHITE)
    assert not runs.runaway_pawn(chess.Board("4r3/4P3/k2K4/8/8/8/8/8 b - - 0 1"), chess.WHITE), "not a lone king"
    assert runs.heavy_piece_kept(chess.Board("4Q3/8/k2K4/8/8/8/8/8 b - - 0 1"), chess.WHITE)
    assert not runs.heavy_piece_kept(chess.Board("3kQ3/8/8/3K4/8/8/8/8 b - - 0 1"), chess.WHITE), "Kxe8 draws"

    down = FakeTablebase()
    down.down = True
    run = goal_run("8/1k6/3KP3/8/8/8/8/8 b - - 0 1", "hold", holdMoves=6)
    result = run_async(runs.goal_move(run, chess.Move.from_uci("b7a6"), down, fake_engines()))
    assert run["status"] == "failed" and result["reason"] == "unstoppable" and result["reply"] is None
    assert result["best"] is None, "a Stockfish guess is not shown as the move that held"


def test_goal_run_hold_counts_as_held_only_when_the_attacker_cannot_win():
    gone = goal_run("8/8/8/8/8/2K5/3p4/6k1 w - - 0 1", "hold", holdMoves=6)
    assert chess.Move.from_uci("c3d2") in chess.Board(gone["fen"]).legal_moves
    result = run_async(runs.goal_move(gone, chess.Move.from_uci("c3d2"), FakeTablebase(), fake_engines()))
    assert gone["status"] == "won" and result["reason"] == "held", "the last pawn is gone: a fact, not a guess"


# ----------------------------------------------------------------- API


def test_lessons_need_login(harness):
    assert harness.client.get("/api/lessons").status_code == 401
    assert harness.post("/api/lessons/back-rank/steps/deliver/move", {"uci": "d1d8"}).status_code in (401, 403)


def test_overview_and_detail_hide_explanations_until_done(player):
    overview = player.client.get("/api/lessons").json()
    assert [c["id"] for c in overview["courses"]] == ["openings", "mates", "endgames", "decisions"]
    rep = next(ls for ls in overview["courses"][0]["lessons"] if ls["id"] == "rep-white-e4")
    assert rep == {**rep, "kind": "repertoire", "side": "white", "total": 8, "done": 0, "complete": False}
    detail = player.client.get("/api/lessons/back-rank").json()
    assert [s["explain"] for s in detail["steps"] if s["type"] == "find"] == [None, None]
    assert player.client.get("/api/lessons/nope").status_code == 404


def test_find_step_with_mate_task_counts_only_checkmate_and_awards_once(player):
    miss = player.post("/api/lessons/back-rank/steps/deliver/move", {"uci": "g2g3"}).json()
    assert not miss["accepted"] and miss["notMate"] and not miss["step"]["done"] and miss["xp"] is None
    hit = player.post("/api/lessons/back-rank/steps/deliver/move", {"uci": "d1d8"}).json()
    assert hit["accepted"] and not hit["notMate"] and hit["step"]["done"] and hit["step"]["explain"]
    assert hit["xp"]["amount"] == 5 and hit["xp"]["reason"] == "lesson_step"
    again = player.post("/api/lessons/back-rank/steps/deliver/move", {"uci": "d1d8"}).json()
    assert again["accepted"] and again["xp"] is None
    assert player.post("/api/lessons/back-rank/steps/deliver/move", {"uci": "d1e2"}).status_code == 422
    assert player.post("/api/lessons/back-rank/steps/puzzles/move", {"uci": "d1d8"}).status_code == 404


def test_goal_run_over_the_api_is_idempotent_and_records_the_step(player):
    run = player.post("/api/lessons/rook-mate/steps/finish/run").json()
    assert run["status"] == "running" and run["movesLeft"] == 2 and run["side"] == "white"
    body = {"uci": "h1h8", "ply": 0}
    first = player.post(f"/api/lesson-runs/{run['id']}/move", body).json()
    assert first["ok"] and first["reason"] == "mate" and first["run"]["status"] == "won"
    assert first["step"]["done"] and first["xp"]["amount"] == 5
    repeat = player.post(f"/api/lesson-runs/{run['id']}/move", body).json()
    assert repeat == first
    late = player.post(f"/api/lesson-runs/{run['id']}/move", {"uci": "h1h7", "ply": 0})
    assert late.status_code == 409 and late.json()["error"] == "run_finished"
    other = player.post("/api/lessons/rook-mate/steps/finish/run").json()
    stale = player.post(f"/api/lesson-runs/{other['id']}/move", {"uci": "h1h8", "ply": 3})
    assert stale.status_code == 409 and stale.json()["error"] == "stale_run"
    hint = player.post(f"/api/lesson-runs/{other['id']}/hint").json()
    assert hint["uci"] == "h1h8"
    assert player.client.get(f"/api/lesson-runs/{other['id']}").json()["hints"] == 1
    again = player.post(f"/api/lesson-runs/{other['id']}/move", {"uci": "h1h8", "ply": 0}).json()
    assert again["reason"] == "mate" and again["xp"] is None



def test_goal_run_credits_once_after_a_crash_and_never_overwrites_a_newer_write(player):
    h, repo = player, player.repo
    real_create, real_replace = repo.create, repo.replace
    fault = {"progress_down": True, "other_tab_hint": False}

    async def create(doc):
        if doc.get("type") == "progress" and fault["progress_down"]:
            raise RuntimeError("progress write failed")
        return await real_create(doc)

    async def replace(doc, etag):
        if doc.get("type") == "progress" and fault["progress_down"]:
            raise RuntimeError("progress write failed")
        new_etag = await real_replace(doc, etag)
        if doc.get("type") == "lessonrun" and fault["other_tab_hint"] and not doc["last"].get("complete"):
            fault["other_tab_hint"] = False  # another tab writes right after this move was saved
            other, other_etag = await repo.get(doc["userId"], doc["id"])
            other["hints"] += 1
            await real_replace(other, other_etag)
        return new_etag

    repo.create, repo.replace = create, replace
    xp_before = h.client.get("/api/progress").json()["xp"]
    run = h.post("/api/lessons/rook-mate/steps/finish/run").json()
    body = {"uci": "h1h8", "ply": 0}
    with pytest.raises(RuntimeError):
        h.post(f"/api/lesson-runs/{run['id']}/move", body)
    assert h.client.get(f"/api/lesson-runs/{run['id']}").json()["status"] == "won"

    fault["progress_down"] = False
    retried = h.post(f"/api/lesson-runs/{run['id']}/move", body).json()
    assert retried["run"]["status"] == "won" and retried["step"]["done"] and retried["xp"]["amount"] == 5
    assert h.post(f"/api/lesson-runs/{run['id']}/move", body).json() == retried
    assert h.client.get("/api/progress").json()["xp"] == xp_before + 5

    fault["other_tab_hint"] = True
    other = h.post("/api/lessons/rook-mate/steps/finish/run").json()
    assert h.post(f"/api/lesson-runs/{other['id']}/move", body).json()["run"]["status"] == "won"
    assert h.client.get(f"/api/lesson-runs/{other['id']}").json()["hints"] == 1, "the other tab's write survives"
    assert h.client.get("/api/progress").json()["xp"] == xp_before + 5

def play_line(h, lesson: dict, run: dict, wrong_first: bool = False) -> dict:
    nodes = {n["id"]: n for n in lesson["repertoire"]["nodes"]}
    line = next(ln for ln in lesson["repertoire"]["lines"] if ln["id"] == run["lineId"])
    result = None
    if wrong_first:
        expected = nodes[line["nodes"][len(run["moves"])]]
        board = chess.Board(run["fen"])
        wrong = next(m.uci() for m in board.legal_moves if m.uci() != expected["uci"])
        result = h.post(f"/api/lesson-runs/{run['id']}/move", {"uci": wrong, "ply": len(run["moves"])}).json()
        assert not result["ok"] and result["reason"] == "wrong_move"
        assert result["expected"]["uci"] == expected["uci"] and result["expected"]["purpose"]
        run = result["run"]
    while run["status"] == "running":
        node = nodes[line["nodes"][len(run["moves"])]]
        result = h.post(f"/api/lesson-runs/{run['id']}/move", {"uci": node["uci"], "ply": len(run["moves"])}).json()
        assert result["ok"] and result["purpose"] == node["purpose"], result
        run = result["run"]
    return result


def test_repertoire_practice_counts_only_clean_lines_and_masters_the_opening(player):
    lesson = player.client.get("/api/lessons/rep-black-d4").json()
    first = player.post("/api/lessons/rep-black-d4/practice").json()
    assert first["side"] == "black" and first["moves"][0]["by"] == "opponent" and first["moves"][0]["purpose"]
    sloppy = play_line(player, lesson, first, wrong_first=True)
    assert sloppy["reason"] == "line_done" and sloppy["run"]["mistakes"] == 1 and sloppy["lesson"]["done"] == 0
    gains = []
    for _ in range(len(lesson["repertoire"]["lines"])):
        run = player.post("/api/lessons/rep-black-d4/practice").json()
        done = play_line(player, lesson, run)
        gains.append(done["xp"])
    assert done["lesson"]["complete"] and done["lesson"]["done"] == len(lesson["repertoire"]["lines"])
    assert gains[:-1] == [None] * (len(gains) - 1)
    assert gains[-1]["amount"] == 30 and set(gains[-1]["badges"]) == {"first_lesson", "opening_mastered"}
    clean = {ln["id"]: ln["clean"] for ln in player.client.get("/api/lessons/rep-black-d4").json()["repertoire"]["lines"]}
    assert set(clean.values()) == {1}
    # Upgrade: old clean lines survive, without pretending their new plans have already been studied.
    detail = player.client.get("/api/lessons/rep-black-d4").json()
    assert detail["complete"] and detail["mastered"] < detail["decisions"]
    xp = player.client.get("/api/progress").json()["xp"]
    for line in catalog().get("rep-black-d4").lines:
        result = player.post("/api/lessons/rep-black-d4/chapter", {
            "line": line.id, "index": len(line.decisions) - 1, "action": "move", "mode": "practice",
            "uci": line.plans[0]["target"][0]["uci"]}).json()
        assert result["xp"] is None and result["lesson"]["complete"]
    assert result["lesson"]["mastered"] == result["lesson"]["decisions"]
    assert player.client.get("/api/progress").json()["xp"] == xp


def test_chapter_resume_hint_repair_and_unaided_credit(player):
    path = "/api/lessons/rep-white-e4"
    lesson = catalog().get("rep-white-e4")
    line = lesson.line("italian")

    def play(i, uci=None, mode="practice", action="move"):
        return player.post(path + "/chapter", {"action": action, "index": i, "line": line.id,
                                               "mode": mode, "uci": uci}).json()

    learn = play(0, "e2e4", mode="learn")
    assert learn["lesson"]["studied"] == 1 and not learn["lesson"]["mastered"] and not learn["xp"]
    assert play(0, "e2e4")["lesson"]["mastered"] == 1
    wrong = play(1, "d2d4")
    assert not wrong["accepted"] and wrong["lesson"]["mastered"] == 1
    player.clock.advance(4 * 86400_000)
    rep = player.client.get(path).json()["repertoire"]
    assert rep["resume"] == {"line": "italian", "mode": "practice", "index": 1, "answered": False}
    assert rep["aided"] == [line.decisions[1]]
    for _ in range(2):
        fixed = play(1, "g1f3")
        assert fixed["lesson"]["studied"] == 2 and fixed["lesson"]["mastered"] == 1
    play(2, action="hint")
    assert play(2, "f1c4")["lesson"]["mastered"] == 1
    assert play(1, "g1f3")["lesson"]["mastered"] == 2
    assert play(2, "f1c4")["lesson"]["mastered"] == 3
    for i in range(3, 6):
        assert play(i, lesson.nodes[line.decisions[i]].uci)["lesson"]["done"] == 0
    assert play(6, line.plans[0]["target"][0]["uci"])["lesson"]["done"] == 1
    assert player.client.get(path).json()["repertoire"]["resume"]["answered"]


def test_import_running_old_practice_and_preserve_hint(player):
    path = "/api/lessons/rep-black-e4"
    run = player.post(path + "/practice").json()
    item = catalog().get("rep-black-e4")
    line = item.line(run["lineId"])
    player.post(f"/api/lesson-runs/{run['id']}/move", {"ply": 1, "uci": item.nodes[line.decisions[0]].uci})
    player.post(f"/api/lesson-runs/{run['id']}/hint")
    body = {"legacy": run["id"], "action": "open", "mode": "practice", "line": line.id, "index": 1}
    result = player.post(path + "/chapter", body).json()
    assert result["progress"]["seen"] == line.decisions[:1] and not result["progress"]["known"]
    assert result["progress"]["aided"] == line.decisions[1:2]
    assert player.post(path + "/chapter", {**body, "index": 0}).status_code == 409


def test_comparison_records_only_the_requested_goal_and_shows_material(player):
    for step, expected, accepted in [("pawn", [1, -2, -1], False), ("knight", [1, -2, 1], True)]:
        path = f"/api/lessons/count/steps/{step}/choose"
        result = player.post(path, {"uci": "f3e5"}).json()
        assert result["accepted"] is accepted and result["step"]["done"] is accepted
        assert [m["balance"] for m in result["target" if accepted else "alternative"]] == expected
        assert result["explain"] and result["contrast"]
        assert player.post(path, {"uci": "f3e5"}).json()["xp"] is None
    series = catalog().get("xray").steps[0]["target"]
    assert [m["balance"] for m in series] == [1, 0, 1, -2, 1, -8, 1]
    assert [m["balance"] for m in result["alternative"]] == [0, 0, 1, -2, 1, -2, 3]


def test_outpost_trades_keep_different_pieces_and_only_one_knight_can_be_chased():
    lesson = catalog().get("outpost")
    for step_id, kept in [("keep-knight", chess.KNIGHT), ("keep-bishop", chess.BISHOP)]:
        step = lesson.step(step_id)
        for path in ("target", "alternative"):
            board = chess.Board(step["fen"])
            for m in step[path][:3]:
                board.push_uci(m["uci"])
            if path == "target":
                assert board.pieces(kept, chess.WHITE) and step[path][-1]["balance"] == 0
            if board.piece_at(chess.F5) == chess.Piece(chess.KNIGHT, chess.WHITE):
                assert (chess.Move.from_uci("g7g6") in board.legal_moves) == (step_id == "keep-bishop")


def test_mate_in_three_proves_all_defences_and_teaches_longest_reply():
    lesson = catalog().get("mate-in-3")
    defence = lesson.step("defence")
    board = chess.Board(defence["fen"])
    assert {m.uci() for m in board.legal_moves} == {defence[k][0]["uci"] for k in ("target", "alternative")}
    for branch, length in [("target", 2), ("alternative", 1)]:
        after = board.copy()
        after.push_uci(defence[branch][0]["uci"])
        assert len(mates.mate_in(after, 2)) == length * 2 - 1
    for pid in {p for s in lesson.steps for p in s.get("examples", [])}:
        p = BANK.get(pid)
        assert "mateIn3" in p.themes and p.plies == 3
        b = chess.Board(p.fen)
        b.push_uci(p.moves[0])
        for i in (1, 3, 5):
            b.push_uci(p.moves[i])
            assert mates.mated_within(b, (5 - i) // 2, list(p.moves[i + 1:])), pid
            if i < 5:
                b.push_uci(p.moves[i + 1])
        assert b.is_checkmate()


@pytest.mark.parametrize("helped", [False, True])
def test_mate_in_three_follows_performance(player, helped):
    path = "/api/lessons/mate-in-3/steps/"
    assert player.client.get(path + "full/puzzle").json()["puzzle"]["id"] == "H3fx4"
    p = BANK.get(player.client.get(path + "practice/puzzle").json()["puzzle"]["id"])
    if helped:
        assert player.post(f"/api/puzzles/{p.id}/hint", {"mode": "lesson", "level": 1, "moves": []}).status_code == 200
    for i in (1, 3, 5):
        result = player.post(path + f"practice/puzzles/{p.id}/move", {"moves": list(p.moves[1:i]), "uci": p.moves[i]}).json()
    assert result["outcome"]["lesson"]["stepDone"]
    next_puzzle = BANK.get(player.client.get(path + "challenge/puzzle").json()["puzzle"]["id"])
    assert next_puzzle.rating < p.rating if helped else next_puzzle.rating > p.rating


def test_lesson_puzzles_count_solved_puzzles_and_finish_the_lesson(player):
    hit = player.post("/api/lessons/mate-in-1/steps/queen-and-king/move", {"uci": "h1h8"}).json()
    assert hit["accepted"] and not hit["lesson"]["complete"]
    outcome = None
    for i in range(5):
        got = player.client.get("/api/lessons/mate-in-1/steps/puzzles/puzzle").json()
        assert got["solved"] == i and got["count"] == 5 and got["puzzle"]["mode"] == "lesson"
        puzzle = BANK.get(got["puzzle"]["id"])
        assert "mateIn1" in puzzle.themes
        result = player.post(f"/api/lessons/mate-in-1/steps/puzzles/puzzles/{puzzle.id}/move",
                             {"moves": [], "uci": puzzle.moves[1]}).json()
        assert result["done"] and result["correct"]
        outcome = result["outcome"]
        assert outcome["firstAttempt"] and outcome["lesson"]["solved"] == i + 1
    assert outcome["lesson"]["stepDone"] and outcome["lesson"]["lesson"]["complete"]
    assert outcome["xp"]["amount"] == 8 + 5 + 20 and "first_lesson" in outcome["xp"]["badges"]
    off_topic = next(p for p in BANK.all if not p.themes.intersection({"mateIn1"}))
    assert player.post(f"/api/lessons/mate-in-1/steps/puzzles/puzzles/{off_topic.id}/move",
                       {"moves": [], "uci": off_topic.moves[1]}).status_code == 404


def test_human_moves_mark_repertoire_coverage(player):
    lesson = player.client.get("/api/lessons/rep-white-e4").json()
    nodes = {n["id"]: n for n in lesson["repertoire"]["nodes"]}
    after_e4 = lesson["repertoire"]["roots"][0]
    got = player.client.get("/api/lessons/rep-white-e4/human", params={"node": after_e4}).json()
    assert got["elo"] == 800 and 1 <= len(got["moves"]) <= 4
    children = {nodes[c]["uci"]: c for c in nodes[after_e4]["children"]}
    for move in got["moves"]:
        assert move["node"] == children.get(move["uci"]) and 0 < move["p"] <= 1
    assert player.client.get("/api/lessons/rep-white-e4/human", params={"node": "n999"}).status_code == 404
    assert player.client.get("/api/lessons/back-rank/human").status_code == 404


def test_endgame_goal_without_tables_never_claims_the_hold_or_awards_xp(player):
    player.tablebase.down = True
    run = player.post("/api/lessons/opposition/steps/defend/run").json()
    assert run["verifiedBy"] is None
    hint = player.post(f"/api/lesson-runs/{run['id']}/hint").json()
    assert hint["source"] == "engine" and hint["verifiedBy"] == "engine"
    result = None
    for ply, target in zip(range(0, 12, 2), ["d8", "c8", "b8", "a8", "a7", "a6"]):
        board = chess.Board(player.client.get(f"/api/lesson-runs/{run['id']}").json()["fen"])
        move = chess.Move(board.king(chess.BLACK), chess.parse_square(target))
        result = player.post(f"/api/lesson-runs/{run['id']}/move", {"uci": move.uci(), "ply": ply}).json()
    assert result["run"]["status"] == "undecided" and result["reason"] == "unverified"
    assert result["xp"] is None and result["step"]["done"] is False


def test_endgame_goal_through_the_api_reports_the_tablebase_verdict(player):
    run = player.post("/api/lessons/opposition/steps/defend/run").json()
    assert run["side"] == "black" and run["goal"] == "hold" and run["movesLeft"] == 6
    after = chess.Board(run["fen"])
    after.push_uci("e7d7")
    player.tablebase.overrides[after.epd()] = 1
    result = player.post(f"/api/lesson-runs/{run['id']}/move", {"uci": "e7d7", "ply": 0}).json()
    assert result["reason"] == "lost_draw" and result["run"]["status"] == "failed"
    assert result["run"]["verifiedBy"] == "tablebase" and result["step"]["done"] is False

