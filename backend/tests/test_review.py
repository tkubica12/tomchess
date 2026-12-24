import asyncio
import json
import math
import re
import time

import chess
import pytest

from tomchess.analysis.classify import CLASSES, WIN_K, ep, move_accuracy, summarise
from tomchess.analysis.evaluate import line_dict
from tomchess.coach import claims as C
from tomchess.coach import notation
from tomchess.coach.service import (CLASS_CZ, Coach, _before, _forced, _grade_claim, _mates, _move_label,
                                    _numbered)
from tomchess.engines.core import EvalLine
from tomchess.storage import MemoryRepository
from tomchess.analysis.recovery import QUEUED_STALE_MS
from tomchess.coach.validate import MOVE_NUMBER_TIGHT, Facts, check
from tomchess.coach.study import LEASE_MS
from tomchess.training.progress import XP

from .conftest import FRONTEND, Harness, make_settings

DRAW = [0, 1000, 0]


def cp_for(wdl):
    """Centipawns whose Lichess win% equals the WDL expected points, so tests can think in EP."""
    e = (wdl[0] + wdl[1] / 2) / 1000
    if e >= 0.9999 or e <= 0.0001:
        return 1000 if e > 0.5 else -1000
    return -math.log(1 / e - 1) / WIN_K


def pos(fen, wdl, lines=(), played=None, by="human"):
    board = chess.Board(fen)
    entry = {"ply": 0, "fen": fen, "turn": "white" if board.turn else "black",
             "eval": {"cp": cp_for(wdl), "mate": None, "wdl": list(wdl)}, "lines": []}
    for uci_line, line_wdl in lines:
        b = board.copy()
        san = []
        for uci in uci_line:
            san.append(b.san(chess.Move.from_uci(uci)))
            b.push_uci(uci)
        entry["lines"].append({"uci": uci_line[0], "san": san[0], "pv": list(uci_line), "pvSan": san, "cp": cp_for(line_wdl),
                               "mate": None, "wdl": list(line_wdl)})
    if played:
        entry["played"] = {"uci": played, "san": board.san(chess.Move.from_uci(played)), "by": by}
    return entry


def chain(*entries):
    for i, e in enumerate(entries):
        e["ply"] = i
    return list(entries)


ROOKS_W = "4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1"
ROOKS_AFTER_RA5 = "4k3/8/8/R2r4/8/8/8/4K3 b - - 1 1"


def test_hanging_rook_is_a_blunder_with_refutation_and_better_line():
    positions = chain(
        pos(ROOKS_W, DRAW, [(["a1a8", "e8e7"], DRAW), (["a1b1", "d5d1"], DRAW)], played="a1a5"),
        pos(ROOKS_AFTER_RA5, [0, 0, 1000], [(["d5a5", "e1d2"], [0, 0, 1000])]),
    )
    move = summarise(positions, "white")["moves"][0]
    assert move["cls"] == "blunder"
    assert move["loss"] == pytest.approx(0.4754, abs=1e-4)
    assert "hanging_piece" in move["reasons"]
    assert move["best"] == {"uci": "a1a8", "san": "Ra8+"}
    assert move["refutation"]["fen"] == ROOKS_AFTER_RA5 and move["refutation"]["moves"][0] == "d5a5"
    assert move["better"]["moves"] == ["a1a8", "e8e7"]
    assert move["accuracy"] < 20


def test_only_good_move_is_great_and_thresholds_grade_smaller_losses():
    after = "R3k3/8/8/3r4/8/8/8/4K3 b - - 1 1"
    great = chain(pos(ROOKS_W, [500, 500, 0], [(["a1a8", "e8e7"], [500, 500, 0]), (["a1b1"], DRAW)], played="a1a8"),
                  pos(after, [500, 500, 0]))
    assert summarise(great, "white")["moves"][0]["cls"] == "great"
    for after_wdl, expected in (([0, 900, 100], "inaccuracy"), ([0, 780, 220], "mistake"), ([0, 600, 400], "blunder"),
                                ([0, 940, 60], "good"), ([0, 980, 20], "excellent")):
        positions = chain(pos(ROOKS_W, DRAW, [(["a1a8", "e8e7"], DRAW)], played="a1b1"),
                          pos("4k3/8/8/3r4/8/8/8/1R2K3 b - - 1 1", after_wdl))
        assert summarise(positions, "white")["moves"][0]["cls"] == expected, after_wdl


def test_failing_to_punish_a_blunder_is_a_miss_and_becomes_a_key_moment():
    positions = chain(
        pos("4k3/8/8/3r4/8/8/8/R3K3 b - - 0 1", DRAW, [(["e8d8"], DRAW)], played="e8e7", by="bot"),
        pos("8/4k3/8/3r4/8/8/8/R3K3 w - - 1 2", [700, 300, 0], [(["a1a7", "e7e6"], [700, 300, 0])], played="a1a2"),
        pos("8/4k3/8/3r4/8/8/R7/4K3 b - - 2 2", [300, 600, 100]),
    )
    result = summarise(positions, "white")
    bot_move, my_move = result["moves"]
    assert bot_move["cls"] == "blunder"
    assert my_move["cls"] == "miss"
    assert result["keyMoments"] == [{"ply": 1, "kind": "missed", "cls": "miss"}]


def test_opening_theory_forced_moves_and_accuracy():
    start = chess.STARTING_FEN
    after_e4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    after_e5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    book = summarise(chain(pos(start, DRAW, [(["e2e4"], DRAW)], played="e2e4"),
                           pos(after_e4, DRAW, [(["e7e5"], DRAW)], played="e7e5", by="bot"),
                           pos(after_e5, DRAW)), "white")
    assert [m["cls"] for m in book["moves"]] == ["book", "book"]
    assert book["opening"]["eco"].startswith("C")

    forced_fen = "7k/5Q2/8/8/8/p7/8/K7 b - - 0 1"
    assert chess.Board(forced_fen).legal_moves.count() == 1
    forced = summarise(chain(pos(forced_fen, [1000, 0, 0], [(["a3a2"], [1000, 0, 0])], played="a3a2"),
                             pos("7k/5Q2/8/8/8/8/p7/K7 w - - 0 2", [1000, 0, 0])), "black")["moves"][0]
    assert forced["forced"] and forced["cls"] == "best" and forced["accuracy"] == 100.0

    assert move_accuracy(0.5, 0.5) == 100.0
    assert move_accuracy(0.6, 0.4) == pytest.approx(40.0, abs=0.2)


