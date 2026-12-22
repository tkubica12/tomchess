"""Techniques are named only when the board and the engine's line confirm them, in the right tense."""

import chess
import pytest

from tomchess.analysis import insight
from tomchess.coach import formulate, positional, teaching, techniques


def _line(board, move, sans):
    """The engine's continuation after ``move`` as UCI."""
    b = board.copy()
    b.push(move)
    out = []
    for san in sans:
        step = b.parse_san(san)
        out.append(step.uci())
        b.push(step)
    return out


def _facts(fen, san, sans, mode, human=True, actual=False, played=None):
    board = chess.Board(fen)
    move = board.parse_san(san)
    line = {"pv": _line(board, move, sans)} if sans else None
    return {lang: [s for _, s in techniques._facts_sentences(board, move, human, lang == "en", line, mode, actual, played)]
            for lang in ("cs", "en")}


def test_nothing_is_exploited_after_mate():
    # After 31.Qxc5 the reply Qe3 is mate: no skewer or anything else may follow it.
    board = chess.Board("r3r1k1/p4pp1/2p4p/1pn3q1/3K4/N4P2/P1Q4P/1R1R4 w - - 9 31")
    board.push_san("Qxc5")
    assert _facts(board.fen(), "Qe3#", [], "reply", human=False) == {"cs": [], "en": []}


def test_the_piece_that_walked_away_from_its_defence():
    board = chess.Board("r2qk2r/p3p2p/1p4pb/2p5/4Q3/5PB1/PPP3PP/2KR1BNR w kq - 1 16")
    move = board.parse_san("Kb1")
    pv = _line(board, move, ["Qxd1#"])
    assert techniques._abandoned(board, move, pv, True, False, True, False) == (
        "Tvůj král na c1 kryl věž na d1. Když odešel, soupeř ji vzal a dal mat (Dxd1#).")
    assert techniques._abandoned(board, move, pv, True, True, True, False) == (
        "Your king on c1 was guarding the rook on d1. Once it left, your opponent took it and gave mate (Qxd1#).")
    assert techniques._abandoned(board, move, pv, True, False, False, True) == (
        "Tvůj král na c1 kryl věž na d1. Když odešel, soupeř ji mohl vzít a dát mat (Dxd1#).")
    # The mate ends the game: no unprotected bishop on f1 after it.
    board.push(move)
    assert _facts(board.fen(), "Qxd1#", [], "reply", human=False, actual=True) == {"cs": [], "en": []}


@pytest.mark.parametrize("fen, san, human, hypothetical, cs, en", [
    ("8/1R6/pQp5/8/k4P2/1p4K1/8/8 w - - 2 46", "Qxb3+", True, False,
     "Po tvém šachu Dxb3+ nemá soupeř jinou možnost než Ka5.", "After your Qxb3+, your opponent has no choice but Ka5."),
    ("5rk1/p1p2ppp/2Nr1n2/8/8/2PbP3/P4PPP/R1B1R1K1 w - - 3 15", "Ne7+", False, True,
     "Kdyby soupeř zahrál Je7+, neměl bys jinou možnost než Kh8.",
     "Had your opponent played Ne7+, you would have had no choice but Kh8."),
])
def test_the_only_reply_names_the_move_it_answers(fen, san, human, hypothetical, cs, en):
    board = chess.Board(fen)
    move = board.parse_san(san)
    assert techniques._forced(board, move, hypothetical, human, False) == cs
    assert techniques._forced(board, move, hypothetical, human, True) == en


def test_a_temporary_castling_block_is_neither_a_lost_right_nor_a_second_benefit():
    # 18...Bxf3 covers d1 only until 19.Nxf3; White keeps the right and castles later.
    board = chess.Board("r3k2r/p2n1ppp/8/1B2p3/1B4bP/2PP1P2/PP6/R3K1NR b Qkq - 0 18")
    move = board.parse_san("Bxf3")
    facts = insight.move_facts(board, move)
    assert facts.castling == [] and facts.guard == {"queen": [chess.D1]}
    pv = _line(board, move, ["Nxf3"])
    assert techniques._paused(board, move, facts.guard, pv, True, False) == ""
    for en in (False, True):
        assert not techniques.FAMILIES["castling"].search(techniques._jobs(board, move, facts, True, en, {"pv": pv}))
    # 8.Bc4 covers g8 and Black's answers keep it covered: castling is paused, not lost.
    board = chess.Board("rnbqk2r/ppp1p1bp/6p1/4PpN1/3Pp3/8/PPP2PPP/R1BQKB1R w KQkq f6 0 8")
    move = board.parse_san("Bc4")
    facts = insight.move_facts(board, move)
    assert facts.castling == []
    pv = _line(board, move, ["c5", "c3"])
    assert techniques._paused(board, move, facts.guard, pv, True, False, "d8d7") == (
        "Tvůj střelec na c4 teď hlídá pole g8, takže soupeř zatím nemůže udělat krátkou rošádu.")
    assert techniques._paused(board, move, facts.guard, pv, True, True, "d8d7") == (
        "Your bishop on c4 now covers g8, so your opponent cannot castle kingside for the moment.")
    # A check only a king move answers costs the right for good.
    board = chess.Board("r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4")
    assert insight.move_facts(board, board.parse_san("Bxf7+")).castling == ["all"]


