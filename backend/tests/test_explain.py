"""VYU-8: drill explanations compare the best move, the try and the game move with lines cut by teaching value."""

import asyncio
import time
from types import SimpleNamespace

import chess
import pytest

from tomchess.analysis.classify import VARIANT_PLIES
from tomchess.analysis.grade import grade_move
from tomchess.engines.core import EvalLine
from tomchess.training import explain

from .test_review import FakeLLM, set_language
from .test_training import DAY, seed_drill
from .conftest import Harness, make_settings

DRAW = [0, 1000, 0]
SHORT = "4k3/8/8/4n3/3P4/8/8/4K3 w - - 0 1"
# White is a pawn down; b4 hits the knight, which grabs a4 for a moment: Rxd6 wins the pawn back with tempo on
# ply 9 and the bishop retreats. h3 first lets the bishop cover a4 (Bd7), so the same pawn is then lost for good.
ORDER = "7k/4b2p/3p2p1/2n5/P5b1/8/1P2PPPP/3R2K1 w - - 0 1"
ORDER_BEST = ["b2b4", "c5a4", "h2h3", "g4h5", "g1f1", "h8g8", "f1e1", "e7f6", "d1d6", "f6g7"]
ORDER_TRY = ["h2h3", "g4d7", "b2b4", "c5a4", "g1f1", "h8g8"]
ORDER_GAME = ["g1f1", "c5a4", "f1e1", "h8g8"]
ROOKS = "4k3/8/8/3r4/8/8/8/R3K3 w - - 0 1"
TRADE = "3rk3/p7/8/8/8/8/P7/3RK3 w - - 0 1"
# Kings shuffle for eight plies, then the rook takes a pawn the king can take back: material is never settled.
OPEN = "1k6/p7/8/8/8/8/8/R3K3 w - - 0 1"
OPEN_TRY = ["e1e2", "b8b7", "e2e3", "b7b8", "e3e4", "b8b7", "e4e5", "b7b8", "a1a7"]
# Rxh7+ lures the king from g7, the only guard of the queen on f6.
DEFLECT = "8/6kp/5q2/8/3Q4/7R/8/6K1 w - - 0 1"
# Qg8+ Rxg8 Nf7# (smothered mate).
SMOTHER = "4r2k/6pp/7N/3Q4/8/8/8/6K1 w - - 0 1"
GREEDY = "4k3/8/8/8/8/8/p7/R3K3 w - - 0 1"
# h7 promotes; Kxf7 Kxh6 leaves two bare kings.
RACE = "8/4Kp2/7P/6k1/8/8/8/8 w - - 0 1"
# Lichess puzzle 1IIxW (CC0): Qd8+ mates on the back rank; the tempting Rxe7 Qxe7 is an even trade, and the pawn
# Black gives up later (…c4 bxc4) only buys play in a lost position.
BACK_RANK = "r5k1/1b2rppp/p4q2/2p5/8/1P6/P1PQ2PP/3RR2K w - - 2 23"
BACK_RANK_TRY = ["e1e7", "f6e7", "h1g1", "c5c4", "b3c4", "h7h5", "d1e1", "e7c5", "d2f2", "c5f2"]


def line(fen, pv, cp, mate=None):
    board = chess.Board(fen)
    sans = []
    for uci in pv:
        move = chess.Move.from_uci(uci)
        sans.append(board.san(move))
        board.push(move)
    return {"uci": pv[0], "san": sans[0], "pv": pv, "pvSan": sans, "cp": cp, "mate": mate, "wdl": DRAW}


def score(cp):
    return {"cp": cp, "mate": None, "wdl": DRAW}


def explained(fen, lines, root, lang, **kw):
    comparison = asyncio.run(explain.compare(None, fen, lines, score=score(root), **kw))
    return comparison, explain.render(comparison, lang)


def branch(rendered, role):
    return next(b for b in rendered["branches"] if role in b["roles"])


class Scripted:
    """Stockfish stand-in answering every extension request with the next scripted line, counting the calls."""
    ready = True

    def __init__(self, *pvs, delay=0.0):
        self.pvs = list(pvs)
        self.calls = 0
        self.delay = delay

    async def deep_eval(self, board, depth, max_time_s, multipv=1, root_moves=None):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        return [EvalLine(pv=self.pvs.pop(0) if self.pvs else [], cp=0, mate=None, wdl=(0, 1000, 0))]


# ------------------------------------------------------------------------------------------------ teaching line


def test_a_won_piece_is_shown_right_after_the_capture_and_the_answer():
    taught = explain.cut(chess.Board(SHORT), ["d4e5", "e8e7", "e1e2", "e7e6"])
    assert (taught.n, taught.reason, taught.end - taught.start) == (2, "settled", 3)


