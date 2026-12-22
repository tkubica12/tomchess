"""Verified facts behind the v0.3 coaching: mate proofs, techniques, positional verdicts and grounded wording."""

import asyncio
import json

import chess
import pytest

from tomchess.analysis import classify, insight, mates
from tomchess.coach import formulate, positional, techniques
from tomchess.coach.teaching import lesson

from .test_study import study_data

TWO_ROOK_PAIRS = "r5k1/5ppp/8/8/8/2R1R3/2R1RPPP/6K1 w - - 0 1"
BACK_RANK = "6k1/5ppp/8/8/8/8/5PPP/RR4K1 w - - 0 1"


def test_mate_proof_checks_every_defence():
    board = chess.Board(TWO_ROOK_PAIRS)
    assert mates.mate_in(board, 1) is None
    proof = mates.mate_in(board, 2)
    assert proof and proof[0].uci() in ("c3c8", "e3e8") and len(proof) == 3
    after = board.copy()
    after.push_uci("h2h3")
    assert not mates.mated_within(after, 1), "Black can still answer before the second rook arrives"


def _missed(fen, best, played, after_eval):
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(played)
    return classify._missed_mate(board, after, best, None, {"eval": after_eval}, played, "white")


def test_missed_mate_needs_a_proven_shorter_mate_that_the_move_really_gave_up():
    best = {"uci": "c3c8", "mate": 2, "pv": ["c3c8", "a8c8", "c2c8"]}
    # The engine lost the mate after another mating move; the proof over all defences keeps it.
    assert _missed(TWO_ROOK_PAIRS, best, "e3e8", {"cp": 600}) is None
    assert _missed(TWO_ROOK_PAIRS, best, "h2h3", {"cp": 600}) == 2
    mate = {"uci": "b1b8", "mate": 1, "pv": ["b1b8"]}
    assert _missed(BACK_RANK, mate, "a1a8", {"mate": 0}) is None
    assert _missed(BACK_RANK, mate, "h2h3", {"cp": 900}) == 1


def test_pins_and_skewers_need_a_real_loss():
    ruy = chess.Board("r1bqkbnr/ppp2ppp/2np4/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 4")
    assert insight.pins(ruy, chess.B5) == [insight.Technique("pin", chess.B5, (chess.C6, chess.E8))]
    # The pinned queen simply takes an unguarded bishop; guarded, the pin costs her.
    assert insight.pins(chess.Board("4k3/8/2q5/1B6/8/8/8/4K3 b - - 0 1"), chess.B5) == []
    assert insight.pins(chess.Board("4k3/8/2q5/1B6/P7/8/8/4K3 b - - 0 1"), chess.B5)
    assert insight.skewers(chess.Board("6r1/8/8/3k4/8/8/B7/4K3 b - - 0 1"), chess.A2) == [
        insight.Technique("skewer", chess.A2, (chess.D5, chess.G8))]
    assert insight.skewers(chess.Board("6r1/8/8/3k4/2B5/8/8/4K3 b - - 0 1"), chess.C4) == []
    assert insight.skewers(chess.Board("6r1/8/8/3k4/2B5/1P6/8/4K3 b - - 0 1"), chess.C4)


def test_removing_a_defender_counts_only_if_the_piece_stays_lost_after_taking_back():
    # 1.Rxd8: the rook on h8 just takes back on d8.
    assert insight.removes_defender(chess.Board("3r3r/k7/8/8/8/8/8/3R2K1 w - - 0 1"), chess.Move.from_uci("d1d8")) == []
    # 1.Qxe7: after Bxe7 the bishop is taken on e7 instead.
    assert insight.removes_defender(chess.Board("2k5/4q3/5b2/6B1/8/8/4Q3/6K1 w - - 0 1"),
                                    chess.Move.from_uci("e2e7")) == [chess.F6]


