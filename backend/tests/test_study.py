"""Review teaching uses legal boards and a separate cache, never the three practice slots as a budget."""

import asyncio
import json
import re

import chess
import pytest

from tomchess.analysis.classify import refresh_review_grades, summarise
from tomchess.analysis.grade import grade_move
from tomchess.analysis.motifs import forks
from tomchess.coach import story as story_module
from tomchess.coach import teaching
from tomchess.coach.service import Coach
from tomchess.coach.story import BETTER, WORSE, Moment, _intro, _link, _moment_texts, _scores, _states, band, state
from tomchess.coach.story import story as story_paragraphs
from tomchess.coach.study import _BETTER, MAX_FORMULATED, story_groups, summary_text
from tomchess.storage import MemoryRepository

from .conftest import make_settings
from .test_coach_claims import DeepEngines
from .test_review import DRAW, FakeLLM, chain, pos

LONG_GAME = " ".join(f"Nf3 Nf6 Ng1 Ng8 Nf3 Nf6 Ng1 Ng8 {p} {p.replace('3', '6')}" for p in "a3 b3 c3 d3 e3 h3".split())


def study_data(line, *, color="white", fen=chess.STARTING_FEN, reason="timeout", winner="black"):
    b = chess.Board(fen)
    entries = []
    for san in line.split():
        move = b.parse_san(san)
        mine = b.turn == (color == "white")
        entries.append(pos(b.fen(), DRAW, [([move.uci()], DRAW)], move.uci(), "human" if mine else "bot"))
        b.push(move)
    positions = chain(*entries, pos(b.fen(), DRAW))
    return ({"gameId": "test", "userId": "user", "humanColor": color, "revision": 1,
             "result": {"winner": winner, "reason": reason}},
            {"version": 5, "positions": positions, **summarise(positions, color)})


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_lesson_is_local_to_the_opening_ply_and_summary_uses_the_real_ending(lang):
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4")
    first, bishop = (teaching.lesson(a, i, lang) for i in (0, 4))
    name = "Italská hra" if lang == "cs" else "Italian Game"
    assert name not in first.point and name in bishop.point and "f7" in bishop.point
    assert ("jen král" if lang == "cs" else "only the king") in bishop.point
    assert not bishop.habit, "a book move is not a lesson"
    assert teaching.important(a) == list(range(5)) and not a["keyMoments"]
    story = teaching.overview(g, a, lang)
    assert bishop.point not in story["start"][0]
    assert story["end"] == ["Prohrál jsi na čas." if lang == "cs" else "You lost on time."]
    assert ("hodinách" if lang == "cs" else "clock") in story["lesson0"][0]
    g, a = study_data("Ra5 Rxa5 Kd2", fen="4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1", winner=None, reason="draw_agreed")
    a["positions"][1]["eval"]["cp"] = -600
    story = teaching.overview(g, a, lang)
    assert name not in story["start"][0]
    assert story["end"] == ["Na remíze jste se dohodli." if lang == "cs" else "You agreed a draw."]
    a["positions"][0]["lines"] = pos(a["positions"][0]["fen"], DRAW, [(["a1b1"], DRAW)])["lines"]
    for p in a["positions"][1:]:
        p["eval"]["cp"] = -600
    a.update(summarise(a["positions"], "white"))
    paragraphs = story_paragraphs(g, a, lang)
    assert [p.ply for p in paragraphs if p.key.startswith("moment")] == [0]
    assert ("hůř" if lang == "cs" else "worse") in paragraphs[0].text


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_counterattack_and_habit_depend_on_the_reply_and_whether_it_was_played(lang):
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Nxf7 Qxg2")
    before, after = a["positions"][8:10]
    before["lines"] = pos(before["fen"], DRAW, [(["e1g1"], DRAW)])["lines"]
    after["eval"]["cp"] = -700
    a.update(summarise(a["positions"], g["humanColor"]))
    card = teaching.lesson(a, 8, lang)
    assert set(forks(chess.Board(before["fen"]), chess.Move.from_uci("e5f7"))) == {chess.G5, chess.H8}
    actual = "V partii" if lang == "cs" else "In the game"
    assert actual in card.point and all(square in card.point for square in ("g5", "h8", "g2", "h1"))
    assert ("rošáda" if lang == "cs" else "Castling") in card.point
    assert ("vidličky" if lang == "cs" else "fork") in card.habit
    del after["played"]
    hypothetical = teaching.lesson(a, 8, lang)
    assert actual not in hypothetical.point and ("možná odpověď" if lang == "cs" else "possible reply") in hypothetical.point


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_routine_pawn_trade_is_not_a_fork_and_colle_is_whites_plan(lang):
    g, a = study_data("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4", color="black")
    before, after = a["positions"][11:13]
    before["lines"] = pos(before["fen"], DRAW, [(["c5c4", "d3e2"], DRAW)])["lines"]
    after["eval"]["cp"] = 140
    a.update(summarise(a["positions"], g["humanColor"]))
    card = teaching.lesson(a, 11, lang)
    assert not forks(chess.Board(before["fen"]), chess.Move.from_uci("d5e4"))
    assert all(square in card.point for square in ("d3", "d5", "e4", "c3", "c4"))
    assert ("Materiál zůstal vyrovnaný" if lang == "cs" else "Material stays level") in card.point
    assert ("obránce" if lang == "cs" else "defender") in card.habit
    assert not teaching.lesson(a, 0, lang).habit and not teaching.lesson(a, 1, lang).habit
    assert "e4" in teaching.lesson(a, 4, lang).point
    assert ("Proti bílému" if lang == "cs" else "Against White") in teaching.lesson(a, 5, lang).point
    story = teaching.overview(g, a, lang)
    assert "Colle" in story["start"][0] and card.point not in story["moment0"][0] and "d3" in story["moment0"][0]
    assert ("mírnou převahu" if lang == "cs" else "slight edge") not in story["end"][0]
    a["positions"][-1]["eval"]["cp"] = 380
    story = teaching.overview(g, a, lang)
    assert ("rezervu na hodinách" if lang == "cs" else "reserve on the clock") not in str(story)
    assert ("hodiny" if lang == "cs" else "clock") in story["end"][0]
    del after["played"]
    hypothetical = teaching.lesson(a, 11, lang).point
    assert ("Kdyby" if lang == "cs" else "If your opponent") in hypothetical
    assert "c3" in hypothetical and "f6" in hypothetical


def test_formulation_falls_back_per_group_after_one_repair_and_long_games_are_capped():
    g, a = study_data(LONG_GAME)
    for i, m in enumerate(a["moves"]):
        m["cls"] = ("brilliant", "great", "miss", "mistake", "blunder")[i] if i < 5 else "book"
    a["moves"][-1]["forced"] = True
    a["moves"][-2]["cls"] = "good"

    class Ungrounded(FakeLLM):
        async def complete(self, instructions, prompt, **kwargs):
            picks = json.loads(await super().complete(instructions, prompt, **kwargs))
            if "0" in picks:
                picks["0"] = [{"t": "The king wins on h8.", "f": ["F1"]}]
            return json.dumps(picks)

    llm = Ungrounded()
    coach = Coach(MemoryRepository(), llm, None, make_settings())
    result = asyncio.run(coach.review(g, a, "en"))
    assert result["status"] == "done" and len(result["moments"]) == len(a["moves"])
    assert len(llm.calls) == 2 and llm.calls[0]["tier"] == "review"
    retry = llm.calls[1]["prompt"]
    assert '"0"' in retry and "h8" in retry and '"intro"' not in retry, "only the failed group is sent back"
    assert result["moments"]["0"]["text"] == teaching.lesson(a, 0, "en").readings()[0]
    for key in ("2", "4"):
        lesson = teaching.lesson(a, int(key), "en")
        assert result["moments"][key]["text"].startswith(" ".join(lesson.point.split()))
    assert asyncio.run(coach.review(g, a, "en")) == result and len(llm.calls) == 2

    g, a = study_data(LONG_GAME)
    for m in a["moves"]:
        m["cls"] = "great" if m["color"] == "white" else "book"
    llm = FakeLLM()
    coach = Coach(MemoryRepository(), llm, None, make_settings())
    result = asyncio.run(coach.review(g, a, "en"))
    prompts = [json.loads(call["prompt"]) for call in llm.calls]
    moves = [key for prompt in prompts for key in prompt if key.isdigit()]
    assert result["status"] == "done" and len(moves) == MAX_FORMULATED and len(llm.calls) == 2
    assert all(card["text"] for card in result["moments"].values())