def test_a_pawn_lost_for_a_moment_is_shown_until_it_is_won_back_and_the_attacked_bishop_retreats():
    board = chess.Board(ORDER)
    taught = explain.cut(board, ORDER_BEST)
    assert taught.n == 10 > VARIANT_PLIES and taught.reason == "settled"
    assert taught.curve[VARIANT_PLIES] == taught.start - 1 and taught.low == taught.start - 1
    assert taught.end == taught.start
    best = line(ORDER, ORDER_BEST, -60)
    graded = asyncio.run(grade_move(None, ORDER, score(-60), [best], "b2b4", "d", cut=explain.plies))
    assert graded["bestLine"]["san"][-2:] == ["Rxd6", "Bg7"]
    review = asyncio.run(grade_move(None, ORDER, score(-60), [best], "b2b4", "d"))
    assert len(review["bestLine"]["moves"]) == VARIANT_PLIES


def test_a_line_is_never_cut_inside_an_exchange():
    taught = explain.cut(chess.Board(TRADE), ["d1d8"])
    assert (taught.n, taught.reason, taught.settled) == (1, "end", False)
    traded = explain.cut(chess.Board(TRADE), ["d1d8", "e8d8", "e1e2", "d8e7", "e2e3", "e7e6"])
    assert traded.n >= 2 and traded.moves[:2] == ["d1d8", "e8d8"] and traded.settled