def test_czech_and_english_notation_are_both_understood():
    board = chess.Board()
    assert notation.find_move(board, "Proč ne Jf3?")[0] == chess.Move.from_uci("g1f3")
    assert notation.find_move(board, "a co Nc3")[0] == chess.Move.from_uci("b1c3")
    assert notation.find_move(board, "tah g1h3?")[0] == chess.Move.from_uci("g1h3")
    assert notation.find_move(board, "♘a3")[0] == chess.Move.from_uci("b1a3")
    assert notation.find_move(board, "Proč ne Sxf7?") == (None, "Sxf7")
    castle = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    assert notation.find_move(castle, "co 0-0-0?")[0] == chess.Move.from_uci("e1c1")
    promo = chess.Board("8/4P1k1/8/8/8/8/8/4K3 w - - 0 1")
    assert notation.find_move(promo, "e8D")[0] == chess.Move.from_uci("e7e8q")
    assert notation.to_czech("Nxf7+") == "Jxf7+" and notation.to_czech("e8=Q#") == "e8=D#"


def test_validator_drops_unverified_moves_and_claims():
    facts = Facts(moves={"Jf3", "Sc4", "e5", "Jxe5"}, endorsed={("e5", "")},
                  grades={("Sc4", ""): {"inaccuracy"}}, you=chess.WHITE)
    text = ("Zahrál jsi Jf3. Lepší bylo Nc3. Po Sc4 dáš mat. Získáš dámu. Ztratíš jezdce. "
            "Šance klesla na 62 %. Šance je 40 %. Pole f7 je slabé. Hraj d4. Příště zahraj Nf3.")
    checked = check(text, facts)
    assert checked.text == "Zahrál jsi Jf3. Příště zahraj Jf3."
    assert checked.dropped == 8
    assert [code for _fragment, code in checked.rejected] == ["move", "own_words", "own_words", "material", "number",
                                                               "number", "wording", "move"], "every rejection says why"
    numbered = check("Tahem **4. Jxe5** jsi hrál aktivně. Po 4… e5 hraj Sc4.\n\nPravidlo: kryj figury.", facts)
    assert numbered.text == "Tahem 4.\u00a0Jxe5 jsi hrál aktivně. Po 4…\u00a0e5 hraj Sc4.\n\nPravidlo: kryj figury."
    tight = check("Tah 3.Sc4 je nepřesný. Lepší bylo 3…e5.", facts)
    assert tight.text == "Tah 3.\u00a0Sc4 je nepřesný. Lepší bylo 3…\u00a0e5."
    assert MOVE_NUMBER_TIGHT.sub("#", "ztráta 2.5 bodu") == "ztráta 2.5 bodu"



def test_squares_named_as_squares_are_not_moves():
    board = chess.Board()
    assert notation.find_move(board, "Co hrozí na f7?") == (None, None)
    assert notation.find_move(board, "Proč ne e4?")[0] == chess.Move.from_uci("e2e4")
    assert notation.find_move(board, "Proč ne Jf7?") == (None, "Jf7")
    assert notation.find_move(board, "Je pole e4 důležité, nebo mám hrát d4?")[0] == chess.Move.from_uci("d2d4")


def test_validator_takes_signs_order_squares_and_material_from_the_verified_positions():
    only_e4 = Facts()
    only_e4.add_line(["e4"])
    assert check("Zahraj e4#.", only_e4).dropped == 1, "a mate sign needs a verified mate"
    assert check("Zahraj e4+.", only_e4).text == "Zahraj e4."

    italian = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    facts = Facts(you=chess.WHITE)
    facts.add_line(["Sxf7+", "Kxf7", "Jxe5+"], chess.Board(italian))
    assert check("Po Sxf7 Kxf7 Jxe5 máš zpátky pěšce.", facts).rejected[0][1] == "material", \
        "material is stated only by citing a verified claim"
    end = facts.texts["na konci varianty 4.\u00a0Sxf7+ … 5.\u00a0Jxe5+ má soupeř v materiálu asi o 1 bod víc"
                      " (1 bod ≈ 1 pěšec)"]
    assert check(f"Po Sxf7 Kxf7 Jxe5 hraješ aktivně. [{end}]", facts).text == (
        "Po Sxf7+ Kxf7 Jxe5+ hraješ aktivně. Na konci varianty 4.\u00a0Sxf7+ … 5.\u00a0Jxe5+ "
        "má soupeř v materiálu asi o 1 bod víc (1 bod ≈ 1 pěšec)."), "a claim ending the text gets its full stop"
    assert check("Hraj 4. Sxf7 4… Kxf7.", facts).text == "Hraj 4.\u00a0Sxf7+ 4…\u00a0Kxf7."
    assert check("Po Sxf7 Jxe5 vyhraješ.", facts).dropped == 1, "moves out of their verified order"
    assert check("Tvůj jezdec na f3 je aktivní.", facts).dropped == 0
    assert check("Jezdec na d4 je aktivní.", facts).rejected[0][1] == "piece_on", "no knight stands on d4"
    assert check("Soupeřův jezdec na f3 je aktivní.", facts).rejected[0][1] == "piece_on", "the f3 knight is yours"
    assert check("Jezdec na c6 kryje pěšce.", facts).rejected[0][1] == "defence"
    assert check("Získáš pěšce.", facts).dropped == 1


