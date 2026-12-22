"""Live grade and short comment in training games: the review's rules on quick engine lines, no language model."""

import asyncio

import chess

from tomchess.coach import live
from tomchess.coach.service import Coach
from tomchess.engines.core import EvalLine
from tomchess.storage import MemoryRepository

from .conftest import make_settings
from .test_review import FakeLLM, cp_for

QUEEN_TRAP = ["e4", "e5", "Qh5", "Nc6", "Qxe5"]
SCHOLAR = ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qf3"]
BACK_RANK = "6k1/5ppp/8/r6Q/8/8/5PPP/3R2K1 w - - 0 1"
PAWNS = "4k3/pppp4/8/8/8/8/PPPP4/4K3 w - - 0 1"


class Lines:
    """Engine lines (White's view, depth 20) for chosen positions as ``(pv, cp)`` or ``(pv, None, mate)``; any
    other position gets a level line per legal move. A root move is answered from the position's lines. The
    review's deeper search answers from ``deep`` where given (at ``deep_depth``), otherwise like the quick one."""

    def __init__(self, table=None, depth=20, deep=None, deep_depth=16):
        self.table = table or {}
        self.depth = depth
        self.deep = deep
        self.deep_depth = deep_depth
        self.deep_calls = 0

    def _line(self, pv, cp, mate=None, depth=None):
        wdl = (0, 1000, 0) if mate is None else ((1000, 0, 0) if mate > 0 else (0, 0, 1000))
        return EvalLine(pv=list(pv), cp=cp, mate=mate, wdl=wdl, depth=depth or self.depth)

    async def quick_eval(self, board, multipv=2, time_s=0.25, root_moves=None):
        rows = self.table.get(board.fen())
        if rows is None:
            rows = [([m.uci()], 0) for m in sorted(board.legal_moves, key=lambda m: m.uci())]
        if root_moves:
            wanted = {m.uci() for m in root_moves}
            rows = [r for r in rows if r[0][0] in wanted] or [([root_moves[0].uci()], 0)]
        return [self._line(*row) for row in rows[:multipv]]

    async def deep_eval(self, board, depth=16, max_time_s=2.0, multipv=1, root_moves=None):
        self.deep_calls += 1
        if self.deep is None:
            return await self.quick_eval(board, multipv, max_time_s, root_moves)
        rows = self.deep.get(board.fen()) or [([m.uci()], 0) for m in sorted(board.legal_moves, key=lambda m: m.uci())]
        return [self._line(*row, depth=self.deep_depth) for row in rows[:multipv]]


def fen_after(sans, start=None):
    board = chess.Board(start) if start else chess.Board()
    for san in sans:
        board.push_san(san)
    return board.fen()


def game_of(sans, start=None, comments=True, human="white", game_id="g-live"):
    board = chess.Board(start) if start else chess.Board()
    moves = []
    for san in sans:
        move = board.parse_san(san)
        mine = (board.turn == chess.WHITE) == (human == "white")
        moves.append({"uci": move.uci(), "san": san, "by": "human" if mine else "bot"})
        board.push(move)
    return {"gameId": game_id, "mode": "training", "status": "active", "coachComments": comments,
            "humanColor": human, "initialFen": start, "setupMoves": [], "moves": moves}


def comment(game, ply, engines=None, lang="cs", coach=None, confirm=False):
    coach = coach or Coach(MemoryRepository(), FakeLLM(), engines or Lines(), make_settings())
    return asyncio.run(coach.comment("user-1", game, ply, lang, confirm=confirm))


def queen_trap_lines():
    return Lines({
        fen_after(QUEEN_TRAP[:4]): [(["f1c4", "g8f6"], 30), (["d2d3", "g8f6"], 20), (["b1c3", "g8f6"], 10),
                                    (["h5e5", "c6e5"], -870)],
        fen_after(QUEEN_TRAP): [(["c6e5", "f2f4"], -870), (["f8e7", "e5g7"], 120)],
    })


