"""On-click hints: derived from the verified solution, a nudge first, then the piece; Czech and English."""

import chess
import pytest

from tomchess.training import hints
from tomchess.training.puzzles import PuzzleBank

CASES = [
    # (position, solution line, motif, Czech level 2, English level 2)
    ("6k1/1p3ppp/8/8/8/8/5PPP/3RR1K1 w - - 0 1", ["d1d8"], "mate",
     "Zamysli se nad svou věží na d1 – dokázala by dát mat?", "Think about your rook on d1 – could it deliver mate?"),
    ("3r2k1/5ppp/8/8/8/8/R4PPP/R5K1 w - - 0 1", ["a2a8", "d8a8", "a1a8"], "mate_attack",
     "Zamysli se nad svou věží na a2 – dokázala by zahájit útok na krále?",
     "Think about your rook on a2 – could it start the attack on the king?"),
    ("8/4P3/8/8/8/k7/8/4K3 w - - 0 1", ["e7e8q"], "promote",
     "Zamysli se nad svým pěšcem na e7 – dokázal by dojít až na konec šachovnice?",
     "Think about your pawn on e7 – could it reach the last rank?"),
    ("r5k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1", ["h2h3"], "defend_mate",
     "Zamysli se nad svým pěšcem na h2 – dokázal by tu hrozbu zastavit?",
     "Think about your pawn on h2 – could it stop that threat?"),
    ("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1", ["d1d5"], "win_piece",
     "Zamysli se nad svou věží na d1 – mohla by sebrat soupeřovu dámu?",
     "Think about your rook on d1 – could it capture the opponent's queen?"),
    ("r3r2k/8/8/1N6/8/8/8/7K w - - 0 1", ["b5c7"], "fork",
     "Zamysli se nad svým jezdcem na b5 – dokázal by napadnout dvě figury zároveň?",
     "Think about your knight on b5 – could it attack two pieces at once?"),
    ("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", ["b5c7"], "fork_check",
     "Zamysli se nad svým jezdcem na b5 – dokázal by dát šach a zároveň napadnout další figuru?",
     "Think about your knight on b5 – could it give check and attack another piece at the same time?"),
    ("4k3/8/8/3q4/8/8/8/R3K3 w - - 0 1", ["a1a5"], "attack_queen",
     "Zamysli se nad svou věží na a1 – dokázala by ohrozit soupeřovu dámu?",
     "Think about your rook on a1 – could it attack the opponent's queen?"),
    ("4k3/8/1p6/R7/8/8/8/4K3 w - - 0 1", ["a5a1"], "save_piece",
     "Zamysli se nad svou věží na a5 – je tam v bezpečí?", "Think about your rook on a5 – is it safe there?"),
    ("4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1", ["f1b5"], "pin",
     "Zamysli se nad svým střelcem na f1 – dokázal by svázat soupeřova jezdce?",
     "Think about your bishop on f1 – could it pin the opponent's knight?"),
    ("4k3/8/8/8/8/8/8/R3K3 w - - 0 1", ["a1a8"], "check",
     "Zamysli se nad svou věží na a1 – dokázala by dát šach?", "Think about your rook on a1 – could it give check?"),
    ("4k3/8/8/5b2/8/8/6P1/4K3 w - - 0 1", ["g2g4"], "attack_piece",
     "Zamysli se nad svým pěšcem na g2 – dokázal by napadnout soupeřova střelce?",
     "Think about your pawn on g2 – could it attack the opponent's bishop?"),
    ("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", ["e2e4"], "quiet",
     "Zamysli se nad svým pěšcem na e2 – co by se stalo, kdyby postoupil?",
     "Think about your pawn on e2 – what if it advanced?"),
]