def test_english_text_gets_the_same_checks_and_english_notation():
    facts = Facts(moves={"Jf3", "Sc4", "e5", "Jxe5"}, you=chess.WHITE)
    text = ("You played Nf3. Nc3 was better. After Bc4 you deliver mate. You win the queen. You lose a knight. "
            "Your outlook fell to 62 %. It is 40 %. The f7 square is weak. Play d4. Next time play Jf3.")
    checked = check(text, facts, "en")
    assert checked.text == "You played Nf3. Next time play Nf3."
    assert checked.dropped == 8
    assert check("Bc4 is checkmate.", facts, "en").dropped == 1
    assert check("Then you get mated.", facts, "en").dropped == 1
    assert check("Získáš dámu.", facts, "en").dropped == 1, "a Czech claim is checked in an English text too"
    assert check("The material is level.", facts, "en").dropped == 1, "material only as a cited claim"
    assert check("Zahrál jsi Nf3.", facts).text == "Zahrál jsi Jf3."

    italian = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    line = Facts(you=chess.WHITE)
    line.add_line(["Sxf7+", "Kxf7", "Jxe5+"], chess.Board(italian))
    assert check("5. Jxe5 takes a pawn.", line, "en").text == "5.\u00a0Nxe5+ takes a pawn."
    assert check("5. Nxe5 takes a knight.", line, "en").rejected[0][1] == "deed"
    assert check("After Bxf7 Kxf7 Nxe5 you get the pawn back.", line, "en").rejected[0][1] == "material"
    assert check("Your knight on f3 is active.", line, "en").dropped == 0
    assert check("The knight on d4 is active.", line, "en").rejected[0][1] == "piece_on"
    assert check("The knight on c6 defends the pawn.", line, "en").rejected[0][1] == "defence"
    assert check("You win a pawn.", line, "en").dropped == 1
    assert check("4. Bxf7 wins a pawn.", line, "en").rejected[0][1] == "deed", \
        "the bishop is lost for it by the end of the verified line"


SICILIAN = "rnbqkbnr/pp1ppppp/8/2p5/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2"  # 1. e4 c5 2. d4, Black to move


class ScriptedEngines:
    """Stockfish-like lines for chosen positions, scores from White's side."""

    def __init__(self, lines):
        self.lines = lines

    async def quick_eval(self, board, multipv=2, time_s=0.25, root_moves=None):
        key = (board.fen(), root_moves[0].uci() if root_moves else None)
        return [EvalLine(pv=pv, cp=cp, mate=None, wdl=(0, 1000, 0)) for pv, cp in self.lines.get(key, [])][:multipv]


class Replies:
    """The model's answers in order; the last one repeats."""

    enabled = True

    def __init__(self, *texts):
        self.texts = list(texts)
        self.prompts: list[str] = []
        self.systems: list[str] = []

    async def complete(self, instructions, prompt, tier="main", max_output_tokens=1500, effort="low", **_kw):
        self.prompts.append(prompt)
        self.systems.append(instructions)
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]


def move_prose(board, uci, grade, lines, llm, lang, engines=None):
    """The model's checked prose about the move ``uci`` from the facts of its quick lines (best first, the
    played move's own line last); ``text`` is None when no attempt passed the check."""
    move = chess.Move.from_uci(uci)
    best, *_others, same = lines
    played_cz = notation.to_czech(board.san(move))
    facts = Facts(you=board.turn, topic=(board.fen(), uci))
    facts.root(board, _before(board, move), full=False)
    facts.add_line([played_cz], board, detail=True)
    data = {"zahranýTah": {"tah": _move_label(board, played_cz), "známka": CLASS_CZ[grade],
                           "hráčHraje": "bílými" if board.turn == chess.WHITE else "černými"}}
    facts.grade(played_cz, grade, board)
    _grade_claim(facts, board, move, CLASS_CZ[grade])
    reply = notation.czech_line(board, same["pv"][:3])
    facts.add_line(reply, board, endorse_from=1)
    if len(reply) > 1:
        data["zahranýTah"]["pravděpodobnéPokračování"] = _numbered(board, reply)
    if best["uci"] != uci:
        better = notation.czech_line(board, best["pv"][:3])
        facts.add_line(better, board, endorse_from=0)
        data["lepšíTah"] = _numbered(board, better[:1])
        facts.add_claim(f"lepší bylo {data['lepšíTah']}", f"{notation.english_text(data['lepšíTah'])} was better")
        data["lepšíPokračování"] = _numbered(board, better)
        for peer in lines[1:-1]:
            alt = notation.czech_line(board, peer["pv"][:1])
            facts.add_line(alt, board, endorse_from=0)
            data["stejněDobrýJeTaké"] = _numbered(board, alt)
            options = [C.label(board, chess.Move.from_uci(ln["uci"])) for ln in (best, peer)]
            facts.add_claim(f"lepší byly jiné tahy, například {options[0]} nebo {options[1]}",
                            f"other moves were better, for example {notation.english_text(options[0])} or "
                            f"{notation.english_text(options[1])}")
    _mates(facts, board, [best, same])
    _forced(facts, board, lines[:-1])
    coach = Coach(MemoryRepository(), llm, engines, make_settings())
    text = asyncio.run(coach._answer("ask", data, facts, "fast", 300, lang, retries=1))
    return {"text": text, "prompts": llm.prompts}


def comment_on_nc6(replies, lang, d5_after_e6=40):
    """Prose about 2… Nc6: 2… cxd4 is best, 2… e6 as good, and the engine's reply to 2… e6 is 3. d5."""
    board = chess.Board(SICILIAN)
    after_e6 = board.copy()
    after_e6.push_san("e6")
    engines = ScriptedEngines({
        (after_e6.fen(), None): [(["d4d5", "e6d5"], 40)] if d5_after_e6 == 40 else [(["g1f3", "d7d5"], 40)],
        (after_e6.fen(), "d4d5"): [(["d4d5", "e6d5"], d5_after_e6)]})
    lines = [line_dict(board, EvalLine(pv=pv, cp=cp, mate=None, wdl=(0, 1000, 0)))
             for pv, cp in ((["c5d4", "g1f3", "b8c6"], 30), (["e7e6", "g1f3"], 40), (["b8c6", "d4d5", "c6e5"], 120))]
    llm = Replies(*([replies] if isinstance(replies, str) else replies))
    return move_prose(board, "b8c6", "inaccuracy", lines, llm, lang, engines)