def test_a_book_move_is_graded_book_like_in_the_review():
    coach = Coach(MemoryRepository(), FakeLLM(), Lines(), make_settings())
    game = game_of(["e4", "e5", "Nc3"])
    for ply in (0, 2):
        result = comment(game, ply, coach=coach)
        assert (result["cls"], result["preliminary"], result["pending"], result["text"]) == ("book", True, False, "")
        assert "prompt" not in result


def test_a_hanging_queen_gets_a_question_then_a_hint_and_a_solution():
    llm = FakeLLM()
    coach = Coach(MemoryRepository(), llm, queen_trap_lines(), make_settings())
    result = asyncio.run(coach.comment("user-1", game_of(QUEEN_TRAP), 4, "cs"))
    assert (result["cls"], result["preliminary"], result["final"]) == ("blunder", True, False)
    assert result["text"] == "Pozor, tímhle tahem jsi nechal figuru bez krytí.", "the reply itself stays hidden"
    assert result["prompt"] == {
        "question": "Najdeš, co mohl soupeř udělat po tvém tahu?", "hint": "Po tvém tahu: podívej se na svou dámu na e5.",
        "hintSquares": ["e5"],
        "solution": {"text": "Například: soupeřův jezdec z c6 vezme tvou dámu na e5.", "line": "3… Jxe5 4. f4",
                     "moves": ["c6e5", "f2f4"], "san": ["Nxe5", "f4"], "fen": fen_after(QUEEN_TRAP)}}
    assert llm.calls == []
    english = comment(game_of(QUEEN_TRAP), 4, queen_trap_lines(), "en")
    assert english["text"] == "Careful, this move leaves a piece unprotected."
    assert english["prompt"]["hint"] == "After your move: look at your queen on e5."
    assert english["prompt"]["solution"]["text"] == "For example: your opponent's knight from c6 takes your queen on e5."
    assert english["prompt"]["solution"]["line"] == "3… Nxe5 4. f4"


def test_a_missed_mate_is_a_question_with_a_solution_in_words():
    lines = Lines({
        fen_after(SCHOLAR[:6]): [(["h5f7"], None, 1), (["h5f3", "f8c5"], 30), (["h5e2", "f8c5"], 20)],
        fen_after(SCHOLAR): [(["f8c5", "b1c3"], 30)],
    })
    result = comment(game_of(SCHOLAR), 6, lines)
    assert result["cls"] == "miss" and result["text"] == "", "the grade says it; the question follows"
    assert result["prompt"] == {
        "question": "Vidíš, jak šlo před tvým tahem dát mat jedním tahem?", "hint": "Začni šachem dámou.",
        "hintSquares": ["h5"],
        "solution": {"text": "Dáma vezme pěšce na f7 a je to mat.", "line": "4. Dxf7#", "moves": ["h5f7"],
                     "san": ["Qxf7#"], "fen": fen_after(SCHOLAR[:6])}}
    english = comment(game_of(SCHOLAR), 6, lines, "en")["prompt"]
    assert (english["question"], english["hint"]) == ("Can you see the mate in one you had before your move?",
                                                      "Start with a queen check.")
    assert (english["solution"]["text"], english["solution"]["line"]) == (
        "Your queen takes the pawn on f7 and it's mate.", "4. Qxf7#")


def test_a_missed_mate_that_also_loses_the_queen_says_both():
    # 1.e4 e5 2.Bc4 Nc6 3.Qh5 Nf6 4.d3?? Nxh5: 4.Qxf7# was there, and the move leaves the queen to the knight.
    seq = ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "d3"]
    lines = Lines({
        fen_after(seq[:6]): [(["h5f7"], None, 1), (["h5f3", "f8c5"], 30), (["h5e2", "f8c5"], 20)],
        fen_after(seq): [(["f6h5", "g2g4"], -900), (["f8c5", "h5f7"], None, 1)],
    })
    cs = comment(game_of(seq), 6, lines)
    assert cs["cls"] == "miss"
    assert cs["text"] == "Tímhle tahem přicházíš o dámu na h5.", "no 'on top of that' before the question"
    assert cs["prompt"]["question"] == "Vidíš, jak šlo před tvým tahem dát mat jedním tahem?"
    en = comment(game_of(seq), 6, lines, "en")
    assert en["text"] == "This move loses your queen on h5."


