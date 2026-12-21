"""Review teaching uses legal boards and a separate cache, never the three practice slots as a budget."""

import asyncio
import json

import chess
import pytest

from tomchess.analysis.classify import refresh_review_grades, summarise
from tomchess.analysis.grade import grade_move
from tomchess.analysis.motifs import forks
from tomchess.coach import teaching
from tomchess.coach.service import Coach
from tomchess.coach.study import BATCH_SIZE, MAX_BATCH_CALLS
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
    assert ("vlastního krále" if lang == "cs" else "own king") in bishop.habit
    assert teaching.important(a) == list(range(5)) and not a["keyMoments"]
    story = teaching.overview(g, a, lang)
    assert bishop.point not in story["start"][0]
    assert story["end"] == ["Prohrál jsi na čas." if lang == "cs" else "You lost on time."]
    assert ("hodinách" if lang == "cs" else "clock") in story["plan"][0]
    g, a = study_data("Ra5 Rxa5 Kd2", fen="4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1", winner=None, reason="draw_agreed")
    a["positions"][1]["eval"]["cp"] = -600
    story = teaching.overview(g, a, lang)
    assert name not in story["start"][0]
    assert story["end"] == ["Na remíze jste se dohodli." if lang == "cs" else "You agreed a draw."]
    for p in a["positions"][2:]:
        p["eval"]["cp"] = -600
    assert ("Zlom" if lang == "cs" else "turning point") in teaching.overview(g, a, lang)["white"][0]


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
    assert ("rovná výměna" if lang == "cs" else "trade is even") in card.point
    assert ("obránce" if lang == "cs" else "defender") in card.habit
    assert teaching.lesson(a, 0, lang).habit != teaching.lesson(a, 1, lang).habit
    assert "e4" in teaching.lesson(a, 4, lang).point
    assert ("Proti bílému" if lang == "cs" else "Against White") in teaching.lesson(a, 5, lang).point
    story = teaching.overview(g, a, lang)
    assert "Colle" in story["start"][0] and card.point not in story["black"][0]
    assert ("mírnou převahu" if lang == "cs" else "slight edge") not in story["end"][0]
    a["positions"][-1]["eval"]["cp"] = 380
    story = teaching.overview(g, a, lang)
    assert ("rezervu na hodinách" if lang == "cs" else "reserve on the clock") not in story["plan"][0]
    assert ("hodiny" if lang == "cs" else "clock") in story["end"][0]
    del after["played"]
    hypothetical = teaching.lesson(a, 11, lang).point
    assert ("Kdyby" if lang == "cs" else "If your opponent") in hypothetical
    assert "c3" in hypothetical and "f6" in hypothetical


def test_batches_make_progress_budget_long_games_and_fail_closed_per_ply():
    g, a = study_data(LONG_GAME)
    for i, m in enumerate(a["moves"]):
        m["cls"] = ("brilliant", "great", "miss", "mistake", "blunder")[i] if i < 5 else "book"
    a["moves"][-1]["forced"] = True
    a["moves"][-2]["cls"] = "good"

    class Batch(FakeLLM):
        pending = None

        async def complete(self, instructions, prompt, **kwargs):
            picks = json.loads(await super().complete(instructions, prompt, **kwargs))
            if len(self.calls) == 1:
                picks["0"] = picks["end"]
                picks["1"] = "The king wins. [T999]"
            if len(self.calls) == 2:
                self.pending = await coach.study("user", g, a, "en").state()
            return json.dumps(picks)

    llm = Batch()
    coach = Coach(MemoryRepository(), llm, None, make_settings())
    result = asyncio.run(coach.review(g, a, "en"))
    assert result["status"] == "done" and len(result["moments"]) == len(a["moves"])
    assert llm.pending["status"] == "pending" and llm.pending["summary"]["text"]
    assert len(llm.pending["preparing"]) == len(teaching.important(a)) - BATCH_SIZE
    assert len(llm.calls) == MAX_BATCH_CALLS
    for key, card in result["moments"].items():
        assert card["text"] in teaching.lesson(a, int(key), "en").readings()
        assert "[T" not in card["text"]
    assert asyncio.run(coach.review(g, a, "en")) == result and len(llm.calls) == MAX_BATCH_CALLS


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
    assert all("\n\n" in card["text"] for card in study["moments"].values())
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
    assert "Blackburne-Kostić" in story["start"][0] and "4." in story["white"][0]
    assert "e5" in story["white"][0] and "g2" in story["white"][0]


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
    assert "lost the bishop on b4 to the pawn on a3" in story["black"][0]
    assert story["black"][0].index("b4") < story["black"][0].index("c2")
    assert "turning point" not in str(story)
    assert all(word in story["white"][0] for word in ("fork on c2", "king to d1"))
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
        assert square in point and "trade is even" in point and "gain" not in point
        assert "rovná výměna" in teaching.lesson(a, i, "cs").point
    for lang in ("cs", "en"):
        habits = [teaching.lesson(a, i, lang).habit for i in range(12, 19)]
        assert all(one != two for one, two in zip(habits, habits[1:]))


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_pawns_already_traded_and_another_knight_capture_would_be_unsafe(lang):
    _, a = study_data("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3 h6 axb4 d5 d3 dxe4 dxe4 Nxb4", color="black")
    card = teaching.lesson(a, 14, lang)
    assert all(s in card.point for s in ("d3", "e4", "f6", "c3"))
    assert ("stálo materiál" if lang == "cs" else "lose material") in card.point
    assert ("může dobrat" if lang == "cs" else "could take the pawn back") not in card.point
    assert card.point.index("rovná výměna" if lang == "cs" else "trade is even") < card.point.index("f6")
    assert card.habit != teaching.lesson(a, 13, lang).habit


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
        assert ("ústupu" if lang == "cs" else "retreating") in card.habit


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
        assert ("kryje" if cs else "protects") in first.habit
        card = teaching.lesson(a, 1, lang)
        target = ("tvou nekrytou dámu" if cs else "your undefended queen") if color == "white" else (
            "soupeřovu nekrytou dámu" if cs else "your opponent’s undefended queen")
        assert all(word in card.point for word in (target, "c6", "b6", "d4"))
        story = teaching.overview(g, a, lang)
        assert all(word in story["black"][0] for word in (target, "d4", "Zlom" if cs else "turning point"))
        assert story["white"][0].count("b6") == 1
        if color == "white":
            assert first.habit in story["plan"][0]


def test_old_review_cannot_keep_a_fork_badge_for_a_pawn_that_can_be_taken():
    _, a = study_data("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4")
    a["moves"][10]["reasons"] = ["allowed_fork"]
    refresh_review_grades(a, "white")
    assert "allowed_fork" not in a["moves"][10]["reasons"]