def test_a_move_claimed_to_prevent_another_must_make_it_impossible_or_clearly_worse():
    # EN-01: after 2… e6 the push 3. d5 stays legal and is the engine's first choice; only 2… cxd4 removes it.
    plain = lambda text: text.replace("\u00a0", " ")  # noqa: E731
    fixed_en = "2… Nc6 lets White push 3. d5 and chase your knight. 2… cxd4 or 2… e6 was better."
    english = comment_on_nc6(["2… Nc6 lets White push 3. d5 and chase your knight. "
                              "2… cxd4 or 2… e6 was better; both avoid that push.", fixed_en], "en")
    assert plain(english["text"]) == fixed_en, "the claim is sent back and the answer written again, not cut"
    assert "both avoid that push" in english["prompts"][1] and "prevents or allows" in english["prompts"][1]
    fixed_cs = "2… Jc6 pustí bílého do 3. d5 a ten vyžene jezdce. Lepší bylo 2… cxd4 nebo 2… e6."
    czech = comment_on_nc6(["2… Jc6 pustí bílého do 3. d5 a ten vyžene jezdce. "
                            "Lepší bylo 2… cxd4 nebo 2… e6, oba tahy tomu postupu zabrání.", fixed_cs], "cs")
    assert plain(czech["text"]) == fixed_cs
    assert "zabrání" in czech["prompts"][1] and "něčemu zabrání nebo něco dovolí" in czech["prompts"][1]

    true_en = "2… Nc6 lets White push 3. d5. Only 2… cxd4 avoids that push. Only 2… cxd4 takes the pawn on d4."
    first_try = comment_on_nc6(true_en, "en")
    assert plain(first_try["text"]) == true_en and len(first_try["prompts"]) == 1
    true_cs = "2… Jc6 pustí bílého do 3. d5. Postupu 3. d5 zabrání jen 2… cxd4. Pěšce na d4 odstraní jen 2… cxd4."
    assert plain(comment_on_nc6(true_cs, "cs")["text"]) == true_cs

    # Wrong both times: no fragment reaches the player (the caller answers from the facts alone).
    wrong = comment_on_nc6("2… Nc6 lets White push 3. d5. 2… e6 takes the pawn. 2… e6 avoids 3. d5. "
                           "3. d5 attacks your bishop. 2… Nc6 was best.", "en")
    assert wrong["text"] is None
    retry = plain(wrong["prompts"][1])
    for fragment in ("2… e6 takes the pawn", "2… e6 avoids 3. d5", "3. d5 attacks your bishop", "2… Nc6 was best"):
        assert fragment in retry, fragment
    wrong_cs = comment_on_nc6("2… Jc6 pustí bílého do 3. d5. Pěšce odstraní 2… e6. Po 2… e6 už 3. d5 není možné. "
                              "2… cxd4 je chyba. Místo 2… cxd4 bylo lepší 2… Jc6.", "cs")
    assert wrong_cs["text"] is None and len(wrong_cs["prompts"]) == 2

    # When the engine finds the push clearly worse after 2… e6, the same claim holds.
    held = comment_on_nc6("2… cxd4 or 2… e6 was better; both avoid that push.", "en", d5_after_e6=-150)
    assert held["text"] is None, "without the push named earlier there is nothing to check"
    held = comment_on_nc6("2… Nc6 lets White push 3. d5. 2… cxd4 or 2… e6 was better; both avoid that push.", "en",
                          d5_after_e6=-150)
    assert held["text"].endswith("both avoid that push.")


def test_english_questions_name_squares_and_moves():
    board = chess.Board()
    assert notation.find_move(board, "What's the threat on f7?") == (None, None)
    assert notation.find_move(board, "Why not Nf3?")[0] == chess.Move.from_uci("g1f3")
    assert notation.find_move(board, "Is the e4 square important, or should I play d4?")[0] == \
        chess.Move.from_uci("d2d4")
    assert notation.in_language("Jxe5+", "en") == "Nxe5+" and notation.in_language("e8=D#", "en") == "e8=Q#"
    assert notation.english_text("Po Sc4 a O-O hraj Dh5.") == "Po Bc4 a O-O hraj Qh5."

class FakeLLM:
    enabled = True

    def __init__(self):
        self.replies: list = []
        self.calls: list[dict] = []
        self.down = False

    async def complete(self, instructions, prompt, tier="main", max_output_tokens=1500, effort="low", **_kw):
        self.calls.append({"tier": tier, "prompt": prompt})
        if self.down:
            raise RuntimeError("model down")
        if prompt.startswith("{"):
            return json.dumps(echo_formulation(prompt))
        reply = self.replies.pop(0) if self.replies else "Dobrý tah."
        return reply(prompt) if callable(reply) else reply

    async def close(self):
        return None