def test_a_winning_move_that_misses_a_short_mate_is_graded_more():
    lines = Lines({
        BACK_RANK: [(["d1d8"], None, 1), (["h5a5", "h7h6", "d1d8"], None, 2)],
        fen_after(["Qxa5"], BACK_RANK): [(["h7h6", "d1d8"], None, 1)],
    })
    result = comment(game_of(["Qxa5"], BACK_RANK), 0, lines, "en")
    assert result["cls"] == "more" and result["text"] == "This still wins, but there was a faster way."
    assert result["prompt"]["hint"] == "Start with a rook check."
    assert result["prompt"]["solution"]["text"] == "Your rook goes to d8 and it's mate."
    assert comment(game_of(["Qxa5"], BACK_RANK), 0, lines)["prompt"]["solution"]["text"] == "Věž jde na d8 a je to mat."


def test_a_move_that_allows_mate_says_so_and_asks_for_the_reply():
    lines = Lines({
        fen_after(["f3", "e5"]): [(["b1c3", "d7d5"], -30), (["e2e4", "g8f6"], -20), (["d2d4", "e5d4"], -30),
                                  (["g2g4", "d8h4"], None, -1)],
        fen_after(["f3", "e5", "g4"]): [(["d8h4"], None, -1), (["d7d5", "b1c3"], -50)],
    })
    result = comment(game_of(["f3", "e5", "g4"]), 2, lines)
    assert result["cls"] == "blunder" and result["text"] == "Tímhle tahem jsi soupeři dovolil mat."
    assert result["prompt"]["hint"] == "Soupeř mohl začít šachem dámou."
    assert result["prompt"]["solution"]["text"] == "Soupeřova dáma jde na h4 a je to mat."
    english = comment(game_of(["f3", "e5", "g4"]), 2, lines, "en")["prompt"]["solution"]
    assert (english["text"], english["line"]) == ("Your opponent's queen goes to h4 and it's mate.", "2… Qh4#")


def test_a_missed_free_piece_asks_how_to_win_material():
    knight = "4k3/8/8/4n3/8/5N2/8/4K3 w - - 0 1"
    lines = Lines({
        knight: [(["f3e5", "e8e7"], 300), (["e1e2", "e5c6"], 0), (["e1d1", "e5f3"], -300)],
        fen_after(["Ke2"], knight): [(["e5c6", "e2e3"], 0), (["e8e7"], 0)],
    })
    result = comment(game_of(["Ke2"], knight), 0, lines)
    assert result["prompt"]["question"] == "Vidíš, jak šlo před tvým tahem získat materiál?"
    assert result["prompt"]["hint"] == "Podívej se na jezdce na e5."
    assert result["prompt"]["solution"]["text"] == "Například: jezdec vezme jezdce na e5."
    assert "Jxe5" not in result["text"]
    english = comment(game_of(["Ke2"], knight), 0, lines, "en")["prompt"]
    assert (english["hint"], english["solution"]["text"]) == ("Look at the knight on e5.",
                                                              "For example: your knight takes the knight on e5.")


def pawn_rows(loss, second=0.49):
    """A quiet 1. a3 that loses ``loss`` expected points against the best 1. Ke2."""
    def cp(e):
        return round(cp_for([round(e * 1000), 0, 1000 - round(e * 1000)]))
    return {
        PAWNS: sorted([(["e1e2"], 0), (["e1f2"], cp(second)), (["a2a3"], cp(0.5 - loss))], key=lambda r: -r[1]),
        fen_after(["a3"], PAWNS): [(["e8e7"], cp(0.5 - loss))],
    }


def pawn_lines(loss, depth=20):
    return Lines(pawn_rows(loss), depth=depth)


def state(result):
    return "final" if result["final"] else "pending" if result["pending"] else "preliminary"