@pytest.mark.parametrize("fen, san, sans, mode, cs, en", [
    # The pinned queen may still move along the e-file and even take the rook.
    ("rnbq1rk1/ppp2ppp/8/3pQ3/8/8/PPPP1PPP/RNB1K2R b KQ - 0 9", "Re8", ["d4", "Nc6", "Qxe8+", "Qxe8+", "Be3", "Nxd4", "Na3"],
     "better",
     "Po Ve8 jsi mohl využít vazbu: věž na e8 by vázala dámu na e5 ke králi na e1, takže by ta figura nesměla opustit "
     "sloupec e, jinak by odkryla krále.",
     "After Re8 you could have used a pin: the rook on e8 would pin the queen on e5 to the king on e1, so it could not "
     "leave the e-file without exposing the king."),
    ("6k1/2p3pp/3P2b1/6Bn/7P/r4r2/2QK4/q7 b - - 0 34", "Ra2", ["Qxa2+", "Qxa2+", "Ke1", "Qg2", "Bc1", "Rf1#"], "played",
     "Vazba: věž na a2 váže dámu na c2 ke králi na d2, takže ta figura nesmí opustit 2. řadu, jinak by odkryla krále.",
     "Pin: the rook on a2 pins the queen on c2 to the king on d2, so it cannot leave rank 2 without exposing the king."),
    ("2kr1bnr/pppb1ppp/2n2q2/3p4/3P4/3BPNB1/PP3PPP/RN1QK2R w KQ - 3 9", "Bh4", ["Qe6", "Bxd8", "Nxd8"], "better",
     "Po Sh4 jsi mohl využít napíchnutí: střelec na h4 by napadal dámu na f6, a kdyby ta figura uhnula, přišla by na "
     "řadu věž na d8 za ní.",
     "After Bh4 you could have used a skewer: the bishop on h4 would attack the queen on f6; if it moved away, the rook "
     "on d8 behind it could be taken."),
    # The queen on e7 still guards f6 until it is taken: the loss is only conditional.
    ("2kr3r/pp1bq2p/2p2bp1/6B1/8/1B6/PPP1QPPP/R4RK1 w - - 0 17", "Qxe7", ["Bxe7", "Bxe7", "Rde8"], "better",
     "Po Dxe7 jsi mohl využít odstranění obránce: sebraná figura kryla střelce na f6, který by pak zůstal bez ochrany.",
     "After Qxe7 you could have used a removal of the defender: the captured piece was guarding the bishop on f6, which "
     "would then be unprotected."),
])
def test_techniques_are_worded_as_what_the_line_really_allows(fen, san, sans, mode, cs, en):
    assert _facts(fen, san, sans, mode) == {"cs": [cs], "en": [en]}


def test_a_pin_the_line_never_uses_is_not_named():
    # 9...Qxd1+ "pins" the bishop on c1, but Kxd1 simply takes the queen; the gain comes from ...bxc4.
    assert _facts("rnbqkb1r/8/8/ppP1pppp/2B5/2N1P3/PPP2PPP/R1BQK1NR b KQkq - 0 9", "Qxd1+",
                  ["Kxd1", "bxc4", "Nf3", "Nc6", "Nxg5", "Bxc5"], "better") == {"cs": [], "en": []}


@pytest.mark.parametrize("fen, san", [
    ("r2q4/p1p1k1pp/2p1b3/2b3B1/6n1/2NP1Q2/PPP2PPP/R4RK1 b - - 4 13", "Kd6"),
    ("8/1R6/p7/6k1/PP5R/7K/8/7r w - - 3 45", "Kg3"),
    ("8/1pR5/p4k2/8/PP3p2/5np1/8/3r1K1R w - - 2 39", "Kg2"),
    ("r4b1r/pp2pkpp/n1p5/3P4/2P1P3/1P6/P7/R2K1q1n w - - 3 19", "Kc2"),
])
def test_a_king_fleeing_check_uncovers_no_attack(fen, san):
    board = chess.Board(fen)
    assert insight.discovered(board, board.parse_san(san)) == []


def test_a_half_open_file_is_not_called_open_and_names_what_the_rook_aims_at():
    start = chess.Board("2kr2nr/1pp2ppp/p1n3Q1/3N4/1bBP1Bb1/5N2/PP3PPP/R4RK1 b - - 0 16")
    end = start.copy()
    end.push_san("hxg6")
    effects = insight.effects(start, end)
    cs = positional.describe(effects, chess.WHITE, False, limit=3)
    en = positional.describe(effects, chess.WHITE, True, limit=3)
    assert "Soupeřova věž na h8 má teď polootevřený sloupec h a míří po něm až na tvého pěšce na h2." in cs
    assert "Your opponent’s rook on h8 now has the half-open h-file and aims down it at your pawn on h2." in en
    assert "the open h-file" not in en and "otevřeném" not in cs
    assert "teď" not in positional.describe(effects, chess.WHITE, False, limit=3, actual=False)
    g = formulate.group("m1", "move", "Soupeřova věž na h8 má teď polootevřený sloupec h a míří po něm až na tvého pěšce na h2.")
    assert "claim not in cited facts: open_line" in formulate.check("Soupeřova věž na h8 stojí na otevřeném sloupci h.", ["F1"], g)
    assert formulate.check("Soupeřova věž na h8 má polootevřený sloupec h.", ["F1"], g) == []
    g = formulate.group("m1", "move", "Your opponent’s rook on h8 now has the half-open h-file.")
    assert "claim not in cited facts: open_line" in formulate.check("Your opponent’s rook on h8 is on the open h-file.", ["F1"], g)


