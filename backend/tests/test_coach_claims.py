"""Verified claims (LLM-3): the coach audit's errors, cut answers and misread questions, in Czech and English.

Every chess fact reaches the player either as a claim computed by code from the position it is about, or as a
statement about a named move that the validator replays on the board. Anything else is sent back to the model with
the reasons, and when that fails too the player gets a short answer built from the verified claims alone.
"""

import asyncio
import json
import random
import re

import chess

from tomchess.analysis.classify import summarise
from tomchess.analysis.evaluate import line_dict
from tomchess.coach import claims as C
from tomchess.coach import notation
from tomchess.coach.service import Coach, _before, _forced, _referenced, move_facts
from tomchess.coach.validate import Facts, check
from tomchess.engines.core import EvalLine
from tomchess.storage import MemoryRepository

from .conftest import make_settings
from .test_review import SICILIAN, move_prose, pos

NBSP = "\u00a0"
GAME_A = "e4 c5 d4 Nc6 dxc5 Nf6 Bc4 e6 Bg5 a6 Nc3 Bxc5 Nh3 h6 Bf4 Bd4 Qh5 d5 exd5".split()
GAME_C = "d4 c5 c4 e6 d5 exd5".split()
GAME_D = "c4 e5 g3 Bd6 Nf3 Nc6 d4 exd4 Nxd4 Ne5 Nf5 Bb4+ Bd2 Bxd2+ Qxd2 Nxc4 Qc3 d5 Nxg7+ Kf8".split()


def board_after(moves: list[str]) -> chess.Board:
    board = chess.Board()
    for san in moves:
        board.push_san(san)
    return chess.Board(board.fen())


def cz(board: chess.Board, sans: list[str]) -> list[str]:
    b = board.copy()
    out = []
    for san in sans:
        move = b.parse_san(san)
        out.append(notation.to_czech(b.san(move)))
        b.push(move)
    return out


def plain(text: str) -> str:
    return text.replace(NBSP, " ")


def codes(text: str, facts: Facts, lang: str) -> list[str]:
    return [code for _fragment, code in check(text, facts, lang).rejected]


def cite(facts: Facts, cs_text: str) -> str:
    return f"[{facts.texts[cs_text]}]"


# ------------------------------------------------------------------ audit errors


def test_reach_does_not_label_a_defended_bishop_as_part_of_a_fork():
    board = chess.Board("rnb2k1r/p1Q1np1p/p2p1rp1/8/4P3/n7/PPPP1PPP/RNB1K1NR w KQ - 1 9")
    move = board.parse_san("Qc3")
    cs, en = C.reach_claim(board, move, chess.WHITE)
    assert all(sq in text for text in (cs, en) for sq in ("a3", "f6", "c8"))
    assert "vidlička" not in cs and "fork" not in en
    board.remove_piece_at(chess.E7)
    cs, en = C.reach_claim(board, move, chess.WHITE)
    assert "vidlička" in cs and "fork" in en


def test_game_a_the_piece_taken_and_who_gains_come_from_the_line_position():
    # After 10. exd5 Bxf2+ 11. Kxf2 Nxh5 Black takes White's queen on h5, not "you win the knight on h5".
    board = board_after(GAME_A)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Bxf2+", "Kxf2", "Nxh5"]), board)
    assert codes("Po 10… Sxf2+ 11. Kxf2 získáš jezdce na h5.", facts, "cs") == ["deed"]
    assert codes("After 10… Bxf2+ 11. Kxf2 you win the knight on h5.", facts, "en") == ["deed"]
    assert codes("Po 10… Sxf2+ 11. Kxf2 získáš dámu na h5.", facts, "cs") == ["deed"], "the opponent takes it"
    assert check("Po 10… Sxf2+ 11. Kxf2 Jxh5 ti soupeř vezme dámu na h5.", facts).rejected == []
    assert check("After 10… Bxf2+ 11. Kxf2 Nxh5 the opponent takes your queen on h5.", facts, "en").rejected == []
    taken = "11…" + NBSP + "Jxh5 (ve variantě po 10…" + NBSP + "Sxf2+) bere tvou dámu na h5"
    assert plain(check(f"Pozor na šach. {cite(facts, taken)}.", facts).text) == \
        "Pozor na šach. 11… Jxh5 (ve variantě po 10… Sxf2+) bere tvou dámu na h5."
    assert plain(check(f"Watch the check. {cite(facts, taken)}.", facts, "en").text) == \
        "Watch the check. 11… Nxh5 (in the line after 10… Bxf2+) takes your queen on h5."


def test_game_a_what_a_move_can_take_is_read_after_the_move_it_follows():
    # After 9… d5 10. Qf3 the piece on c4 is White's bishop from 4. Bc4: 10… dxc4 takes a bishop, not a pawn.
    board = board_after(GAME_A[:-1])
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Qf3", "dxc4"]), board)
    assert codes("Po 10. Df3 může černý vzít pěšce na c4.", facts, "cs") == ["deed"]
    assert codes("After 10. Qf3 Black can take the pawn on c4.", facts, "en") == ["deed"]
    assert check("Po 10. Df3 může černý vzít střelce na c4.", facts).rejected == []
    assert check("After 10. Qf3 Black can take the bishop on c4.", facts, "en").rejected == []
    assert codes("Po 10. Df3 můžeš vzít střelce na c4.", facts, "cs") == ["deed"], "it is Black who can take"


def test_forced_only_with_one_legal_move_or_a_second_choice_a_mistake_worse():
    # After 8… Bd4 the engine rates 9. Qd3, Qe2 and Qd2 alike: "9. Dd3 je vynucené" is not a fact.
    board = board_after(GAME_A[:16])
    facts = Facts(you=chess.WHITE)
    facts.add_line(cz(board, ["Qd3"]), board, endorse_from=0)

    def line(uci, cp):
        return {"pv": [uci], "cp": cp, "mate": None, "wdl": None}

    _forced(facts, board, [line("d1d3", 40), line("d1e2", 30)])
    for text, lang, code in (("9. Dd3 je vynucený tah.", "cs", "forcing"), ("Musíš hrát 9. Dd3.", "cs", "forcing"),
                             ("9. Dd3 je jediný dobrý tah.", "cs", "deed"), ("9. Qd3 is forced.", "en", "forcing"),
                             ("9. Qd3 is the only move.", "en", "deed"),
                             ("9. Qd3 is the only good move.", "en", "deed")):
        assert codes(text, facts, lang) == [code], text
    _forced(facts, board, [line("d1d3", 40), line("d1e2", -250)])
    only = "9." + NBSP + "Dd3 je jediný dobrý tah; ostatní tahy engine hodnotí výrazně hůř"
    assert plain(check(f"{cite(facts, only)}.", facts, "en").text) == \
        "9. Qd3 is the only good move; the engine rates every other move clearly worse."
    # Said of the named move, the engine's fact may be put in own words; "the only move" means the only legal one.
    assert check("9. Dd3 je jediný dobrý tah.", facts).rejected == []
    assert check("9. Qd3 is the only good move.", facts, "en").rejected == []
    assert check("Jediný dobrý tah je 9. Dd3.", facts).rejected == []
    assert check("The only good move was 9. Qd3.", facts, "en").rejected == []
    assert codes("9. Qd3 is the only move.", facts, "en") == ["deed"]
    assert codes("9. Dd3 je vynucený tah.", facts, "cs") == ["forcing"]


def test_game_d_defence_is_read_from_the_attackers_and_defenders_of_the_square():
    # After 11. Bg2 the queen on c3 defends the knight on g7 along c3–g7, so Kxg7 is illegal.
    board = board_after(GAME_D)
    assert board.fen() == "r1bq1knr/ppp2pNp/8/3p4/2n5/2Q3P1/PP2PP1P/RN2KB1R w KQ - 1 11"
    move = board.parse_san("Bg2")
    facts = Facts(you=chess.WHITE)
    facts.root(board, _before(board, move))
    facts.add_line(cz(board, ["Bg2"]), board, detail=True)
    assert codes("11. Sg2 nechává černému nekrytou figuru na g7.", facts, "cs")[0] in ("defence", "piece_on")
    assert codes("11. Bg2 leaves your knight on g7 undefended.", facts, "en") == ["defence"]
    defended = "po 11." + NBSP + "Sg2 je tvůj jezdec na g7 napadený, ale krytý"
    assert codes(f"Král na f8 jezdce nevezme; {cite(facts, defended)}.", facts, "cs") == ["wording"]
    assert plain(check(f"{cite(facts, defended)}.", facts).text) == \
        "Po 11. Sg2 je tvůj jezdec na g7 napadený, ale krytý."
    assert plain(check(f"{cite(facts, defended)}.", facts, "en").text) == \
        "After 11. Bg2 your knight on g7 is attacked but defended."


def test_game_c_structure_and_material_are_counted_on_the_board_the_sentence_is_about():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Bf4", "d4", "e3", "Nf6", "Nf3", "dxe3", "fxe3"]), board, endorse_from=1)
    facts.add_line(cz(board, ["cxd5", "Nf6", "Nc3", "g6", "e4", "d6", "h3", "Bg7"]), board, endorse_from=0)
    # After 7. fxe3 only e3 stands on the e-file: no doubled pawns, but an isolated one.
    assert codes("In the engine line, you challenge it with e3, and after Nf6 and Nf3, Black trades "
                 "it with dxe3; you recapture with fxe3, leaving you with doubled e-pawns.", facts, "en")
    assert "structure" in codes("After 7. fxe3 you have doubled e-pawns.", facts, "en")
    assert "structure" in codes("Po 7. fxe3 máš zdvojené pěšce na sloupci e.", facts, "cs")
    assert not any("zdvojené" in c.cs and "sloupci e" in c.cs for c in facts.claims.values())
    isolated = "na konci varianty 4." + NBSP + "Sf4 … 7." + NBSP + "fxe3 máš izolovaného pěšce na e3"
    assert plain(check(f"{cite(facts, isolated)}.", facts, "en").text) == \
        "At the end of the line 4. Bf4 … 7. fxe3 you have an isolated pawn on e3."
    # 4. cxd5 only wins back the pawn: material is level at the end of the line.
    assert codes("It’s the engine’s best move: Black replies with Nf6 without taking back, and you’re "
                 "still a pawn up at the end of the verified line.", facts, "en")
    assert "material" in codes("After 7… Bg7 you’re still a pawn up.", facts, "en")
    assert "material" in codes("Po 7… Sg7 máš pořád pěšce navíc.", facts, "cs")
    level = "na konci varianty 4." + NBSP + "cxd5 … 7…" + NBSP + "Sg7 je materiál vyrovnaný"
    assert plain(check(f"Tah 4. cxd5 je tu nejlepší. {cite(facts, level)}.", facts).text) == \
        "Tah 4. cxd5 je tu nejlepší. Na konci varianty 4. cxd5 … 7… Sg7 je materiál vyrovnaný."
    assert plain(check(f"{cite(facts, 'v této pozici má soupeř navíc pěšce')}.", facts, "en").text) == \
        "In this position the opponent has an extra pawn."


def test_citations_are_checked_and_never_shown_raw():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["cxd5"]), board, detail=True)
    claim = facts.texts["v této pozici má soupeř navíc pěšce"]
    assert check(f"Hraj aktivně. [{claim}].", facts).rejected == []
    for text, code in ((f"Hraj aktivně. [T99].", "unknown_claim"), ("Hraj aktivně. [T].", "unknown_claim"),
                       (f"Kvůli [{claim}] hraj aktivně.", "claim_inline"), (f"Jak říká {claim}, hraj.", "unknown_claim")):
        result = check(text, facts)
        assert [c for _f, c in result.rejected] == [code], text
        assert "[T" not in result.text and not re.search(r"\bT\d", result.text)
    # A whole claim may follow a joining word: it is a clause, nothing has to be declined.
    assert plain(check(f"Protože [{claim}], hraj aktivně.", facts).text) == \
        "Protože v této pozici má soupeř navíc pěšce, hraj aktivně."
    both = check(f"Hraj aktivně; [{claim}, {facts.texts['4.' + NBSP + 'cxd5 bere soupeřova pěšce na d5']}].", facts)
    assert plain(both.text) == ("Hraj aktivně; v této pozici má soupeř navíc pěšce; "
                                "4. cxd5 bere soupeřova pěšce na d5.")


def test_the_same_fact_in_own_words_is_rejected_but_its_citation_passes():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    best = board.parse_san("cxd5")
    facts.add_line(cz(board, ["cxd5", "Nf6"]), board, endorse_from=0, detail=True)
    facts.add_only_good(board, best)
    facts.add_no_mate()
    pairs = [
        ("v této pozici má soupeř navíc pěšce", "material", "Soupeř je o pěšce napřed.", "Black is a pawn up."),
        ("v této pozici má soupeř zdvojené pěšce na sloupci d", "structure", "Černý má na sloupci d zdvojené pěšce.",
         "Black's d-pawns are doubled."),
        ("v této pozici je soupeřův pěšec na d5 napadený a nekrytý", "defence", "Pěšec na d5 visí.",
         "The pawn on d5 is hanging."),
        ("4." + NBSP + "cxd5 je jediný dobrý tah; ostatní tahy engine hodnotí výrazně hůř", "forcing",
         "4. cxd5 je vynucený tah.", "4. cxd5 is forced."),
        (C.NO_MATE[0], "mate", "Mat tu nehrozí.", "There is no mate here."),
    ]
    for claim, code, own_cs, own_en in pairs:
        assert claim in facts.texts, claim
        assert code in codes(own_cs, facts, "cs"), own_cs
        assert code in codes(own_en, facts, "en"), own_en
        assert check(f"{cite(facts, claim)}.", facts, "cs").rejected == []
        assert check(f"{cite(facts, claim)}.", facts, "en").rejected == []
    # What a named move takes, attacks or whether it checks may be said in own words: it is replayed on the board.
    assert check("Tah 4. cxd5 bere pěšce na d5.", facts).rejected == []
    assert plain(check("Tah 4. cxd5 nedává šach.", facts).text) == "Tah 4. cxd5 nedává šach.", "a claim copied inline"
    assert codes("Tah 4. cxd5 dává šach.", facts, "cs") == ["deed"]
    assert codes("4. cxd5 takes a knight.", facts, "en") == ["deed"]


def test_a_deed_belongs_to_the_move_named_earlier_in_the_sentence_and_is_replayed():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["cxd5", "Nf6"]), board)
    facts.add_line(cz(board, ["Nf3", "Nf6", "cxd5"]), board)
    facts.add_line(cz(board, ["e3", "d4"]), board)
    for text, lang in (("4. cxd5 je přirozený tah a bereš pěšce na d5.", "cs"),
                       ("Zahraj 4. cxd5, které bere pěšce na d5.", "cs"),
                       ("Zahraj 4. cxd5, kterým bereš pěšce na d5.", "cs"),
                       ("4. cxd5 je přirozený tah a získáváš pěšce.", "cs"),
                       ("Zahraj 4. Jf3, po kterém získáš pěšce.", "cs"),
                       ("4. cxd5 is a natural move and you take the pawn on d5.", "en"),
                       ("Play 4. cxd5, which takes the pawn on d5.", "en"),
                       ("Play 4. Nf3, after which you win a pawn.", "en")):
        assert check(text, facts, lang).rejected == [], text
    for text, lang, code in (("4. cxd5 je přirozený tah a bereš jezdce na d5.", "cs", "deed"),
                             ("Zahraj 4. Jf3, po kterém získáš jezdce.", "cs", "deed"),
                             ("Zahraj 4. e3, po kterém získáváš pěšce.", "cs", "deed"),
                             ("4. cxd5 je přirozený tah a tvůj jezdec bere pěšce na d5.", "cs", "own_words"),
                             ("4. cxd5 je přirozený tah a soupeř bere pěšce na d5.", "cs", "own_words"),
                             ("Play 4. Nf3, after which you win a knight.", "en", "deed"),
                             ("4. cxd5 is a natural move and the opponent takes the pawn on d5.", "en", "own_words")):
        found = codes(text, facts, lang)
        assert found and found[0] in ({code} if code == "deed" else {"deed", "own_words"}), (text, found)