def test_a_quick_grade_shows_its_word_only_when_its_sign_is_clear():
    clear = comment(game_of(["a3"], PAWNS), 0, pawn_lines(0.13))
    near = comment(game_of(["a3"], PAWNS), 0, pawn_lines(0.075))
    shallow = comment(game_of(["a3"], PAWNS), 0, pawn_lines(0.13, depth=6))
    assert (clear["cls"], state(clear)) == ("mistake", "preliminary"), "a clear mistake: its word, as an estimate"
    assert state(near) == "pending" and state(shallow) == "pending"
    for waiting in (near, shallow):
        assert waiting["text"] == "" and "prompt" not in waiting, "no words before the confirmation"
    first = comment(game_of(["a3"], PAWNS), 0, Lines(pawn_rows(-0.03, second=0.0)))
    hair = comment(game_of(["a3"], PAWNS), 0, Lines(pawn_rows(-0.01, second=0.0)))
    assert (first["cls"], state(first)) == ("best", "preliminary"), "the first choice by a clear margin"
    assert (hair["cls"], state(hair)) == ("best", "pending"), "a first choice by a hair can be excellent in the review"
    assert hair["tentative"] is True and first["tentative"] is False, "the older name of pending"


def confirm_game(engines, game, lang="cs", coach=None):
    """Every human move graded quickly and then confirmed, like the client does during the game."""
    coach = coach or Coach(MemoryRepository(), FakeLLM(), engines, make_settings())
    out = {}
    for ply, move in enumerate(game["moves"]):
        if move["by"] == "human":
            quick = asyncio.run(coach.comment("user-1", game, ply, lang))
            out[ply] = (quick, asyncio.run(coach.comment("user-1", game, ply, lang, confirm=True)))
    return coach, out


def test_the_reviews_own_search_confirms_a_quick_grade():
    # The quick search sees 1. a3 just past the inaccuracy boundary; the review's search finds it merely good.
    engines = Lines(pawn_rows(0.052), depth=8, deep=pawn_rows(0.03))
    coach, graded = confirm_game(engines, game_of(["a3"], PAWNS))
    quick, confirmed = graded[0]
    assert (state(quick), quick["text"]) == ("pending", ""), "an unsure grade is an estimate and says nothing yet"
    assert (confirmed["cls"], state(confirmed)) == ("good", "final")
    calls = engines.deep_calls
    game = game_of(["a3"], PAWNS)
    assert asyncio.run(coach.comment("user-1", game, 0, "cs", confirm=True)) == confirmed
    assert asyncio.run(coach.comment("user-1", game, 0, "cs")) == confirmed, "a reload shows the confirmed grade"
    assert asyncio.run(coach.comment("user-1", game, 0, "en"))["cls"] == "good", "another language: same values"
    assert engines.deep_calls == calls


def test_a_first_choice_by_a_hair_waits_for_the_reviews_search():
    # The quick search puts 1. a3 first by 0.01; the review's search puts 1. Ke2 first by the same.
    engines = Lines(pawn_rows(-0.01, second=0.0), deep=pawn_rows(0.01, second=0.0))
    _, graded = confirm_game(engines, game_of(["a3"], PAWNS), "en")
    quick, confirmed = graded[0]
    assert state(quick) == "pending"
    assert (confirmed["cls"], state(confirmed)) == ("excellent", "final")


def test_a_failed_confirmation_stays_an_estimate():
    class Down(Lines):
        async def deep_eval(self, *_a, **_kw):
            raise RuntimeError("engine busy")

    game = game_of(["a3"], PAWNS)
    for loss, shown in ((0.13, "preliminary"), (0.075, "pending")):
        coach = Coach(MemoryRepository(), FakeLLM(), Down(pawn_rows(loss)), make_settings())
        quick = comment(game, 0, coach=coach)
        failed = comment(game, 0, coach=coach, confirm=True)
        assert state(quick) == shown
        assert failed == {**quick, "unconfirmed": True}, "never final, the estimate keeps its own label"
        assert comment(game, 0, coach=coach) == quick, "nothing unconfirmed is saved as final"
    # No quick grade at all and no confirmation either: still nothing final.
    coach = Coach(MemoryRepository(), FakeLLM(), Down(pawn_rows(0.13)), make_settings())
    failed = comment(game, 0, coach=coach, confirm=True)
    assert (failed["cls"], failed["final"], failed["pending"], failed["unconfirmed"]) == (None, False, True, True)