def test_worker_and_api_share_the_claim_and_ordinary_explanations_are_immediate():
    class Pause(FakeLLM):
        async def complete(self, instructions, prompt, **kwargs):
            if kwargs["purpose"] == "review":
                started.set()
                await resume.wait()
            return await super().complete(instructions, prompt, **kwargs)

    started, resume = asyncio.Event(), asyncio.Event()
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 Bc5 d3")
    a["moves"][6]["cls"] = "good"
    llm = Pause()
    coach = Coach(MemoryRepository(), llm, None, make_settings())

    async def scenario():
        worker = asyncio.create_task(coach.review(g, a))
        await asyncio.wait_for(started.wait(), 3)
        active = await coach.review(g, a)
        assert active["status"] == "pending" and 0 in active["preparing"] and 6 not in active["preparing"]
        assert (await coach.explain("user", g, a, 0))["text"]
        ordinary = await coach.explain("user", g, a, 6)
        assert await coach.explain("user", g, a, 6) == ordinary
        assert active["moments"]["6"] == ordinary and not llm.calls
        resume.set()
        done = await worker
        assert done["moments"]["6"] == ordinary and done["status"] == "done"
        assert await coach.review(g, a) == done
        for i in range(7):
            assert await coach.explain("user", g, a, i) == done["moments"][str(i)]
        assert len(llm.calls) == 1
        for game, analysis, lang in [({**g, "revision": 2}, a, "cs"), (g, {**a, "version": 6}, "cs"), (g, a, "en")]:
            assert (await coach.study("user", game, analysis, lang).state())["status"] == "missing"

    asyncio.run(scenario())


def test_provider_outage_finishes_with_complete_verified_lessons_without_paid_retries():
    llm = FakeLLM()
    llm.down = True
    g, a = study_data(LONG_GAME)
    for m in a["moves"]:
        m["cls"] = "book"
    coach = Coach(MemoryRepository(), llm, None, make_settings())
    study = asyncio.run(coach.review(g, a))
    assert study["status"] == "done" and len(study["moments"]) == len(a["moves"])
    assert all(card["text"] for card in study["moments"].values()) and study["summary"]["text"]
    assert len(llm.calls) == 1


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_trap_bait_first_swing_and_avoidable_mate_are_distinct(lang):
    game, a = study_data("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Nxf7 Qxg2 Rf1 Qxe4+ Be2 Nf3#", reason="checkmate")
    positions = a["positions"]
    for i, cp in enumerate([140, -42, -64, -707, -740, -760, -870], 6):
        positions[i]["eval"]["cp"] = cp
    positions[13]["eval"].update(cp=None, mate=-1)
    positions[14]["eval"].update(cp=None, mate=0, wdl=[0, 0, 1000])
    pos7 = positions[12]
    lines = pos(pos7["fen"], DRAW, [(["d1e2"], DRAW), (["c4e2", "d4f3"], DRAW)])["lines"]
    lines[0]["cp"] = -870
    lines[1].update(cp=None, mate=-1)
    pos7["lines"] = lines
    refresh_review_grades(a, "white")
    assert a["moves"][12]["cls"] == "mistake" and a["moves"][12]["loss"] < .05
    assert 12 in teaching.important(a)
    for line, accepted in zip(lines, [True, False]):
        result = asyncio.run(grade_move(None, pos7["fen"], pos7["eval"], lines, line["uci"], "try"))
        assert result["accepted"] is accepted
    for i in (5, 6, 7):
        assert "Blackburne-Kostić" in teaching.lesson(a, i, lang).point
    assert all(s in teaching.lesson(a, 7, lang).point for s in ("g2", "e5"))
    assert all(s in teaching.lesson(a, 10, lang).point for s in ("h1", "f1", "g2"))
    assert ("De2" if lang == "cs" else "Qe2") in teaching.lesson(a, 12, lang).point
    assert all(s in teaching.lesson(a, 13, lang).point for s in ("e2", "e4", "e1", "f3", "vazba" if lang == "cs" else "pin"))
    story = teaching.overview(game, a, lang)
    assert "Blackburne-Kostić" in story["start"][0] and "e5" in story["start"][0]
    assert "5." in story["moment0"][0] and "f7" in story["moment0"][0] and "plans" not in story
    paragraphs = story_paragraphs(game, a, lang)
    assert [(p.key, p.ply) for p in paragraphs if p.ply is not None] == [("moment0", 8)]
    assert [p.attach for p in paragraphs if p.key == "lesson0"] == ["moment0"], "the bait lesson belongs to its moment"
    assert ("vazb" if lang == "cs" else "pin") in story["end"][0]


def test_short_mate_rule_only_overrides_a_real_choice_including_for_black():
    game, a = study_data("e4 e5", color="black")
    before, after = a["positions"][1:]
    before["eval"]["cp"] = 950
    before["lines"] = pos(before["fen"], DRAW, [(["c7c5"], DRAW)])["lines"]
    before["lines"][0]["cp"] = 950
    after["eval"].update(cp=None, mate=2)
    m = summarise(a["positions"], "black")["moves"][1]
    assert m["cls"] == "mistake" and m["better"]["moves"] == ["c7c5"]
    before["lines"][0].update(cp=None, mate=4)
    assert "allowed_mate" not in summarise(a["positions"], "black")["moves"][1]["reasons"]


def test_practical_checks_are_based_on_the_previous_attack_and_actual_trade():
    g, a = study_data("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3 h6 axb4", color="black")
    before, after = a["positions"][9:11]
    before["lines"] = pos(before["fen"], DRAW, [(["b4c3"], DRAW)])["lines"]
    after["eval"]["cp"] = 710
    a.update(summarise(a["positions"], "black"))
    h6 = teaching.lesson(a, 9, "en")
    assert "pawn on a3" in h6.point and "bishop on b4" in h6.point and "last move" in h6.habit
    g, a = study_data("e4 e5 Bc4 Bc5 Qh5 g6 Qxe5+ Kf8 Ba6 bxa6 Qxc5+ d6 Qc3 Qf6 Qxc7 Ne7 Qc3 Bg4 Qh3 Bxh3 Nxh3")
    king = teaching.lesson(a, 7, "en")
    assert "escapes check" in king.point and "castling" in king.point and "development" not in king.habit
    defence = a["positions"][5]
    defence["lines"] = pos(defence["fen"], DRAW, [(["d8e7"], DRAW)])["lines"]
    a["positions"][6]["eval"]["cp"] = 450
    before, after = a["positions"][18:20]
    before["lines"] = pos(before["fen"], DRAW, [(["c3f6"], DRAW)])["lines"]
    after["eval"]["cp"] = -672
    a.update(summarise(a["positions"], "white"))
    for lang in ("cs", "en"):
        point = teaching.lesson(a, 5, lang).point
        assert all(word in point for word in ("g6", "f7#", "e7", "e5"))
    coach = Coach(MemoryRepository(), FakeLLM(), None, make_settings())
    for i in (18, 19):
        result = asyncio.run(coach.ask("user", g, a, i, [], "Co jsem měl před tahem zkontrolovat a proč?"))
        assert all(s in result["answer"]["text"] for s in ("dámu na h3", "jezdec z g1", "6 bodů", "nekrytou dámu na f6"))