def test_a_mate_is_shown_to_the_mate():
    taught = explain.cut(chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"), ["a1a8", "g8h8"])
    assert (taught.n, taught.reason) == (1, "mate")
    _, rendered = explained("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1",
                            [line("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", ["a1a8"], None, mate=1)], 0, "cs")
    assert branch(rendered, "best")["text"] == "Táhneš věží na a8 a dáváš mat."


def test_a_line_ending_in_checks_is_cut_where_its_material_stopped_changing():
    board = chess.Board("4k3/8/8/4n3/3P4/8/8/R3K3 w - - 0 1")
    pv = ["d4e5", "e8d8", "e1e2", "d8c8", "e2d3", "c8c7", "a1a7"]
    taught = explain.cut(board, pv)
    assert (taught.n, taught.reason, taught.end - taught.start) == (2, "settled", 3)
    assert explain._boards(board, pv)[-1].is_check()


def test_a_line_that_never_settles_is_shown_to_a_quiet_ply_of_a_readable_length():
    board = chess.Board(OPEN)
    taught = explain.cut(board, OPEN_TRY)
    assert (taught.n, taught.reason, taught.settled, len(taught.full)) == (explain.SHOW_PLIES, "open", False, 9)
    assert taught.end == taught.start and taught.curve[-1] == taught.start + 1


def test_a_long_line_stops_once_the_won_material_is_kept_instead_of_counting_every_later_capture():
    board = chess.Board("8/p1p3kp/2p2q2/8/p2Q4/7R/8/6K1 w - - 0 1")
    pv = ["h3h7", "g7h7", "d4f6", "h7g8", "f6c6", "g8h7", "c6a4", "h7g8", "a4a7", "g8h7", "a7c7", "h7g8"]
    taught = explain.cut(board, pv)
    assert (taught.san, taught.reason) == (["Rxh7+", "Kxh7", "Qxf6"], "settled")
    assert taught.end - taught.start == 5


def test_a_settled_point_too_deep_for_a_phone_is_shown_as_an_open_line():
    board = chess.Board("8/4k3/3p4/8/8/3R4/1P6/1K6 w - - 0 1")
    pv = "b1c1 e7e6 c1d1 e6e7 d1e1 e7e6 e1f1 e6e7 f1g1 e7e6 d3d6 e6d6 g1f2 d6e5".split()
    taught = explain.cut(board, pv)
    assert (taught.n, taught.reason, len(taught.full)) == (explain.SHOW_PLIES, "open", 14)
    assert taught.end == taught.start


# White loses the h-pawn at once; only on ply 11 does the rook win a pawn back, attacking the bishop, which retreats.
LATE = "1k5r/p4b2/8/8/8/8/7P/R3K3 w - - 0 1"
LATE_PV = "e1d1 h8h2 d1c1 h2g2 c1b1 g2h2 b1c1 h2g2 c1b1 b8c8 a1a7 f7e6 b1c1 c8d8".split()


def test_a_loss_won_back_after_the_usual_limit_is_shown_to_the_return_and_the_answer_it_forces():
    taught = explain.cut(chess.Board(LATE), LATE_PV)
    assert taught.reason == "settled" and explain.SHOW_MAX < taught.n <= explain.MAX_PLIES
    assert taught.san[-2:] == ["Rxa7", "Be6"] and taught.low == taught.start - 1 and taught.end == taught.start
    # Another pawn lost later is no point of its own: the line stops once the first loss is shown.
    worse = explain.cut(chess.Board("1k5r/p4b2/8/8/8/P7/7P/R3K3 w - - 0 1"),
                        "e1d1 h8h2 d1c1 h2g2 c1b1 g2h2 b1c1 h2g2 c1b1 g2g3 b1c2 g3a3 c2b2 a3a6".split())
    assert (worse.san, worse.reason) == (["Kd1", "Rxh2"], "settled")


def test_a_line_whose_data_ends_down_material_is_extended_only_when_the_engine_sees_more_in_it():
    known = LATE_PV[:8]
    engine = Scripted(LATE_PV[8:])
    taught = asyncio.run(explain.teaching_line(engine, chess.Board(LATE), known, score=score(0)))
    assert engine.calls == 1 and taught.extended == 6 and taught.san[-2:] == ["Rxa7", "Be6"]
    lost = Scripted(LATE_PV[8:])
    taught = asyncio.run(explain.teaching_line(lost, chess.Board(LATE), known, score=score(-400)))
    assert lost.calls == 0 and taught.end == taught.start - 1


def test_stockfish_extends_an_unfinished_line_in_the_same_branch_and_stops_once_it_is_settled():
    board = chess.Board(TRADE)
    engine = Scripted(["e8d8", "e1e2", "d8e7"])
    taught = asyncio.run(explain.teaching_line(engine, board, ["d1d8"]))
    assert engine.calls == 1 and taught.settled and taught.extended == 3 and taught.moves[:2] == ["d1d8", "e8d8"]
    settled = Scripted(["e1e2"])
    asyncio.run(explain.teaching_line(settled, chess.Board(SHORT), ["d4e5", "e8e7", "e1e2", "e7e6"]))
    assert settled.calls == 0


def test_the_extension_is_bounded_by_rounds_and_time():
    board = chess.Board(TRADE)
    one = Scripted(["d1d8"], ["e8d8"])
    taught = asyncio.run(explain.teaching_line(one, board, [], rounds=1))
    assert one.calls == 1 and not taught.settled
    two = Scripted(["d1d8"], ["e8d8"])
    assert asyncio.run(explain.teaching_line(two, board, [])).settled and two.calls == 2
    slow = Scripted(["e8d8"], delay=30)
    started = time.monotonic()
    taught = asyncio.run(explain.teaching_line(slow, board, ["d1d8"], budget_s=0.2))
    assert time.monotonic() - started < 0.2 + explain.LOCK_GRACE_S + 0.5
    assert taught.moves == ["d1d8"] and not taught.settled


# ------------------------------------------------------------------------------------------------ comparison


@pytest.mark.parametrize("lang, headline, order, gone, temporary, tip", [
    ("cs", "Správný nápad, ale ve špatném pořadí: nejdřív tah pěšcem na b4.", "v nejlepší variantě je to tvůj 2. tah",
     "Přijdeš o pěšce.", "ale jen na chvíli", "Na pořadí tahů záleží"),
    ("en", "Right idea, wrong order: start with pawn to b4.", "in the best line it is your second move",
     "You lose a pawn.", "but only for a moment", "Move order matters"),
])
def test_a_planned_move_played_too_early_is_explained_as_move_order(lang, headline, order, gone, temporary, tip):
    comparison, rendered = explained(ORDER, [line(ORDER, ORDER_BEST, -60)], -60, lang,
                                     attempt=line(ORDER, ORDER_TRY, -160),
                                     played=line(ORDER, ORDER_GAME, -170), played_cls="mistake")
    assert comparison.order == {"uci": "h2h3", "index": 2, "roles": ["attempt"], "contrast": None}
    assert rendered["kind"] == "order" and rendered["headline"] == headline and tip in rendered["tip"]
    best, tried, game = (branch(rendered, r) for r in ("best", "attempt", "played"))
    assert best["material"]["temporary"] and temporary in best["text"]
    assert best["line"]["san"] == ["b4", "Nxa4", "h3", "Bh5", "Kf1", "Kg8", "Ke1", "Bf6", "Rxd6", "Bg7"]
    assert tried["line"]["san"] == ["h3", "Bd7", "b4", "Nxa4"] and not tried["material"]["temporary"]
    assert order in tried["text"] and gone in tried["text"] and temporary not in tried["text"]
    assert game["line"]["san"] == ["Kf1", "Nxa4"] and game["cls"] == "mistake" and gone in game["text"]


@pytest.mark.parametrize("lang, covers, taken, tip", [
    ("cs", "Střelec z d7 pak kryje jezdce na a4.",
     "V nejlepší variantě soupeř po tvém prvním tahu táhne jezdcem na d7, takže střelec tam pak už ustoupit nemůže.",
     "ve správném pořadí si soupeřovy figury navzájem zaberou pole"),
    ("en", "From d7, the bishop then protects the knight on a4.",
     "In the best line, your opponent moves the knight to d7 after your first move, so the bishop can no longer "
     "retreat there.", "in the right order, your opponent’s pieces take each other’s squares"),
])
def test_move_order_is_explained_by_the_square_the_first_retreat_takes_from_the_second_piece(lang, covers, taken, tip):
    # b4 hits the knight, whose retreat to d7 takes the square from the bishop h3 hits next; h3 first lets the bishop
    # retreat to d7 and protect the knight on a4.
    fen = "6k1/5ppp/8/2n5/6b1/4P3/1P3PPP/R5K1 w - - 0 1"
    best = line(fen, ["b2b4", "c5d7", "h2h3", "g4h5", "g2g4", "h5g6", "a1a7", "d7f6"], 120)
    comparison, rendered = explained(fen, [best], 120, lang,
                                     attempt=line(fen, ["h2h3", "g4d7", "b2b4", "c5a4", "a1a2", "g8f8"], 20))
    assert comparison.order["contrast"] == {"piece": "bishop", "square": "d7", "retreat": True, "kind": "occupied",
                                            "by": "knight", "mine": False, "after": 1,
                                            "covers": {"piece": "knight", "square": "a4"}}
    text = branch(rendered, "attempt")["text"]
    assert covers in text and taken in text and text.index(covers) < text.index(taken)
    assert rendered["kind"] == "order" and tip in rendered["tip"]


@pytest.mark.parametrize("lang, blocked", [("cs", "král tam pak už ustoupit nemůže"),
                                          ("en", "the king can no longer retreat there")])
def test_move_order_can_end_on_the_delayed_move_without_a_reply(lang, blocked):
    best = line(SMOTHER, ["d5g8", "e8g8", "h6f7"], None, mate=2)
    tried = line(SMOTHER, ["h6f7", "h8g8"], 0)
    comparison = asyncio.run(explain.compare(None, SMOTHER, [best], attempt=tried))
    rendered = explain.render(comparison, lang)
    assert branch(rendered, "best")["line"]["san"] == ["Qg8+", "Rxg8", "Nf7#"]
    assert branch(rendered, "attempt")["line"]["san"] == ["Nf7+", "Kg8"]
    assert blocked in branch(rendered, "attempt")["text"]


def test_move_order_never_credits_the_pinned_bishop_with_defending_the_knight():
    fen = "3k4/5ppp/8/2n5/6b1/4P3/5PPP/R3R1K1 w - - 0 1"
    best = line(fen, ["e1d1", "g4d7", "h2h3", "c5a4"], 240)
    tried = line(fen, ["h2h3", "g4d7", "e1d1", "c5a4"], 0)
    comparison, rendered = explained(fen, [best], 240, "en", attempt=tried)
    assert comparison.order["contrast"] is None
    assert "protects" not in branch(rendered, "attempt")["text"]


@pytest.mark.parametrize("lang, wrong", [("cs", "pořadí"), ("en", "order")])
def test_a_move_the_best_line_only_plays_after_winning_material_is_not_the_right_idea_too_early(lang, wrong):
    # The knight takes the rook first; the pawn push comes later in the same line, but it is no part of the point.
    fen = "5k2/4N3/8/3r4/P7/8/8/7K w - - 0 1"
    best = line(fen, ["e7d5", "f8e8", "a4a5", "e8d7"], 900)
    comparison, rendered = explained(fen, [best], 900, lang, attempt=line(fen, ["a4a5", "f8e7", "a5a6", "d5a5"], -500))
    assert comparison.order is None and rendered["kind"] != "order"
    assert wrong not in rendered["headline"] + branch(rendered, "attempt")["text"] + rendered["tip"]


@pytest.mark.parametrize("lang, won, kept", [("cs", "Získáš jezdce.", "Materiál zůstane stejný."),
                                              ("en", "You win a knight.", "Material stays as it is.")])
def test_a_short_explanation_names_the_won_piece_and_what_the_other_moves_keep(lang, won, kept):
    _, rendered = explained(SHORT, [line(SHORT, ["d4e5", "e8e7", "e1e2", "e7e6"], 600)], 600, lang,
                            attempt=line(SHORT, ["e1d2", "e5c4", "d2d3", "c4b6"], -250),
                            played=line(SHORT, ["d4d5", "e5c4", "e1d1", "e8d7"], -260), played_cls="blunder")
    assert rendered["kind"] == "better"
    assert branch(rendered, "best")["line"]["san"] == ["dxe5", "Ke7"] and won in branch(rendered, "best")["text"]
    assert kept in branch(rendered, "attempt")["text"] and kept in branch(rendered, "played")["text"]


@pytest.mark.parametrize("lang, almost, only", [("cs", "Skoro stejně dobrý je i tah věží na b1.", "jedin"),
                                                 ("en", "Rook to b1 is almost as good.", "only")])
def test_a_close_alternative_is_never_hidden_behind_an_only_move(lang, almost, only):
    lines = [line(ROOKS, ["a1a8", "e8e7", "a8a7", "e7e6"], 0), line(ROOKS, ["a1b1", "e8e7", "b1b7", "e7e6"], -20),
             line(ROOKS, ["a1a5", "d5a5", "e1d2", "a5a2"], -900)]
    _, rendered = explained(ROOKS, lines, 0, lang)
    assert rendered["kind"] == "reveal" and rendered["alternatives"] == [{"uci": "a1b1", "san": "Rb1"}]
    assert almost in branch(rendered, "best")["text"]
    assert only not in (rendered["headline"] + branch(rendered, "best")["text"]).lower()
    _, tried = explained(ROOKS, lines, 0, lang, attempt=lines[1])
    assert tried["kind"] == "good" and branch(tried, "attempt")["cls"] not in ("inaccuracy", "mistake", "blunder")


@pytest.mark.parametrize("lang, repeated", [("cs", "Zopakoval jsi tah z partie."),
                                             ("en", "You repeated the move from your game.")])
def test_the_best_try_and_the_repeated_game_move_are_one_branch_each(lang, repeated):
    best = line(SHORT, ["d4e5", "e8e7", "e1e2", "e7e6"], 600)
    game = line(SHORT, ["d4d5", "e5c4", "e1d1", "e8d7"], -260)
    _, right = explained(SHORT, [best], 600, lang, attempt=best, played=game, played_cls="blunder")
    assert right["kind"] == "best" and [b["roles"] for b in right["branches"]] == [["best", "attempt"], ["played"]]
    _, again = explained(SHORT, [best], 600, lang, attempt=game, played=game, played_cls="blunder")
    assert again["kind"] == "repeat" and again["headline"].startswith(repeated)
    assert [b["roles"] for b in again["branches"]] == [["best"], ["attempt", "played"]]


def test_engine_verdicts_use_beginner_categories_from_the_movers_side():
    mate = {"cp": None, "mate": 3, "wdl": DRAW}
    assert [explain.outcome(score(cp), "white") for cp in (600, 200, -60, -200, -600)] == \
        ["winning", "better", "equal", "worse", "losing"]
    assert (explain.outcome(score(600), "black"), explain.outcome(mate, "white"),
            explain.outcome(mate, "black")) == ("losing", "mate", "mated")


@pytest.mark.parametrize("lang, gone", [
    ("cs", "Výhra se tím ztratí: podle počítače je pak pozice zhruba vyrovnaná."),
    ("en", "The win slips away: according to the engine, the position is then about equal."),
])
def test_an_open_line_is_described_by_the_engine_not_by_unfinished_material(lang, gone):
    best = line(OPEN, ["a1a4", "b8b7", "e1d2", "b7b6", "d2c3", "b6b5", "a4a7"], 500)
    _, rendered = explained(OPEN, [best], 500, lang, attempt=line(OPEN, OPEN_TRY, 0))
    tried = branch(rendered, "attempt")
    assert (tried["reason"], tried["outcome"], len(tried["line"]["moves"])) == ("open", "equal", explain.SHOW_PLIES)
    assert tried["text"].endswith(gone) and "pěšce" not in tried["text"] and "pawn" not in tried["text"]


@pytest.mark.parametrize("lang, pays, guard, temporary", [
    ("cs", "Věž sice obětuješ, ale vyplatí se to: hned potom bereš dámou soupeřovu dámu na f6.",
     "Soupeřův král totiž odešel z g7, odkud hlídal dámu na f6.", "na chvíli"),
    ("en", "You give up the rook, but it pays off: right after that you take the opponent’s queen on f6 with your "
           "queen.", "The opponent’s king has left g7, where it was guarding the queen on f6.", "for a moment"),
])
def test_a_sacrifice_that_wins_more_back_pays_off_instead_of_coming_back(lang, pays, guard, temporary):
    comparison, rendered = explained(DEFLECT, [line(DEFLECT, ["h3h7", "g7h7", "d4f6", "h7g8", "g1g2"], 700)], 700,
                                     lang)
    best = branch(rendered, "best")
    assert best["line"]["san"] == ["Rxh7+", "Kxh7", "Qxf6"] and best["outcome"] == "winning"
    assert pays in best["text"] and guard in best["text"] and temporary not in best["text"]
    assert comparison.branches[0].facts["dip"]["kind"] == "payoff" and not best["material"]["temporary"]
    assert rendered["tip"] == explain.TIPS["deflection"][lang == "en"]


@pytest.mark.parametrize("lang, guard, win", [
    ("cs", "přestane krýt věž na f7", "Získáš střelce."),
    ("en", "no longer guards the rook on f7", "You win a bishop."),
])
def test_deflecting_the_only_guard_explains_why_trading_rooks_wins_a_bishop(lang, guard, win):
    # CC0 G353c: the king has to leave the rook behind if it takes on d7.
    fen = "6k1/r2BKR2/6pp/8/8/7P/8/8 b - - 15 70"
    moves = ["a7d7", "e7d7", "g8f7"]
    best = line(fen, moves, -700)
    _, rendered = explained(fen, [best], -700, lang, tempting=line(fen, ["g6g5", "e7f6"], 500))
    for lesson in (rendered, explain.plain(fen, moves, lang)):
        text = branch(lesson, "best")["text"]
        assert "e7" in text and guard in text and win in text
        assert lesson["tip"] == explain.TIPS["deflection"][lang == "en"]


@pytest.mark.parametrize("lang, mated, missed", [
    ("cs", "Dámu sice obětuješ, ale svým druhým tahem dáš mat.", "Tím propásneš mat, i když pořád vyhráváš."),
    ("en", "You give up the queen, but on your second move you give checkmate.",
     "You miss the checkmate, although you are still winning."),
])
def test_a_mating_sacrifice_ends_with_the_mate_and_other_moves_miss_it(lang, mated, missed):
    mate = {"uci": "d5g8", "cp": None, "mate": 2, "wdl": DRAW}
    lines = [line(SMOTHER, ["d5g8", "e8g8", "h6f7"], None, mate=2)]
    comparison = asyncio.run(explain.compare(None, SMOTHER, lines, score=mate,
                                             played=line(SMOTHER, ["g1f2", "g7h6", "d5d4", "h8g8"], 450),
                                             played_cls="mistake"))
    rendered = explain.render(comparison, lang)
    best, game = branch(rendered, "best"), branch(rendered, "played")
    assert best["reason"] == "mate" and best["outcome"] == "mate" and best["text"].endswith(mated)
    assert "chvíli" not in best["text"] and "moment" not in best["text"]
    assert game["outcome"] == "winning" and missed in game["text"]
    assert rendered["tip"] == explain.TIPS["missed_mate"][lang == "en"]


@pytest.mark.parametrize("lang, even, missed", [
    ("cs", "Po výměně je materiál stejný jako teď.", "Tím propásneš mat a podle počítače máš pak prohranou pozici."),
    ("en", "After the trade, material is the same as now.",
     "You miss the checkmate, and according to the engine, you are then losing."),
])
def test_a_losing_move_is_not_credited_with_a_pawn_the_opponent_gives_up_later(lang, even, missed):
    tried = {**line(BACK_RANK, BACK_RANK_TRY, -682), "wdl": [0, 0, 1000]}
    assert explain.cut(chess.Board(BACK_RANK), BACK_RANK_TRY).end > explain.cut(chess.Board(BACK_RANK), BACK_RANK_TRY).start
    _, rendered = explained(BACK_RANK, [line(BACK_RANK, ["d2d8", "a8d8", "d1d8", "e7e8", "e1e8"], None, mate=3)], 900,
                            lang, attempt=tried, tempting=tried)
    taken = branch(rendered, "attempt")
    assert taken["roles"] == ["attempt", "tempting"] and taken["line"]["san"] == ["Rxe7", "Qxe7"]
    assert even in taken["text"] and missed in taken["text"]
    assert "pěšce" not in taken["text"] and "pawn" not in taken["text"]


def test_a_temporary_loss_or_the_gain_of_a_move_rated_fine_is_kept_whole():
    board = chess.Board(ORDER)
    temporary = explain.cut(board, ORDER_BEST)
    assert explain.no_late_gain(board, temporary) is temporary
    fine = {**line(BACK_RANK, BACK_RANK_TRY, 150), "wdl": [600, 400, 0]}
    _, rendered = explained(BACK_RANK, [line(BACK_RANK, ["d2d8", "a8d8", "d1d8", "e7e8", "e1e8"], None, mate=3)], 900,
                            "en", attempt=fine)
    assert branch(rendered, "attempt")["line"]["moves"] == explain.cut(chess.Board(BACK_RANK), BACK_RANK_TRY).moves


@pytest.mark.parametrize("lang, grabbed, plain", [
    ("cs", "Pěšce sice získáš, ale výhra se ztratí: pozice je pak zhruba vyrovnaná.", "Získáš pěšce."),
    ("en", "You do win a pawn, but the win slips away: the position is then about equal.", "You win a pawn."),
])
def test_grabbing_material_that_throws_away_the_win_is_not_praised(lang, grabbed, plain):
    _, rendered = explained(GREEDY, [line(GREEDY, ["e1d2", "e8d7", "d2c2", "d7c6"], 600)], 600, lang,
                            attempt=line(GREEDY, ["a1a2", "e8d7", "e1d2", "d7c6"], 0))
    tried = branch(rendered, "attempt")
    assert grabbed in tried["text"] and plain not in tried["text"]
    assert rendered["tip"] == explain.TIPS["greedy"][lang == "en"]


def test_material_won_later_in_a_worse_line_is_not_called_greed():
    _, rendered = explained(GREEDY, [line(GREEDY, ["e1d1", "e8d7", "d1c2", "d7c6"], 600)], 600, "en",
                            attempt=line(GREEDY, ["e1d2", "e8d7", "a1a2", "d7c6"], 0))
    assert branch(rendered, "attempt")["line"]["san"][2] == "Rxa2"
    assert rendered["tip"] != explain.TIPS["greedy"][1]


@pytest.mark.parametrize("lang, promoted, drawn", [
    ("cs", "Tvůj pěšec doběhne na h8 a promění se v dámu.",
     "Výhra se tím ztratí: zůstanou jen dva králové, takže je to remíza."),
    ("en", "Your pawn runs through to h8 and becomes a queen.",
     "The win slips away: only the two kings are left, so it’s a draw."),
])
def test_a_promotion_and_a_trade_into_bare_kings_are_told_as_such(lang, promoted, drawn):
    _, rendered = explained(RACE, [line(RACE, ["h6h7", "g5g6", "h7h8q", "f7f5"], 900)], 900, lang,
                            played=line(RACE, ["e7f7", "g5h6", "f7e6", "h6g5"], 0), played_cls="blunder")
    best, game = branch(rendered, "best"), branch(rendered, "played")
    assert best["line"]["san"] == ["h7", "Kg6", "h8=Q"] and promoted in best["text"]
    assert "bod" not in best["text"] and "point" not in best["text"]
    assert game["line"]["san"] == ["Kxf7", "Kxh6"] and drawn in game["text"]
    assert rendered["tip"] == explain.TIPS["race"][lang == "en"]


@pytest.mark.parametrize("lang, drawn", [
    ("cs", "zůstanou jen dva králové, takže je to remíza."),
    ("en", "only the two kings are left, so it’s a draw."),
])
def test_a_thrown_away_race_tells_the_draw_not_a_pawn_won_back_and_tips_the_race(lang, drawn):
    _, rendered = explained(RACE, [line(RACE, ["h6h7", "g5g6"], 900)], 900, lang,
                            attempt=line(RACE, ["e7e8", "g5h6", "e8f7"], 0))
    tried = branch(rendered, "attempt")
    assert tried["line"]["san"] == ["Ke8", "Kxh6", "Kxf7"] and drawn in tried["text"]
    assert "chvíli" not in tried["text"] and "moment" not in tried["text"]
    assert rendered["tip"] == explain.TIPS["race"][lang == "en"]


@pytest.mark.parametrize("en, won, given", [
    (False, "Získáš věž za pěšce.", "Dáš věž za pěšce."),
    (True, "You win a rook for a pawn.", "You give a rook for a pawn."),
])
def test_an_uneven_trade_is_told_from_the_side_that_gains(en, won, given):
    assert explain._captured([chess.PAWN], [chess.ROOK], 2, en) == won
    assert explain._captured([chess.ROOK], [chess.PAWN], 2, en) == given


# ------------------------------------------------------------------------------------------------ API


def test_the_drill_explanation_follows_the_try_and_the_solution_without_changing_the_schedule(player):
    card_id = seed_drill(player, player.clock())
    player.clock.advance(DAY)
    assert player.post(f"/api/drills/{card_id}/explain", {"uci": "a1a5"}).status_code == 409
    missed = player.post(f"/api/drills/{card_id}/attempt", {"uci": "a1a5"}).json()
    assert not missed["success"] and missed["line"]["san"] == ["Ra5", "Rxa5"]
    before = player.client.get(f"/api/drills/{card_id}").json()
    xp = player.client.get("/api/training").json()["progress"]["xp"]

    told = player.post(f"/api/drills/{card_id}/explain", {"uci": "a1a5"})
    assert told.status_code == 200, told.text
    out = told.json()
    assert out["lang"] == "cs" and out["kind"] == "repeat" and out["headline"].startswith("Zopakoval jsi tah z partie")
    assert [b["roles"] for b in out["branches"]] == [["best"], ["attempt", "played"]]
    assert branch(out, "attempt")["line"]["san"] == ["Ra5", "Rxa5"] and "Přijdeš o věž." in branch(out, "attempt")["text"]
    assert player.post(f"/api/drills/{card_id}/explain", {"uci": "a1a5"}).json() == out
    assert player.post(f"/api/drills/{card_id}/explain", {"uci": "a1a9"}).status_code == 422

    after = player.client.get(f"/api/drills/{card_id}").json()
    assert after == before and "teach" not in after
    assert player.client.get("/api/training").json()["progress"]["xp"] == xp

    set_language(player, "en")
    player.clock.advance(DAY)
    shown = player.post(f"/api/drills/{card_id}/reveal").json()
    assert shown["revealed"] and shown["card"]["step"] == 0 and shown["xp"] is None
    solution = player.post(f"/api/drills/{card_id}/explain", {}).json()
    assert solution["lang"] == "en" and solution["kind"] == "reveal"
    assert solution["headline"] == "The best move is rook to a8."
    assert [b["roles"] for b in solution["branches"]] == [["best"], ["played"]]
    assert "You lose a rook." in branch(solution, "played")["text"]


def test_a_rewording_that_loses_whose_move_it_is_keeps_the_built_text(monkeypatch):
    lines = [line(SMOTHER, ["d5g8", "e8g8", "h6f7"], None, mate=2)]
    comparison, rendered = explained(SMOTHER, lines, 0, "en", played=line(SMOTHER, ["g1f2", "g7h6", "d5d4", "h8g8"], 450),
                                     played_cls="mistake")
    game = branch(rendered, "played")["text"]
    assert game.startswith("After your game move")

    async def reworded(llm, groups, lang, **kw):
        return SimpleNamespace(formulated={"best", "played"},
                               texts={"best": "Your queen goes to g8 with check. The knight then mates on f7.",
                                      "played": "After your move, " + game.split(", ", 1)[1]})

    monkeypatch.setattr(explain.formulate, "formulate", reworded)
    out = asyncio.run(explain.polish(object(), comparison, rendered, "en"))
    assert out["polished"] and branch(out, "best")["text"].startswith("Your queen goes")
    assert branch(out, "played")["text"] == game


@pytest.mark.parametrize("lang, lead, misleading", [
    ("cs", "Po lákavém tahu", "Po tvém tahu"), ("en", "After the tempting move", "After your move"),
])
def test_the_tempting_move_is_not_attributed_to_the_player_on_reveal(monkeypatch, lang, lead, misleading):
    best = line(BACK_RANK, ["d2d8", "a8d8", "d1d8", "e7e8", "e1e8"], None, mate=3)
    tempting = line(BACK_RANK, BACK_RANK_TRY, -682)
    comparison, rendered = explained(BACK_RANK, [best], 900, lang, tempting=tempting)
    text = branch(rendered, "tempting")["text"]
    assert text.startswith(lead)

    async def reworded(llm, groups, language, **kw):
        return SimpleNamespace(formulated={"tempting"}, texts={"tempting": text.replace(lead, misleading)})

    monkeypatch.setattr(explain.formulate, "formulate", reworded)
    out = asyncio.run(explain.polish(object(), comparison, rendered, lang))
    assert branch(out, "tempting")["text"] == text
    _, actual = explained(BACK_RANK, [best], 900, lang, attempt=tempting, tempting=tempting)
    assert lead not in branch(actual, "attempt")["text"]


def test_the_language_model_only_rephrases_the_built_text_and_its_outage_keeps_it():
    llm = FakeLLM()
    h = Harness(settings=make_settings(llm_daily_limit=5), llm=llm)
    try:
        h.login()
        card_id = seed_drill(h, h.clock())
        plain = h.post(f"/api/drills/{card_id}/explain", {}).json()
        assert plain["polished"] and llm.calls and llm.calls[-1]["tier"] == "fast"
        llm.down = True
        h.post(f"/api/drills/{card_id}/attempt", {"uci": "a1b1"})
        kept = h.post(f"/api/drills/{card_id}/explain", {"uci": "a1b1"}).json()
        assert not kept["polished"] and kept["kind"] == "good"
    finally:
        h.close()