def test_a_confirmation_that_cannot_be_saved_is_not_final():
    class Full(MemoryRepository):
        async def create(self, doc):
            raise RuntimeError("store down")

        async def replace(self, doc, etag):
            raise RuntimeError("store down")

    coach = Coach(Full(), FakeLLM(), pawn_lines(0.13), make_settings())
    confirmed = comment(game_of(["a3"], PAWNS), 0, coach=coach, confirm=True)
    assert (confirmed["cls"], confirmed["final"], confirmed["preliminary"], confirmed["unconfirmed"]) == (
        "mistake", False, True, True), "the review would not find these values"


def test_confirmations_that_change_or_flip_a_grade_are_counted_in_the_log(caplog):
    # The quick search has 1. a3 clearly first; the review's search finds it an inaccuracy.
    engines = Lines(pawn_rows(-0.03, second=0.0), deep=pawn_rows(0.08, second=0.0))
    with caplog.at_level("INFO", logger="tomchess.coach.service"):
        coach, graded = confirm_game(engines, game_of(["a3"], PAWNS))
    quick, confirmed = graded[0]
    assert (quick["cls"], confirmed["cls"]) == ("best", "inaccuracy")
    logged = [r for r in caplog.records if r.getMessage().startswith("live grade confirmed")]
    assert logged[0].levelname == "WARNING"
    assert logged[0].getMessage() == ("live grade confirmed: best -> inaccuracy; 1 confirmations, 1 changed the grade, "
                                      "1 flipped its sign (1 of them shown)")
    assert coach._live_stats.flipped == 1
    stats = live.Confirmations()
    assert stats.add("mistake", True, "blunder") == (True, False), "a change, not a flip"
    assert stats.add("excellent", False, "inaccuracy") == (True, True)
    assert stats.add(None, False, "good") == (False, False)
    assert (stats.confirmed, stats.changed, stats.flipped, stats.shown_flips) == (3, 2, 1, 0)


def test_light_comments_wait_three_own_moves_and_a_theme_is_not_repeated():
    light, praise = live.Moment("light", False, "x", None, "fork"), live.Moment("light", False, "x", None, "great")
    history = [live.Spoken(0, "light", "great")]
    assert [live.speaks(light, own, history) for own in (1, 2, 3)] == [False, False, True]
    major = live.Moment("major", False, "x", None, "great")
    assert not live.speaks(major, 1, history), "the same situation is not described again right away"
    assert live.speaks(live.Moment("major", True, "x", None, "great"), 1, history), "urgent moments always speak"
    assert live.speaks(live.Moment("major", False, "x", None, "missed_mate"), 1, history)
    assert not live.speaks(praise, 4, [live.Spoken(0, "light", "fork"), live.Spoken(3, "major", "great")])

    # Two found only-moves in a row: praise once, then the grade alone (also after a reload).
    coach = Coach(MemoryRepository(), FakeLLM(), Lines({
        PAWNS: [(["e1e2", "e8e7"], 0), (["e1f2"], -400), (["a2a3"], -400)],
        fen_after(["Ke2", "Ke7"], PAWNS): [(["e2e3", "e7e6"], 0), (["e2f2"], -400), (["a2a3"], -400)],
    }), make_settings())
    game = game_of(["Ke2", "Ke7", "Ke3"], PAWNS)
    first, second = comment(game, 0, coach=coach), comment(game, 2, coach=coach)
    assert first["cls"] == second["cls"] == "great"
    assert first["text"].startswith("Dobře nalezeno.") and second["text"] == ""