def test_the_commented_move_is_the_subject_and_only_the_piece_it_moved_may_be_named():
    board = board_after("e4 e5 Nf3 Nc6".split())
    move = board.parse_san("Bb5")
    facts = Facts(you=chess.WHITE, topic=(board.fen(), move.uci()))
    facts.root(board)
    facts.add_line(cz(board, ["Bb5"]), board, detail=True)
    for text, lang in (("Napadáš jezdce na c6.", "cs"),
                       ("Tvůj střelec na b5 napadá jezdce na c6.", "cs"),
                       ("Hraješ aktivně. 3. Sb5 je známý tah, kterým napadáš jezdce na c6.", "cs"),
                       ("You attack the knight on c6.", "en"),
                       ("Your bishop on b5 attacks the knight on c6.", "en"),
                       ("You play actively. 3. Bb5 is a known move, which attacks the knight on c6.", "en")):
        assert check(text, facts, lang).rejected == [], text
    for text, lang in (("Napadáš pěšce na e5.", "cs"),
                       ("Tvůj jezdec napadá jezdce na c6.", "cs"),
                       ("Tvůj střelec na c4 napadá jezdce na c6.", "cs"),
                       ("Soupeřův střelec napadá jezdce na c6.", "cs"),
                       ("Soupeř napadá jezdce na c6.", "cs"),
                       ("You attack the pawn on e5.", "en"),
                       ("Your knight attacks the knight on c6.", "en"),
                       ("The opponent attacks the knight on c6.", "en")):
        assert codes(text, facts, lang), text
    # The squares the moved piece attacks and whether it checks are replayed too.
    for text, lang in (("Tvůj střelec na b5 napadá pole a4 a c4.", "cs"), ("Your bishop on b5 attacks a4 and c4.", "en"),
                       ("You are attacking a4 and c4.", "en")):
        assert check(text, facts, lang).rejected == [], text
    for text, lang in (("Tvůj střelec napadá pole d4.", "cs"), ("3. Sb5 je zároveň šach.", "cs"),
                       ("Šachem napadáš jezdce na c6.", "cs"), ("3. Bb5 is a check as well.", "en"),
                       ("3. Bb5 leaves your bishop on b5 to be taken.", "en")):
        assert codes(text, facts, lang), text
    # The state of a named square after the move: attacked, defended, as the claims count it.
    for text, lang in (("Jezdec na c6 je napadený, ale krytý.", "cs"), ("Tvůj střelec na b5 je nekrytý.", "cs"),
                       ("Po tahu zůstává soupeřův jezdec na c6 napadený a krytý.", "cs"),
                       ("Napadáš krytého jezdce na c6.", "cs"),
                       ("You attack the defended knight on c6.", "en"),
                       ("The knight on c6 is attacked but defended.", "en"),
                       ("Your bishop on b5 is undefended.", "en")):
        assert check(text, facts, lang).rejected == [], text
    for text, lang in (("Tvůj střelec na b5 je napadený.", "cs"), ("Jezdec na c6 je nekrytý.", "cs"),
                       ("Napadáš nekrytého jezdce na c6.", "cs"), ("You attack the undefended knight on c6.", "en"),
                       ("Napadáš nekrytého jezdce.", "cs"),
                       ("Před tahem je jezdec na c6 nekrytý.", "cs"), ("Jezdec na c6 visí.", "cs"),
                       ("The knight on c6 is undefended.", "en"), ("Your c6 pawn is attacked.", "en"),
                       ("The knight on c6 is hanging.", "en")):
        assert codes(text, facts, lang)[:1] in (["defence"], ["piece_on"]), text


def test_what_the_opponent_can_take_after_the_named_move_is_read_after_it():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Nf3", "dxc4"]), board)
    assert check("4. Jf3 je přirozený tah, ale soupeř může vzít pěšce na c4.", facts).rejected == []
    assert check("4. Nf3 is natural, but the opponent can take the pawn on c4.", facts, "en").rejected == []
    assert codes("4. Jf3 je přirozený tah, ale soupeř může vzít jezdce na f3.", facts, "cs") == ["deed"]
    assert codes("4. Nf3 is natural, but the opponent can take the knight on f3.", facts, "en") == ["deed"]
    assert codes("4. Jf3 je přirozený tah, ale soupeřův pěšec může vzít pěšce na c4.", facts, "cs")


def test_joined_verbs_share_their_subject_and_a_defended_target_is_read_from_the_board():
    board = board_after("e4 e5 Nf3 d6 Bc4 h6".split())
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Bxf7+"]), board)
    facts.add_line(cz(board, ["Bb5+"]), board)
    for text, lang in (("4. Sxf7+ bere pěšce na f7 a dává šach.", "cs"),
                       ("4. Bxf7+ takes the pawn on f7 and gives check.", "en"),
                       ("Zahraj 4. Sxf7+, které bere pěšce na f7 a zároveň dává šach.", "cs"),
                       ("Play 4. Bxf7+, taking that pawn and giving check.", "en"),
                       ("4. Sxf7+ bere pěšce na f7, ale je krytý.", "cs"),
                       ("4. Bxf7+ takes the pawn on f7, but it is defended.", "en")):
        assert check(text, facts, lang).rejected == [], text
    for text, lang, code in (("4. Sxf7+ bere pěšce na f7 a dává mat.", "cs", "deed"),
                             ("4. Bxf7+ takes the pawn on f7, which is undefended.", "en", "defence"),
                             ("4. Sxf7+ bere pěšce na f7, ale je nekrytý.", "cs", "defence"),
                             ("4. Bb5+ gives check, but it is defended.", "en", "defence")):
        assert codes(text, facts, lang) == [code], text


def test_a_citation_after_a_sentence_is_a_sentence_and_a_square_before_pawn_is_a_square():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    material = cite(facts, "v této pozici má soupeř navíc pěšce")
    for text, shown in ((f"Hraj aktivně {material}.", "Hraj aktivně. V této pozici má soupeř navíc pěšce."),
                        (f"Hraj aktivně {material}", "Hraj aktivně. V této pozici má soupeř navíc pěšce."),
                        (f"Hraj aktivně, protože {material}.",
                         "Hraj aktivně, protože v této pozici má soupeř navíc pěšce.")):
        result = check(text, facts)
        assert result.rejected == [] and plain(result.text) == shown, text
    assert notation.names_square("your e4 pawn is weak", 5, "e4")
    assert not notation.names_square("after e4 you can castle", 6, "e4")
    facts.add_line(cz(board, ["cxd5", "Nf6"]), board)
    take = cite(facts, "4." + NBSP + "cxd5 bere soupeřova pěšce na d5")
    for text, shown, lang in ((f"4. cxd5 bere pěšce na d5 {take}, ale hraj opatrně.",
                               "4. cxd5 bere pěšce na d5, ale hraj opatrně.", "cs"),
                              (f"4. cxd5 takes the pawn on d5 {take} and you play actively.",
                               "4. cxd5 takes the pawn on d5 and you play actively.", "en"),
                              (f"{material} 4. cxd5 bere pěšce na d5.",
                               "V této pozici má soupeř navíc pěšce. 4. cxd5 bere pěšce na d5.", "cs")):
        result = check(text, facts, lang)
        assert result.rejected == [] and plain(result.text) == shown, text
    assert codes(f"Kvůli {material} hraj aktivně.", facts, "cs") == ["claim_inline"]


def test_a_move_that_attacks_nothing_is_read_from_the_board():
    board = board_after(GAME_C)
    move = board.parse_san("Nf3")
    facts = Facts(you=chess.WHITE, topic=(board.fen(), move.uci()))
    facts.root(board)
    facts.add_line(cz(board, ["Nf3"]), board, detail=True)
    for text, lang in (("Tvůj jezdec napadá pole e5 a g5, ale žádnou figuru soupeře.", "cs"),
                       ("4. Jf3 nenapadá žádnou figuru soupeře.", "cs"),
                       ("Your knight attacks no enemy piece.", "en"),
                       ("Your knight on f3 attacks e5 and g5, but no enemy piece.", "en")):
        assert check(text, facts, lang).rejected == [], text
    bishop = board_after("e4 e5 Nf3 Nc6".split())
    bb5 = bishop.parse_san("Bb5")
    facts = Facts(you=chess.WHITE, topic=(bishop.fen(), bb5.uci()))
    facts.add_line(cz(bishop, ["Bb5"]), bishop, detail=True)
    for text, lang in (("Tvůj střelec nenapadá žádnou figuru soupeře.", "cs"),
                       ("Tvůj střelec napadá pole a4 a c4, ale žádnou figuru soupeře.", "cs"),
                       ("Your bishop attacks no enemy piece.", "en")):
        assert codes(text, facts, lang) == ["deed"], text


def test_space_and_the_queenside_are_not_material_or_a_queen():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["Nf3", "Nf6"]), board)
    assert codes("4. Jf3 je přirozený tah a získáváš prostor na dámském křídle.", facts, "cs") == ["wording"]
    assert codes("4. Nf3 is a natural move, gaining space for a later pawn push.", facts, "en") == ["wording"]
    assert codes("4. Jf3 je přirozený tah a získáváš pěšce na dámském křídle.", facts, "cs")
    assert codes("You played White in the Horwitz Defense.", facts, "en") == ["wording"]
    assert codes("Your pawn is defended.", facts, "en") == ["defence"]


def test_echoed_grade_and_motion_are_rendered_once_for_the_same_move():
    board = chess.Board()
    board.fullmove_number = 6
    e4 = line_dict(board, EvalLine(pv=["e2e4"], cp=40, mate=None, wdl=(0, 1000, 0)))
    grade = "6.\u00a0e4: best"
    action = "with 6.\u00a0e4, your pawn occupies a central square"
    model = Model(lambda prompt: f"{grade}. {cited(grade)(prompt)} {cited(action)(prompt)} {action}.")
    result = move_prose(board, "e2e4", "best", [e4, e4], model, "en")
    assert len(model.prompts) == 1
    assert plain(result["text"]) == "With 6. e4 (best), your pawn occupies a central square."


def test_instructional_templates_skip_plain_geometry_and_use_a_net_material_estimate():
    for fen, san in ((chess.STARTING_FEN, "e4"), (board_after(["e4"]).fen(), "d5"),
                     ("4k3/8/8/8/8/8/8/4K3 w - - 0 16", "Kf2")):
        b = chess.Board(fen)
        facts = Facts(you=b.turn)
        facts.add_line([san], b, detail=True)
        for lang in ("cs", "en"):
            for brief in (True, False):
                prompt = " ".join(facts.claim_list(lang, brief=brief))
                assert not re.search("moves (forward|closer)|přibližuje|dopředu|sloupci|on rank", prompt)
                if san == "e4":
                    assert prompt.count("e4") == 1 and ("střed" if lang == "cs" else "central square") in prompt
    b = chess.Board("4k3/pp6/8/8/8/8/8/RN2K1b1 w - - 0 1")
    for you, cs, en in ((True, "máš", "you have"), (False, "má soupeř", "the opponent has"),
                        (None, "má bílý", "White has")):
        assert C.material(b, you, C.ROOT) == (f"v této pozici {cs} v materiálu asi o 3 body víc (1 bod ≈ 1 pěšec)",
                                             f"in this position {en} about 3 more points of material "
                                             "(1 point ≈ 1 pawn)")
    equal = chess.Board("4k3/8/8/8/8/8/8/1N2K1b1 w - - 0 1")
    assert "roughly equal in value" in C.material(equal, True, C.ROOT)[1]


def test_moving_along_the_back_rank_is_not_returning_to_it():
    board = chess.Board("3k2nr/1ppb2pp/r1q2p2/p2p4/8/3PB3/PPP1QPPP/R3R1K1 b - - 5 17")
    facts = Facts(you=chess.BLACK)
    facts.add_line(["Kc8"], board, detail=True)
    assert not any("return" in c.en or "vrací" in c.cs for c in facts.claims.values())
    for lang, wrong, right in (
        ("en", "Best move: with 17… Kc8, you tuck your king back onto the back rank.",
         "With 17… Kc8, your king moves sideways from d8 to c8. With 17… Kc8, your king stays on the back rank."),
        ("cs", "Tahem 17… Kc8 se tvůj král vrací na základní řadu.",
         "Tahem 17… Kc8 jde tvůj král z d8 na c8 do strany. Při 17… Kc8 zůstává tvůj král na základní řadě."),
    ):
        assert codes(wrong, facts, lang)
        assert "wording" in codes(wrong.removeprefix("Best move: "), facts, lang)
        assert codes("17… Kc8: best.", facts, lang) == ["verdict"]
        ids = [f"[{c.id}]." for c in facts.claims.values() if "sideways" in c.en or "stays on" in c.en]
        result = check(" ".join(ids), facts, lang)
        assert not result.rejected and plain(result.text) == right
        assert codes("18… Kc8.", facts, lang) == ["move"]