def test_an_attacked_piece_alone_gains_no_tempo():
    start = chess.Board("r2qkb1r/p3p2p/1p4p1/2pQ4/4p3/5PB1/PPP3PP/2KR1BNR w kq - 0 15")
    end = start.copy()
    end.push_san("Qxe4")
    effects = insight.effects(start, end)
    assert not [e for e in effects if e.kind == "tempo"]
    for en in (False, True):
        assert "tempo" not in positional.describe(effects, chess.WHITE, en)


def test_a_diagonal_toward_the_king_needs_the_line_to_use_it():
    board = chess.Board("r2qk1nr/1ppb1ppp/p1n5/1B6/1b1P4/2N2N2/PP3PPP/R1BQ1RK1 w kq - 0 11")
    move = board.parse_san("Bc4")
    pv = _line(board, move, ["Nf6", "Bxf7+"])
    assert techniques._diagonal(board, move, pv, True, False) == (
        "Tvůj střelec na c4 teď míří po volné diagonále na pěšce na f7 vedle soupeřova krále na e8.")
    assert techniques._diagonal(board, move, pv, True, True) == (
        "Your bishop on c4 now aims down the open diagonal at the pawn on f7 next to your opponent’s king on e8.")
    assert techniques._diagonal(board, move, _line(board, move, ["Nf6", "Re1"]), True, False) == ""


def _sortie(cls="inaccuracy", played="b8c6", pv=("g8f6", "h5h4")):
    fen = "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq c6 0 2"
    return {"moves": [{"cls": cls, "reasons": [], "uci": "d1h5", "by": "human", "forced": False}],
            "positions": [{"fen": fen}, {"lines": [{"pv": list(pv)}], "played": {"uci": played}}]}


def test_an_early_queen_sortie_chased_with_tempo_is_called_premature():
    assert techniques._unprepared(_sortie(), 0, False) == (
        "Není to vyloženě chyba, ale výpad je předčasný. Soupeř může odpovědět Jf6 a napadnout tvou dámu na h5 a přitom "
        "vyvinout figuru; ve variantě Stockfishe pak dáma ustupuje (Dh4).")
    assert techniques._unprepared(_sortie(played="g8f6"), 0, True) == (
        "Not exactly a mistake, but the sortie is premature. Your opponent answered Nf6, attacking your queen on h5, "
        "developing a piece at the same time; in Stockfish’s line the queen then retreats (Qh4).")
    card = "Jedna možná odpověď: soupeřův jezdec z g8 táhne na f6 a napadá dámu na h5."
    # Stockfish's line is one line, not a proof: the queen also had other squares (and Qxf7+), so no "has to".
    assert techniques._unprepared(_sortie(), 0, False, card) == (
        "Není to vyloženě chyba, ale výpad je předčasný: ve variantě Stockfishe pak dáma ustupuje (Dh4).")
    card_en = "One possible reply: your opponent’s knight from g8 goes to f6 and attacks the queen on h5."
    assert techniques._unprepared(_sortie(), 0, True, card_en) == (
        "Not exactly a mistake, but the sortie is premature: in Stockfish’s line the queen then retreats (Qh4).")
    # Without the retreat in the line, or for a good move, nothing is claimed.
    assert techniques._unprepared(_sortie(pv=("g8f6", "b1c3")), 0, False) == ""
    assert techniques._unprepared(_sortie(cls="good"), 0, False) == ""


@pytest.mark.parametrize("lang, template, claim", [
    ("cs", "ve variantě Stockfishe pak dáma ustupuje (Dh4).", "Dáma pak musí ustoupit (Dh4)."),
    ("en", "in Stockfish’s line the queen then retreats (Qh4).", "The queen then has to retreat (Qh4)."),
])
def test_an_engine_line_is_no_necessity_for_the_validator_either(lang, template, claim):
    text = techniques._unprepared(_sortie(), 0, lang == "en")
    assert text.endswith(template)
    g = formulate.group("k", "move", text)
    assert all("forced" not in fact.families for fact in g.facts.values())
    assert formulate.check(claim, list(g.facts), g) == ["claim not in cited facts: forced"]
    for habit in teaching.EXCHANGE_HABITS.values():
        assert "forced" not in formulate.group("k", "move", habit[0 if lang == "en" else 1]).facts["F1"].families