def echo_formulation(prompt: str) -> dict:
    """A grounded answer to a formulation request: the template facts themselves, merged to fit the limit."""
    data = json.loads(prompt.split("\n\n")[0])
    answer = {}
    for key, group in data.items():
        facts = [(fid, text) for fid, text in group["facts"].items() if fid.startswith("F")]
        size = -(-len(facts) // group["max_sentences"])
        chunks = [facts[i:i + size] for i in range(0, len(facts), size)]
        answer[key] = [{"t": " ".join(t for _, t in chunk), "f": [fid for fid, _ in chunk]} for chunk in chunks]
    return answer


@pytest.fixture
def coached():
    llm = FakeLLM()
    h = Harness(settings=make_settings(llm_daily_limit=3), llm=llm)
    h.llm = llm
    h.login()
    yield h
    h.close()


def finished_game(h):
    game = h.new_game()
    state = h.wait_bot(h.move(game, "e2e4").json())
    state = h.wait_bot(h.move(state, "d2d4").json())
    resigned = h.post(f"/api/games/{game['id']}/resign", {"requestId": "resign-0001"})
    assert resigned.status_code == 200
    deadline = time.time() + 10
    while time.time() < deadline:
        body = h.client.get(f"/api/games/{game['id']}/analysis").json()
        if body["analysis"] and body["analysis"]["coach"]["status"] not in ("pending", "missing"):
            return body
        time.sleep(0.05)
    raise AssertionError("analysis did not finish")


def test_finished_game_gets_full_review_automatically(coached):
    body = finished_game(coached)
    analysis = body["analysis"]
    assert body["status"] == "done"
    assert len(analysis["positions"]) == 5 and len(analysis["moves"]) == 4
    assert all(m["cls"] in CLASSES for m in analysis["moves"])
    assert analysis["moves"][0]["mine"]["moves"][:2] == [body["game"]["moves"][0]["uci"], body["game"]["moves"][1]["uci"]]
    assert "human" in analysis["positions"][0] and "human" not in analysis["positions"][1]
    assert analysis["accuracy"]["white"] is not None
    review = analysis["coach"]
    assert review["lang"] == "cs" and review["status"] == "done"
    assert "Partii jsi vzdal." in review["summary"]["text"] and "Pro příště" in review["summary"]["text"]
    assert "0" in review["moments"] and "střed" in review["moments"]["0"]["text"]
    assert "userId" not in analysis
    heartbeat = coached.post("/api/heartbeat", {"kind": "analysis", "id": body["game"]["id"]}).json()
    assert heartbeat["continue"] is True


def test_prepared_explanations_are_one_level_and_cache_hits_even_for_old_clients(coached):
    body = finished_game(coached)
    gid = body["game"]["id"]
    prepared = body["analysis"]["coach"]["moments"]["0"]
    calls = len(coached.llm.calls)
    for payload in ({"ply": 0}, {"ply": 0, "more": True}):
        assert coached.post(f"/api/games/{gid}/coach/explain", payload).json() == prepared
    assert len(coached.llm.calls) == calls


def test_questions_are_answered_from_engine_calculation(coached):
    gid = finished_game(coached)["game"]["id"]
    coached.llm.replies = ["Po Jf3 je pozice v pořádku. Dh5 by nefungovalo.", "Po Jf3 je pozice v pořádku."]
    answer = coached.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": [], "question": "Proč ne Jf3?"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["checked"] == {"san": "Nf3", "uci": "g1f3", "legal": True}
    assert body["answer"]["text"].startswith("1.\u00a0Jf3: stejně dobrý jako nejlepší.")
    assert "tvůj jezdec poprvé zapojuje do hry" in body["answer"]["text"] and "možnéDůvody" in coached.llm.calls[-1]["prompt"]
    assert "dotazovanýTah" in coached.llm.calls[-1]["prompt"]
    assert body["answer"]["variants"][0]["moves"][0] == "g1f3"

    coached.llm.replies = ["Tah a3 je tu nejlepší."]
    best = coached.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": [], "question": "A co a3?"}).json()
    prompt = coached.llm.calls[-1]["prompt"]
    assert "nejlepší tah podle enginu" in prompt and prompt.count("vyhlídkyTáhnoucího%") == 2
    assert [v["id"] for v in best["answer"]["variants"]] == ["ask-best"]

    calls = len(coached.llm.calls)
    illegal = coached.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": [], "question": "Proč ne Sxf7?"})
    assert illegal.json()["checked"] == {"text": "Sxf7", "legal": False}
    assert len(coached.llm.calls) == calls

    branch = coached.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": ["e2e5"], "question": "A teď?"})
    assert branch.status_code == 422


def test_analysis_board_and_try_again_keep_the_original(coached):
    body = finished_game(coached)
    gid = body["game"]["id"]
    evaluated = coached.post(f"/api/games/{gid}/evaluate", {"ply": 0, "moves": ["e2e4", "e7e5"]})
    assert evaluated.status_code == 200
    assert evaluated.json()["fen"].startswith("rnbqkbnr/pppp1ppp/8/4p3/4P3/")
    assert evaluated.json()["lines"]
    assert coached.post(f"/api/games/{gid}/evaluate", {"ply": 0, "moves": ["e2e5"]}).status_code == 422

    tried = coached.post(f"/api/games/{gid}/try", {"ply": 0, "uci": "g1f3"})
    assert tried.status_code == 200
    assert set(tried.json()) >= {"accepted", "cls", "best", "line"}
    assert tried.json()["hinted"] is False

    hint = coached.post(f"/api/games/{gid}/hint", {"ply": 0, "level": 2})
    assert hint.status_code == 200, hint.text
    assert hint.json()["level"] == 2 and hint.json()["square"] and hint.json()["text"].startswith("Zamysli se nad")
    assert coached.post(f"/api/games/{gid}/hint", {"ply": 999}).status_code == 422
    best = tried.json()["best"]["uci"]
    helped = coached.post(f"/api/games/{gid}/try", {"ply": 0, "uci": best}).json()
    assert helped["accepted"] and helped["hinted"]


def test_alternative_game_bot_answers_from_any_review_position_and_stores_nothing(coached):
    body = finished_game(coached)
    gid = body["game"]["id"]
    assert body["branchOpponent"]["id"] == "maia-800"
    before = coached.client.get("/api/games").json()["games"]

    coached.fake.scripted = ["b8c6"]
    reply = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": ["g1f3"]})
    assert reply.status_code == 200, reply.text
    assert reply.json() == {"uci": "b8c6", "san": "Nc6", "gameOver": None,
                            "fen": "r1bqkbnr/pppppppp/2n5/8/8/5N2/PPPPPPPP/RNBQKB1R w KQkq - 2 2"}

    # "What if the opponent had played …": the player moves the bot's piece, then plays on and the bot answers.
    assert coached.post(f"/api/games/{gid}/branch/reply", {"ply": 1, "moves": ["e7e5"]}).json()["error"] == "not_bot_turn"
    answered = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 1, "moves": ["e7e5", "g1f3"]})
    assert answered.status_code == 200 and answered.json()["fen"].split(" ")[1] == "w"

    assert coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": ["e2e5"]}).json()["error"] == "invalid_branch"
    mated = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": ["f2f3", "e7e5", "g2g4", "d8h4"]})
    assert mated.status_code == 422 and mated.json()["error"] == "game_over_position"
    coached.fake.fail_count = 1
    failed = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": ["g1f3"]})
    assert failed.status_code == 503 and failed.json()["error"] == "bot_error"

    assert coached.client.get("/api/games").json()["games"] == before
    assert coached.client.get("/api/games/active").json()["game"] is None
    assert coached.client.get(f"/api/games/{gid}").json()["moves"] == body["game"]["moves"]