def test_movement_requires_the_history_of_that_exact_piece():
    b = chess.Board()

    def motion(san):
        return " ".join(en for _, en in C.motion_claims(b, b.parse_san(san), chess.WHITE))

    assert "develops" in motion("Nf3")
    b.push_san("Nf3")
    b.push_san("Nf6")
    assert "returns to g1" in motion("Ng1") and "returns to the back rank" in motion("Ng1")
    assert "develops" in motion("Nc3")
    b.push_san("Ng1")
    b.push_san("Ng8")
    assert "develops" not in motion("Nf3")
    b = chess.Board(b.fen())
    assert "returns" not in motion("Nf3") and "develops" not in motion("Nf3")
    b = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
    assert "from e8 to c8 and the rook from a8 to d8" in motion("O-O-O")
    b.push_san("O-O-O")
    b.push_san("Rh2")
    assert chess.A8 in C._visited(b, chess.D8)
    assert chess.A8 not in C._visited(b, chess.H8)
    b = chess.Board("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
    assert "promotes to a knight on a8" in motion("a8=N")


def test_outlook_and_other_quantities_must_be_cited_for_the_right_ply():
    b = chess.Board("r2k2nr/1ppbqppp/p2b4/2Np4/8/1N6/PPPPQPPP/R1B1K2R b KQ - 9 11")
    positions, moves = [], []
    for san, score in (("Bxc5", 0.914), ("Nxc5", 0.0779), ("Qxc5", 0.921)):
        positions.append(pos(b.fen(), [0, 1000, 0]))
        moves.append(dict(san=san, uci=b.parse_san(san).uci(), by="bot" if b.turn else "human",
                          cls="best", reasons=[], epBefore=score, epAfter=score))
        b.push_san(san)
    analysis = {"positions": positions, "moves": moves}
    game = {"humanColor": "black"}
    _, facts, _ = move_facts(analysis, game, 0, "T0-")
    _, later, _ = move_facts(analysis, game, 2, "T2-")
    facts.merge(later)
    old, new = [f"[{c.id}]" for c in facts.claims.values() if "outlook" in c.en]
    for lang, error, expected, prefix in (
        ("en", "After 12. Nxc5, you played 12… Qxc5 to take White's other knight, and your outlook stayed at 91%.",
         "After 11… Bxc5, Black's outlook stays at 91%. After 12… Qxc5, Black's outlook stays at 92%.",
         "After 12… Qxc5, "),
        ("cs", "Po 12… Dxc5 zůstaly tvoje vyhlídky na 91 %.",
         "Po 11… Sxc5 zůstávají vyhlídky černého na 91 %. Po 12… Dxc5 zůstávají vyhlídky černého na 92 %.",
         "Po 12… Dxc5, "),
    ):
        result = check(f"{old}. {new}.", facts, lang)
        assert not result.rejected and plain(result.text) == expected
        for raw in (error, expected, "92%", "0.921", "+1,5", "Accuracy: 92.", "Počet chyb: 3.", "Two moves."):
            assert codes(raw, facts, lang), raw
        assert "claim_inline" in codes(f"{prefix}{old}.", facts, lang)
        assert codes(f"{new}.", Facts(), lang) == ["unknown_claim"]


def test_a_citation_without_a_full_stop_still_ends_its_sentence():
    board = board_after(GAME_C)
    facts = Facts(you=chess.WHITE)
    facts.root(board)
    facts.add_line(cz(board, ["cxd5", "Nf6"]), board)
    material = cite(facts, "v této pozici má soupeř navíc pěšce")
    take = cite(facts, "4." + NBSP + "cxd5 bere soupeřova pěšce na d5")
    result = check(f"{material} {take} Hraj aktivně.", facts)
    assert result.rejected == []
    assert plain(result.text) == ("V této pozici má soupeř navíc pěšce. 4. cxd5 bere soupeřova pěšce na d5. "
                                  "Hraj aktivně.")
    result = check(f"{material} {take} Play actively.", facts, "en")
    assert result.rejected == []
    assert plain(result.text) == ("In this position the opponent has an extra pawn. 4. cxd5 takes the opponent's pawn on "
                                  "d5. Play actively.")


# --------------------------------------------------------------- the property


PIECE_CS = {"pěšec": chess.PAWN, "pěšce": chess.PAWN, "pěšců": chess.PAWN, "jezdec": chess.KNIGHT,
            "jezdce": chess.KNIGHT, "jezdců": chess.KNIGHT, "střelec": chess.BISHOP, "střelce": chess.BISHOP,
            "střelců": chess.BISHOP, "věž": chess.ROOK, "věže": chess.ROOK, "věží": chess.ROOK, "dáma": chess.QUEEN,
            "dámu": chess.QUEEN, "dámy": chess.QUEEN, "dam": chess.QUEEN, "král": chess.KING, "krále": chess.KING}
VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
SIDE = {"máš": "you", "má soupeř": "them", "soupeř má": "them", "má bílý": chess.WHITE, "bílý má": chess.WHITE,
        "má černý": chess.BLACK, "černý má": chess.BLACK}
SIDES = "|".join(sorted(SIDE, key=len, reverse=True))
OWNERS = "tvůj|tvoje|tvého|tvou|soupeřův|soupeřova|soupeřovu|bílý|bílá|bílého|bílou|černý|černá|černého|černou"
# "3…\u00a0exd4 (ve variantě po 1.\u00a0e4)": a move deeper in a line names the line's first move.
LABEL = r"(?P<label>\S+\u00a0\S+)(?: \(ve variantě po (?P<first>\S+\u00a0\S+)\))?"
CLAIM_PATTERNS = {
    "level": re.compile(r"^(?P<where>.+) je materiál vyrovnaný$"),
    "points": re.compile(rf"^(?P<where>.+?) (?P<side>{SIDES}) v materiálu asi o (?P<amount>\d+) bod(?:y|ů)? víc"
                         r" \(1 bod ≈ 1 pěšec\)$"),
    "even_points": re.compile(r"^(?P<where>.+) je bodová hodnota materiálu přibližně stejná \(1 bod ≈ 1 pěšec\)$"),
    "material": re.compile(rf"^(?P<where>.+?) (?P<s1>{SIDES}) navíc (?P<a>.+?)(?: a (?P<s2>{SIDES}) navíc (?P<b>.+))?$"),
    "structure": re.compile(rf"^(?P<where>.+?) (?P<side>{SIDES}) (?P<kind>zdvojené|izolovaného|izolované|volného|volné)"
                            r" pěšce na (?:sloupci |sloupcích )?(?P<items>.+)$"),
    "piece": re.compile(rf"^(?P<where>.+?) je (?P<owner>{OWNERS}) (?P<piece>\w+) na (?P<sq>[a-h][1-8]) (?P<state>"
                        r"napaden[ýá] a nekryt[ýá]|napaden[ýá] levnější figurou|napaden[ýá], ale kryt[ýá]"
                        r"|vázan[ýá] ke králi)$"),
    "reach": re.compile(rf"^po {LABEL} (?P<verb>napadá|nenapadá) (?P<owner>{OWNERS}) (?P<piece>\w+) na "
                        r"(?P<sq>[a-h][1-8]) (?P<rest>.+)$"),
    "check": re.compile(rf"^{LABEL} (?P<state>dává mat|dává šach|nedává šach)$"),
    "capture": re.compile(rf"^{LABEL} bere (?P<owner>{OWNERS}) (?P<piece>\w+) na (?P<sq>[a-h][1-8])$"),
    "only": re.compile(rf"^{LABEL} je jediný možný tah$"),
}


def _owner_color(word: str, you: chess.Color | None) -> chess.Color:
    if word.startswith("tv"):
        return you
    if word.startswith("soupeř"):
        return not you
    return chess.WHITE if word.startswith("bíl") else chess.BLACK


def _side_color(word: str, you: chess.Color | None) -> chess.Color:
    side = SIDE[word]
    return you if side == "you" else (not you) if side == "them" else side


def _counts(text: str) -> dict[int, int]:
    out = {}
    for item in re.split(r", | a ", text):
        n, word = re.fullmatch(r"(?:(\d+) )?(\w+)", item).groups()
        out[PIECE_CS[word]] = int(n or 1)
    return out


def _verify(claim: str, places: dict[str, chess.Board], moves: dict[str, tuple[chess.Board, chess.Move]],
            you: chess.Color | None, first: str) -> str:
    """Checks one Czech claim with python-chess alone; returns its kind."""
    for kind, pattern in CLAIM_PATTERNS.items():
        m = pattern.match(claim)
        if not m:
            continue
        if kind in ("level", "material", "structure", "piece", "points", "even_points"):
            board = places[m["where"]]
        else:
            before, move = moves[m["label"]]
            board = before.copy(stack=False)
            board.push(move)
            # Only the line's first move goes without the line named.
            assert m["first"] == (None if m["label"] == first else first), claim
        if kind == "level":
            assert all(len(board.pieces(p, True)) == len(board.pieces(p, False)) for p in VALUE if p != chess.KING)
        elif kind in ("points", "even_points"):
            net = sum(VALUE[p.piece_type] * (1 if p.color else -1) for p in board.piece_map().values())
            if kind == "points":
                assert _side_color(m["side"], you) == (net > 0) and abs(net) == int(m["amount"])
            else:
                assert net == 0
        elif kind == "material":
            stated = {}
            for side, items in ((m["s1"], m["a"]), (m["s2"], m["b"])):
                if side:
                    color = _side_color(side, you)
                    for piece, n in _counts(items).items():
                        stated[piece] = n if color == chess.WHITE else -n
            real = {p: len(board.pieces(p, True)) - len(board.pieces(p, False)) for p in VALUE if p != chess.KING}
            assert stated == {p: d for p, d in real.items() if d}, (claim, board.fen())
        elif kind == "structure":
            color = _side_color(m["side"], you)
            own = [chess.square_file(s) for s in board.pieces(chess.PAWN, color)]
            for item in re.split(r", | a ", m["items"]):
                if m["kind"] == "zdvojené":
                    assert own.count(chess.FILE_NAMES.index(item)) >= 2, (claim, board.fen())
                    continue
                square = chess.parse_square(item)
                assert board.piece_at(square) == chess.Piece(chess.PAWN, color), (claim, board.fen())
                f, r = chess.square_file(square), chess.square_rank(square)
                if m["kind"].startswith("izol"):
                    assert f - 1 not in own and f + 1 not in own, (claim, board.fen())
                else:
                    for t in board.pieces(chess.PAWN, not color):
                        ahead = chess.square_rank(t) > r if color == chess.WHITE else chess.square_rank(t) < r
                        assert not (abs(chess.square_file(t) - f) <= 1 and ahead), (claim, board.fen())
        elif kind == "piece":
            square = chess.parse_square(m["sq"])
            color = _owner_color(m["owner"], you)
            piece = board.piece_at(square)
            assert piece == chess.Piece(PIECE_CS[m["piece"]], color), (claim, board.fen())
            state = m["state"]
            if state.startswith("váz"):
                assert board.is_pinned(color, square), (claim, board.fen())
            else:
                attackers = board.attackers(not color, square)
                defended = bool(board.attackers(color, square))
                assert attackers, (claim, board.fen())
                if "nekryt" in state:
                    assert not defended, (claim, board.fen())
                else:
                    cheaper = min(VALUE[board.piece_type_at(a)] for a in attackers) < VALUE[piece.piece_type]
                    assert defended and cheaper == ("levnější" in state), (claim, board.fen())
        elif kind == "reach":
            square = chess.parse_square(m["sq"])
            piece = board.piece_at(square)
            assert square == move.to_square and piece.color == _owner_color(m["owner"], you)
            assert piece.piece_type == PIECE_CS[m["piece"]], (claim, board.fen())
            hit = sorted(board.attacks(square))
            enemies = [s for s in hit if board.piece_at(s) and board.piece_at(s).color != piece.color]
            rest = m["rest"].removesuffix(" (vidlička)")
            if m["verb"] == "nenapadá":
                assert rest == "žádné pole" and not hit
            elif enemies:
                named = re.findall(rf"({OWNERS}) (\w+) na ([a-h][1-8])", rest)
                assert [chess.parse_square(s) for _o, _p, s in named] == enemies, (claim, board.fen())
                for owner, word, s in named:
                    assert board.piece_at(chess.parse_square(s)) == chess.Piece(PIECE_CS[word],
                                                                                _owner_color(owner, you))
            else:
                names = re.fullmatch(r"pole (.+), ale žádnou figuru soupeře", rest).group(1)
                assert re.split(r", | a ", names) == [chess.square_name(s) for s in hit], (claim, board.fen())
        elif kind == "check":
            assert (m["state"] == "dává mat") == board.is_checkmate()
            assert (m["state"] != "nedává šach") == board.is_check()
        elif kind == "capture":
            assert before.is_capture(move)
            square = chess.parse_square(m["sq"])
            taken = before.piece_at(square)
            assert taken == chess.Piece(PIECE_CS[m["piece"]], _owner_color(m["owner"], you)), (claim, before.fen())
            assert square == move.to_square or (before.is_en_passant(move) and
                                                chess.square_file(square) == chess.square_file(move.to_square))
        elif kind == "only":
            assert before.legal_moves.count() == 1
        return kind
    # The only bare FEN with a known history is the standard start.
    before, move = moves[first]
    start, end = chess.square_name(move.from_square), chess.square_name(move.to_square)
    assert first in claim, claim
    if "rošádě" in claim:
        assert before.is_castling(move)
        assert f"král z {start} na {end}" in claim
        return "castle"
    if "mění na" in claim:
        assert PIECE_CS[claim.split()[-1]] == move.promotion and end in claim
        return "promotion"
    name, owner = next((word, side) for word in PIECE_CS for side in OWNERS.split("|")
                       if f" {side} {word} " in claim)
    assert before.piece_at(move.from_square) == chess.Piece(PIECE_CS[name], _owner_color(owner, you))
    if " jde " in claim:
        delta = (int(end[1]) - int(start[1])) * (1 if before.turn else -1)
        direction = "dopředu" if delta > 0 else "dozadu" if delta < 0 else "do strany"
        assert claim.endswith(f"z {start} na {end} {direction}")
    elif "sloupci" in claim:
        assert claim.endswith(f"na {end}, na {end[1]}. řadě a sloupci {end[0]}")
    elif "základní" in claim:
        home = "1" if before.turn else "8"
        assert start[1] == home and ("zůstává" in claim) == (end[1] == home)
    elif "poprvé" in claim:
        assert before.fen() == chess.STARTING_FEN and start in ("g1", "b1")
    elif claim.endswith(" střed"):
        assert end in ("e4", "d4", "e5", "d5")
    elif "okraji" in claim:
        assert end[0] in "ah" or end[1] in "18"
    elif "přibližuje" in claim:
        def distance(s):
            return max(abs(ord(s[0]) - ord("a") - 3.5), abs(int(s[1]) - 4.5))
        assert distance(end) < distance(start)
    else:
        raise AssertionError(f"claim of unknown form: {claim}")
    return "motion"


def _random_line(rng: random.Random) -> tuple[chess.Board, list[chess.Move]]:
    board = chess.Board()
    for _ in range(rng.randrange(0, 40)):
        moves = list(board.legal_moves)
        captures = [m for m in moves if board.is_capture(m)]
        if not moves:
            break
        board.push(rng.choice(captures if captures and rng.random() < 0.6 else moves))
    start = chess.Board(board.fen())
    line = []
    for _ in range(rng.randrange(1, 9)):
        moves = list(board.legal_moves)
        if not moves:
            break
        captures = [m for m in moves if board.is_capture(m)]
        move = rng.choice(captures if captures and rng.random() < 0.6 else moves)
        line.append(move)
        board.push(move)
    return start, line


def test_every_claim_of_random_lines_agrees_with_python_chess():
    rng = random.Random(20261221)
    seen: dict[str, int] = {}
    for _ in range(250):
        start, line = _random_line(rng)
        if not line:
            continue
        you = rng.choice([chess.WHITE, chess.BLACK, None])
        facts = Facts(you=you)
        facts.root(start)
        sans, places, moves = [], {"v této pozici": start}, {}
        b = start.copy(stack=False)
        first = C.label(b, line[0])
        for move in line:
            lbl = C.label(b, move)
            sans.append(notation.to_czech(b.san(move)))
            moves[lbl] = (b.copy(stack=False), move)
            b.push(move)
            places[f"po {lbl}"] = places[f"na konci varianty {first} … {lbl}"] = b.copy(stack=False)
        facts.add_line(sans, start, detail=True)
        for claim in facts.claims.values():
            kind = _verify(claim.cs, places, moves, you, first)
            seen[kind] = seen.get(kind, 0) + 1
            squares = lambda t: sorted(re.findall(r"(?<![\w])[a-h][1-8](?![\w])", t))  # noqa: E731
            assert claim.en and squares(claim.en) == squares(claim.cs), claim
        # Nothing is left out: every capture and check of the line, and the material at its start.
        texts = [c.cs for c in facts.claims.values()]
        for lbl, (before, move) in moves.items():
            if before.is_capture(move):
                assert any(t.startswith(lbl) and " bere " in t for t in texts), lbl
            if before.gives_check(move):
                assert any(t.startswith(lbl) and " dává " in t for t in texts), lbl
        assert any(t.startswith("v této pozici") and ("materiál" in t or "navíc" in t) for t in texts)
    assert set(seen) >= {"level", "material", "points", "even_points", "piece", "reach", "check", "capture", "motion"}, seen


# ------------------------------------------------------ cut answers and questions


class Model:
    """The model's answers in order (the last one repeats); an answer may be a function of the prompt."""

    enabled = True

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def complete(self, instructions, prompt, tier="main", max_output_tokens=1500, effort="low", **_kw):
        self.prompts.append(prompt)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return answer(prompt) if callable(answer) else answer


def cited(wording: str, then: str = ""):
    """An answer citing the verified claim with this wording, looked up in the prompt's list."""
    def answer(prompt):
        ids = re.findall(rf"\[(T\d+)\] {re.escape(wording)}\"", prompt)
        assert ids, wording
        return f"{then}[{ids[0]}].".strip()
    return answer


class DeepEngines:
    """Engine lines for chosen positions, scores from White's side; other moves get a level line."""

    def __init__(self, lines):
        self.lines = lines

    async def ensure_ready(self, timeout=60):
        return True

    async def deep_eval(self, board, depth=16, max_time_s=1.5, multipv=1, root_moves=None):
        key = (board.fen(), root_moves[0].uci() if root_moves else None)
        found = self.lines.get(key) or ([([root_moves[0].uci()], 0)] if root_moves else [])
        return [EvalLine(pv=pv, cp=cp, mate=None, wdl=(0, 1000, 0)) for pv, cp in found][:multipv]

    quick_eval = deep_eval


def ask(question, fen, human, lines, answers, lang, ply=0, positions=None):
    model = Model(*answers)
    coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
    analysis = {"positions": positions or [{"fen": fen}], "moves": []}
    game = {"gameId": "g-ask", "humanColor": human}
    result = asyncio.run(coach.ask("user-1", game, analysis, ply, [], question, lang))
    return result, model.prompts


def required_citations(prompt):
    data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("{"):])
    required = data.get("requiredCitations") or data["povinnéCitace"]
    return " ".join(f"{cid}." for cid in required)