def test_missed_fork_and_equal_resignation_explain_different_moments():
    game, a = study_data("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3 h6 axb4 d5 d3 dxe4 dxe4 Nxb4 Qxd8+ Kxd8 Bd2 Na6 "
                         "Nd5 Nxe4 Bxa6 bxa6 Bc3 Bb7 O-O-O Nxf2 Rd2", color="black", winner="white", reason="resign")
    positions = a["positions"]
    positions[18]["lines"] = pos(positions[18]["fen"], DRAW, [(["e1d1"], DRAW)])["lines"]
    positions[18]["eval"]["cp"] = 701
    before, after = positions[19:21]
    positions[9]["lines"] = pos(positions[9]["fen"], DRAW, [(["b4c3"], DRAW)])["lines"]
    positions[10]["lines"] = pos(positions[10]["fen"], DRAW, [(["a3b4"], DRAW)])["lines"]
    positions[10]["eval"]["cp"] = 710
    before["lines"] = pos(before["fen"], DRAW, [(["b4c2", "e1e2", "c2a1"], DRAW)])["lines"]
    before["eval"]["cp"] = -261
    after["eval"]["cp"] = 750
    positions[-1]["eval"].update(cp=4, wdl=[6, 990, 4])
    positions[-1]["lines"] = pos(positions[-1]["fen"], DRAW, [(["f2h1"], DRAW)])["lines"]
    a.update(summarise(positions, "black"))
    coach = Coach(MemoryRepository(), FakeLLM(), None, make_settings())
    for i in (19, 20):
        result = asyncio.run(coach.ask("user", game, a, i, [], "What should I have checked before moving, and why?", "en"))
        assert all(s in result["answer"]["text"] for s in ("knight", "c2", "rook on a1", "king on e1"))
    story = teaching.overview(game, a, "en")
    assert all(s in story["end"][0] for s in ("resigned", "equal", "rook on h1"))
    assert "ještě mohl vzít věž na h1" in teaching.overview(game, a, "cs")["end"][0]
    assert "bishop on b4" in story["moment0"][0] and "h6" in story["moment0"][0]
    assert "fork on c2" in story["moment1"][0] and "let the advantage slip" in story["moment1"][0]
    assert "biggest chance" not in str(story), "an own blunder from a better position is no missed chance"
    assert [p.ply for p in story_paragraphs(game, a, "en") if p.key.startswith("moment")] == [9, 19]
    assert "decisive" not in str(story)
    llm = FakeLLM()
    sf = DeepEngines({(before["fen"], None): [(["b4c2", "e1e2", "c2a1"], -261)]})
    coach = Coach(MemoryRepository(), llm, sf, make_settings())
    direct = asyncio.run(coach.ask("user", game, a, 20, [], "Does Nxc2+ attack the rook on a1?", "en"))
    text = direct["answer"]["text"]
    assert direct["ply"] == 19 and text.startswith("Yes, ") and text.count("a1") == 1
    assert "knight on c2" in text and direct["answer"]["variants"] and not llm.calls


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("color, winner, sign", [("white", "black", 1), ("black", "white", -1)])
def test_resigning_while_ahead_names_the_player_and_respects_the_outlook_threshold(lang, color, winner, sign):
    g, a = study_data("e4 e5", color=color, winner=winner, reason="resign")
    score = a["positions"][-1]["eval"]
    ahead = ("Partii jsi vzdal, přestože jsi podle Stockfishe stál výrazně lépe." if lang == "cs" else
             "You resigned even though Stockfish gave you a clear advantage.")
    # 110 and 111 centipawns straddle the 60% expected-points threshold.
    score["cp"] = sign * 110
    assert ahead not in teaching.overview(g, a, lang)["end"]
    score["cp"] = sign * 111
    assert teaching.overview(g, a, lang)["end"] == [ahead]
    g["result"]["winner"] = color
    assert ahead not in teaching.overview(g, a, lang)["end"]


def test_a_defended_bishop_is_not_a_fork_target_for_a_queen():
    board = chess.Board("rnb2k1r/p1Q1np1p/p2p1rp1/8/4P3/8/PPPP1PPP/RNB1K1NR w KQ - 1 9")
    move = board.parse_san("Qc3")
    assert not forks(board, move)
    board.remove_piece_at(chess.E7)
    assert set(forks(board, move)) == {chess.C8, chess.F6}


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_moving_a_guarded_bishop_leaves_the_queen_attacked_not_saved_from_a_fork(lang):
    _, a = study_data("Qc3 Bg4 Qh3 Bxh3 Nxh3", fen="rnb2k1r/p1Q1np1p/p2p1qp1/8/4P3/8/PPPP1PPP/RNB1K1NR w KQ - 1 9")
    before, after = a["positions"][1:3]
    before["lines"] = pos(before["fen"], DRAW, [(["f6c3", "b1c3", "b8c6", "g1e2"], DRAW)])["lines"]
    after["lines"] = pos(after["fen"], DRAW, [(["c3f6", "h8g8", "f6g5"], DRAW)])["lines"]
    after["eval"]["cp"] = 70
    a.update(summarise(a["positions"], "white"))
    assert not forks(chess.Board(a["positions"][0]["fen"]), chess.Move.from_uci("c7c3"))
    card = teaching.lesson(a, 1, lang)
    assert all(s in card.point for s in ("e7", "c8", "g4", "c3", "f6"))
    assert ("dál napadá dámu na f6" if lang == "cs" else "still attacks the queen on f6") in card.point
    assert ("lépe než po Sg4 a Dxf6" if lang == "cs" else "better than after Bg4 and Qxf6") in card.point
    assert not any(s in text for text in card.readings() for s in ("vidlič", "fork", "zachránil", "saves one"))


def test_saving_one_of_two_forked_rooks_does_not_ignore_the_attack():
    _, a = study_data("O-O-O Nxf2 Rd2", color="black", fen="r2k3r/pbp2pp1/p6p/3Np3/4n3/2B2N1P/1PP2PP1/R3K2R w KQ - 2 14")
    positions = a["positions"]
    assert set(forks(chess.Board(positions[1]["fen"]), chess.Move.from_uci("e4f2"))) == {chess.D1, chess.H1}
    positions[1]["lines"] = pos(positions[1]["fen"], DRAW, [(["e4f2", "f3e5", "f2d1"], DRAW)])["lines"]
    positions[2]["eval"]["cp"] = 607
    positions[2]["lines"] = pos(positions[2]["fen"], DRAW, [(["f3e5", "f7f6"], DRAW)])["lines"]
    positions[3]["lines"] = pos(positions[3]["fen"], DRAW, [(["f2h1", "d5b6", "d8e7"], DRAW)])["lines"]
    a.update(summarise(positions, "black"))
    for lang in ("cs", "en"):
        castle = teaching.lesson(a, 0, lang)
        assert all(s in castle.point for s in ("d1", "d5", "d8", "odtažný" if lang == "cs" else "uncover"))
        point = teaching.lesson(a, 2, lang).point
        assert all(s in point for s in ("d1", "h1", "d2", "f2", "zachránil" if lang == "cs" else "saves", "e5"))
        assert ("neřeší" if lang == "cs" else "nothing to stop") not in point
        a["moves"][2]["materialChange"]["best"] = -10
        assert "e5" not in teaching.lesson(a, 2, lang).point
        a.update(summarise(positions, "black"))


def test_brilliance_requires_the_offered_piece_to_be_taken_not_an_unrelated_capture():
    _, a = study_data("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3", color="black")
    after = a["positions"][-1]
    after["lines"] = pos(after["fen"], DRAW, [(["b4c3", "d2c3", "f6e4", "f3e5", "c6e5", "c1f4"], DRAW)])["lines"]
    a["moves"][-1].update(cls="brilliant", reasons=["sacrifice"])
    refresh_review_grades(a, "black")
    assert a["moves"][-1]["cls"] == "best" and "sacrifice" not in a["moves"][-1]["reasons"]
    _, a = study_data("Rxa5 Rxa5 Kd2 Rxa6 Kc3", fen="4k3/8/N7/r2r4/8/8/8/R3K3 w - - 0 1")
    after = a["positions"][1]
    after["lines"] = pos(after["fen"], DRAW, [(["d5a5", "e1d2", "a5a6", "d2c3"], DRAW)])["lines"]
    a.update(summarise(a["positions"], "white"))
    assert a["moves"][0]["materialChange"]["played"] == -3
    assert a["moves"][0]["cls"] == "best"
    _, a = study_data("Ra5 Rxa5 Kd2", fen="4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1")
    taken = a["positions"][1]
    taken["lines"] = pos(taken["fen"], DRAW, [(["d5a5", "e1d2"], DRAW)])["lines"]
    a.update(summarise(a["positions"], "white"))
    assert a["moves"][0]["cls"] == "brilliant"
    assert "rook on a5" in teaching.lesson(a, 0, "en").point