@pytest.mark.parametrize("fen,line,motif,cs,en", CASES, ids=[c[2] for c in CASES])
def test_a_hint_names_the_idea_first_and_the_piece_second_in_both_languages(fen, line, motif, cs, en):
    board = chess.Board(fen)
    assert hints.derive(board, line).motif == motif
    first = hints.hint(board, line, 1)
    assert first == {"level": 1, "of": 2, "motif": motif, "text": hints.IDEA[motif][0], "square": None}
    assert hints.hint(board, line, 1, "en")["text"] == hints.IDEA[motif][1]
    # The first hint never gives the move away: neither its squares nor the moving piece's name.
    move = chess.Move.from_uci(line[0])
    for square in (move.from_square, move.to_square):
        assert chess.square_name(square) not in first["text"]
    assert hints.hint(board, line, 2) == {"level": 2, "of": 2, "motif": motif, "text": cs,
                                          "square": chess.square_name(move.from_square)}
    assert hints.hint(board, line, 2, "en")["text"] == en


def test_a_discovered_check_and_a_mate_threat_are_named_for_what_they_are():
    board = chess.Board("4k3/8/8/8/4N3/8/8/4RK2 w - - 0 1")
    assert hints.derive(board, ["e4c5"]).motif == "discovered_check"
    assert "uhnul z cesty" in hints.hint(board, ["e4c5"], 2)["text"]
    # Mate in two that starts with a check says so on the second hint.
    board = chess.Board("2r3k1/5ppp/8/8/8/8/3R1PPP/3R2K1 w - - 0 1")
    line = ["d2d8", "c8d8", "d1d8"]
    assert hints.derive(board, line).motif == "mate_attack"
    assert hints.hint(board, line, 2)["text"] == ("Zamysli se nad svou věží na d2 – dokázala by zahájit útok na "
                                                  "krále? Začni šachem.")
    assert hints.hint(board, line, 2, "en")["text"].endswith("Start with a check.")


def test_an_illegal_solution_is_refused():
    with pytest.raises(ValueError):
        hints.derive(chess.Board(), ["e2e5"])


def test_every_bundled_puzzle_gets_a_hint_and_a_mate_in_one_is_called_a_mate():
    bank = PuzzleBank()
    for p in bank.all[::25]:
        board = chess.Board(p.fen)
        board.push_uci(p.moves[0])
        idea = hints.derive(board, list(p.moves[1:]))
        assert board.piece_type_at(idea.square) == idea.piece
        if "mateIn1" in p.themes:
            assert idea.motif == "mate", p.id
        for lang in ("cs", "en"):
            assert hints.hint(board, list(p.moves[1:]), 2, lang)["text"]


def test_a_pinned_piece_is_never_offered_and_a_discovered_check_promises_no_capture():
    # The knight on c4 is pinned to its king by the queen: the hint follows the legal solution, never the knight.
    pinned = chess.Board("2k5/8/2q5/8/2N5/8/8/2K1R3 w - - 0 1")
    assert pinned.is_pinned(chess.WHITE, chess.C4)
    line = ["e1e8"]
    idea = hints.derive(pinned, line)
    assert idea.square == chess.E1 and hints.hint(pinned, line, 2)["square"] == "e1"
    with pytest.raises(ValueError):
        hints.derive(pinned, ["c4d6"])
    discovered = chess.Board("4k3/8/8/8/4N3/8/8/4RK2 w - - 0 1")
    for lang in ("cs", "en"):
        for level in (1, 2):
            text = hints.hint(discovered, ["e4c5"], level, lang)["text"]
            assert not any(word in text for word in ("sebrat", "braní", "capture"))


@pytest.mark.parametrize("fen,uci", [
    ("4r1k1/8/8/3q4/8/8/4P3/4K3 w - - 0 1", "e2e4"),   # the pawn ends up pinned on the e-file
    ("4r3/8/3q4/8/8/8/5Nk1/4K3 w - - 0 1", "f2e4"),    # the knight blocks the check and is pinned there
], ids=["pinned-pawn", "pinned-blocker"])
def test_a_piece_pinned_after_a_legal_move_promises_no_attack_it_cannot_carry_out(fen, uci):
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(uci)
    assert after.is_pinned(chess.WHITE, chess.parse_square(uci[2:]))
    idea = hints.derive(board, [uci])
    assert idea.motif not in ("attack_queen", "fork", "fork_check", "attack_piece", "win_material")
    for lang in ("cs", "en"):
        text = " ".join(hints.hint(board, [uci], level, lang)["text"] for level in (1, 2))
        assert not any(word in text for word in ("dám", "queen", "napadnout", "attack", "ohrozit"))