def test_best_move_answer_shows_the_same_fresh_and_review_line_only_once():
    board, positions = board_after(["d4"]), []
    draw = [0, 1000, 0]
    for san in "Nf6 Nf3 e6 Nc3 a6 e3 c5 Bd3 d5 e4".split():
        positions.append(pos(board.fen(), draw, played=board.parse_san(san).uci(), by="bot" if board.turn else "human"))
        board.push_san(san)
    fen = "rnbqkb1r/1p3ppp/p3pn2/2pp4/3PP3/2NB1N2/PPP2PPP/R1BQK2R b KQkq - 0 6"
    assert board.fen() == fen
    pv = "c5c4 e4e5 c4d3 e5f6 d8f6 d1d3 f8d6 e1g1".split()
    positions.append(pos(fen, draw, [(pv, draw)], played="d5e4"))
    board.push_san("dxe4")
    positions.append(pos(board.fen(), [700, 300, 0]))
    analysis = {"positions": positions, **summarise(positions, "black")}
    assert analysis["moves"][10]["better"]["id"] == "10-better"

    def answer(prompt):
        data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("{"):])
        return required_citations(prompt) + " " + data["possibleReasons"][0] + "."

    model = Model(answer)
    coach = Coach(MemoryRepository(), model, DeepEngines({(fen, None): [(pv, 0)]}), make_settings())
    result = asyncio.run(coach.ask("user-1", {"humanColor": "black"}, analysis, 10, [],
                                   "What is the best move here and why?", "en"))
    assert len(model.prompts) == 1
    assert plain(result["answer"]["text"]).startswith("The engine recommends 6… c4.")
    line, = result["answer"]["variants"]
    assert line["id"] == "ask-best" and line["fen"] == fen and line["moves"] == pv
    assert line["san"] == "c4 e5 cxd3 exf6 Qxf6 Qxd3 Bd6 O-O".split()


def test_referenced_variants_keep_distinct_positions_lengths_and_late_divergences():
    moves = "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 d2d3 g8f6".split()
    first = {"id": "ask-best", "label": "Best line", "fen": chess.STARTING_FEN, "moves": moves}
    duplicate = {**first, "id": "0-better", "label": "Lepší pokračování", "moves": moves.copy()}
    other_position = {**first, "fen": board_after(["a3", "a6"]).fen()}
    other_seventh = {**first, "moves": moves[:6] + ["c2c3", "g8f6"]}
    shorter = {**first, "moves": moves[:6]}
    variants = [first, other_position, duplicate, other_seventh, shorter]
    assert _referenced("1. e4", variants, True) == [first, other_position, other_seventh, shorter]
    assert _referenced("", variants + [{**duplicate, "id": "0-refutation"}], True) == [duplicate]


def test_explanation_distinguishes_actual_game_from_a_line_sharing_the_same_first_move():
    board, positions = chess.Board(), []
    wdl = [0, 1000, 0]
    engine = ["e2e4", "c7c5", "b1c3", "e7e6", "d2d4", "c5d4"]
    for i, uci in enumerate(["e2e4", "d7d5", "e4d5", "d8d5"]):
        positions.append(pos(board.fen(), wdl, [(engine, wdl)] if not i else [], played=uci))
        board.push_uci(uci)
    positions.append(pos(board.fen(), wdl))
    analysis = {"positions": positions, **summarise(positions, "white")}
    game = {"gameId": "game-w", "revision": 1, "humanColor": "white"}
    _, facts, _ = move_facts(analysis, game, 0)
    for lang, actual, option, hypothetical in (
        ("cs", "2. exd5 (v partii po 1… d5) bere soupeřova pěšce na d5",
         "místo 1… d5 mohl černý odpovědět 1… c5 2. Jc3 e6", "3… cxd4 (ve variantě po 1… c5)"),
        ("en", "2. exd5 (in the game after 1… d5) takes the opponent's pawn on d5",
         "instead of 1… d5, Black could reply 1… c5 2. Nc3 e6", "3… cxd4 (in the line after 1… c5)"),
    ):
        claims = {plain(getattr(c, lang)): c.id for c in facts.claims.values()}
        assert any(s.startswith(hypothetical) for s in claims)
        assert not any("exd5 (" in s and "1. e4)" in s for s in claims)
        model = Model(f"[{claims[actual]}]. [{claims[option]}].")
        coach = Coach(MemoryRepository(), model, DeepEngines({}), make_settings())
        assert actual in claims and option in claims
        result = asyncio.run(coach.explain("user-1", game, analysis, 0, lang))
        assert "exd5" not in result["text"] and "Nc3" not in result["text"] and "[T" not in result["text"]
        assert not model.prompts
        # The branch the sentence names has its own Show button, from the position where it leaves the game.
        branch = next(v for v in result["variants"] if v["id"] == "0-alternative")
        assert branch["fen"] == board_after(["e4"]).fen() and branch["moves"][:3] == ["c7c5", "b1c3", "e7e6"]


def test_lines_in_text_number_only_white_moves_and_a_black_first_move():
    from tomchess.coach.service import _numbered, _numbered_en
    start, black = chess.Board(), board_after(["e4"])
    assert _numbered(start, cz(start, ["e4", "c5", "Nc3", "e6"])) == "1. e4 c5 2. Jc3 e6"
    assert _numbered(black, cz(black, ["c5", "Nc3", "e6"])) == "1… c5 2. Jc3 e6"
    assert _numbered_en(black, [black.parse_san("c5"), chess.Move.from_uci("b1c3")]) == "1… c5 2. Nc3"


def test_practically_equal_moves_get_one_recommendation_in_explanation_and_answer():
    # Z1: after 1. d4 the review grades 1… Nf6 as best; 1… d5 is the engine's first line by a hair.
    board, positions = chess.Board(), []
    wdl = [0, 1000, 0]
    for uci, lines, by in (("d2d4", [], "bot"),
                           ("g8f6", [(["d7d5", "c2c4"], wdl), (["g8f6", "c2c4"], wdl)], "human")):
        positions.append(pos(board.fen(), wdl, lines, played=uci, by=by))
        board.push_uci(uci)
    positions.append(pos(board.fen(), wdl))
    analysis = {"positions": positions, **summarise(positions, "black")}
    game = {"gameId": "game-z", "revision": 1, "humanColor": "black"}
    _, facts, _ = move_facts(analysis, game, 1)
    texts = {plain(c.cs) for c in facts.claims.values()} | {plain(c.en) for c in facts.claims.values()}
    assert {"engine doporučuje 1… Jf6", "1… Jf6 a 1… d5 jsou zhruba stejně dobré",
            "the engine recommends 1… Nf6", "1… Nf6 and 1… d5 are about equally good"} <= texts
    assert not any(t.endswith(("doporučuje 1… d5", "recommends 1… d5")) for t in texts)
    root = board_after(["d4"])
    lines = {(root.fen(), None): [(["d7d5", "c2c4"], 22), (["g8f6", "c2c4"], 21)]}
    for lang, question, expected in (("cs", "Jaký je tu nejlepší tah?", "Engine doporučuje 1… Jf6"),
                                     ("en", "What is the best move here?", "The engine recommends 1… Nf6")):
        model = Model(required_citations)
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 1, [], question, lang))
        text = plain(result["answer"]["text"])
        assert text.startswith(expected) and "1… d5" not in text.split(".")[0], text
        prompt = model.prompts[0]
        assert ("1… Jf6 a 1… d5 jsou zhruba stejně dobré" if lang == "cs" else
                "1… Nf6 and 1… d5 are about equally good") in plain(prompt)


def test_prevent_and_allow_questions_start_with_yes_or_no_from_the_legality_of_the_later_move():
    # C20-02: 2… Nc6 does not stop 3. d5, which then attacks the knight; only 2… cxd4 removes the pawn.
    b = chess.Board("rnbqkbnr/pp1ppppp/8/2p5/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2")
    nc6 = b.copy()
    nc6.push_san("Nc6")
    cxd4 = b.copy()
    cxd4.push_san("cxd4")
    lines = {(b.fen(), None): [(["c5d4"], 30), (["b8c6"], -40)], (nc6.fen(), None): [(["d4d5"], 60)],
             (cxd4.fen(), None): [(["g1f3"], 0)]}
    no_cs = "Ne, po 2… Jc6 může bílý pořád hrát 3. d5. Po 3. d5 napadá soupeřův pěšec na d5 tvého jezdce na c6"
    no_en = "No, after 2… Nc6, White can still play 3. d5. After 3. d5 the opponent's pawn on d5 attacks your knight on c6"
    for lang, question, expected in (
        ("cs", "Zabrání 2...Jc6 tahu 3.d5?", no_cs),
        ("en", "Does 2...Nc6 prevent 3.d5?", no_en),
        ("cs", "Zabrání 2...Jc6 tahu 3.d5? Co bere 2...cxd4?", no_cs),
        ("en", "Does 2...Nc6 prevent 3.d5? What does 2...cxd4 capture?", no_en),
        ("en", "After 2...Nc6, is 3.d5 prevented?", "No, after 2… Nc6, White can still play 3. d5."),
        ("cs", "Zastaví 2...cxd4 postup 3.d5?", "Ano, po 2… cxd4 bílý nemůže hrát 3. d5."),
        ("en", "Does 2...cxd4 stop 3.d5?", "Yes, after 2… cxd4, White cannot play 3. d5."),
        ("cs", "Dovolí 2...Jc6 tah 3.d5?", "Ano, po 2… Jc6 může bílý hrát 3. d5."),
        ("en", "Does 2...Nc6 allow 3.d5?", "Yes, after 2… Nc6, White can play 3. d5."),
    ):
        # A grade first (QA: "2… Nc6: mistake. …") is rejected; the fallback still leads with the answer.
        for answers, attempts in (([required_citations], 1), ([lambda p: "2… Jc6: chyba. " + required_citations(p)], 3)):
            result, prompts = ask(question, b.fen(), "black", lines, answers, lang)
            text = plain(result["answer"]["text"])
            assert text.startswith(expected), (question, text)
            assert len(prompts) == attempts, (question, len(prompts))
        if "cxd4 capture" in question or "bere 2...cxd4" in question:
            assert ("Tahem 2… cxd4 bere černý pěšec z c5 bílého pěšce na d4" if lang == "cs" else
                    "With 2… cxd4, Black's pawn from c5 takes White's pawn on d4") in text, text


def test_material_in_points_is_explained_once_per_text():
    facts = Facts(you=chess.WHITE)
    up = C.material(chess.Board("4k3/pp6/8/8/8/8/8/RN2K1b1 w - - 0 1"), True, C.ROOT)
    even = C.material(chess.Board("4k3/8/8/8/8/8/8/1N2K1b1 w - - 0 1"), True, ("na konci", "at the end"))
    ids = [facts.add_claim(*up), facts.add_claim(*even)]
    for lang, gloss in (("cs", "(1 bod ≈ 1 pěšec)"), ("en", "(1 point ≈ 1 pawn)")):
        text = check(" ".join(f"[{cid}]." for cid in ids), facts, lang).text
        assert text.count(gloss) == 1 and text.index(gloss) < text.index(".")

def test_only_move_and_king_capture_questions_get_a_verified_lead_in_both_languages():
    before = chess.Board("r1bqk2r/1p1p1pp1/p1n1pn1p/2b5/2B1PB2/2N4N/PPP2PPP/R2QK2R b KQkq - 1 8")
    after = before.copy()
    after.push_san("Bd4")
    lines = {(after.fen(), None): [(["d1d2"], 30), (["d1d3"], 28)]}
    king = chess.Board("r1bq1knr/ppp2pNp/8/3p4/2n5/2Q3P1/PP2PP1P/RN2KB1R w KQ - 1 11")
    defended = king.copy()
    defended.push_san("Bg2")
    lines[defended.fen(), None] = [(["g8e7"], 0)]
    for lang, forced, capture, decision, defender in (
        ("cs", "Musí po 8...Sd4 bílý zahrát 9.Dd3?",
         "Po 11.Sg2 je jezdec na g7 krytý mou dámou, nebo ho může černý král vzít?",
         "Ne, 9. Dd3 není jediný možný tah; lze hrát i 9. Dd2.",
         "Ne, po 11. Sg2 černý král nemůže brát na g7. Po 11. Sg2 pole g7 kryje bílá dáma z c3."),
        ("en", "Must White play 9.Qd3 after 8...Bd4?",
         "After 11.Bg2 is the knight on g7 defended by my queen, or can the black king take it?",
         "No, 9. Qd3 is not the only legal move; 9. Qd2 is also legal.",
         "No, after 11. Bg2, Black's king cannot capture on g7. After 11. Bg2 g7 is defended by White's queen from c3."),
    ):
        for question, fen, human, expected in ((forced, before.fen(), "black", decision),
                                               (capture, king.fen(), "white", defender)):
            for answer, attempts in ((required_citations, 1), (lambda p: "Yes. " + required_citations(p), 3)):
                result, prompts = ask(question, fen, human, lines, [answer], lang)
                assert plain(result["answer"]["text"]) == expected
                assert len(prompts) == attempts