def test_exchange_is_counted_through_the_last_recapture_not_a_temporary_queen_gain():
    _, a = study_data("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4 Nxe4 Bxe4 cxd4 Qxd4 Qxd4 Nxd4", color="black")
    for i, square in ((12, "e4"), (16, "d4")):
        point = teaching.lesson(a, i, "en").point
        assert square in point and "Material stays level" in point and "gain" not in point
        assert "Materiál zůstal vyrovnaný" in teaching.lesson(a, i, "cs").point
    for lang in ("cs", "en"):
        habits = [h for i in range(len(a["moves"])) if (h := teaching.lesson(a, i, lang).habit)]
        assert len(habits) == len(set(habits)) <= 3


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_pawns_already_traded_and_another_knight_capture_would_be_unsafe(lang):
    _, a = study_data("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3 h6 axb4 d5 d3 dxe4 dxe4 Nxb4", color="black")
    card = teaching.lesson(a, 14, lang)
    assert all(s in card.point for s in ("d3", "e4", "f6", "c3"))
    assert ("stálo materiál" if lang == "cs" else "lose material") in card.point
    assert ("může dobrat" if lang == "cs" else "could take the pawn back") not in card.point
    unchanged = "Výměna na celkovém poměru materiálu nic nezměnila" if lang == "cs" else "The exchange left the material balance unchanged"
    assert card.point.index(unchanged) < card.point.index("f6")
    assert ("o 3 body víc" if lang == "cs" else "3 points up") in card.point, "White is a bishop up after axb4"
    assert teaching._lesson(a, 14, lang).habit != teaching._lesson(a, 13, lang).habit


@pytest.mark.parametrize("line, target, support, defence", [
    ("e4 e5 Bc4 Bc5 Qh5", "f7", "c4", "d8e7"),
    ("e4 e5 Bc4 Bc5 Qf3", "f7", "c4", "d8e7"),
    ("e4 e5 Bc4 Bc5 a3 Qh4", "f2", "c5", "d1e2"),
    ("e4 e5 Bc4 Bc5 a3 Qf6", "f2", "c5", "d1e2"),
])
def test_new_mate_threat_precedes_other_targets_and_has_a_real_defence(line, target, support, defence):
    _, a = study_data(line)
    after = a["positions"][-1]
    after["lines"] = pos(after["fen"], DRAW, [([defence], DRAW)])["lines"]
    for lang, queen in [("cs", "D"), ("en", "Q")]:
        point = teaching.lesson(a, len(a["moves"]) - 1, lang).point
        assert f"{queen}x{target}#" in point.split(".")[0]
        assert support in point and defence[2:] in point
        if line.endswith("Qh5"):
            assert "e5" in point and point.index(target) < point.index("e5")


def test_mate_threat_is_not_inferred_from_a_queen_attack_alone_or_an_ineffective_reply():
    _, a = study_data("e4 e5 Qh5")
    assert "Qxf7#" not in teaching.lesson(a, 2, "en").point
    _, a = study_data("e4 e5 Bc4 Bc5 Qh5")
    after = a["positions"][-1]
    after["lines"] = pos(after["fen"], DRAW, [(["a7a6"], DRAW), (["d8e7"], DRAW)])["lines"]
    point = teaching.lesson(a, 4, "en").point
    assert "a6" not in point and "e7" in point


def test_retreat_from_a_pawn_attack_names_the_attacker_and_the_escape_square():
    _, a = study_data("d4 Nd7", fen="r4k1r/p3np1p/3p1qp1/p1n5/4P3/5P2/PPPP1NPP/RNB1K2R w KQ - 1 14")
    for lang in ("cs", "en"):
        card = teaching.lesson(a, 1, lang)
        assert all(s in card.point for s in ("d4", "c5", "d7"))
        assert ("ústupu" if lang == "cs" else "retreating") in teaching._lesson(a, 1, lang).habit
        assert not card.habit, "a well-found retreat is not the game's lesson"


@pytest.mark.parametrize("color", ["white", "black"])
def test_missed_queen_explains_whose_piece_escaped_in_the_game_and_why_it_turned(color):
    g, a = study_data("Qb6 c6 Qd4 c5", color=color, reason="resign",
                      fen="r1b1kb1r/ppppqp1p/8/6p1/2BQP1n1/2N5/PPP2PPP/R1B1K1NR w KQkq - 1 10")
    positions = a["positions"]
    for p, cp in zip(positions, [893, -684, 661, 650, 740]):
        p["eval"]["cp"] = cp
    positions[0]["lines"] = pos(positions[0]["fen"], DRAW, [(["d4h8"], DRAW)])["lines"]
    positions[1]["lines"] = pos(positions[1]["fen"], DRAW, [(["a7b6"], DRAW)])["lines"]
    a.update(summarise(positions, color))
    for lang in ("cs", "en"):
        cs = lang == "cs"
        first = teaching.lesson(a, 0, lang)
        assert ("dvou pěšců" if cs else "two pawns") in first.point
        assert ("kryje" if cs else "protects") in teaching._lesson(a, 0, lang).habit
        card = teaching.lesson(a, 1, lang)
        target = ("tvou nekrytou dámu" if cs else "your undefended queen") if color == "white" else (
            "soupeřovu nekrytou dámu" if cs else "your opponent’s undefended queen")
        assert all(word in card.point for word in (target, "c6", "b6", "d4"))
        story = teaching.overview(g, a, lang)
        anchored = [(p.key, p.ply) for p in story_paragraphs(g, a, lang)]
        if color == "white":
            assert ("moment0", 0) in anchored and "b6" in story["moment0"][0]
            assert first.habit and first.habit in story["lesson0"][0]
        else:
            assert ("moment0", 1) in anchored
            assert all(word in story["moment0"][0] for word in (target, "d4"))


def test_old_review_cannot_keep_a_fork_badge_for_a_pawn_that_can_be_taken():
    _, a = study_data("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4")
    a["moves"][10]["reasons"] = ["allowed_fork"]
    refresh_review_grades(a, "white")
    assert "allowed_fork" not in a["moves"][10]["reasons"]


def rescore(a, cps, color="white"):
    """Every position gets the given eval and a different best move, so each played move has a real loss."""
    for p, cp in zip(a["positions"], cps):
        p["eval"].update(cp=cp, mate=None)
        if p.get("played"):
            board = chess.Board(p["fen"])
            alt = next(m for m in board.legal_moves if m.uci() != p["played"]["uci"])
            p["lines"] = pos(p["fen"], DRAW, [([alt.uci()], DRAW)])["lines"]
            p["lines"][0].update(cp=cp, mate=None)
    a.update(summarise(a["positions"], color))


def plain(paragraphs):
    return " ".join(p.text for p in paragraphs).replace("\xa0", " ")


def anchored(paragraphs):
    """The plies the summary can show: unique, in game order, never on a general lesson."""
    _, anchors = summary_text(paragraphs, {})
    plies = [x["ply"] for x in anchors]
    assert len(plies) == len(set(plies)) and plies == sorted(plies)
    assert all(p.ply is None for p in paragraphs if p.key.startswith("lesson"))
    return plies


CLAIMS = {"en": (("winning", "won"), ("big advantage", "big"), ("slightly better", "slight"), ("slight edge", "slight"),
                 ("better", "better"), ("smaller edge", "better"), ("level", "level"),
                 ("slightly worse", "slightly_worse"), ("worse", "worse"), ("losing", "lost"), ("turned", "turned")),
          "cs": (("vyhráno", "won"), ("velk", "big"), ("o něco lépe", "slight"), ("malá výhoda", "slight"),
                 ("lépe", "better"), ("menší výhoda", "better"), ("vyrovna", "level"),
                 ("o něco hůř", "slightly_worse"), ("hůř", "worse"), ("prohru", "lost"), ("obrátila", "turned"))}