def test_a_running_mate_and_a_running_passed_pawn_are_not_repeated_word_for_word():
    _, a = study_data("a4 Kg7 a5 Kf7 a6 Ke7", fen="7k/8/8/8/8/8/P7/7K w - - 0 1")
    assert [lesson(a, i, "cs").point for i in (2, 4)] == ["Volný pěšec jde dál, k proměně mu zbývají 3 pole.",
                                                          "Volný pěšec jde dál, k proměně mu zbývají 2 pole."]
    assert "no enemy pawns ahead" in lesson(a, 0, "en").point
    assert lesson(a, 4, "en").point == "The passed pawn keeps going: 2 squares left to promotion."
    _, a = study_data("Kf2 Kh7 Ke3 Kh6 Kd4 Kh5", fen="7k/8/8/8/8/8/R7/1R4K1 w - - 0 1")
    for i, p in enumerate(a["positions"]):
        n = 6 - (i + 1) // 2
        p["eval"] = {"cp": 1000, "mate": n, "wdl": [1000, 0, 0]}
        for line in p["lines"]:
            line.update(cp=1000, mate=n, wdl=[1000, 0, 0])
    a.update(classify.summarise(a["positions"], "white"))
    assert [lesson(a, i, "cs").point for i in (2, 4)] == ["Mat je dál vynucený, podle Stockfishe nejpozději za 4 tahy.",
                                                          "Mat je dál vynucený, podle Stockfishe nejpozději za 3 tahy."]
    assert lesson(a, 4, "en").point == "The mate is still forced: Stockfish mates in at most 3 more moves."


@pytest.mark.parametrize("fen, uci, cs, en", [
    # A knight fork through the king is the same check, not a second job.
    ("3q3k/8/8/4N3/8/8/8/6K1 w - - 0 1", "e5f7", "", ""),
    ("rnb1kbnr/pppp1ppp/8/4q3/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "g1f3",
     "Tah má dvě výhody najednou: napadá dámu na e5 a zároveň zapojuje do hry další figuru.",
     "The move does two jobs at once: it attacks the queen on e5 and brings a new piece into play."),
    ("1r2k3/8/8/8/1N6/8/8/3Q2K1 w - - 0 1", "d1a4",
     "Tah má dvě výhody najednou: dává šach a zároveň zachraňuje napadeného jezdce na b4.",
     "The move does two jobs at once: it gives check and saves the knight on b4, which was under attack."),
])
def test_two_jobs_name_distinct_verified_benefits(fen, uci, cs, en):
    board, move = chess.Board(fen), chess.Move.from_uci(uci)
    facts = insight.move_facts(board, move)
    assert techniques._jobs(board, move, facts, True, False) == cs
    assert techniques._jobs(board, move, facts, True, True) == en


def test_trade_verdict_needs_a_structural_effect_and_stockfish_agreement():
    doubled = [insight.Effect("doubled", chess.WHITE, files=(5,))]
    plain = "Soupeři zůstali zdvojení pěšci na sloupci f."
    assert positional.describe(doubled, chess.WHITE, False) == plain
    assert positional.describe(doubled, chess.WHITE, False, engine_gain=0.01) == plain
    assert positional.describe(doubled, chess.WHITE, False, engine_gain=0.05) == plain + " Výměna tedy prospěla tobě."
    mixed = doubled + [insight.Effect("development", chess.BLACK)]
    assert "prospěla" not in positional.describe(mixed, chess.WHITE, False, engine_gain=0.2)
    tempo = positional.describe([insight.Effect("tempo", chess.WHITE)], chess.WHITE, True, engine_gain=0.2)
    assert tempo == "Your opponent must deal with a check first, so you gain a tempo."


def _group():
    return formulate.group("m4", "move", "Jezdec na f3 napadá dámu na e5. Lepší bylo Jc3, protože kryje pěšce na e4.",
                           extra=["Tah Jf3 jsi zahrál ty."], must=[0, 1])


def test_facts_are_single_sentences_but_move_numbers_stay_whole():
    assert formulate.sentences("Dáma táhla na e5. Po 12. Jf3 přišla vidlička. Pak 13... Vd8 kryl. Konec!") == [
        "Dáma táhla na e5.", "Po 12. Jf3 přišla vidlička.", "Pak 13... Vd8 kryl.", "Konec!"]


@pytest.mark.parametrize("sentence, cited, problem", [
    ("Tvůj jezdec na f3 napadá dámu na e5.", ["C1", "F1"], None),
    ("Jezdec na f3 napadá dámu na e6.", ["F1"], "square not in cited facts: e6"),
    ("Jezdec na f3 váže dámu na e5.", ["F1"], "claim not in cited facts: pin"),
    ("Soupeřův jezdec na f3 napadá dámu na e5.", ["C1", "F1"], "side not in cited facts: opponent"),
    ("Jezdec na f3 napadá dámu, takže získáš 3 body.", ["F1"], "number not in cited facts: 3"),
    ("Jezdec na f3 napadá dámu na e5, protože je silný.", ["F1"], "claim not in cited facts: causal"),
    ("Jezdec na f3 napadá dámu na e5.", ["F9"], "unknown fact F9"),
    ("Jezdec na f3 napadá dámu na e5.", [], "no fact cited"),
    ("Jezdec na f3 napadá dámu a získáš body.", ["F1"], "claim not in cited facts: material"),
])
def test_every_formulated_sentence_is_grounded_in_the_facts_it_cites(sentence, cited, problem):
    problems = formulate.check(sentence, cited, _group())
    assert (problems == []) if problem is None else problem in problems