def test_direct_answers_to_legality_checks_captures_and_forced_moves():
    b = board_after(GAME_C)
    lines = {(b.fen(), None): [(["c4d5"], 400), (["g1f3"], -100)]}
    for lang, illegal, check_q, capture, forced, good in (
        ("cs", "Můžu zahrát 4.e5?", "Dává 4.cxd5 šach?", "Bere 4.cxd5 pěšce?",
         "Je 4.cxd5 jediný legální tah?", "Je 4.cxd5 jediný dobrý tah?"),
        ("en", "Can I play 4.e5?", "Does 4.cxd5 give check?", "Does 4.cxd5 take a pawn?",
         "Is 4.cxd5 the only legal move?", "Is 4.cxd5 the only good move?"),
    ):
        for question, positive in ((illegal, False), (check_q, False), (capture, True), (forced, False), (good, True)):
            result, prompts = ask(question, b.fen(), "white", lines, [required_citations], lang)
            expected = ("Ano, " if positive else "Ne, ") if lang == "cs" else ("Yes, " if positive else "No, ")
            assert result["answer"]["text"].startswith(expected), (question, result)
            assert len(prompts) == int(question != illegal)


def test_yes_no_tracks_the_actual_defender_and_only_legal_reply_not_the_notation():
    defended = board_after([*GAME_D, "Bg2"])
    open_square = defended.copy()
    open_square.remove_piece_at(chess.C3)
    only = chess.Board("7k/8/5K2/8/8/8/R7/7R b - - 0 1")
    lines = {(defended.fen(), None): [(["g8e7"], 0)], (open_square.fen(), None): [(["f8g7"], 0)],
             (only.fen(), None): [(["h8g8"], 0)]}
    for lang, target, move, forced, yes, no in (
        ("cs", "Může král vzít g7?", "Může černý 11…Kxg7?", "Je 1…Kg8 jediný tah?", "Ano, ", "Ne, "),
        ("en", "Can the king take g7?", "Can Black play 11...Kxg7?", "Is 1...Kg8 forced?", "Yes, ", "No, "),
    ):
        for question in (target, move):
            for board, lead in ((defended, no), (open_square, yes)):
                result, _ = ask(question, board.fen(), "white", lines, [required_citations], lang)
                assert result["answer"]["text"].startswith(lead), (question, result)
                assert "g7" in result["answer"]["text"]
        answer, _ = ask(forced, only.fen(), "black", lines, [required_citations], lang)
        assert plain(answer["answer"]["text"]).startswith(yes + "1… Kg8")


def test_recapture_on_the_same_square_is_decided_after_the_prefix():
    before = board_after(["e4", "d5"])
    after = before.copy()
    after.push_san("exd5")
    lines = {(after.fen(), None): [(["d8d5"], 0)]}
    for lang, question, answer in (
        ("cs", "Po 2.exd5 může dáma vzít na d5?", "Ano, tahem 2… Dxd5 bere černá dáma z d8"),
        ("en", "After 2.exd5, can the queen take d5?", "Yes, with 2… Qxd5, Black's queen from d8"),
        ("cs", "Může po 2.exd5 černý král vzít na d5?", "Ne, po 2. exd5 černý král nemůže brát na d5"),
        ("en", "Can the black king recapture on d5 after 2.exd5?", "No, after 2. exd5, Black's king cannot capture on d5"),
    ):
        result, _ = ask(question, before.fen(), "white", lines, [required_citations], lang)
        assert plain(result["answer"]["text"]).startswith(answer), (question, result)


def test_pawn_question_keeps_the_prefix_and_the_balance_of_the_exchange_even_on_fallback():
    b = board_after(GAME_C)
    after = b.copy()
    after.push_san("cxd5")
    lines = {(after.fen(), None): [(["g7g6"], 0)]}
    for lang, question, off_topic, expected in (
        ("en", "Which pawn takes which after 4.cxd5? Does that win a pawn overall?",
         "the verified lines show no forced mate",
         "With 4. cxd5, White's pawn from c4 takes Black's pawn on d5. Before 4. cxd5 Black has an extra pawn. "
         "After 4. cxd5 material is level."),
        ("cs", "Který pěšec bere kterého po 4.cxd5? Získám tím celkově pěšce?",
         "ověřené varianty neukazují vynucený mat",
         "Tahem 4. cxd5 bere bílý pěšec z c4 černého pěšce na d5. Před tahem 4. cxd5 má černý navíc pěšce. "
         "Po 4. cxd5 je materiál vyrovnaný."),
    ):
        for responses, attempts in (([cited(off_topic)], 3), ([cited(off_topic), required_citations], 2)):
            result, prompts = ask(question, b.fen(), "white", lines, responses, lang)
            assert len(prompts) == attempts
            assert result["moves"] == ["c4d5"] and plain(result["answer"]["text"]) == expected
        model = Model(required_citations)
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        root = board_after(GAME_C[:-1])
        analysis = {"positions": [{"fen": root.fen()}, {"fen": b.fen()}], "moves": [{"uci": "e6d5"}]}
        result = asyncio.run(coach.ask("user-1", {"humanColor": "white"}, analysis, 1, [], question, lang))
        text = plain(result["answer"]["text"])
        assert "3… exd5" in text and "e6" in text
        assert text.endswith("material is level." if lang == "en" else "materiál vyrovnaný.")


def test_question_about_my_move_requires_check_and_targets_of_the_selected_move_not_the_engine_reply():
    cases = [(chess.STARTING_FEN, "g1f3", ["g1f3", "e7e5", "f3e5"], "jezdec na f3", "knight on f3", "g5"),
             ("rnb1kbnr/pppp2pp/8/3Nq3/8/8/PPP1PPPP/R1BQKB1R w KQkq - 0 7",
              "d1d3", ["c1f4", "e5d5"], "dáma na d3", "queen on d3", "h7")]
    for fen, uci, pv, piece_cs, piece_en, target in cases:
        b = chess.Board(fen)
        positions = [pos(fen, [0, 1000, 0], [(pv, [0, 1000, 0])], played=uci)]
        b.push_uci(uci)
        positions.append(pos(b.fen(), [0, 1000, 0]))
        analysis = {"positions": positions, **summarise(positions, "white")}
        lines = {(fen, None): [(pv, 0)], (b.fen(), None): [([next(iter(b.legal_moves)).uci()], 0)]}
        for lang, question, negative, piece in (
            ("cs", "Dávám svým tahem šach? Co přesně napadám?", "nedává šach", piece_cs),
            ("en", "Does my move give check? What exactly do I attack?", "is not check", piece_en),
        ):
            for branch in ([], [uci]):
                model = Model(lambda prompt: required_citations(prompt).split(". ")[0] + ".")
                coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
                result = asyncio.run(coach.ask("user-1", {"humanColor": "white"}, analysis, 0, branch, question, lang))
                text = plain(result["answer"]["text"])
                assert len(model.prompts) == 3 and negative in text and piece in text and target in text
                assert text.startswith("Ne, " if lang == "cs" else "No, ")
                assert "[T" not in text and "xe5" not in text and "%" not in text


def test_named_piece_and_target_or_unverifiable_question():
    board = board_after(["Nf3"])
    lines = {(board.fen(), None): [(["e7e5"], 0)]}
    for lang, question, unknown, expected, unavailable, wrong in (
        ("en", "Does my knight on f3 attack e5?", "What does my rook on f3 attack?",
         "In this position your knight on f3 attacks e5.", "I can't verify that reliably right now.",
         "Your rook on f3 attacks e5."),
        ("cs", "Napadá můj jezdec na f3 pole e5?", "Co napadá moje věž na f3?",
         "V této pozici napadá tvůj jezdec na f3 pole e5.", "Tohle teď neumím spolehlivě ověřit.",
         "Tvoje věž na f3 napadá pole e5."),
    ):
        answer, prompts = ask(question, board.fen(), "white", lines, [required_citations], lang)
        assert len(prompts) == 1 and answer["answer"]["text"] == expected
        # A question the reader cannot place goes to the model; its claim about a rook that is not there is
        # rejected and the answer comes from the computed facts, never as a bare "cannot verify".
        answer, prompts = ask(unknown, board.fen(), "white", lines, ["{}", wrong], lang)
        text = plain(answer["answer"]["text"])
        assert len(prompts) == 4 and text and text != unavailable
        assert "rook on f3" not in text and "věž na f3" not in text


def test_questions_read_move_numbers_and_sides_in_both_notations():
    board = chess.Board(SICILIAN)
    e6, d5 = chess.Move.from_uci("e7e6"), chess.Move.from_uci("d4d5")
    for text in ("Can White play 3.d5 after 2...e6?", "Can White play 3.d5 after 2...e6? Which pawn is captured by "
                 "2...cxd4?", "After 2..e6, is 3. d5 good?", "Může bílý po 2...e6 zahrát 3.d5?",
                 "Může bílý po 2… e6 zahrát 3. d5?", "Co když po e6 bílý zahraje d5?"):
        parsed = notation.parse_question(board, text)
        assert (parsed.prefix, parsed.asked, parsed.problem) == ([e6], d5, None), text
    follow_up = notation.parse_question(board, "Is 2...Nc6 checkmate? After 3.d5, must my knight go back to b8?")
    assert (follow_up.prefix, follow_up.asked) == ([], chess.Move.from_uci("b8c6")), "3.d5 comes after the move asked"
    then = notation.parse_question(board, "Je po 2...Jc6 vynucený mat? Co napadá 3.d5?")
    assert (then.prefix, then.asked) == ([chess.Move.from_uci("b8c6")], d5)
    for text, problem, side in (("Proč ne 3.d5?", "wrong_side", chess.WHITE), ("Can White play d5?", "wrong_side",
                                chess.WHITE), ("Proč ne 7… e6?", "wrong_number", chess.BLACK),
                                ("Why not 2. d5?", "wrong_side", chess.WHITE)):
        parsed = notation.parse_question(board, text)
        assert (parsed.asked, parsed.problem, parsed.side) == (None, problem, side), text
    assert notation.parse_question(board, "Proč ne 2…d5?").asked == chess.Move.from_uci("d7d5")


def test_a_question_about_the_other_sides_move_is_answered_after_the_named_move():
    after_e6 = chess.Board(SICILIAN)
    after_e6.push_san("e6")
    lines = {(after_e6.fen(), None): [(["d4d5", "g8f6", "b1c3"], 40), (["g1f3", "d7d5"], 30)]}
    answer = cited("ano, 3.\u00a0d5 je legální tah")
    result, prompts = ask("Může bílý po 2...e6 zahrát 3.d5?", SICILIAN, "black", lines, [answer], "cs")
    assert result["checked"] == {"san": "d5", "uci": "d4d5", "legal": True, "after": "2… e6"}
    assert result["moves"] == ["e7e6"] and plain(result["answer"]["text"]) == "Ano, 3. d5 je legální tah."
    assert len(prompts) == 1
    assert '"tah": "d5"' in prompts[0] and '"naTahu": "bílý"' in prompts[0]

    english, _ = ask("Can White play 3.d5 after 2...e6?", SICILIAN, "black", lines,
                     [cited("yes, 3.\u00a0d5 is legal")], "en")
    assert english["checked"]["after"] == "2… e6"
    assert plain(english["answer"]["text"]) == "Yes, 3. d5 is legal."

    misread, prompts = ask("Can Black play 3.d5?", SICILIAN, "black", lines, ["unused"], "en")
    assert misread["checked"] is None and not prompts
    assert misread["answer"]["text"].startswith("In this position Black is to move, so 3. d5 for White can't")
    cs, _ = ask("Proč ne 7… e6?", SICILIAN, "black", lines, ["unused"], "cs")
    assert cs["answer"]["text"].startswith("Číslo tahu v otázce (7… e6) nesedí na tuto pozici: tady je na řadě 2. tah")

    # Asked at the position after 2… Nc6 about 2… e6: the question is about the move that led there.
    after_nc6 = chess.Board(SICILIAN)
    after_nc6.push_san("Nc6")
    earlier, _ = ask("Why not 2...e6?", None, "black", {(SICILIAN, None): [(["c5d4"], 30)]}, ["Fine."], "en", ply=1,
                     positions=[{"fen": SICILIAN}, {"fen": after_nc6.fen()}])
    assert earlier["ply"] == 0 and earlier["checked"]["uci"] == "e7e6"


AFTER_NC6 = "r1bqkbnr/pp1ppppp/2n5/2p5/3PP3/8/PPP2PPP/RNBQKBNR w KQkq - 1 3"
NC6_LINES = {(SICILIAN, None): [(["c5d4", "g1f3", "e7e5"], 30)],
             (SICILIAN, "b8c6"): [(["b8c6", "d4d5", "c6b8"], 150)],
             (AFTER_NC6, None): [(["d4d5", "c6b8", "f2f4"], 150)]}


def test_a_rejected_answer_is_written_again_not_cut():
    # B, question 2: the cut answer kept only "d5 attacks c6, Nb8". Now the model hears why and answers again.
    first = "No, Nc6 doesn’t force mate; it’s a mistake. The pawn advance d5 attacks your knight on c6."
    result, prompts = ask("Does 2...Nc6 force mate? What does 3.d5 attack?", SICILIAN, "black", NC6_LINES,
                          [first, cited("the verified lines show no forced mate", "No. 2… Nc6 is a mistake. ")], "en")
    assert plain(result["answer"]["text"]) == ("The verified lines show no forced mate. "
                                              "After 3. d5 the opponent's pawn on d5 attacks your knight on c6.")
    assert len(prompts) == 3 and "Your previous answer failed the fact check" in prompts[1]
    assert "missing part of the answer" in prompts[2]
    assert "Rejected parts:" in prompts[1] and "doesn’t force mate" in prompts[1]

    # A, question 2, in Czech: the same, and when every attempt fails the player gets the verified facts.
    result, prompts = ask("Vede 2...Jc6 k vynucenému matu?", SICILIAN, "black", NC6_LINES,
                          ["Ne, 2… Jc6 nevede k vynucenému matu, ale tah je chyba."], "cs")
    assert len(prompts) == 3, "two retries"
    text = plain(result["answer"]["text"])
    assert text == "Ověřené varianty neukazují vynucený mat."
    # "Is there a forced mate after 2… Nc6?" asks about the position after it.
    after, _ = ask("Je po 2...Jc6 vynucený mat?", SICILIAN, "black", NC6_LINES, ["Ne, mat tu není."], "cs")
    assert after["moves"] == ["b8c6"] and plain(after["answer"]["text"]) == \
        "Ověřené varianty neukazují vynucený mat."


def test_a_fallback_answer_keeps_what_the_question_asked():
    # D, question 2: "Is 11. Nh5 mate, check or a retreat? What does my knight on h5 attack?" was cut to one
    # unrelated sentence. Without a passing answer the player still gets check, reach and mate from the claims.
    fen = "r1bq1knr/ppp2pNp/8/3p4/2n5/2Q3P1/PP2PP1P/RN2KB1R w KQ - 1 11"
    lines = {(fen, None): [(["g7h5", "d8g5", "h5f4"], 120), (["f1g2", "d8f6"], 60)]}
    wrong = "11. Jh5 je ústup a nedává šach. V ověřené variantě po Dg5 zahraješ Jf4 a napadneš dámu."
    result, _ = ask("Je 11.Jh5 mat, šach, nebo jen ústup? Co můj jezdec na h5 napadá?", fen, "white", lines,
                    [wrong], "cs")
    assert plain(result["answer"]["text"]) == (
        "11. Jh5 nedává šach. Po 11. Jh5 napadá tvůj jezdec na h5 pole g3, f4, f6 a g7, ale žádnou figuru soupeře.")
    english, _ = ask("Is 11.Nh5 mate, check or just a retreat?", fen, "white", lines, ["11. Nh5 is mate."], "en")
    assert plain(english["answer"]["text"]) == "11. Nh5 is not check."