def assert_named_states(text, a, human, lang, ply=None):
    """Every move the story names with a standing ("went wrong with X and ...") and the verdict of the moment at
    ``ply`` must say the standing right after that move, never a later one; "did not make use of it" needs the
    standing back within two plies. Returns how many claims were checked."""
    en = lang == "en"
    scores, states = _scores(a, human), _states(a, human)
    labels = {teaching._numbered(chess.Board(a["positions"][m["ply"]]["fen"]), [m["uci"]], en, 1).replace("\xa0", " "):
              m["ply"] for m in a["moves"]}
    text = text.replace("\xa0", " ")
    named = (r"went wrong with (\d+(?:\.|…) \S+?)(?: and ([^.]+)|(, but [^.]+))\." if en else
             r"chyboval tahem (\d+(?:\.|…) \S+?)(?: a ([^.]+)|(, ale [^.]+))\.")
    claims = [(labels[x], tail) for x, tail, _ in re.findall(named, text) if tail]
    unused = [labels[x] for x, _, gone in re.findall(named, text) if gone]
    # The moment's standing: "After that ..." or, after a sentence about a move not played, "After 3. Nf3, ...".
    verdict = re.search(r"After (?:that|(\d+(?:\.|…) \S+?),) ((?:you|the position) [^.]+)\." if en else
                        r"(?:Potom|Po tahu (\d+(?:\.|…) \S+?)) ((?:už|jsi měl pořád) [^.]+)\.", text)
    if verdict and verdict.group(1):
        assert ply is None or labels[verdict.group(1)] == ply, (verdict.group(0), ply)
        claims.append((labels[verdict.group(1)], verdict.group(2)))
    elif verdict and ply is not None:
        claims.append((ply, verdict.group(2)))
    for k, tail in claims:
        claim = next(b for word, b in CLAIMS[lang] if word in tail)
        before, after = states[k], state(scores[k + 1])
        if claim == "turned":
            assert (before >= BETTER and after <= WORSE) or (before <= WORSE and after >= BETTER), (k, tail)
        else:
            assert band(scores[k + 1]) == claim, (k, tail, round(scores[k + 1], 3))
    for k in unused:
        assert states[k] in states[k + 2:k + 4], (k, "the standing did not come back within two plies")
    return len(claims) + len(unused)


def qa_game():
    """1.e4 e5 2.Bc4 c6 3.Qh5 Nf6?? 4.Qh3?? (Qxf7# was mate) h6 5.Qe6+??"""
    g, a = study_data("e4 e5 Bc4 c6 Qh5 Nf6 Qh3 h6 Qe6+", winner="black", reason="resign")
    p = a["positions"]
    p[5]["lines"] = pos(p[5]["fen"], DRAW, [(["d8e7"], DRAW)])["lines"]
    p[6]["eval"].update(cp=None, mate=1)
    p[6]["lines"] = pos(p[6]["fen"], DRAW, [(["h5f7"], DRAW)])["lines"]
    p[6]["lines"][0].update(cp=None, mate=1)
    for i, cp, best in ((7, -745, "d7d5"), (8, -60, "d2d3")):
        p[i]["eval"]["cp"] = cp
        p[i]["lines"] = pos(p[i]["fen"], DRAW, [([best], DRAW)])["lines"]
        p[i]["lines"][0]["cp"] = cp
    p[9]["eval"]["cp"] = -900
    a.update(summarise(p, "white"))
    return g, a


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_story_tells_the_earlier_missed_mate_and_keeps_it_in_the_rewrite(lang):
    g, a = qa_game()
    paragraphs = story_paragraphs(g, a, lang)
    text = plain(paragraphs)
    cs = lang == "cs"
    assert ("Dxf7#" if cs else "Qxf7#") in text
    assert ("Do té chvíle byla pozice vyrovnaná" if cs else "Until then the position was level") not in text
    assert ("chyboval tahem 3… Jf6 a měl jsi vyhráno" if cs else "went wrong with 3… Nf6 and you were winning") in text
    assert ("Největší šanci" if cs else "biggest chance") not in text
    assert anchored(paragraphs) == [6, 8]
    mate = next(p for p in paragraphs if p.ply == 6)
    group = next(x for x in story_groups(paragraphs) if x.key == mate.key)
    kept = " ".join(group.facts[f].text for f in group.must).replace("\xa0", " ")
    # The mate instead of the move did not happen: the standing names the played move.
    assert all(word in kept for word in (("Dxf7#", "Po tahu 4. Dh3 už jsi stál na prohru.") if cs else
                                         ("Qxf7#", "After 4. Qh3, you were losing.")))


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_repeated_missed_mate_in_one_is_told_once_with_its_count(lang):
    g, a = study_data("h3 Nc4 g3 Na5 Kg2 Nc4 Re8#", fen="6k1/5ppp/8/n7/8/8/5PPP/4R1K1 w - - 0 29",
                      winner="white", reason="checkmate")
    p = a["positions"]
    for i, q in enumerate(p[:-1]):
        q["eval"].update(cp=None, mate=1)
        if i % 2 == 0:
            q["lines"] = pos(q["fen"], DRAW, [(["e1e8"], DRAW)])["lines"]
            q["lines"][0].update(cp=None, mate=1)
    p[-1]["eval"].update(cp=None, mate=0, wdl=[1000, 0, 0])
    a.update(summarise(p, "white"))
    paragraphs = story_paragraphs(g, a, lang)
    text = plain(paragraphs)
    count = ("Mat jedním tahem jsi minul třikrát, poprvé ve 29. tahu." if lang == "cs" else
             "You missed mate in one three times, first on move 29.")
    assert text.count(count) == 1 and ("29. Ve8#" if lang == "cs" else "29. Re8#") in text
    assert ("koncovce" if lang == "cs" else "endgame") in text, "no queens, a rook and a knight, move 29"
    assert anchored(paragraphs) == [0]


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_intro_and_turning_points_follow_every_change_of_lead(lang):
    cs = lang == "cs"
    line = ("Nf3 Nf6 Ng1 Ng8 " * 4).strip()
    g, a = study_data(line, winner="black", reason="resign")
    rescore(a, [0, 0, 300, 300, 300, -300, -300, -300, 300, 300, 300, -300, -300, -600, -600, -700, -800])
    paragraphs = story_paragraphs(g, a, lang)
    text = plain(paragraphs)
    assert paragraphs[0].text.startswith("Vedení se několikrát změnilo" if cs else "The lead changed hands three times")
    assert ("Tady ses o výhodu připravil." if cs else "This is where you let the advantage slip.") in text
    assert ("Pak soupeř chyboval tahem 4… Jg8 a hra se obrátila." if cs else
            "Then your opponent went wrong with 4… Ng8 and the game turned.") in text
    assert ("Největší šanci" if cs else "biggest chance") not in text
    assert anchored(paragraphs) == [4, 10]
    assert sum(assert_named_states(p.text, a, "white", lang, p.ply if p.key.startswith("moment") else None)
               for p in paragraphs) >= 3

    g, a = study_data(line, winner="black", reason="resign")
    rescore(a, [0, 0, -300, -300, -300, 0, 0, 0, 0, 0, -300, -300, -600, -600, -600, -700, -800])
    intro = story_paragraphs(g, a, lang)[0].text
    assert ("pozice se pak ještě vyrovnala" if cs else "the position levelled out again") in intro
    assert ("nepustil" if cs else "never let") not in intro


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_change_before_the_plans_is_told_there_in_game_order(lang):
    g, a = study_data(("Nf3 Nf6 Ng1 Ng8 " * 6).strip(), winner="black", reason="resign")
    rescore(a, [0, 0, 0] + [-300] * 7 + [300] * 13 + [-500, -600])
    paragraphs = story_paragraphs(g, a, lang)
    plans = next(p for p in paragraphs if p.key == "plans")
    assert plain([plans]).startswith("Pak soupeř chyboval tahem 5… Jf6 a hra se obrátila." if lang == "cs" else
                                 "Then your opponent went wrong with 5… Nf6 and the game turned.")
    assert not any("5… " in plain([p]) for p in paragraphs if p.key.startswith("moment"))
    assert anchored(paragraphs) == [2, plans.ply, 22]


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_plans_read_castling_from_the_moves_not_the_king_square(lang):
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 Bc5 d3 Nf6 Nc3 O-O Bxf7+ Kxf7 Be3 d6 h3 h6 a3 a6 Qd2 Be6 Rb1 Rb8 Rc1 Rc8",
                      winner=None, reason="draw_agreed")
    plans = next(p for p in story_paragraphs(g, a, lang) if p.key == "plans").text
    assert ("soupeř už měl krále po rošádě schovaného, ale braním na f7 s ním vyšel ven" if lang == "cs" else
            "your opponent had already castled, but taking on f7 brought the king back out") in plans
    assert ("Ani jeden král" if lang == "cs" else "Neither king") not in plans