def test_points_count_as_material_only_with_a_number():
    g = formulate.group("m1", "move", "The knight on f3 attacks the queen on e5.", extra=["You played Nf3."])
    assert formulate.check("Up to that point, the knight on f3 attacks the queen on e5.", ["F1"], g) == []
    assert "claim not in cited facts: material" in formulate.check("The knight on f3 wins 3 points.", ["F1"], g)


def test_a_group_needs_its_required_facts_and_a_sentence_limit():
    g = _group()
    one = [{"t": "Tvůj jezdec na f3 napadá dámu na e5.", "f": ["C1", "F1"]}]
    text, problems = formulate.validate(one, g)
    assert text is None and problems == ["required facts not used: F2"]
    both = one + [{"t": "Lepší bylo Jc3, protože kryje pěšce na e4.", "f": ["F2"]}]
    assert formulate.validate(both, g) == ("Tvůj jezdec na f3 napadá dámu na e5. Lepší bylo Jc3, protože kryje pěšce na e4.", [])
    g.max_sentences = 1
    assert "too many sentences (2 > 1)" in formulate.validate(both, g)[1]


class ScriptedLLM:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    async def complete(self, system, prompt, **kwargs):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _answer(**groups):
    return json.dumps(groups, ensure_ascii=False)


def test_formulation_repairs_once_then_keeps_the_verified_template():
    good = [{"t": "Tvůj jezdec na f3 napadá dámu na e5.", "f": ["C1", "F1"]},
            {"t": "Lepší bylo Jc3, protože kryje pěšce na e4.", "f": ["F2"]}]
    bad = [{"t": "Jezdec na f3 váže dámu na e5.", "f": ["F1", "F2"]}]
    story = formulate.group("intro", "story", "Partie skončila remízou.")
    llm = ScriptedLLM(_answer(m4=bad, intro=[{"t": "Partie skončila remízou.", "f": ["F1"]}]), _answer(m4=good))
    out = asyncio.run(formulate.formulate(llm, [_group(), story], "cs"))
    assert out.formulated == {"m4", "intro"} and out.repaired == 1 and out.rejected == 1 and out.calls == 2
    repair = llm.prompts[1]
    assert '"m4"' in repair and '"intro"' not in repair.split("\n\n")[0] and "pin" in repair

    llm = ScriptedLLM(_answer(m4=bad), "not json")
    out = asyncio.run(formulate.formulate(llm, [_group()], "cs"))
    assert out.formulated == set() and out.texts["m4"] == _group().template and out.rejected == 2

    out = asyncio.run(formulate.formulate(ScriptedLLM(TimeoutError()), [_group()], "cs"))
    assert out.calls == 0 and out.texts == {"m4": _group().template}


SAMPLE_GAMES = [
    ("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Nxf7 Qxg2", "white"),
    ("d4 d5 Nf3 Nf6 e3 e6 Nc3 c5 Bd3 a6 e4 dxe4 Nxe4 Nxe4 Bxe4 cxd4 Qxd4 Qxd4 Nxd4", "black"),
    ("e4 e5 Nf3 Nc6 h3 Nf6 Nc3 Bb4 a3 h6 axb4 d5 d3 dxe4 dxe4 Nxb4", "black"),
    ("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7", "white"),
    ("e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6 Nxe5 Bxd1 Bxf7 Ke7 Nd5", "white"),
]
BANNED = ("nevidím", "don't see", "don’t see", "vzít krále", "sebrat krále", "take the king", "capture the king",
          "Je to rovná výměna.", "It is an even trade.")


@pytest.mark.parametrize("line, color", SAMPLE_GAMES)
def test_cards_never_use_banned_wording_and_lessons_stay_rare(line, color):
    _, a = study_data(line, color=color)
    for lang in ("cs", "en"):
        cards = [lesson(a, i, lang) for i in range(len(a["moves"]))]
        for card in cards:
            assert card.point and not any(b in card.point for b in BANNED), card.point
        habits = [c.habit for c in cards if c.habit]
        assert len(habits) == len(set(habits)) <= 3