def test_move_lesson_rejects_free_prose_and_keeps_the_consequence_separate_from_the_alternative():
    # B, "Explain more": dropping the 2… cxd4 sentence left "After 3. Nf3" without its branch.
    after_nc6 = chess.Board(SICILIAN)
    after_nc6.push_san("Nc6")
    positions = [pos(SICILIAN, [300, 400, 300], [(["c5d4", "g1f3", "e7e5"], [300, 400, 300]),
                                                 (["e7e6", "b1c3"], [320, 400, 280])], played="b8c6"),
                 pos(after_nc6.fen(), [600, 300, 100], [(["d4d5", "c6b8"], [600, 300, 100])])]
    positions[1]["ply"] = 1
    analysis = {"positions": positions, **summarise(positions, "black")}
    game = {"gameId": "g-b", "revision": 1, "humanColor": "black", "mode": "training"}
    data, facts, variants = move_facts(analysis, game, 0)
    assert any(v["id"].endswith("better") for v in variants), "the played move keeps its engine variants"
    assert move_facts(analysis, game, 1)[0]["pozice"]["fen"] == after_nc6.fen(), "the final position works too"

    torso = ("Better is 2… cxd4, removing White’s d4-pawn. 2… cxd4 takes the pawn on e4. After 3. Nf3, you play "
             "3… e5 to support your pawn on d4.")
    for answer in (torso, '{"0":"[T999]"}', '{"0":"[T1]. Qh5."}'):
        model = Model(answer)
        coach = Coach(MemoryRepository(), model, DeepEngines({}), make_settings())
        text = asyncio.run(coach.explain("user-1", game, analysis, 0, "en"))["text"]
        assert not model.prompts and "Nf3" not in text and "[T" not in text and "Qh5" not in text
        assert "knight on c6" in text and "cxd4" in text and "pawn on d4" in text


# ------------------------------------------------------ open questions in plain words

# Black's knight on e5 is attacked by the queen on e2; 9… f6 defends it. Castling instead leaves it to 10. Qxe5.
PINNED_KNIGHT = "e4 e5 Nf3 Nc6 Bb5 Nf6 O-O Bc5 Nc3 Bd4 Nxd4 exd4 Nd5 Nxd5 exd5 Ne5 Qe2 f6".split()
READ_CASTLE = json.dumps({"kind": "hypothetical", "polar": True, "focus": ["e5"],
                          "lines": [{"start": "before", "moves": ["O-O", "Qxe5"]}]})


def open_game(moves: list[str], cls: str = "best"):
    board, fens, ucis = chess.Board(), [chess.STARTING_FEN], []
    for san in moves:
        move = board.parse_san(san)
        ucis.append(move.uci())
        board.push(move)
        fens.append(board.fen())
    positions = [{"fen": fen} for fen in fens]
    analysis = {"positions": positions,
                "moves": [{"uci": uci, "san": san, "cls": cls} for uci, san in zip(ucis, moves)]}
    game = {"gameId": "g-open", "humanColor": "black", "moves": [{"uci": uci} for uci in ucis]}
    return game, analysis


def castle_lines():
    """f6 holds; castling instead lets the queen take the knight for nothing."""
    before = board_after(PINNED_KNIGHT[:-1])
    after = board_after(PINNED_KNIGHT)
    return {(before.fen(), None): [(["f7f6", "f2f4", "e8g8"], 40)],
            (before.fen(), "e8g8"): [(["e8g8", "e2e5", "d7d6", "e5g3", "d8f6", "b5e2"], 420)],
            (after.fen(), None): [(["f2f4", "e8g8", "f4e5"], 40), (["a2a3", "e8g8"], 30)]}


def test_castling_sacrifice_question_is_answered_from_the_engine_line():
    """The question that once got only "I can't verify that": castling instead of 9… f6, is losing the knight to the
    queen a sacrifice? The model reads it into a line, the engine computes it and the answer says no."""
    game, analysis = open_game(PINNED_KNIGHT)
    for lang, question, answer, wanted in (
        ("cs", "Ale pokud udělám rošádu tak přijdu o jezdce jeho dámou, je to tedy oběť?",
         "Ne, není to oběť. Po 9… O-O 10. Dxe5 přijdeš o jezdce a nic za něj nedostaneš. "
         "Proto bylo 9… f6 dobré: kryje tvého jezdce na e5.",
         ("Ne, ", "přijdeš o jezdce", "9… f6")),
        ("en", "But if I castle I lose the knight to his queen, so is it a sacrifice?",
         "No, it is not a sacrifice. After 9… O-O 10. Qxe5 you lose your knight and get nothing for it. "
         "That is why 9… f6 was good: it defends your knight on e5.",
         ("No, ", "you lose your knight", "9… f6")),
    ):
        model = Model(READ_CASTLE, answer)
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_lines()), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 18, [], question, lang))
        text = plain(result["answer"]["text"])
        assert len(model.prompts) == 2 and all(w in text for w in wanted), text
        facts = plain(model.prompts[1])
        assert ("9… O-O proto není oběť, ale ztráta materiálu bez náhrady" if lang == "cs" else
                "so 9… O-O is not a sacrifice but material lost for nothing") in facts
        assert ("tah 9… f6 kryje tvého jezdce na e5" if lang == "cs" else "9… f6 defends your knight on e5") in facts
        line = next(v for v in result["answer"]["variants"] if v["id"] == "ask-line-1")
        assert line["moves"][:2] == ["e8g8", "e2e5"] and line["fen"] == board_after(PINNED_KNIGHT[:-1]).fen()


def test_open_answer_falls_back_to_the_computed_facts():
    """A model that keeps inventing (or is down) still leaves a useful answer about the asked line, never "I can't"."""
    game, analysis = open_game(PINNED_KNIGHT)
    for lang, question, invented, wanted in (
        ("cs", "Co kdybych místo toho udělal rošádu? Je to oběť?", "Po 9… O-O 10. Dxe5 získáš dámu.",
         ("Ne, ", "přijdeš o jezdce", "není oběť")),
        ("en", "What if I had castled instead? Is it a sacrifice?", "After 9… O-O 10. Qxe5 you win the queen.",
         ("No, ", "you lose a knight", "not a sacrifice")),
    ):
        model = Model(READ_CASTLE, invented)
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_lines()), make_settings())
        text = plain(asyncio.run(coach.ask("user-1", game, analysis, 18, [], question, lang))["answer"]["text"])
        assert len(model.prompts) == 4 and all(w in text for w in wanted), text
        assert "neumím" not in text and "can't" not in text and "queen" not in text.split(".")[0].replace("Qxe5", "")

    class Down(Model):
        async def complete(self, *_a, **_kw):
            raise RuntimeError("model down")

    coach = Coach(MemoryRepository(), Down(), DeepEngines(castle_lines()), make_settings())
    text = plain(asyncio.run(coach.ask("user-1", game, analysis, 18, [], "Co mi teď hrozí?", "cs"))["answer"]["text"])
    assert text and "neumím" not in text and "10. f4" in text


def test_open_question_in_a_branch_and_off_topic():
    """A question inside a branch is read in that position; an off-topic one gets a polite answer."""
    game, analysis = open_game(PINNED_KNIGHT)
    castled = board_after(PINNED_KNIGHT[:-1])
    castled.push_san("O-O")
    lines = {(castled.fen(), None): [(["e2e5", "d7d6", "e5g3"], 420)]}
    read = json.dumps({"kind": "threat", "polar": False, "focus": [], "lines": []})
    for lang, question, wanted in (("cs", "Co mi teď hrozí?", "soupeř hrozí tahem 10. Dxe5 vzít tvého jezdce na e5"),
                                   ("en", "What is my opponent threatening?",
                                    "the opponent threatens 10. Qxe5 to take your knight on e5")):
        model = Model(read, lambda prompt: "[" + re.findall(rf"\[(T\d+)\] {re.escape(wanted)}\"", plain(prompt))[0] + "].")
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 17, ["e8g8"], question, lang))
        assert result["moves"] == ["e8g8"] and plain(result["answer"]["text"]).lower().startswith(wanted.lower())
    for lang, question, polite in (("cs", "Jaké bude zítra počasí?", "jsem šachový trenér"),
                                   ("en", "What's the weather tomorrow?", "I'm your chess coach")):
        model = Model(json.dumps({"kind": "off_topic", "polar": False, "focus": [], "lines": []}), "unused")
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_lines()), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 18, [], question, lang))
        assert len(model.prompts) == 1 and polite in result["answer"]["text"] and not result["answer"]["variants"]


def test_plain_questions_go_to_the_model_reading_and_notation_to_the_exact_reader():
    game, analysis = open_game(PINNED_KNIGHT)
    for question in ("Co když udělám rošádu?", "Je to oběť?", "Proč ne rošáda?", "Co mi hrozí?", "Jaký je tady plán?",
                     "Kde mám slabinu?", "Můžu vzít pěšce?", "What if I castle?", "Where is my weakness?"):
        model = Model(json.dumps({"kind": "plan", "polar": False, "focus": [], "lines": []}), "Hraj dál.")
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_lines()), make_settings())
        asyncio.run(coach.ask("user-1", game, analysis, 18, [], question, "cs"))
        assert '"questionLanguage"' in model.prompts[0], question
    model = Model(lambda prompt: required_citations(prompt))
    coach = Coach(MemoryRepository(), model, DeepEngines(castle_lines()), make_settings())
    asyncio.run(coach.ask("user-1", game, analysis, 18, [], "Proč ne 10. f4?", "cs"))
    assert '"questionLanguage"' not in model.prompts[0]


def test_castling_that_is_no_longer_possible_is_explained_not_guessed():
    """The king has already moved: the answer says so (model or fallback), instead of inventing a reason."""
    moves = "e4 e5 Nf3 Nc6 Bc4 Ke7 Nc3 d6".split()
    game, analysis = open_game(moves)
    lines = {(board_after(moves).fen(), None): [(["d2d4", "c8g4"], 30)]}
    read = json.dumps({"kind": "why_not", "polar": False, "focus": [], "lines": []})
    for lang, question, wanted in (("cs", "Proč tady nemůžu udělat rošádu?", "tvůj král už se pohnul z výchozího pole"),
                                   ("en", "Why can't I castle here?", "your king has already left its starting square")):
        model = Model(read, lambda prompt: "[" + re.findall(rf"\[(T\d+)\] {re.escape(wanted)}", plain(prompt))[0] + "].")
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        text = plain(asyncio.run(coach.ask("user-1", game, analysis, 8, [], question, lang))["answer"]["text"])
        assert wanted.lower() in text.lower() and len(model.prompts) == 2, text

    class AnswerDown(Model):
        async def complete(self, *_a, **kw):
            if kw.get("purpose") == "ask-read":
                return read
            raise RuntimeError("model down")

    coach = Coach(MemoryRepository(), AnswerDown(), DeepEngines(lines), make_settings())
    text = plain(asyncio.run(coach.ask("user-1", game, analysis, 8, [], "Proč nemůžu udělat rošádu?", "cs"))["answer"]["text"])
    assert text.lower().startswith("tvůj král už se pohnul"), text


def test_a_move_that_removes_the_threat_may_be_said_to_stop_it():
    """"That stops the threat to your bishop" is accepted only for a move after which the threat is gone."""
    moves = "e4 e5 Nf3 Nc6 Bc4 Nf6 Nc3 d5".split()
    game, analysis = open_game(moves)
    game["humanColor"] = "white"
    board = board_after(moves)
    lines = {(board.fen(), None): [(["e4d5", "f6d5"], 20)],
             (board.fen(), "h2h3"): [(["h2h3", "d5c4"], -350)]}
    null = board.copy(stack=False)
    null.push(chess.Move.null())
    lines[(null.fen(), None)] = [(["d5c4", "d1e2"], -350)]
    for line, answer, ok in ((["exd5"], "Yes, take the pawn with 5. exd5. That stops the threat to your bishop on c4.", True),
                             (["h3"], "No, 5. h3 is worse. That stops the threat to your bishop on c4.", False)):
        read = json.dumps({"kind": "capture", "polar": True, "focus": [], "lines": [{"start": "now", "moves": line}]})
        model = Model(read, answer, answer, answer)
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        text = plain(asyncio.run(coach.ask("user-1", game, analysis, 8, [], "Should I take the pawn?", "en"))["answer"]["text"])
        assert (text == plain(answer)) == ok and (len(model.prompts) == 2) == ok, text

def test_open_answers_may_deny_a_verdict_or_say_the_material_is_level():
    """Plain sentences the open validator once rejected though the facts said exactly that."""
    from tomchess.coach.validate import Facts, check

    board = board_after(PINNED_KNIGHT[:-1])

    def facts(grade):
        f = Facts(you=chess.BLACK)
        f.root(board)
        f.add_line(["f6"], board, detail=True)
        f.grade("f6", grade, board)
        f.add_claim("v této pozici je materiál vyrovnaný", "in this position material is level")
        f.add_claim("soupeř teď nemá žádnou přímou hrozbu", "the opponent has no direct threat right now")
        f.add_claim("tah 9… f6 kryje tvého jezdce na e5", "9… f6 defends your knight on e5")
        f.open, f.standing = True, "level"
        return f

    for text, grade, ok in (
        ("9… f6 defended your knight on e5, but it was a blunder.", "blunder", True),
        ("9… f6 defended your knight on e5, but it wasn’t a good move.", "blunder", True),
        ("9… f6 defended your knight on e5, but it wasn’t a good move.", "best", False),
        ("Zahrál jsi 9… f6, ale nebyl to dobrý tah.", "mistake", True),
        ("9… f6 defended your knight on e5, but it was a good move.", "blunder", False),
        ("Your opponent has no direct threat right now.", "blunder", True),
        ("Material is equal.", "blunder", True),
        ("Materiál je vyrovnaný.", "blunder", True),
        ("Material is equal, and you win a pawn.", "blunder", False),
    ):
        rejected = check(text, facts(grade), "cs" if text.startswith(("Zahrál", "Materiál")) else "en").rejected
        assert (not rejected) == ok, (text, grade, rejected)

def test_open_answers_read_the_subject_the_owner_and_a_parried_mate():
    """"jeho dáma vezme tvého pěšce" (the queen is the subject), "your opponent's knight" (not yours) and "3… g6 stops
    the mate" (the threat is gone after it), each against the board."""
    from tomchess.coach import asking
    from tomchess.coach.validate import Facts, check

    board = board_after("e4 e5 Bc4 Nc6 Qh5".split())
    null = board.copy(stack=False)
    null.push(chess.Move.null())
    mate = chess.Move.from_uci("h5f7")
    assert asking.parry_claim(null, mate, board, chess.Move.from_uci("g7g6"))
    assert asking.parry_claim(null, mate, board, chess.Move.from_uci("d8e7"))
    assert asking.parry_claim(null, mate, board, chess.Move.from_uci("a7a6")) is None

    def facts():
        f = Facts(you=chess.BLACK)
        f.root(board)
        f.add_line(["g6", "Df3"], board, endorse_from=0)
        f.add_line(["Dxf7#"], null, endorse_from=0, detail=True)
        f.add_claim("soupeř hrozí tahem 4. Dxf7# vzít tvého pěšce na f7", "the opponent threatens 4. Qxf7# to take your pawn on f7")
        f.add_claim("4. Dxf7# dává mat", "4. Qxf7# is checkmate")
        f.add_claim("po 3… g6 napadá tvůj pěšec na g6 soupeřovu dámu na h5",
                    "after 3… g6 your pawn on g6 attacks the opponent's queen on h5")
        f.add_claim("tvůj jezdec na c6 kryje pěšce na e5", "your knight on c6 defends the pawn on e5")
        f.parries.add((board.fen(), "g7g6"))
        f.open, f.standing = True, "level"
        return f

    for text, lang, ok in (
        ("Soupeř ti hrozí matem tahem 4. Dxf7#: jeho dáma vezme tvého pěšce na f7.", "cs", True),
        ("Soupeř ti hrozí matem tahem 4. Dxf7#: jeho dáma vezme tvého jezdce na c6.", "cs", False),
        ("Zahraj 3… g6: tím matu zabráníš a zároveň napadneš soupeřovu dámu na h5.", "cs", True),
        ("Play 3… g6: that stops the mate.", "en", True),
        ("Play 3… Qe7: that stops the mate.", "en", False),
        ("After 3… g6 your pawn attacks your opponent’s queen on h5.", "en", True),
        ("After 3… g6 your pawn attacks your queen on h5.", "en", False),
    ):
        rejected = check(text, facts(), lang).rejected
        assert (not rejected) == ok, (text, rejected)