def test_endgame_needs_no_queens_little_material_and_move_twenty():
    from tomchess.coach.story import _phase

    def phase(fen, en):
        _, a = study_data("a3", fen=fen)
        return _phase(a, a["moves"][0], en)

    rooks = "4k3/ppp2ppp/2n5/3r4/8/2N5/PPP2PPP/3R2K1 w - - 0 {}"
    assert [phase(rooks.format(30), en) for en in (False, True)] == ["v koncovce", "in the endgame"]
    assert [phase(rooks.format(15), en) for en in (False, True)] == ["po výměně dam", "after the queen trade"]
    minors = "r3k2r/ppp2ppp/2n2n2/8/8/2N2N2/PPP2PPP/R3K2R w KQkq - 0 25"
    assert phase(minors, False) == "po výměně dam", "two rooks and two knights are too much for an endgame"
    assert phase("3qk3/ppp2ppp/8/3r4/8/8/PPP2PPP/3R2KQ w - - 0 35", True) == "", "queens on: not an endgame"


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_losing_part_of_a_winning_advantage_reads_only_better(lang):
    g, a = study_data("a3 Kd7 b3 Ke7 c3 Kd7 d3 Ke7", fen="4k3/8/8/8/8/8/PPPP4/4K3 w - - 0 1",
                      winner="white", reason="resign")
    rescore(a, [700, 250, 250, 260, 260, 270, 270, 280, 280])
    text = plain(story_paragraphs(g, a, lang))
    assert ("Tady jsi o část výhody přišel." if lang == "cs" else "This is where you gave away part of your advantage.") in text
    assert ("Po tahu 1. a3 už jsi stál jen lépe." if lang == "cs" else "After 1. a3, you were only better.") in norm(text)


@pytest.mark.parametrize("sentence", ["Podle enginu bylo lepší Jc3.", "The engine preferred Nc3.",
                                      "Pro soupeře bylo lepší Jc3.", "Soupeř měl raději zahrát Jc3.",
                                      "Your opponent should have played Nc3.", "Místo tahu Dh3 jsi mohl dát mat."])
def test_better_move_openers_are_kept_by_the_rewrite(sentence):
    assert _BETTER.match(sentence)

@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_phase_the_previous_moment_named_is_not_repeated(lang):
    from tomchess.coach.story import Moment, _lead, _phase

    en = lang == "en"
    _, a = study_data("a3 a6", fen="r1b1kb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1B1KB1R w KQkq - 0 10")
    first, second = a["moves"]
    first["phase"] = second["phase"] = "middlegame"
    phase = _phase(a, first, en)
    assert phase == ("after the queen trade" if en else "po výměně dam")
    assert phase in _lead(a, Moment("instructive", 0, 0.1), first, en)
    assert phase not in _lead(a, Moment("instructive", 1, 0.1), second, en, phase)


SHUFFLE = ("Nf3 Nf6 Ng1 Ng8 " * 3).strip()