def test_without_the_engine_the_move_simply_has_no_grade_yet():
    class Broken:
        async def quick_eval(self, *_a, **_kw):
            raise RuntimeError("engine down")

    coach = Coach(MemoryRepository(), None, Broken(), make_settings())
    game = game_of(QUEEN_TRAP)
    assert comment(game, 4, coach=coach) == {"ply": 4, "uci": "h5e5", "san": "Qxe5", "cls": None, "final": True,
                                              "preliminary": False, "pending": False, "tentative": False, "text": "",
                                              "tier": "engine"}
    coach.engines = queen_trap_lines()
    assert comment(game, 4, coach=coach)["cls"] == "blunder", "a failed grade is not cached"


def test_comment_sentences_keep_move_numbers_and_checks_whole():
    text = "Po 3. Jxd5 vyhráváš pěšce. Hraj Jxf7+. Pak 4... Dxd8 a konec. Ještě něco."
    assert live.sentences(text) == "Po 3. Jxd5 vyhráváš pěšce. Hraj Jxf7+."
    assert live.sentences(text, 3) == "Po 3. Jxd5 vyhráváš pěšce. Hraj Jxf7+. Pak 4... Dxd8 a konec."


def test_a_defended_piece_that_a_cheaper_one_can_take_is_not_called_unprotected():
    # 1.e4 e5 2.Bc4 c6 3.Qh5 Nf6 4.Qh3 h6 5.Qe6+: the bishop on c4 covers e6, but a pawn takes the queen.
    seq = ["e4", "e5", "Bc4", "c6", "Qh5", "Nf6", "Qh3", "h6", "Qe6+"]
    lines = Lines({
        fen_after(seq[:8]): [(["h3g3", "d7d5"], 0), (["d2d3", "d7d5"], -20), (["h3e6", "f7e6"], -900)],
        fen_after(seq): [(["f7e6", "c4e2"], -900), (["d7e6", "c4e6"], -880)],
    })
    cs = comment(game_of(seq), 8, lines)
    assert cs["cls"] == "blunder"
    assert cs["text"] == "Pozor, po tomhle tahu může levnější soupeřova figura vzít tvou figuru a krytí to nevyváží."
    assert "bez krytí" not in cs["text"]
    # The bot may already have taken the queen when this appears: the prompt names the position it is about.
    assert cs["prompt"]["question"] == "Najdeš, co mohl soupeř udělat po tvém tahu?"
    assert cs["prompt"]["hint"] == "Po tvém tahu: podívej se na svou dámu na e6."
    assert cs["prompt"]["solution"]["fen"] == fen_after(seq)
    en = comment(game_of(seq), 8, lines, "en")
    assert en["text"] == ("Careful, after this move a cheaper enemy piece can take one of yours, and protecting it doesn't make "
                          "up for that.")
    assert (en["prompt"]["question"], en["prompt"]["hint"]) == (
        "Can you find what your opponent could do after your move?", "After your move: look at your queen on e6.")

    # In the game the pawn from d7 took the queen: the solution says what happened, in words.
    taken = game_of(seq + ["dxe6"])
    cs = comment(taken, 8, lines)["prompt"]["solution"]
    assert cs["text"] == "Pěšec z d7 vzal dámu. Střelec ji sice kryl, ale po dobrání bys dostal za dámu jen pěšce."
    assert (cs["moves"], cs["line"]) == (["d7e6", "c4e6"], "5… dxe6 6. Sxe6")
    en = comment(taken, 8, lines, "en")["prompt"]["solution"]
    assert en["text"] == ("The pawn from d7 took your queen. Your bishop did protect it, but taking back would only win "
                          "a pawn for the queen.")
    # A capture that did not happen in the game is not told as one.
    other = comment(game_of(seq + ["Qe7"]), 8, lines)["prompt"]["solution"]
    assert other["moves"][0] == "f7e6" and not other["text"].startswith("Pěšec z d7")


V10 = ["e4", "e5", "Bc4", "c6", "Qh5", "Nf6", "Qh3", "h6", "Qe6+", "dxe6", "a3", "Ng4", "d4"]