def test_alternative_game_reports_automatic_draw_before_or_after_the_reply(coached):
    gid = finished_game(coached)["game"]["id"]
    moves = ["g1f3", "g8f6", "f3g1", "f6g8"] * 4
    coached.fake.scripted = [moves[-1]]
    reply = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": moves[:-1]})
    assert reply.status_code == 200 and reply.json()["gameOver"] == "fivefold_repetition"
    ended = coached.post(f"/api/games/{gid}/branch/reply", {"ply": 0, "moves": moves})
    assert ended.status_code == 422 and ended.json() == {"error": "game_over_position", "gameOver": "fivefold_repetition"}
    assert coached.post(f"/api/games/{gid}/evaluate", {"ply": 0, "moves": moves}).json()["gameOver"] == "fivefold_repetition"


def test_review_questions_accept_the_full_input_length(coached):
    path = f"/api/games/{finished_game(coached)['game']['id']}/coach/ask"
    for length in (301, 400, 401):
        question = "Proč ne Sxf7?".ljust(length, "?")
        res = coached.post(path, {"ply": 0, "question": question})
        if length > 400:
            assert res.status_code == 422
        else:
            assert res.status_code == 200 and res.json()["question"] == question


def test_alternative_game_keeps_playing_and_coaching_past_200_plies(coached):
    from tomchess.review import MAX_BRANCH_MOVES

    base = f"/api/games/{finished_game(coached)['game']['id']}"
    cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
    # Three knight cycles between pawn moves avoid both fivefold repetition and the 75-move rule.
    moves = []
    for rank in (2, 3):
        for file in "abcdegh":
            moves += cycle * 3 + [f"{file}{rank}{file}{rank+1}", f"{file}{9-rank}{file}{8-rank}"]
    moves += cycle
    assert len(moves) == 200
    assert coached.post(f"{base}/evaluate", {"ply": 0, "moves": moves}).json()["gameOver"] is None
    moves.append("g1f3")
    coached.fake.scripted = ["g8f6"]
    reply = coached.post(f"{base}/branch/reply", {"ply": 0, "moves": moves})
    assert reply.status_code == 200 and reply.json()["uci"] == "g8f6"
    moves.append(reply.json()["uci"])
    context = {"ply": 0, "moves": moves}
    for path in ("evaluate", "branch/comment", "coach/ask"):
        payload = {**context, "at": 200, "question": "Jak pokračovat?"}
        result = coached.post(f"{base}/{path}", payload)
        assert result.status_code == 200, result.text
        if path == "branch/comment":
            assert result.json()["uci"] == "g1f3" and result.json()["ply"] == 200
        if path == "coach/ask":
            assert result.json()["moves"] == moves
    oversized = {"ply": 0, "moves": ["g1f3"] * (MAX_BRANCH_MOVES + 1)}
    assert coached.post(f"{base}/evaluate", oversized).json()["detail"][0]["type"] == "too_long"


def test_alternative_game_bot_keeps_the_games_level_and_an_import_gets_the_nearest_maia():
    from tomchess.review import branch_opponent

    played = {"mode": "training", "opponent": {"id": "maia-1300-t07", "engine": "maia", "selfElo": 1300, "oppoElo": 800,
                                               "temperature": 0.7, "topP": 0.9}}
    assert branch_opponent(played) is played["opponent"]
    older = {"mode": "rated", "opponent": {"id": "maia-1000", "engine": "maia", "label": "Výzva"}}
    assert branch_opponent(older)["id"] == "maia-800"
    imported = {"mode": "imported", "opponent": {"id": "chesscom", "engine": "human", "rating": 950}}
    assert branch_opponent(imported)["id"] == "maia-1300-t07"
    assert branch_opponent({**imported, "opponent": {"id": "chesscom", "engine": "human", "rating": 2400}})["id"] == "maia-2500-t03"
    assert branch_opponent({**imported, "opponent": {"id": "chesscom", "engine": "human", "rating": None}})["id"] == "maia-800"