def norm(text):
    return text.replace("\xa0", " ")


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_named_error_gets_the_standing_right_after_it_and_a_later_return_its_own_cause(lang):
    """Game 23: 22…Ne5 left the player (Black) slightly worse; only the opponent's later error gave the edge back."""
    g, a = study_data(SHUFFLE, color="black", winner="black", reason="resign")
    rescore(a, [0, 0, -700, -700, -700, -700, 146, 150, 150, -234, -234, -234, -234], "black")
    states = _states(a, "black")
    link, named = _link(a, states, "black", 2, 10, states[2], lang == "en")
    assert norm(link) == ("Pak jsi chyboval tahem 3… Jf6 a stál jsi o něco hůř. "
                          "Potom ale soupeř chyboval tahem 5. Jf3 a zase jsi stál lépe." if lang == "cs" else
                          "Then you went wrong with 3… Nf6 and you were slightly worse. "
                          "Later, though, your opponent went wrong with 5. Nf3 and you were better again.")
    assert named == 8 and assert_named_states(link, a, "black", lang) == 2


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("back", [6, 8])
def test_did_not_make_use_of_it_only_when_the_standing_came_back_within_two_plies(lang, back):
    """Game 47: 22.Be5 lost a level position; the opponent's return is told as its own error, not as 22.Be5's result."""
    cs = lang == "cs"
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0, 0, 0, 0, 5] + [-477] * (back - 5) + [0] * (13 - back))
    states = _states(a, "white")
    link, _ = _link(a, states, "white", 2, 10, states[2], not cs)
    if back == 6:
        expected = ("Pak jsi chyboval tahem 3. Jf3, ale soupeř to nevyužil." if cs else
                    "Then you went wrong with 3. Nf3, but your opponent did not make use of it.")
    else:
        expected = ("Pak jsi chyboval tahem 3. Jf3 a stál jsi na prohru. "
                    "Potom ale soupeř chyboval tahem 4… Jg8 a pozice se vyrovnala." if cs else
                    "Then you went wrong with 3. Nf3 and you were losing. "
                    "Later, though, your opponent went wrong with 4… Ng8 and the position was level.")
    assert norm(link) == expected and assert_named_states(link, a, "white", lang)


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("own", [3, 7])
def test_an_early_opponent_error_is_unused_only_when_it_was_given_straight_back(lang, own):
    """Game 10: 7.Nf3 gave the player (Black) a won game he kept for a long time; 20…Qg6 threw it away later."""
    cs = lang == "cs"
    g, a = study_data(SHUFFLE, color="black", winner="black", reason="resign")
    rescore(a, [0, 0, 0] + [-700] * (own - 2) + [0] * (12 - own), "black")
    link, named = _link(a, _states(a, "black"), "black", 0, 10, None, not cs)
    if own == 3:
        expected = ("Předtím soupeř chyboval tahem 2. Jg1, ale ty jsi to nevyužil." if cs else
                    "Before that, your opponent went wrong with 2. Ng1, but you did not make use of it.")
    else:
        expected = ("Předtím soupeř chyboval tahem 2. Jg1 a měl jsi vyhráno. "
                    "Potom jsi ale chyboval tahem 4… Jg8 a pozice se vyrovnala." if cs else
                    "Before that, your opponent went wrong with 2. Ng1 and you were winning. "
                    "Later, though, you went wrong with 4… Ng8 and the position was level.")
    assert norm(link) == expected and assert_named_states(link, a, "black", lang)


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_slip_and_verdict_of_one_move_tell_the_same_moment(lang):
    """Game 30: after 9…Be6 the player (Black) was still slightly better, and 10.b4 gave more back at once."""
    cs = lang == "cs"
    g, a = study_data(SHUFFLE, color="black", winner="black", reason="resign")
    rescore(a, [-700] * 4 + [-100] + [-289] * 8, "black")
    [(text, must, _, _)] = _moment_texts(a, [Moment("slip", 3, .3)], "black", lang)
    for sentence in (("Tady jsi o většinu výhody přišel.", "Po tahu 2… Jg8 už jsi stál jen o něco lépe.",
                      "Soupeř to ale nevyužil.") if cs else
                     ("This is where you gave away most of your advantage.", "After 2… Ng8, you were only slightly better.",
                      "Your opponent did not make use of it.")):
        assert sentence in norm(text) and sentence in [norm(s) for s in must]
    assert ("vyrovnan" if cs else "level") not in text and ("o část" if cs else "part of") not in text
    assert assert_named_states(text, a, "black", lang, 3)


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("before, after, cs_text, en_text", [
    (220, 120, ("Tvůj náskok se zmenšil.", "Po tahu 2. Jg1 už jsi stál jen o něco lépe."),
     ("Your lead shrank.", "After 2. Ng1, you were only slightly better.")),
    (220, 0, ("Tady ses o výhodu připravil.", "Po tahu 2. Jg1 už byla pozice vyrovnaná."),
     ("This is where you let the advantage slip.", "After 2. Ng1, the position was level.")),
    (700, 450, ("Tady jsi o část výhody přišel.", "Po tahu 2. Jg1 jsi měl pořád velkou výhodu."),
     ("This is where you gave away part of your advantage.", "After 2. Ng1, you still had a big advantage.")),
])
def test_a_slip_is_worded_by_how_much_of_the_lead_is_left(lang, before, after, cs_text, en_text):
    """Games 09 and 21: a small drop near the threshold only shrank the lead; game 02: +4.5 is still a big advantage."""
    g, a = study_data(SHUFFLE, winner="white", reason="resign")
    rescore(a, [before] * 3 + [after] * 10)
    [(text, _, _, _)] = _moment_texts(a, [Moment("slip", 2, .2)], "white", lang)
    assert all(s in norm(text) for s in (cs_text if lang == "cs" else en_text))
    assert assert_named_states(text, a, "white", lang, 2)


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("later, biggest", [(-700, False), (-100, True)])
def test_only_the_largest_missed_gain_is_the_biggest_chance(lang, later, biggest):
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [300, 0, 0] + [later] * 10)
    [(text, _, _, _)] = _moment_texts(a, [Moment("missed", 0, .3)], "white", lang)
    assert text.startswith(("Největší šanci jsi měl" if lang == "cs" else "Your biggest chance came") if biggest else
                           ("Dobrou příležitost jsi měl" if lang == "cs" else "You had a good chance"))


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_lesson_read_away_from_its_move_names_the_move(lang, monkeypatch):
    """Games 26 and 28: a tip about another move must not read as if it were about the moment above it."""
    cs = lang == "cs"
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [300] * 5 + [-300] * 8)
    monkeypatch.setattr(story_module, "moments", lambda *args: [Moment("decisive", 4, .5)])
    monkeypatch.setattr(teaching, "_plan", lambda *args: {4: ("x", "Habit A."), 5: ("y", "Habit B."),
                                                          10: ("z", "Habit C.")})
    paragraphs = story_paragraphs(g, a, lang)
    lessons = {p.key: (norm(p.text), p.attach) for p in paragraphs if p.key.startswith("lesson")}
    assert lessons == {"lesson0": ("Pro příště: Habit A." if cs else "Next time: Habit A.", "moment0"),
                       "lesson1": ("A ještě (k tahu 3… Jf6): Habit B." if cs else "Also (at 3… Nf6): Habit B.", "moment0"),
                       "lesson2": ("A ještě (k tahu 6. Jg1): Habit C." if cs else "Also (at 6. Ng1): Habit C.", None)}
    # Games 30, 40, 44 and 46: a lesson without its own moment is read before the result, not after the mate.
    assert paragraphs[-1].key == "end"


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_lost_game_decided_by_the_players_blunder_is_not_very_accurate(lang):
    """Games 36 and 45: high accuracy, yet the player's own move decided the loss."""
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0] * 5 + [-700] * 8)
    a["accuracy"]["white"] = 92
    intro = norm(_intro(a, "white", g["result"], lang))
    assert ("Většinu partie jsi hrál přesně, ale rozhodl tah 3. Jf3." if lang == "cs" else
            "You played accurately for most of the game, but 3. Nf3 decided it.") in intro
    assert ("velmi přesně" if lang == "cs" else "very accurately") not in intro


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("verified", [True, False])
def test_own_error_brings_its_cause_and_the_verified_better_move_and_the_rewrite_keeps_them(lang, verified,
                                                                                            monkeypatch):
    """Game 06 (14.b4, 38.a8=Q): what the move stopped doing and the concrete alternative with its reason."""
    cs = lang == "cs"
    cause = "Jezdec z g1 přestal krýt pole e2." if cs else "The knight on g1 stopped guarding e2."
    reason = ("Lepší bylo zahrát d4, protože pěšec by kryl e5." if cs else
              "Better was d4, because the pawn would cover e5.")
    plain_better = "Lepší bylo zahrát Jc3." if cs else "Better was Nc3."
    went = "Tvůj jezdec z g1 táhl na f3." if cs else "Your knight from g1 went to f3."
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0] * 5 + [-700] * 8)
    monkeypatch.setattr(story_module, "moments", lambda *args: [Moment("decisive", 4, .5)])
    monkeypatch.setattr(teaching, "_decision", lambda *args: f"{went} {plain_better}")
    monkeypatch.setattr(teaching, "decision_cause", lambda _a, ply, _l: cause if verified and ply == 4 else "",
                        raising=False)
    monkeypatch.setattr(teaching, "better_reason", lambda _a, ply, _l: reason if verified and ply == 4 else "",
                        raising=False)
    paragraphs = story_paragraphs(g, a, lang)
    moment = next(p for p in paragraphs if p.key == "moment0")
    text = norm(moment.text)
    if not verified:
        assert f"{went} {plain_better}" in text and cause not in text and reason not in text
        return
    assert text.count(went) == 1 and plain_better not in text
    assert text.index(went) < text.index(cause) < text.index(reason) < text.index("Po tahu 3. Jf3" if cs else "After 3. Nf3,")
    group = next(x for x in story_groups(paragraphs) if x.key == "moment0")
    kept = norm(" ".join(group.facts[f].text for f in group.must))
    for sentence in (("Rozhodující zlom přišel", "tahem 3. Jf3.", went, cause, reason, "Po tahu 3. Jf3 už jsi stál na prohru.")
                     if cs else ("The decisive turn came", "with 3. Nf3.", went, cause, reason, "After 3. Nf3, you were losing.")):
        assert sentence in kept
    assert group.max_sentences == len(group.must)


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("kind", ["plain", "better", "if", "line"])
def test_a_standing_after_a_move_not_played_names_the_played_move(lang, kind, monkeypatch):
    """Game 06 (38.a8=Q, better Rb8): after a sentence about a move that was not played, "After that" would read as
    the result of that move, so the standing names the move actually played."""
    cs = lang == "cs"
    went = "Tvůj jezdec z g1 táhl na f3." if cs else "Your knight from g1 went to f3."
    body = {"plain": went,
            "better": f"{went} {'Lepší bylo zahrát Jc3.' if cs else 'Better was Nc3.'}",
            "if": f"{went} {'Kdybys zahrál Jc3, soupeř by musel táhnout Jc6.' if cs else 'If you had played Nc3, your opponent would have had to play Nc6.'}",
            "line": f"{went} {'Lepší bylo zahrát Jc3.' if cs else 'Better was Nc3.'} "
                    f"{'Ve variantě pak dáma uhne na f3.' if cs else 'In that line the queen then retreats to f3.'}"}[kind]
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0] * 5 + [-700] * 8)
    monkeypatch.setattr(story_module, "moments", lambda *args: [Moment("decisive", 4, .5)])
    monkeypatch.setattr(teaching, "_decision", lambda *args: body)
    monkeypatch.setattr(story_module, "_reasons", lambda _a, _m, _l, what: (what, []))
    text = norm(next(p for p in story_paragraphs(g, a, lang) if p.key == "moment0").text)
    named = "Po tahu 3. Jf3 už jsi stál na prohru." if cs else "After 3. Nf3, you were losing."
    vague = "Potom už jsi stál na prohru." if cs else "After that you were losing."
    assert text.endswith(vague if kind == "plain" else named), text
    assert assert_named_states(text, a, "white", lang, 4)


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("before, after, expected", [
    (-60, -60, ("Hrál jsi přesně, jen jsi přehlédl mat.", "You played accurately, but you overlooked a mate.")),
    (-60, -900, ("Většinou jsi hrál přesně, ale jednou jsi hrubě chyboval a přehlédl jsi i mat.",
                 "You mostly played accurately, but you made one serious error and also missed a mate.")),
    (400, -900, ("Většinou jsi hrál přesně, ale jedna chyba tě stála výhodu a přehlédl jsi i mat.",
                 "You mostly played accurately, but one error cost you your advantage and you also missed a mate.")),
    # Game 21 (4…cxd5): from winning to a slight edge (≈ +0.9, 58 %), which the story tells as "only a small
    # advantage left"; the intro must not say the advantage was lost.
    (1200, 90, ("Většinou jsi hrál přesně, ale jedna chyba ti výhodu zmenšila a přehlédl jsi i mat.",
                "You mostly played accurately, but one error reduced your advantage and you also missed a mate.")),
    (1200, 40, ("Většinou jsi hrál přesně, ale jedna chyba tě stála výhodu a přehlédl jsi i mat.",
                "You mostly played accurately, but one error cost you your advantage and you also missed a mate.")),
])
def test_an_accurate_game_with_a_missed_mate_says_only_the_mate_only_without_other_serious_errors(
        lang, before, after, expected):
    """Games 29, 48, 10 and 21: "accurate, only the mate" although another move lost a fifth of a point or more."""
    g, a = qa_game()
    p = a["positions"]
    p[8]["eval"]["cp"] = p[8]["lines"][0]["cp"] = before
    p[9]["eval"]["cp"] = after
    a.update(summarise(p, "white"))
    a["accuracy"]["white"] = 90
    intro = norm(_intro(a, "white", g["result"], lang))
    assert intro.endswith(expected[lang == "en"]), intro


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("cp, told", [(900, False), (-300, True)])
def test_plans_leave_out_a_material_count_the_evaluation_contradicts(lang, cp, told, monkeypatch):
    """Game 23, 11.hxg3: "your opponent was 3 points up" while a bishop hung and the player stood winning."""
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 d6 d3 Bg4 O-O Nf6 Nc3 Be7 h3 O-O a3 a6",
                      winner=None, reason="draw_agreed")
    rescore(a, [0] * 12 + [cp] * 5)
    for m in a["moves"][12:]:
        m["phase"] = "middlegame"
    monkeypatch.setattr(story_module.motifs, "balance", lambda board, color: -3)
    text, _ = story_module._plans(a, "white", lang)
    assert (("o 3 body materiálu víc" if lang == "cs" else "3 points of material up") in text) is told, text


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_plans_count_material_after_an_exchange_not_in_its_middle(lang):
    """Game 29: "after move 10" fell right after 10…Bxf3, before 11.Qxf3 took back, and read three points down."""
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 d6 d3 Bg4 O-O Nf6 Nc3 Bxf3 Qxf3 Be7 h3 O-O a3 a6",
                      winner=None, reason="draw_agreed")
    for m in a["moves"][12:]:
        m["phase"] = "middlegame"
    text, ply = story_module._plans(a, "white", lang)
    assert ply == 12, "the snapshot is after the recapture 7.Qxf3"
    assert text == ("Po zahájení: ty jsi měl rošádu hotovou, soupeřův král ale zůstal ve středu." if lang == "cs" else
                    "After the opening: you had castled, while your opponent’s king was still in the centre.")


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_standing_that_came_back_is_told_as_again_not_repeated(lang):
    """Game 16: two opponent errors in a row each left the player winning; the second says "again"."""
    g, a = study_data(("Nf3 Nf6 Ng1 Ng8 " * 4).strip(), winner="black", reason="resign")
    # 2…Ng8 wins, 3.Nf3 (not an error) drops to a big advantage, 3…Nf6 wins again, 5.Nf3 loses.
    rescore(a, [0, 0, 0, 0, 540, 440, 560, 560, 560] + [-900] * 8)
    paragraphs = story_paragraphs(g, a, lang)
    text = norm(next(p for p in paragraphs if p.key == "moment0").text)
    assert ("Předtím soupeř chyboval tahem 2… Jg8 a měl jsi vyhráno. "
            "Potom soupeř chyboval tahem 3… Jf6 a zase jsi měl vyhráno." if lang == "cs" else
            "Before that, your opponent went wrong with 2… Ng8 and you were winning. "
            "Then your opponent went wrong with 3… Nf6 and you were winning again.") in text
    assert sum(assert_named_states(p.text, a, "white", lang, p.ply if p.key.startswith("moment") else None)
               for p in paragraphs) >= 3