def test_a_hint_names_only_pieces_that_stand_on_the_board_of_its_question():
    # Before 7. d4, 7. Nf3 wins material (7… Nxf2 8. Kxf2): the knight is on g4 there; it reaches f2 only in the line.
    lines = Lines({
        fen_after(V10[:12]): [(["g1f3", "g4f2", "e1f2", "b7b5"], -600), (["d2d4", "e5d4"], -640)],
        fen_after(V10): [(["b7b5", "c4b3"], -640)],
    })
    cs = comment(game_of(V10), 12, lines, confirm=True)
    en = comment(game_of(V10), 12, lines, "en", confirm=True)
    assert cs["cls"] == "excellent" and cs["text"] == "Není to chyba, ale šlo to líp."
    assert cs["prompt"]["question"] == "Vidíš, jak šlo před tvým tahem získat materiál?"
    assert (cs["prompt"]["hint"], cs["prompt"]["hintSquares"]) == ("Podívej se na jezdce na g4.", ["g4"])
    assert cs["prompt"]["solution"]["text"] == (
        "Například: jezdec z g1 jde na f3, soupeřův jezdec z g4 vezme tvého pěšce na f2 a král ho vezme.")
    assert cs["prompt"]["solution"]["line"] == "7. Jf3 Jxf2 8. Kxf2 b5"
    assert (en["prompt"]["hint"], en["prompt"]["solution"]["text"]) == (
        "Look at the knight on g4.", "For example: your knight from g1 goes to f3, your opponent's knight from g4 takes "
                                     "your pawn on f2 and your king takes it.")
    board = chess.Board(cs["prompt"]["solution"]["fen"])
    assert board.fen() == fen_after(V10[:12]), "the board of the question: before the move"
    for text in (cs["prompt"]["hint"], en["prompt"]["hint"], cs["prompt"]["solution"]["text"],
                 en["prompt"]["solution"]["text"]):
        assert live.names_fit(text, [board]), text
    assert not live.names_fit("Podívej se na jezdce na f2.", [board])
    assert not live.names_fit("Look at the knight on f2.", [board])


def test_the_guard_checks_every_named_piece_against_its_board():
    board = chess.Board(fen_after(SCHOLAR[:6]))
    assert live.names_fit("Dáma vezme pěšce na f7 a je to mat.", [board])
    assert live.names_fit("Your queen takes the pawn on f7 and it's mate.", [board])
    assert not live.names_fit("Podívej se na věž na f7.", [board]), "a pawn stands on f7, not a rook"
    assert not live.names_fit("Look at your bishop on e4.", [board]), "the square is empty"
    assert live.names_fit("Začni šachem dámou.", [board]), "no square, nothing to check"


def test_a_lost_pawn_is_asked_about_and_an_ignored_threat_is_told_apart():
    start = "4k3/8/8/2p5/3P4/4P3/8/4K3 w - - 0 1"
    unguarded = comment(game_of(["e4"], start), 0, Lines({
        start: [(["d4c5", "e8d7"], 50), (["e1d2", "e8d7"], 30), (["e3e4", "c5d4"], -100)],
        fen_after(["e4"], start): [(["c5d4", "e1d2"], -100), (["e8d7"], 40)],
    }))
    assert unguarded["cls"] == "mistake" and unguarded["text"] == "Pozor, tímhle tahem jsi nechal pěšce bez krytí."
    assert unguarded["prompt"]["hint"] == "Po tvém tahu: podívej se na svého pěšce na d4."
    assert unguarded["prompt"]["solution"]["text"] == "Například: soupeřův pěšec vezme tvého pěšce na d4."
    assert unguarded["prompt"]["solution"]["line"] == "1… cxd4 2. Kd2"

    seq = ["e4", "d5", "a3"]
    ignored = comment(game_of(seq), 2, Lines({
        fen_after(seq[:2]): [(["e4d5", "d8d5"], 50), (["b1c3", "d5e4"], 30), (["a2a3", "d5e4"], -100)],
        fen_after(seq): [(["d5e4", "b1c3"], -100), (["g8f6"], 40)],
    }), "en")
    assert ignored["text"] == "Your opponent was already threatening something and this move doesn't deal with it."
    assert "exd" not in ignored["text"] and ignored["prompt"]["solution"]["san"] == ["dxe4", "Nc3"]
