"""Review teaching uses legal boards and a separate cache, never the three practice slots as a budget."""

import asyncio
import json

import chess
import pytest

from tomchess.analysis.classify import summarise
from tomchess.coach import teaching
from tomchess.coach.service import Coach
from tomchess.coach.study import BATCH_SIZE, MAX_BATCH_CALLS
from tomchess.storage import MemoryRepository

from .conftest import make_settings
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
    assert ("druhého útočníka" if lang == "cs" else "second attacker") in bishop.habit
    assert teaching.important(a) == list(range(5)) and not a["keyMoments"]
    story = teaching.overview(g, a, lang)
    assert set(story) == {"start", "white", "black", "end", "plan"}
    assert story["end"] == ["Prohrál jsi na čas." if lang == "cs" else "You lost on time."]
    assert ("hodinách" if lang == "cs" else "clock") in story["plan"][0]
    g, a = study_data("Ra5 Rxa5 Kd2", fen="4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1", winner=None, reason="draw_agreed")
    a["positions"][1]["eval"]["cp"] = -600
    story = teaching.overview(g, a, lang)
    assert name not in story["start"][0]
    assert story["end"] == ["Na remíze jste se dohodli." if lang == "cs" else "You agreed a draw."]
    for p in a["positions"][2:]:
        p["eval"]["cp"] = -600
    assert ("Zlom" if lang == "cs" else "turning point") in teaching.overview(g, a, lang)["end"][0]


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_counterattack_and_habit_depend_on_the_reply_and_whether_it_was_played(lang):
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Nxf7 Qxg2")
    before, after = a["positions"][8:10]
    before["lines"] = pos(before["fen"], DRAW, [(["e1g1"], DRAW)])["lines"]
    after["eval"]["cp"] = -700
    a.update(summarise(a["positions"], g["humanColor"]))
    card = teaching.lesson(a, 8, lang)
    actual = "V partii" if lang == "cs" else "In the game"
    assert actual in card.point and all(square in card.point for square in ("g5", "h8", "g2", "h1"))
    assert ("rošáda" if lang == "cs" else "Castling") in card.point
    assert ("vidličky" if lang == "cs" else "fork") in card.habit
    del after["played"]
    hypothetical = teaching.lesson(a, 8, lang)
    assert actual not in hypothetical.point and ("možná odpověď" if lang == "cs" else "possible reply") in hypothetical.point


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_fork_can_be_neutralised_by_capturing_the_attacker(lang):
    g, a = study_data("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4", color="black")
    before, after = a["positions"][11:13]
    before["lines"] = pos(before["fen"], DRAW, [(["c5c4", "d3e2"], DRAW)])["lines"]
    after["eval"]["cp"] = 140
    a.update(summarise(a["positions"], g["humanColor"]))
    card = teaching.lesson(a, 11, lang)
    assert all(square in card.point for square in ("d3", "f3", "c4"))
    assert ("jezdec z c3 bere přímo útočníka" if lang == "cs" else "knight from c3 took the attacker") in card.point
    assert ("ústupu" if lang == "cs" else "moving it away") in card.point
    assert ("útočník přežije" if lang == "cs" else "survive") in card.habit
    story = teaching.overview(g, a, lang)
    assert all(card.point not in p and ("útočník hned padl" if lang == "cs" else "attacker was taken") in p
               for p in story["black"])
    del after["played"]
    assert ("jezdec z c3 může vzít" if lang == "cs" else "knight from c3 could take") in teaching.lesson(a, 11, lang).point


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
    assert result["status"] == "done" and len(result["moments"]) == len(a["moves"]) - 2
    assert llm.pending["status"] == "pending" and llm.pending["summary"]["text"]
    assert len(llm.pending["moments"]) == BATCH_SIZE
    assert len(llm.calls) == MAX_BATCH_CALLS
    for key, card in result["moments"].items():
        assert card["text"] in teaching.lesson(a, int(key), "en").readings()
        assert "[T" not in card["text"]
    assert asyncio.run(coach.review(g, a, "en")) == result and len(llm.calls) == MAX_BATCH_CALLS


def test_worker_and_api_share_the_claim_and_manual_explanations_survive_batch_saves():
    class Pause(FakeLLM):
        async def complete(self, instructions, prompt, **kwargs):
            if kwargs["purpose"] == "review":
                started.set()
                await resume.wait()
            return await super().complete(instructions, prompt, **kwargs)

    started, resume = asyncio.Event(), asyncio.Event()
    g, a = study_data("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5")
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
        assert len(llm.calls) == 1
        resume.set()
        done = await worker
        assert done["moments"]["6"] == ordinary and done["status"] == "done"
        assert await coach.review(g, a) == done
        for i in range(7):
            assert await coach.explain("user", g, a, i) == done["moments"][str(i)]
        assert len(llm.calls) == 2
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