def test_alternative_game_grades_the_players_moves_on_the_reviews_own_values(coached):
    body = finished_game(coached)
    gid = body["game"]["id"]
    user_id, _ = next(key for key in coached.repo._items if key[1] == f"analysis:{gid}")
    calls = len(coached.llm.calls)
    graded = coached.post(f"/api/games/{gid}/branch/comment", {"ply": 2, "moves": ["g1f3", "b8c6"], "at": 0})
    assert graded.status_code == 200, graded.text
    first = graded.json()
    assert (first["ply"], first["uci"], first["san"], first["tier"]) == (0, "g1f3", "Nf3", "engine")
    assert first["cls"] is not None and len(coached.llm.calls) == calls
    silent = coached.post(f"/api/games/{gid}/branch/comment",
                          {"ply": 2, "moves": ["g1f3", "b8c6"], "at": 0, "comments": False}).json()
    assert silent["text"] == "" and "prompt" not in silent
    assert coached.post(f"/api/games/{gid}/branch/comment",
                        {"ply": 2, "moves": ["g1f3", "b8c6"], "at": 1}).json()["error"] == "invalid_ply"
    assert coached.post(f"/api/games/{gid}/branch/comment", {"ply": 2, "moves": ["g1f3"], "at": 1}).status_code == 422

    # The review said the first move lost a lot: the confirmed grade of the same move in an alternative game agrees,
    # because the branch point keeps the review's values instead of a search of its own.
    doc, etag = asyncio.run(coached.repo.get(user_id, f"analysis:{gid}"))
    start = doc["positions"][0]
    start["lines"] = [{**start["lines"][0], "uci": "e2e4", "san": "e4", "pv": ["e2e4"], "pvSan": ["e4"],
                       "cp": 40, "mate": None, "wdl": [100, 850, 50]},
                      {**start["lines"][0], "uci": "g2g4", "san": "g4", "pv": ["g2g4"], "pvSan": ["g4"],
                       "cp": -400, "mate": None, "wdl": [0, 50, 950]}]
    start["eval"] = {"cp": 40, "mate": None, "wdl": [100, 850, 50]}
    asyncio.run(coached.repo.replace(doc, etag))
    confirmed = coached.post(f"/api/games/{gid}/branch/comment",
                             {"ply": 0, "moves": ["g2g4"], "at": 0, "confirm": True}).json()
    assert confirmed["final"] is True and confirmed["cls"] in ("mistake", "blunder")

    assert asyncio.run(coached.repo.get(user_id, f"comments:{gid}")) is None
    stored, _ = asyncio.run(coached.repo.get(user_id, f"branchcomments:{gid}"))
    assert stored["type"] == "comments" and stored["items"]
    assert coached.client.get(f"/api/games/{gid}/analysis").json()["analysis"]["moves"] == body["analysis"]["moves"]


def test_no_evaluation_or_advice_during_a_rated_game_and_limits(coached):
    gid = finished_game(coached)["game"]["id"]
    live = coached.new_game()
    assert coached.client.get(f"/api/games/{gid}/analysis").json()["error"] == "rated_game_in_progress"
    for path, payload in (("evaluate", {"ply": 0, "moves": []}), ("try", {"ply": 0, "uci": "e2e4"}),
                          ("coach/review", {}), ("coach/explain", {"ply": 0}),
                          ("coach/ask", {"ply": 0, "question": "Proč ne Jf3?"}),
                          ("branch/reply", {"ply": 0, "moves": ["g1f3"]}),
                          ("branch/comment", {"ply": 0, "moves": ["g1f3"], "at": 0})):
        refused = coached.post(f"/api/games/{gid}/{path}", payload)
        assert refused.status_code == 409 and refused.json()["error"] == "rated_game_in_progress", path
    assert coached.post(f"/api/games/{live['id']}/abort").status_code == 200

    coached.llm.down = True
    question = {"ply": 0, "question": "Proč ne Jf3?"}
    down = coached.post(f"/api/games/{gid}/coach/ask", question)
    # A model outage still answers from the engine's verified facts and says honestly that more can come later.
    text = down.json()["answer"]["text"]
    assert down.status_code == 200 and "Jf3" in text and "zkus se za chvíli zeptat znovu" in text, text
    assert "neumím" not in text
    assert coached.client.get(f"/api/games/{gid}/analysis").json()["analysis"]["moves"]
    coached.llm.down = False
    codes = [coached.post(f"/api/games/{gid}/coach/ask", question).status_code for _ in range(3)]
    assert codes[-1] == 429 and codes.count(200) >= 1


def test_grading_uses_the_lichess_win_curve_not_steep_engine_wdl():
    # 1. e4 d6 2. Jf3 Sg4: Stockfish +0.95 for d4, +0.24 after 3. a3. Engine WDL would call a3 a blunder.
    best = {"cp": 95, "mate": None, "wdl": [445, 545, 10]}
    a3 = {"cp": 24, "mate": None, "wdl": [40, 950, 10]}
    loss = ep(best, "white") - ep(a3, "white")
    assert 0.05 <= loss < 0.10
    assert ep({"cp": None, "mate": 3, "wdl": [1000, 0, 0]}, "black") == 0.0
    assert ep({"cp": None, "mate": 0, "wdl": [0, 0, 1000]}, "white") == 0.0


def test_material_change_waits_for_the_recapture():
    from tomchess.analysis.motifs import settled_change
    board = chess.Board()
    for uci in ("e2e4", "d7d6", "g1f3", "c8g4"):
        board.push_uci(uci)
    # 3. a3 c5 4. h3 Sxf3 5. Dxf3: bishop for knight is an even trade.
    assert settled_change(board, ["a2a3", "c7c5", "h2h3", "g4f3", "d1f3", "a7a6"], chess.WHITE) == 0
    rook = chess.Board("4k3/8/8/3r4/8/8/8/3RK3 w - - 0 1")
    assert settled_change(rook, ["d1d5", "e8e7"], chess.WHITE) == 5
    assert settled_change(rook, ["e1e2", "d5d1"], chess.WHITE) == 0



def wait_review(h, gid, done=lambda body: body["analysis"] is not None):
    deadline = time.time() + 10
    while time.time() < deadline:
        body = h.client.get(f"/api/games/{gid}/analysis").json()
        if done(body):
            return body
        time.sleep(0.05)
    raise AssertionError("analysis did not finish")