def test_blocking_a_check_is_called_getting_out_of_check():
    board = chess.Board("4r3/8/3q4/8/8/8/5Nk1/4K3 w - - 0 1")
    assert hints.derive(board, ["f2e4"]).motif == "escape_check"
    assert hints.hint(board, ["f2e4"], 1)["text"] == "Jsi v šachu. Jak se z něj dostaneš nejlépe?"
    assert hints.hint(board, ["f2e4"], 2)["text"] == "Zamysli se nad svým jezdcem na f2 – dokázal by ten šach zastavit?"
    assert hints.hint(board, ["f2e4"], 2, "en")["text"] == "Think about your knight on f2 – could it stop the check?"


def test_a_move_along_the_line_of_its_own_pin_still_attacks():
    # The rook stays on the e-file between its king and the queen that pins it, and can take that queen.
    board = chess.Board("4q1k1/8/8/8/8/8/4R3/4K3 w - - 0 1")
    assert hints.derive(board, ["e2e4"]).motif == "attack_queen"


def test_castling_that_gives_check_points_to_the_king_and_says_the_rook_gives_the_check():
    board = chess.Board("5k2/8/8/8/8/8/8/4K2R w K - 0 1")
    idea = hints.derive(board, ["e1g1"])
    assert (idea.motif, idea.piece, idea.square) == ("check", chess.KING, chess.E1)
    assert hints.hint(board, ["e1g1"], 1)["text"] == "Prohlédni si šachy, které můžeš dát."
    assert hints.hint(board, ["e1g1"], 2) == {"level": 2, "of": 2, "motif": "check", "square": "e1",
                                              "text": "Zamysli se nad svým králem na e1 – jak bys jeho tahem mohl "
                                                      "dát šach věží?"}
    assert hints.hint(board, ["e1g1"], 2, "en")["text"] == ("Think about your king on e1 – how could moving it let "
                                                            "your rook give check?")


def test_an_ordinary_castling_is_about_the_kings_safety_without_naming_the_move():
    board = chess.Board("r1bqk2r/pppp1ppp/8/1B1Pn3/1P1p4/P7/2PPQPPP/R1B1K2R b KQkq - 0 10")
    idea = hints.derive(board, ["e8g8"])
    assert (idea.motif, idea.piece, idea.square) == ("king_safety", chess.KING, chess.E8)
    texts = {lang: [hints.hint(board, ["e8g8"], level, lang)["text"] for level in (1, 2)] for lang in ("cs", "en")}
    assert texts["cs"] == ["Mysli na bezpečí svého krále.", "Zamysli se nad svým králem na e8 – kde by byl v bezpečí?"]
    assert texts["en"] == ["Think about the safety of your king.", "Think about your king on e8 – where would it be safe?"]
    for text in texts["cs"] + texts["en"]:
        assert not any(word in text for word in ("g8", "rošád", "castl", "věž", "rook"))


def test_a_castling_that_only_prepares_a_later_mate_claims_no_check():
    board = chess.Board("7k/p7/4B3/6NN/8/8/8/4K2R w K - 0 1")
    line = ["e1g1", "a7a6", "f1f8"]
    idea = hints.derive(board, line)
    assert (idea.motif, idea.piece, idea.square, idea.check) == ("king_safety", chess.KING, chess.E1, False)
    assert [hints.hint(board, line, level)["text"] for level in (1, 2)] == [
        "Mysli na bezpečí svého krále.", "Zamysli se nad svým králem na e1 – kde by byl v bezpečí?"]
    assert [hints.hint(board, line, level, "en")["text"] for level in (1, 2)] == [
        "Think about the safety of your king.", "Think about your king on e1 – where would it be safe?"]