def test_a_line_the_engine_cut_inside_an_exchange_is_finished_before_counting_material():
    """Stockfish may stop its line at "7. Sxf7+ Vxf7": the recapture 8. Jxf7 must be counted, not "only a pawn"."""
    moves = "e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d3 d6 Ng5 O-O".split()
    game, analysis = open_game(moves)
    game["humanColor"] = "white"
    board = board_after(moves)
    cut = board.copy()
    cut.push_san("Bxf7+")
    cut.push_san("Rxf7")
    lines = {(board.fen(), None): [(["c2c3", "h7h6"], 20)],
             (board.fen(), "c4f7"): [(["c4f7", "f8f7"], -250)],
             (cut.fen(), None): [(["g5f7", "g8f7", "c2c3"], -250)]}
    read = json.dumps({"kind": "hypothetical", "polar": True, "focus": [],
                       "lines": [{"start": "current", "moves": ["Bxf7+"]}]})
    model = Model(read, "Ne.")
    coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
    result = asyncio.run(coach.ask("user-1", game, analysis, 12, [], "Is it a good idea to sacrifice my bishop?", "en"))
    facts = plain(model.prompts[1])
    assert "7. Bxf7+ Rxf7 8. Nxf7 Kxf7" in facts and "win only a pawn" not in facts, facts
    assert "you lose a bishop and a knight but win a rook and a pawn" in facts
    assert "two minor pieces are usually worth more than a rook and a pawn" in facts
    line = next(v for v in result["answer"]["variants"] if v["id"] == "ask-line-1")
    assert line["moves"][:4] == ["c4f7", "f8f7", "g5f7", "g8f7"]
def test_a_threat_that_wins_a_piece_a_move_later_is_named_and_a_defended_piece_may_be_called_defended():
    """"Co mi teď hrozí?" after 9… f6: 10. f4 attacks the pinned knight, which falls only on the next move (11. fxe5).
    The answer may say so and may call the knight defended; a capture of a piece no fact mentions is rejected."""
    game, analysis = open_game(PINNED_KNIGHT)
    after = board_after(PINNED_KNIGHT)
    lines = castle_lines()
    lines[(after.fen(), None)] = [(["f2f4", "e8g8", "f4e5", "f6e5", "d5d6"], 260)]
    read = json.dumps({"kind": "threat", "polar": False, "focus": [], "lines": []})
    for lang, question, answer, claim in (
        ("cs", "Co mi teď hrozí?",
         "Hrozí ti 10. f4: soupeř pěšcem napadne tvého jezdce na e5. Jezdec je sice krytý, ale v ověřené variantě "
         "ho soupeř sebere tahem 11. fxe5.",
         "soupeř hrozí tahem 10. f4 a ve variantě pak tahem 11. fxe5 vezme tvého jezdce na e5"),
        ("en", "What is my opponent threatening?",
         "Your opponent threatens 10. f4, attacking your knight on e5. The knight is defended, but in the line your "
         "opponent then takes it with 11. fxe5.",
         "the opponent threatens 10. f4 and in the line then takes your knight on e5 with 11. fxe5"),
    ):
        model = Model(read, answer)
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        text = plain(asyncio.run(coach.ask("user-1", game, analysis, 18, [], question, lang))["answer"]["text"])
        assert claim in plain(model.prompts[1]) and len(model.prompts) == 2 and text == plain(answer), text

    wrong = "Hrozí ti 10. f4 a soupeř ti pak sebere dámu."
    model = Model(read, wrong, wrong, wrong)
    coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
    text = plain(asyncio.run(coach.ask("user-1", game, analysis, 18, [], "Co mi teď hrozí?", "cs"))["answer"]["text"])
    assert len(model.prompts) == 4 and "dámu" not in text and "jezdce" in text, text

def test_a_question_about_a_term_frees_general_sentences_but_not_the_term_applied_to_the_board():
    """"Co je to vidlička?" may be answered in general; "here 8… d5 was a pawn fork" still needs a computed fact."""
    from tomchess.coach.validate import Facts, check

    board = board_after("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+ Bd2 Bxd2+ Nbxd2 d5".split())
    f = Facts(you=chess.WHITE)
    f.root(board)
    f.add_line(["exd5", "Jxd5"], board, endorse_from=0)
    f.add_claim("8… d5 napadá tvého střelce na c4", "8… d5 attacks your bishop on c4")
    f.allowed, f.open, f.standing = {"*"}, True, "level"
    for text, ok in (("Vidlička je dvojí útok: jedna figura napadne dva cíle najednou.", True),
                     ("Tady ti soupeř dal pěšcovou vidličku.", False),
                     ("Soupeřův pěšec po 8… d5 napadá tvého střelce na c4.", True)):
        assert (not check(text, f, "cs").rejected) == ok, text

def test_a_free_capture_is_a_threat_even_when_the_position_is_already_lost():
    """After 10. f4 it is your move and the game is lost either way, so the expected score hardly moves; fxe5 still
    wins your pinned knight and must be named as the threat, not "no direct threat"."""
    moves = PINNED_KNIGHT + ["f4"]
    game, analysis = open_game(moves)
    board = board_after(moves)
    null = board.copy(stack=False)
    null.push(chess.Move.null())
    lines = {(board.fen(), None): [(["e8g8", "f4e5", "f6e5"], 700)],
             (null.fen(), None): [(["f4e5", "f6e5", "d5d6"], 900)]}
    read = json.dumps({"kind": "threat", "polar": False, "focus": [], "lines": []})
    model = Model(read, "Hrozí ti 11. fxe5: soupeř ti vezme jezdce na e5.")
    coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
    text = plain(asyncio.run(coach.ask("user-1", game, analysis, 19, [], "Co mi teď hrozí?", "cs"))["answer"]["text"])
    facts = plain(model.prompts[1])
    assert "soupeř hrozí tahem 11. fxe5 vzít tvého jezdce na e5" in facts and "nemá žádnou přímou" not in facts, facts
    assert text == "Hrozí ti 11. fxe5: soupeř ti vezme jezdce na e5.", text

# 1.e4 e5 2.Nf3 Nc6 3.Bb5 Nf6 4.Nc3 Bb4 5.a3 Bc5 6.b4 Bd4 7.Nxd4 exd4 8.Nd5 Nxd5 9.exd5 Ne5 10.Qe2 f6: the player has
# Black; 10… d6 is illegal (the d7 pawn is pinned by the bishop on b5) and castling lets the queen take on e5.
G1 = "e4 e5 Nf3 Nc6 Bb5 Nf6 Nc3 Bb4 a3 Bc5 b4 Bd4 Nxd4 exd4 Nd5 Nxd5 exd5 Ne5 Qe2 f6".split()
STORED_CASTLE = {"uci": "e8g8", "san": "O-O", "pv": ["e8g8"], "pvSan": ["O-O"], "cp": 0, "mate": None,
                 "wdl": [0, 1000, 0]}


class Recording(Model):
    """The model stub that also records the tier and reasoning effort of every call."""

    def __init__(self, *answers):
        super().__init__(*answers)
        self.calls = []

    async def complete(self, instructions, prompt, tier="main", max_output_tokens=1500, effort="low", **kw):
        self.calls.append((tier, effort, kw.get("schema") is not None))
        return await super().complete(instructions, prompt, tier, max_output_tokens, effort, **kw)


class Outage(Model):
    async def complete(self, *_a, **_kw):
        raise RuntimeError("model down")


def castle_exchange(settled: bool = True):
    """After 10… O-O 11. Dxe5 Ve8 the queen is pinned on the e-file; 12. De2 still loses it to 12… Vxe2+ 13. Sxe2."""
    before = board_after(G1[:-1])
    took = board_after(G1[:-1] + ["O-O", "Qxe5"])
    back = board_after(G1[:-1] + ["O-O", "Qxe5", "Re8", "Qe2"])
    done = board_after(G1[:-1] + ["O-O", "Qxe5", "Re8", "Qe2", "Rxe2+", "Bxe2"])
    lines = {(before.fen(), None): [(["e8g8", "e1g1"], 0)],
             (board_after(G1).fen(), None): [(["f2f4", "e8g8", "f4e5"], 300)],
             (took.fen(), None): [(["f8e8", "e5e2"], -300)],
             (done.fen(), None): [(["d7d6"], -100)]}
    if settled:
        lines[(back.fen(), None)] = [(["e8e2", "b5e2"], -100)]
    return lines


def test_a_move_asked_instead_of_an_earlier_one_is_read_for_that_side_and_explained_when_illegal():
    """QA04: "Mohl jsem místo 10...f6 zahrát 10...d6?" judges Black's 10… d6 (illegal: the d7 pawn is pinned by the
    bishop on b5 to the king), never 10… f6 and never White's d5–d6, also after White's reply and in a branch; the
    model is not asked. White's real 11. d6 after castling stays White's legal move."""
    game, analysis = open_game(G1 + ["f4"], "blunder")
    analysis["positions"][19]["lines"] = [dict(STORED_CASTLE)]
    lines = castle_exchange()
    castled = board_after(G1[:-1] + ["O-O"])
    lines[(castled.fen(), None)] = [(["e2e5", "f8e8"], 0)]
    for ply, branch, lang, question in (
        (20, [], "cs", "Mohl jsem místo 10...f6 zahrát 10...d6? Jak by soupeř odpověděl?"),
        (20, [], "en", "Could I have played 10...d6 instead of 10...f6? Show the line."),
        (19, ["e8g8"], "cs", "Mohl jsem místo právě zahrané rošády zahrát d6? Co by pak udělal bílý?"),
        (19, ["e8g8"], "en", "Could I have played d6 instead of castling on my last move? What would White do?"),
        (21, [], "cs", "Mohl jsem místo 10...f6 zahrát 10...d6?"),
        (19, ["e8g8", "f2f4"], "en", "Could I have played 10...d6 instead of castling?"),
    ):
        model = Recording("{}")
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, ply, branch, question, lang))
        text = plain(result["answer"]["text"])
        assert (result["ply"], result["moves"]) == (19, []), question
        assert result["checked"] == {"text": "d6", "legal": False} and result["answer"]["variants"] == []
        assert not model.calls and "f6" not in text and "11. d6" not in text, text
        if lang == "cs":
            assert text.startswith("Ne, tah d6 v této pozici zahrát nejde.") and "pěšec na d7 je vázaný" in text
            assert "střelcem z b5 ke králi na e8" in text and "Nejlepší tah tu podle enginu je 10… O-O." in text
        else:
            assert text.startswith("No, d6 cannot be played in this position.") and "pawn on d7 is pinned" in text
            assert "bishop on b5 to the king on e8" in text and "The engine's best move here is 10… O-O." in text

    for lang, question in (("cs", "Co když bílý zahraje 11. d6?"), ("en", "What if White plays 11. d6?")):
        coach = Coach(MemoryRepository(), Model("{}"), DeepEngines(lines), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 19, ["e8g8"], question, lang))
        assert result["checked"] == {"san": "d6", "uci": "d5d6", "legal": True}
        assert (result["ply"], result["moves"]) == (19, ["e8g8"])


def test_castling_asked_with_its_number_instead_of_the_move_just_played_in_a_branch_for_either_colour():
    """"Co kdybych místo 10… f6 zahrál 10… O-O?" at the end of a branch is about the position before that branch move,
    for Black and for White alike."""
    game, analysis = open_game(G1)
    lines = castle_exchange()
    white_moves = "e4 e5 Nf3 Nc6 Bc4 Bc5".split()
    white_game, white_analysis = open_game(white_moves)
    white_game["humanColor"] = "white"
    white_lines = {(board_after(white_moves).fen(), None): [(["e1g1", "g8f6"], 0)]}
    for g, a, ls, ply, branch, back, uci, lang, question in (
        (game, analysis, lines, 18, ["d1e2", "f7f6"], ["d1e2"], "e8g8", "cs", "Co kdybych místo 10… f6 zahrál 10… O-O?"),
        (game, analysis, lines, 18, ["d1e2", "f7f6"], ["d1e2"], "e8g8", "en",
         "What if I had played 10... O-O instead of 10... f6?"),
        (game, analysis, lines, 18, ["d1e2", "f7f6"], ["d1e2"], "e8g8", "cs", "A co 10… O-O?"),
        (white_game, white_analysis, white_lines, 6, ["d2d3"], [], "e1g1", "cs", "Co kdybych místo 4. d3 zahrál 4. O-O?"),
        (white_game, white_analysis, white_lines, 6, ["d2d3"], [], "e1g1", "en",
         "What if I had played 4. O-O instead of 4. d3?"),
        (white_game, white_analysis, white_lines, 6, ["d2d3"], [], "e1g1", "en", "And 4. O-O?"),
    ):
        coach = Coach(MemoryRepository(), Model("{}"), DeepEngines(ls), make_settings())
        result = asyncio.run(coach.ask("user-1", g, a, ply, branch, question, lang))
        assert (result["ply"], result["moves"], result["checked"]["uci"]) == (ply, back, uci), question
        assert result["checked"]["legal"] and "O-O" in result["answer"]["text"]


def test_exact_answers_use_the_ask_deployment_and_effort_and_survive_an_outage():
    """Every model call of a question (first answer and rewrites) goes to the ask deployment with its effort; when the
    model is down the verified facts still answer, with an honest note instead of an error or a bare apology."""
    board = chess.Board()
    lines = {(board.fen(), None): [(["e2e4", "e7e5"], 30)]}
    analysis = {"positions": [{"fen": board.fen()}], "moves": []}
    game = {"gameId": "g-ask", "humanColor": "white"}
    for lang, question, invented, note in (
        ("cs", "Proč ne Jf3?", "Jf3 vyhrává dámu.", "zkus se za chvíli zeptat znovu"),
        ("en", "Why not Nf3?", "Nf3 wins the queen.", "ask again in a moment"),
    ):
        model = Recording(invented, required_citations)
        coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings(azure_openai_ask_effort="medium"))
        result = asyncio.run(coach.ask("user-1", game, analysis, 0, [], question, lang))
        assert len(model.calls) >= 2 and all(call[:2] == ("ask", "medium") for call in model.calls), model.calls
        assert result["checked"]["uci"] == "g1f3"

        coach = Coach(MemoryRepository(), Outage(), DeepEngines(lines), make_settings())
        text = plain(asyncio.run(coach.ask("user-1", game, analysis, 0, [], question, lang))["answer"]["text"])
        assert ("Jf3" in text or "Nf3" in text) and note in text, text
        assert "neumím" not in text and "can't verify" not in text