def test_failed_enqueue_still_settles_the_game_and_the_lost_analysis_is_sent_again(player):
    h = player
    send = h.queue.send

    async def queue_down(_body):
        raise RuntimeError("queue down")

    h.queue.send = queue_down
    game = h.new_game()
    h.wait_bot(h.move(game, "e2e4").json())
    assert h.post(f"/api/games/{game['id']}/resign", {"requestId": "resign-0001"}).status_code == 200
    gid = game["id"]
    assert h.client.get(f"/api/games/{gid}/analysis").json()["status"] == "queued"
    assert h.client.get("/api/profile").json()["ratings"][0]["games"] == 1
    assert h.client.get("/api/progress").json()["xp"] == 10

    h.queue.send = send
    early = h.post(f"/api/games/{gid}/analyse")
    assert early.status_code == 202 and early.json()["status"]["status"] == "queued" and h.queue.sent == []

    h.clock.advance(QUEUED_STALE_MS)
    assert h.post(f"/api/games/{gid}/analyse").json()["status"]["reason"] == "retry"
    assert len(h.queue.sent) == 1
    h.client.get(f"/api/games/{gid}/analysis")
    assert len(h.queue.sent) == 1, "a fresh retry is not sent twice"
    done = wait_review(h, gid)
    assert done["status"] == "done"
    assert h.client.get("/api/profile").json()["ratings"][0]["games"] == 1
    assert h.client.get("/api/progress").json()["xp"] == 10 + XP["review"], "the game XP counted once"


def test_redelivery_completes_a_pending_coach_review_without_analysing_again(coached):
    import asyncio

    h = coached
    body = finished_game(h)
    gid, revision = body["game"]["id"], body["game"]["revision"]
    created = body["analysis"]["createdAt"]
    xp = h.client.get("/api/progress").json()["xp"]

    study, = asyncio.run(h.repo.query("sub-player", "study"))
    asyncio.run(h.repo.delete("sub-player", study["id"]))

    calls = len(h.llm.calls)
    h.clock.advance(1000)
    h.client.portal.call(h.queue.send, {"kind": "analysis", "userId": "sub-player", "gameId": gid, "revision": revision})
    after = wait_review(h, gid, lambda b: b["analysis"]["coach"]["status"] == "done")
    assert after["analysis"]["coach"]["status"] == "done"
    assert after["analysis"]["createdAt"] == created, "the engine analysis was reused"
    assert len(h.llm.calls) == calls + 1
    assert h.client.get("/api/progress").json()["xp"] == xp

    study["locks"]["review"] = {"at": h.clock(), "owner": "lost"}
    del study["summary"]
    asyncio.run(h.repo.upsert(study))
    assert h.post(f"/api/games/{gid}/coach/review").json()["status"] == "pending"
    assert len(h.llm.calls) == calls + 1
    h.clock.advance(LEASE_MS)
    assert h.post(f"/api/games/{gid}/coach/review").json()["status"] == "pending"
    assert h.client.get(f"/api/games/{gid}/analysis").json()["analysis"]["coach"]["status"] == "done"
    assert len(h.llm.calls) == calls + 2, "only the lost summary is formulated again"

CZECH_LETTERS = re.compile("[áčďéěíňóřšťúůýž]", re.IGNORECASE)


def set_language(h, language):
    resp = h.client.put("/api/me/settings", json={"language": language},
                        headers={"X-CSRF-Token": h.csrf, "Origin": FRONTEND})
    assert resp.status_code == 200, resp.text


def test_english_account_gets_english_coach_and_keeps_each_language_apart(coached):
    h = coached
    gid = finished_game(h)["game"]["id"]
    set_language(h, "en")

    coach = h.client.get(f"/api/games/{gid}/analysis").json()["analysis"]["coach"]
    assert coach["status"] == "missing" and "centre" in coach["moments"]["0"]["text"] and "summary" not in coach
    calls = len(h.llm.calls)
    assert h.post(f"/api/games/{gid}/coach/review").json()["status"] == "pending"
    assert not CZECH_LETTERS.search(h.llm.calls[-1]["prompt"]), h.llm.calls[-1]["prompt"]
    analysis = h.client.get(f"/api/games/{gid}/analysis").json()["analysis"]
    assert analysis["coach"]["lang"] == "en" and "coachByLang" not in analysis
    assert "You resigned." in analysis["coach"]["summary"]["text"]
    assert h.post(f"/api/games/{gid}/coach/review").json()["lang"] == "en"
    assert len(h.llm.calls) == calls + 1, "a summary is generated once per language"

    explained = h.post(f"/api/games/{gid}/coach/explain", {"ply": 0}).json()
    assert "centre" in explained["text"] and len(h.llm.calls) == calls + 1
    prompt = h.llm.calls[-1]["prompt"]
    assert "You resigned." in prompt and '"kind":"story"' in prompt
    assert not CZECH_LETTERS.search(prompt), prompt

    h.llm.replies = ["After Nf3 the position is fine. Qh5 would not work.", "After Nf3 the position is fine."]
    answer = h.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": [], "question": "Why not Jf3?"}).json()
    assert answer["checked"]["san"] == "Nf3" and "develops your knight for the first time" in answer["answer"]["text"]
    assert "possibleReasons" in h.llm.calls[-1]["prompt"]
    assert "askedMove" in h.llm.calls[-1]["prompt"]
    illegal = h.post(f"/api/games/{gid}/coach/ask", {"ply": 0, "moves": [], "question": "Why not Bxf7?"}).json()
    assert illegal["answer"]["text"] == "Bxf7 cannot be played in this position."

    set_language(h, "cs")
    analysis = h.client.get(f"/api/games/{gid}/analysis").json()["analysis"]
    assert "Partii jsi vzdal." in analysis["coach"]["summary"]["text"]
    calls = len(h.llm.calls)
    czech = h.post(f"/api/games/{gid}/coach/explain", {"ply": 0}).json()
    assert "střed" in czech["text"] and len(h.llm.calls) == calls


def test_new_game_is_reviewed_in_the_account_language(coached):
    set_language(coached, "en")
    coach = finished_game(coached)["analysis"]["coach"]
    assert coach["lang"] == "en" and "You resigned." in coach["summary"]["text"]