def fake_trade(monkeypatch, plies, verdict):
    """teaching.trade_verdict and the played exchange it judges: ``plies`` are the moves of that exchange."""
    plies = sorted(plies)
    monkeypatch.setattr(teaching, "trade_verdict", lambda _a, ply, _l: verdict if ply in plies else "", raising=False)
    monkeypatch.setattr(teaching, "_exchange_span", lambda _m, _p, ply: (plies[0], plies[-1]) if ply in plies else None)


TRADE_VERDICTS = {
    "opponent": ("Za střelce a jezdce jsi dostal věž a pěšce. Výměna pomohla soupeři.",
                 "You gave a bishop and a knight for a rook and a pawn. The trade helped your opponent."),
    "you": ("Za jezdce jsi dostal střelce. Výměna pomohla tobě.", "You gave a knight for a bishop. The trade helped you."),
    "prospects": ("Přišel jsi o pěšce, přesto máš po výměně lepší vyhlídky než před ní.",
                  "You gave up a pawn, yet your prospects after the trade are better than before it."),
}


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("span, helped, after", [
    (range(4, 6), "opponent", "own"),  # level -> losing, and the verdict says it helped the opponent
    (range(4, 6), "you", None),  # the state got worse, but the verdict says it helped the player
    (range(4, 8), "opponent", None),  # game 02: the state was back where it started when the exchange ended
    (range(6, 8), "prospects", "back"),  # losing -> level, and the player's prospects got better
])
def test_the_story_repeats_an_exchange_verdict_only_when_the_exchange_turned_the_game_its_way(
        lang, span, helped, after, monkeypatch):
    """Game 02 (8.Bxf7+ … 9…Kxf7 kept a won game won): the story judges an exchange only when the player's state
    after its last move differs from the state before its first move in the verdict's direction, once, after the
    last named move that belongs to it; otherwise the verdict stays on the card."""
    cs = lang == "cs"
    verdict = TRADE_VERDICTS[helped][0 if cs else 1]
    fake_trade(monkeypatch, span, verdict)
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0, 0, 0, 0, 5, -477, -477, -477, 0, 0, 0, 0, 0])
    states = _states(a, "white")
    link, _ = _link(a, states, "white", 2, 10, states[2], not cs)
    own = "Pak jsi chyboval tahem 3. Jf3 a stál jsi na prohru." if cs else "Then you went wrong with 3. Nf3 and you were losing."
    back = ("Potom ale soupeř chyboval tahem 4… Jg8 a pozice se vyrovnala." if cs else
            "Later, though, your opponent went wrong with 4… Ng8 and the position was level.")
    expected = {"own": f"{own} {verdict} {back}", "back": f"{own} {back} {verdict}", None: f"{own} {back}"}[after]
    assert norm(link) == expected
    assert assert_named_states(link, a, "white", lang) == 2
    told, _ = _link(a, states, "white", 2, 10, states[2], not cs, said=f"Dřív. {verdict}")
    assert norm(told) == f"{own} {back}"


@pytest.mark.parametrize("lang", ["cs", "en"])
@pytest.mark.parametrize("on_card", [False, True])
@pytest.mark.parametrize("turning", [True, False])
def test_a_moment_in_an_exchange_judges_it_before_the_better_move_and_the_rewrite_keeps_it(
        lang, on_card, turning, monkeypatch):
    """Without a turning point (the opponent's recapture gave the advantage straight back) the verdict is only
    where the card already has it."""
    cs = lang == "cs"
    verdict = "Výměna pomohla soupeři." if cs else "The trade helped your opponent."
    went = "Tvůj jezdec z g1 táhl na f3." if cs else "Your knight from g1 went to f3."
    better = "Lepší bylo zahrát Jc3." if cs else "Better was Nc3."
    fake_trade(monkeypatch, {3, 4, 5}, verdict)
    monkeypatch.setattr(teaching, "_decision",
                        lambda *args: f"{went} {verdict} {better}" if on_card else f"{went} {better}")
    monkeypatch.setattr(teaching, "decision_cause", lambda *args: "", raising=False)
    monkeypatch.setattr(teaching, "better_reason", lambda *args: "", raising=False)
    monkeypatch.setattr(story_module, "moments", lambda *args: [Moment("decisive", 4, .5)])
    g, a = study_data(SHUFFLE, winner="black", reason="resign")
    rescore(a, [0] * 5 + [-700] * 8 if turning else [0] * 5 + [-700] + [0] * 7)
    paragraphs = story_paragraphs(g, a, lang)
    text = norm(next(p for p in paragraphs if p.key == "moment0").text)
    group = next(x for x in story_groups(paragraphs) if x.key == "moment0")
    if not (turning or on_card):
        assert verdict not in text and text.index(went) < text.index(better)
        return
    assert text.count(verdict) == 1 and text.index(went) < text.index(verdict) < text.index(better)
    assert verdict in [norm(group.facts[f].text) for f in group.must]