def test_a_capture_after_the_asked_move_is_the_reply_not_the_asked_move_itself():
    """Astra: "Když zahraju 10… O-O, může jeho dáma vzít jezdce na e5?" asks about White's 11. Dxe5 after castling,
    not whether castling takes anything; the line castling + the capture is computed, in the game and in a branch."""
    game, analysis = open_game(G1)
    before = board_after(G1[:-1])
    for ply, branch, lang, question, yes, capture in (
        (20, [], "cs", "Když zahraju 10… O-O, může jeho dáma vzít jezdce na e5?", "Ano", "Dxe5"),
        (20, [], "en", "If I play 10... O-O, can his queen take my knight on e5?", "Yes", "Qxe5"),
        (18, ["d1e2"], "cs", "Když zahraju O-O, může jeho dáma vzít jezdce na e5?", "Ano", "Dxe5"),
    ):
        model = Recording("{}")
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange()), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, ply, branch, question, lang))
        text = plain(result["answer"]["text"])
        assert (result["ply"], result["moves"]) == ((19, []) if not branch else (18, ["d1e2"]))
        assert len(model.calls) == 3 and not any(call[2] for call in model.calls), "no reading call"
        assert text.startswith(yes) and capture in text and "nic nebere" not in text and "does not capture" not in text
        prompt = plain(model.prompts[0])
        # The taken piece and the taking one by name, so the answer can't turn it into "taking with the knight".
        assert ("soupeř nemusí brát tvého jezdce na e5 svou dámou (11. Dxe5)" if lang == "cs" else
                "your opponent doesn't have to take your knight on e5 with their queen (11. Qxe5)") in prompt, prompt
        line = next(v for v in result["answer"]["variants"] if v["id"] == "ask-line-1")
        assert line["fen"] == before.fen() and line["moves"][:2] == ["e8g8", "e2e5"]


def test_a_line_never_ends_while_the_side_to_move_has_a_winning_capture():
    """QA04: after 10… O-O 11. Dxe5 Ve8 12. De2 the pinned queen is still lost to 12… Vxe2+, so castling is no
    sacrifice that pays off; a short principal variation is continued, and a line that stays open gives no verdict."""
    from tomchess.coach import asking

    start = board_after(G1[:-1])
    moves = [start.parse_san("O-O")]
    for san in ("Qxe5", "Re8", "Qe2"):
        after = start.copy()
        for move in moves:
            after.push(move)
        moves.append(after.parse_san(san))
    assert asking.unsettled(start, moves)
    longer = moves + [chess.Move.from_uci("e8e2"), chess.Move.from_uci("b5e2"), chess.Move.from_uci("d7d6")]
    assert asking.quiet_end(start, moves + [chess.Move.from_uci("e8e2")], 2) == 5
    assert asking.quiet_end(start, longer, 2) == 7

    game, analysis = open_game(G1)
    for lang, ply, question, start_word, verdict in (
        ("cs", 20, "Ale pokud udělám rošádu tak přijdu o jezdce jeho dámou, je to tedy oběť?", "before",
         "na materiálu neztrácíš, takže 10… O-O není oběť"),
        ("en", 20, "If I castle instead of 10...f6, can White take my knight with the queen? Is that a sacrifice?",
         "board", "you are not behind in material, so 10… O-O is not a sacrifice"),
    ):
        read = json.dumps({"kind": "hypothetical", "polar": True, "focus": ["e5"],
                           "lines": [{"start": start_word, "moves": ["O-O", "Qxe5"]}]})
        for settled in (True, False):
            model = Model(read, "{}")
            coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange(settled)), make_settings())
            result = asyncio.run(coach.ask("user-1", game, analysis, ply, [], question, lang))
            facts = plain(model.prompts[1])
            line = next(v for v in result["answer"]["variants"] if v["id"] == "ask-line-1")
            assert "oběť, která se vyplatí" not in facts and "sacrifice that pays off" not in facts, facts
            if settled:
                assert line["moves"][:6] == ["e8g8", "e2e5", "f8e8", "e5e2", "e8e2", "b5e2"], line
                assert verdict in facts
                text = plain(result["answer"]["text"])
                assert text.startswith("Ne" if lang == "cs" else "No")
                # The pin is why the knight comes back; even the answer from the facts alone explains it.
                assert ("vázala dámu na e5" if lang == "cs" else "pin the queen on e5") in text, text
                assert "You are not behind" in text or lang == "cs", text
            else:
                assert ("ještě není výměna dohraná" if lang == "cs" else "the exchange isn't finished yet") in facts
                assert verdict not in facts


def test_the_take_line_replays_from_the_position_of_the_question():
    """"Kdyby soupeř bral" starts at the asked position with the asked move, so the board can replay it; the text
    naming the capture brings it."""
    game, analysis = open_game(G1)
    before = board_after(G1[:-1])
    castled = board_after(G1[:-1] + ["O-O"])
    lines = {(before.fen(), None): [(["e8g8", "e1g1", "d7d6"], -50)],
             (castled.fen(), "e2e5"): [(["e2e5", "f8e8", "e5e2", "e8e2", "b5e2", "d7d6"], -400)]}
    read = json.dumps({"kind": "hypothetical", "polar": False, "lines": [{"start": "board", "moves": ["O-O"]}]})
    model = Model(read, "{}")
    coach = Coach(MemoryRepository(), model, DeepEngines(lines), make_settings())
    asyncio.run(coach.ask("user-1", game, analysis, 19, [], "Co když udělám rošádu?", "cs"))
    assert "ifOpponentTakes" in model.prompts[1]
    take = {"id": "ask-take-1", "label": "Kdyby soupeř bral", "fen": before.fen(),
            "moves": ["e8g8", "e2e5", "f8e8"], "san": ["O-O", "Qxe5", "Re8"]}
    line = {"id": "ask-line-1", "label": "Ověřená varianta", "fen": before.fen(), "moves": ["e8g8", "e1g1"],
            "san": ["O-O", "O-O"]}
    assert [v["id"] for v in _referenced("Kdyby soupeř bral 11. Dxe5, …", [line, take], False)] == ["ask-take-1"]
    assert [v["id"] for v in _referenced("Po 10… O-O je to v pořádku.", [line, take], False)] == ["ask-line-1"]


def test_castling_as_the_alternative_to_the_move_just_played_is_never_now():
    """Astra: with White to move after 10… f6, castling is what Black could have played instead of 10… f6. Even when
    the model cannot read the question the castling line is computed from the position before 10… f6."""
    from tomchess.coach import asking

    before = board_after(G1[:-1])
    claims = asking.castling_claims(before, chess.BLACK, "10… f6")
    assert ("místo 10… f6 jsi mohl udělat krátkou rošádu",
            "instead of 10… f6 you could have castled kingside") in claims
    assert not any("teď" in cs or " now" in en for cs, en in claims)

    class NoReading(Model):
        async def complete(self, instructions, prompt, tier="main", max_output_tokens=1500, effort="low", **kw):
            if kw.get("schema") is not None:
                raise RuntimeError("reading down")
            return await super().complete(instructions, prompt, tier, max_output_tokens, effort, **kw)

    game, analysis = open_game(G1)
    for lang, question in (("cs", "Co kdybych udělal rošádu? Je to oběť?"),
                           ("en", "What if I had castled? Is that a sacrifice?")):
        model = NoReading("{}")
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange()), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 20, [], question, lang))
        text = plain(result["answer"]["text"])
        assert "teď udělat můžeš" not in text and "can castle kingside now" not in text, text
        line = next(v for v in result["answer"]["variants"] if v["id"].startswith("ask-"))
        assert line["fen"] == before.fen() and line["moves"][0] == "e8g8"


def test_a_piece_said_to_be_unable_to_move_must_have_no_legal_move():
    """Astra: the pinned pawn on e3 can still play e4 along the pin, so "it can't move" is false; a pinned knight
    really cannot move, and a correct pin explanation stays."""
    from tomchess.coach import asking

    def open_facts(fen, you):
        board = chess.Board(fen)
        f = Facts(you=you)
        f.root(board)
        for claim in asking.pin_mobility_claims(board, you):
            f.add_claim(*claim)
        f.allowed, f.open, f.standing = {"*"}, True, "level"
        return f, board

    f, board = open_facts("rnb2rk1/p1p1qpp1/1p5p/3p4/3P4/4PN2/PP3PPP/R2QKB1R w KQ - 0 11", chess.WHITE)
    assert ("tvůj pěšec na e3 je vázaný ke králi, ale táhnout může po linii vazby: na e4",
            "your pawn on e3 is pinned to the king but can still move along the line of the pin: to e4"
            ) in asking.pin_mobility_claims(board, chess.WHITE)
    for lang, text, ok in (
        ("cs", "Citlivé místo je tvůj pěšec na e3: soupeř ho napadá, a přestože je krytý, kvůli vazbě ke králi se "
               "nemůže pohnout.", False),
        ("en", "Your pawn on e3 is pinned to the king, so it can't move.", False),
        ("cs", "Tvůj pěšec na e3 je vázaný ke králi.", True),
        ("en", "Your pawn on e3 is pinned to the king.", True),
    ):
        result = check(text, f, lang)
        assert (not result.rejected) == ok, (text, result.rejected)
        assert ok or result.rejected[0][1] == "deed"
    f, _board = open_facts(board_after(G1[:-1]).fen(), chess.BLACK)
    for lang, text in (("cs", "Tvůj jezdec na e5 je vázaný ke králi, takže se nemůže pohnout."),
                       ("en", "Your knight on e5 is pinned to the king, so it cannot move.")):
        assert not check(text, f, lang).rejected, text


def test_an_answer_about_a_sacrifice_must_explain_the_tactic_that_wins_the_material_back():
    """QA04 q01: "Ne, není to oběť" with only the material count leaves the beginner without the reason; an answer
    that skips the pin of the queen is rewritten, and one that explains it is kept."""
    game, analysis = open_game(G1)
    read = json.dumps({"kind": "hypothetical", "polar": True, "focus": ["e5"],
                       "lines": [{"start": "before", "moves": ["O-O", "Qxe5"]}]})
    question = "Ale pokud udělám rošádu tak přijdu o jezdce jeho dámou, je to tedy oběť?"
    bare = "Ne, rošáda 10… O-O není oběť. Po 11. Dxe5 Ve8 12. De2 Vxe2+ 13. Sxe2 získáš dámu."
    pinned = ("Ne, rošáda 10… O-O není oběť. Po 11. Dxe5 Ve8 věž vazbou drží dámu u krále a po 12. De2 Vxe2+ "
              "13. Sxe2 získáš dámu.")
    model = Model(read, bare, pinned)
    coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange(True)), make_settings())
    result = asyncio.run(coach.ask("user-1", game, analysis, 20, [], question, "cs"))
    assert len(model.prompts) == 3, model.prompts[2:]
    assert "vazbou" in plain(result["answer"]["text"])
    assert "nevysvětluje taktiku" in plain(model.prompts[2])
    # Sol's own words for the pin ("připoutá") count as explaining it.
    tied = ("Ne, rošáda 10… O-O místo 10… f6 není oběť. Soupeř sice může vzít tvého jezdce dámou, ale po 10… O-O "
            "11. Dxe5 Ve8 12. De2 Vxe2+ 13. Sxe2 d6 získáš dámu za věž a jezdce. Klíč je v tom, že tvoje věž z e8 "
            "připoutá soupeřovu dámu ke králi, takže dáma nesmí opustit sloupec e.")
    held = ("Ne, malá rošáda 10… O-O místo 10… f6 není oběť. Engine ukazuje 10… O-O 11. Dxe5 Ve8 12. De2 Vxe2+ "
            "13. Sxe2 d6. Tvoje věž na e8 přiváže dámu ke králi na e1: dáma nesmí opustit sloupec e, protože by "
            "odkryla krále.")
    for kept in (tied, held):
        model = Model(read, kept)
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange(True)), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 20, [], question, "cs"))
        assert len(model.prompts) == 2 and plain(result["answer"]["text"]) == kept, model.prompts[2:]


def test_the_piece_that_takes_is_not_swapped_for_the_piece_taken():
    """Sol on q01: "Soupeř jezdcem brát nemusí" when White has no knight; it is the queen that need not take your
    knight. A side said to take with a kind of piece must own one, in Czech (instrumental) and in English."""
    game, analysis = open_game(G1)
    for lang, start, question, swapped, right in (
        ("cs", "before", "Ale pokud udělám rošádu tak přijdu o jezdce jeho dámou, je to tedy oběť?",
         "Soupeř jezdcem brát nemusí: engine za něj volí 11. O-O.",
         "Soupeř tvého jezdce dámou brát nemusí: engine za něj volí 11. O-O."),
        ("en", "board", "If I castle instead of 10...f6, can White take my knight with the queen? Is that a sacrifice?",
         "Your opponent doesn't have to take with the knight: the engine chooses 11. O-O.",
         "Your opponent doesn't have to take your knight with the queen: the engine chooses 11. O-O."),
    ):
        read = json.dumps({"kind": "hypothetical", "polar": True, "focus": ["e5"],
                           "lines": [{"start": start, "moves": ["O-O", "Qxe5"]}]})
        lead = ("Ne, rošáda 10… O-O není oběť. Po 11. Dxe5 Ve8 věž vazbou drží dámu u krále. " if lang == "cs" else
                "No, 10… O-O is not a sacrifice. After 11. Qxe5 Re8 the rook pins the queen to the king. ")
        model = Model(read, lead + swapped, lead + right)
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange(True)), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 20, [], question, lang))
        assert len(model.prompts) == 3, "the swapped answer is rewritten"
        assert plain(result["answer"]["text"]) == lead + right


def test_an_answer_may_name_a_moment_inside_the_line_and_the_price_of_a_win():
    """Sol on q01 after the pin rule: "věž na e8 váže dámu" said after the whole line, about a moment inside it, and
    "získáš za jezdce a věž jeho dámu" (the price first) are true; a piece on a square it never reaches is not."""
    game, analysis = open_game(G1)
    read = json.dumps({"kind": "hypothetical", "polar": True, "focus": ["e5"],
                       "lines": [{"start": "before", "moves": ["O-O", "Qxe5"]}]})
    question = "Ale pokud udělám rošádu tak přijdu o jezdce jeho dámou, je to tedy oběť?"
    line = "10… O-O 11. Dxe5 Ve8 12. De2 Vxe2+ 13. Sxe2 d6"
    for text, kept in (
        (f"Ne, rošáda 10… O-O není oběť, ale po {line} získáš za jezdce a věž jeho dámu, takže na materiálu "
         "neztrácíš. Klíč je v tom, že věž na e8 váže dámu ke králi, takže dáma nesmí opustit sloupec e.", True),
        (f"Ne, rošáda 10… O-O není oběť. Po {line} věž na e8 váže dámu ke králi. Tvoje věž na a5 pak získá dámu.",
         False),
    ):
        model = Model(read, text, "x")
        coach = Coach(MemoryRepository(), model, DeepEngines(castle_exchange(True)), make_settings())
        result = asyncio.run(coach.ask("user-1", game, analysis, 20, [], question, "cs"))
        assert (plain(result["answer"]["text"]) == text) is kept, model.prompts[2:]
        if not kept:
            assert "věž na a5" in plain(model.prompts[2])
