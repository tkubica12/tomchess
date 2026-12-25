"""Position of the day: the choice (rotation, difficulty, an instructive tempting move), the prompt, the plan and the
lesson, other tries and coach routes. Positions are synthetic or from the bundled CC0 Lichess bank."""

import asyncio

import chess
import pytest

from tomchess.engines.core import EvalLine
from tomchess.training import potd
from tomchess.training.puzzles import Puzzle, PuzzleBank

from .test_review import FRONTEND, coached, set_language  # noqa: F401 - fixture
from .test_training import BANK, DAY, fail, solve, wrong_move

# White: Ke1, Qd2, Rh1; black: Ke8, Ra8, Nd4. Black's set-up move first, then White solves.
BASE = "r3k3/8/8/8/3n4/8/3Q4/4K2R b K - 0 1"
LESSON = Puzzle("t-lesson", BASE, ("a8a7", "h1h8", "e8e7", "d2d4"), 1200, 80, frozenset({"sacrifice", "long"}))


class Scripted:
    """Engines with scripted scores (White's centipawns per first move) and Maia probabilities."""

    def __init__(self, cp: dict[str, int], human: list[tuple[str, float]]):
        self.cp = cp
        self.human = human

    async def ensure_ready(self, timeout=None):
        return True

    async def deep_eval(self, board, depth=None, max_time_s=None, multipv=1, root_moves=None):
        moves = [m.uci() for m in root_moves] if root_moves else sorted(self.cp, key=self.cp.get, reverse=True)
        return [EvalLine([uci], self.cp.get(uci, 0), None, (500, 0, 500)) for uci in moves[:multipv]]

    async def human_moves(self, board, elo, k=3):
        return [(chess.Move.from_uci(uci), prob) for uci, prob in self.human[:k]]


def rank(cp, human, category=None):
    return asyncio.run(potd.rank(Scripted(cp, human), LESSON, 1200, category))


def test_the_choice_prefers_a_tempting_move_that_fails_badly_and_rejects_an_unconfirmed_solution():
    surprising = rank({"h1h8": 600, "d2d4": -400, "d2d3": 0}, [("d2d4", 0.6), ("h1h8", 0.1)])
    assert surprising["tempting"]["san"] == "Qxd4" and surprising["tempting"]["prob"] == 0.6
    assert surprising["poisoned"] and surprising["lines"][0]["uci"] == "h1h8"
    assert surprising["reason"]["gap"] > 0.5 and surprising["reason"]["solutionProb"] == 0.1

    mild = rank({"h1h8": 600, "d2d3": 300}, [("d2d3", 0.2), ("h1h8", 0.6)])
    assert mild["tempting"]["san"] == "Qd3" and not mild["poisoned"]
    assert surprising["score"] > mild["score"]
    # A move that is about as good is no lesson.
    assert rank({"h1h8": 600, "d2d3": 590}, [("d2d3", 0.6)])["tempting"] is None
    # Stockfish prefers another move clearly: the puzzle's solution is not taught.
    assert rank({"h1h8": 0, "d2d3": 600}, [("d2d3", 0.6)]) is None
    # In the "poisoned piece" category a tempting capture counts most.
    assert rank({"h1h8": 600, "d2d4": -400}, [("d2d4", 0.3)], "poisoned")["score"] > \
        rank({"h1h8": 600, "d2d3": -400}, [("d2d3", 0.3)], "poisoned")["score"]


def test_categories_take_turns_with_the_weakness_and_difficulty_follows_independent_results():
    doc = {"puzzle": {"rating": 1200}, "potd": {"history": []}}
    order = potd.rotation(doc, "2026-01-01", weakness=True)
    assert order[0] == "weakness" and set(order[1:]) == set(potd.VARIETY)
    potd.remember(doc, "2026-01-01", {"id": "a", "category": "weakness"})
    order = potd.rotation(doc, "2026-01-02", weakness=True)
    assert order[-1] == "weakness"
    potd.remember(doc, "2026-01-02", {"id": "b", "category": order[0]})
    # The variety category used longest ago comes first; yesterday's comes last.
    later = potd.rotation(doc, "2026-01-03", weakness=False)
    assert later[-1] == order[0] and later[0] != order[0]

    assert potd.offset(doc) == potd.OFFSET_START
    potd.record_result(doc, "2026-01-02", "solved")
    potd.record_result(doc, "2026-01-02", "failed")  # only the first result of the day counts
    assert potd.offset(doc) == potd.OFFSET_START + potd.OFFSET_SOLO
    for i, result in enumerate(["hinted"] + ["failed"] * 5):
        potd.remember(doc, f"2026-02-{i + 1:02d}", {"id": str(i), "category": "quiet"})
        potd.record_result(doc, f"2026-02-{i + 1:02d}", result)
    assert potd.offset(doc) == potd.OFFSET_MIN
    assert potd.target_rating({"puzzle": {"rating": 5000}, "potd": {"history": []}}, BANK) == BANK.all[-1].rating

    found = potd.candidates(BANK, "quiet", 1300, set(), "seed")
    assert 0 < len(found) <= potd.CANDIDATES
    assert all(p.themes & potd.CATEGORY_THEMES["quiet"] for p in found)
    assert all(potd.baits(p) for p in potd.candidates(BANK, "poisoned", 1300, set(), "seed"))
    assert all(potd.is_endgame(p.themes) for p in potd.candidates(BANK, "endgame", 1300, set(), "seed"))


@pytest.mark.parametrize("fen,setup,cs,en", [
    (BASE, "a8a7", "Soupeř právě táhl věží na a7.", "Your opponent just moved their rook to a7."),
    (BASE, "d4f3", "Soupeř právě táhl jezdcem na f3 a dává ti šach.",
     "Your opponent just moved their knight to f3, giving check."),
    (BASE, "a8a2", "Soupeř právě táhl věží na a2 a napadá tvou dámu.",
     "Your opponent just moved their rook to a2, attacking your queen."),
    ("r3k3/8/8/8/3n4/8/2PQ4/4K2R b K - 0 1", "d4c2", "Soupeř právě vzal tvého pěšce na c2 jezdcem a dává ti šach.",
     "Your opponent just took your pawn on c2 with their knight, giving check."),
])
def test_the_prompt_tells_the_opponents_last_move_and_never_the_solution(fen, setup, cs, en):
    p = Puzzle("t-prompt", fen, (setup, "h1h8"), 1200, 80, frozenset({"sacrifice"}))
    assert potd.prompt(p, "cs")["lead"] == cs and potd.prompt(p, "en")["lead"] == en
    assert "první nápad" in potd.prompt(p, "cs")["ask"] and "first idea" in potd.prompt(p, "en")["ask"]


def test_the_bank_prompts_never_name_the_theme():
    names = ("oběť", "vidl", "sacrific", "fork", "mat", "pin")
    for p in BANK.all[:300]:
        text = (potd.prompt(p, "cs")["lead"] + potd.prompt(p, "en")["lead"]).lower()
        assert not any(n in text for n in names), (p.id, text)


def test_the_position_replaces_the_daily_puzzle_stays_fixed_once_opened_and_keeps_rating_and_xp_fair(player):
    state = player.client.get("/api/training").json()
    daily = state["daily"]
    assert len(daily["drills"]) <= 5 and len(daily["puzzles"]) == 5 and daily["position"]["category"] is None
    opened = player.client.get("/api/training/position").json()
    pid = opened["puzzle"]["id"]
    assert opened["prompt"]["lead"].startswith("Soupeř právě") and not opened["done"] and opened["category"] is None
    assert "themes" not in opened["puzzle"] or not opened["puzzle"]["themes"]
    assert player.post("/api/training/position/explain").json()["error"] == "not_attempted"
    for _ in range(3):
        asyncio.run(asyncio.sleep(0.05))
        assert player.client.get("/api/training").json()["daily"]["dailyPuzzle"] == pid

    rating = player.client.get("/api/training").json()["puzzleRating"]
    outcome = fail(player, {"id": pid}, mode="daily")["outcome"]
    assert outcome["firstAttempt"] and outcome["ratingChange"] < 0
    after = player.client.get("/api/training/position").json()
    assert after["done"] and after["result"] == "failed" and after["attempt"] == wrong_move(pid)
    assert after["category"] in potd.CATEGORIES
    assert player.client.get("/api/training").json()["daily"]["position"]["category"] == after["category"]
    assert player.client.get("/api/training").json()["puzzleRating"] != rating

    lesson = player.post("/api/training/position/explain")
    assert lesson.status_code == 200, lesson.text
    lesson = lesson.json()
    assert lesson["headline"] and lesson["branches"] and lesson["category"] == after["category"]
    assert lesson["attempt"] == wrong_move(pid)
    assert any("attempt" in b["roles"] for b in lesson["branches"])
    assert player.post("/api/training/position/explain").json() == lesson

    # Other tries from the position: the opponent answers, nothing changes in rating, XP or games.
    progress = player.client.get("/api/progress").json()
    assert player.post("/api/training/position/reply", {"moves": []}).json()["error"] == "not_bot_turn"
    assert player.post("/api/training/position/reply", {"moves": ["a1a1"]}).json()["error"] == "illegal_move"
    reply = player.post("/api/training/position/reply", {"moves": [wrong_move(pid)]})
    assert reply.status_code == 200, reply.text
    board = potd.start_board(BANK.get(pid))
    board.push_uci(wrong_move(pid))
    assert chess.Move.from_uci(reply.json()["uci"]) in board.legal_moves
    assert player.client.get("/api/progress").json() == progress
    assert player.client.get("/api/games").json().get("games", []) == []


def test_a_hinted_position_is_unrated_and_the_next_day_brings_a_new_one(player):
    pid = player.client.get("/api/training/position").json()["puzzle"]["id"]
    player.post(f"/api/puzzles/{pid}/hint", {"moves": [], "level": 1, "mode": "daily"})
    outcome = solve(player, {"id": pid}, mode="daily")["outcome"]
    assert outcome["hinted"] and outcome["ratingChange"] is None
    assert outcome["xp"]["amount"] == 4 + 10
    assert player.client.get("/api/training/position").json()["result"] == "hinted"
    player.clock.advance(DAY)
    assert player.client.get("/api/training/position").json()["puzzle"]["id"] != pid


def test_the_coach_answers_about_the_position_after_the_attempt(coached):
    h = coached
    pid = h.client.get("/api/training/position").json()["puzzle"]["id"]
    question = {"moves": [], "question": "Proč je tohle nejlepší?"}
    assert h.post("/api/training/position/ask", question).json()["error"] == "not_attempted"
    solve(h, {"id": pid}, mode="daily")
    h.llm.replies = ["Protože vyhraješ materiál."]
    answer = h.post("/api/training/position/ask", question)
    assert answer.status_code == 200, answer.text
    assert "materiál" in str(answer.json())
    assert h.post("/api/training/position/ask", {"moves": ["a1a1"], "question": "?"}).json()["error"] == \
        "illegal_move"


def test_a_rated_game_in_progress_blocks_the_lesson(player):
    pid = player.client.get("/api/training/position").json()["puzzle"]["id"]
    solve(player, {"id": pid}, mode="daily")
    player.new_game()
    assert player.post("/api/training/position/explain").json()["error"] == "rated_game_in_progress"


# ------------------------------------------------------------------------------------------------ revision


def store_of(h):
    return h.app.state.position_of_day.store


def edit_plan(h, fn):
    def change(doc):
        fn(doc["daily"], doc)
        return True, None

    asyncio.run(store_of(h).update("sub-player", change))
    return asyncio.run(store_of(h).load("sub-player"))


def use_puzzle(h, p):
    """Today's position replaced by ``p`` (opened, so the preparation keeps it)."""
    h.client.get("/api/training")

    def fn(plan, doc):
        plan["dailyPuzzle"] = p.id
        plan["position"].update({"id": p.id, "candidates": [p.id], "opened": True, "prepared": False, "lines": None,
                                 "tempting": None, "reason": None, "texts": {}})

    edit_plan(h, fn)


def other_move(board: chess.Board, *avoid: str) -> str:
    return next(m.uci() for m in board.legal_moves if m.uci() not in avoid and not board.gives_check(m))


@pytest.mark.parametrize("done", [True, False])
def test_a_plan_made_before_the_position_of_the_day_keeps_its_puzzle_and_never_invents_a_result(player, done):
    player.client.get("/api/training")
    found = {}

    def old(plan, doc):
        # A 0.5 plan: the daily puzzle without a position (finished or not), the day's history not yet noted.
        found["pid"] = plan["dailyPuzzle"]
        plan.pop("position")
        plan["dailyPuzzleDone"] = done
        doc["potd"]["history"] = [h for h in doc["potd"]["history"] if h["day"] != plan["day"]]

    edit_plan(player, old)
    pid = found["pid"]
    player.post(f"/api/puzzles/{pid}/hint", {"moves": [], "level": 1, "mode": "daily"})
    before = asyncio.run(store_of(player).load("sub-player"))
    keep = {k: before[k] for k in ("xp", "puzzle", "streak", "counters", "events", "seen")}
    assert store_of(player).hint_level(before, f"puzzle:{pid}") == 1
    first = player.client.get("/api/training/position")
    assert first.status_code == 200, first.text
    position = first.json()
    assert position["puzzle"]["id"] == pid and position["done"] is done
    assert position["result"] is None and position["attempt"] is None and position["prefix"] == []
    assert player.client.get("/api/training/position").json() == position
    state = player.client.get("/api/training").json()["daily"]
    assert state["dailyPuzzle"] == pid and state["dailyPuzzleDone"] is done and state["position"]["result"] is None
    doc = asyncio.run(store_of(player).load("sub-player"))
    assert {k: doc[k] for k in keep} == keep and doc["daily"]["position"]["id"] == pid
    assert store_of(player).hint_level(doc, f"puzzle:{pid}") == 1
    assert [h["day"] for h in doc["potd"]["history"]].count(doc["daily"]["day"]) == 1
    if done:
        lesson = player.post("/api/training/position/explain")
        assert lesson.status_code == 200, lesson.text
        assert lesson.json()["result"] is None and lesson.json()["kind"] == "reveal"
        assert not any("attempt" in b["roles"] for b in lesson.json()["branches"])
    else:
        assert player.post("/api/training/position/explain").json()["error"] == "not_attempted"
        assert solve(player, {"id": pid}, mode="daily")["outcome"]["hinted"]


def late_puzzle() -> Puzzle:
    return next(p for p in BANK.all if len(p.moves) >= 4 and not p.themes & {"mateIn2", "mateIn1"})


@pytest.mark.parametrize("lang, good", [("cs", "První tah máš správně."), ("en", "Your first move was right.")])
def test_a_wrong_move_after_a_good_start_is_stored_and_explained_where_it_happened(player, lang, good):
    set_language(player, lang)
    p = late_puzzle()
    use_puzzle(player, p)
    first = player.post(f"/api/puzzles/{p.id}/move", {"moves": [], "uci": p.moves[1], "mode": "daily"}).json()
    assert first["correct"] and first["reply"] == p.moves[2]
    prefix = list(p.moves[1:3])
    at = potd.start_board(p)
    for uci in prefix:
        at.push_uci(uci)
    wrong = other_move(at, p.moves[3])
    missed = player.post(f"/api/puzzles/{p.id}/move", {"moves": prefix, "uci": wrong, "mode": "daily"}).json()
    assert not missed["correct"] and missed["solution"] == list(p.moves[3:])

    stored = player.client.get("/api/training/position").json()
    assert (stored["result"], stored["attempt"], stored["prefix"]) == ("failed", wrong, prefix)
    lesson = player.post("/api/training/position/explain").json()
    assert lesson["prefix"] == prefix and lesson["attempt"] == wrong and lesson["headline"].startswith(good)
    best = next(b for b in lesson["branches"] if "best" in b["roles"])
    tried = next(b for b in lesson["branches"] if "attempt" in b["roles"])
    # Both from the position where it went wrong; the best line covers the whole rest of the solution, so the board
    # the player was stepping through stays where it was.
    assert best["line"]["fen"] == tried["line"]["fen"] == at.fen()
    assert best["line"]["moves"][:len(p.moves) - 3] == list(p.moves[3:]) and tried["line"]["moves"][0] == wrong
    assert all(b["line"]["fen"] == potd.start_board(p).fen() for b in lesson["branches"] if "tempting" in b["roles"])
    assert lesson["tempting"] is None or set(lesson["tempting"]) == {"uci", "san"}
    assert player.post("/api/training/position/explain").json() == lesson


def test_a_solution_revealed_after_a_good_start_is_not_taken_for_a_wrong_move(player):
    p = late_puzzle()
    use_puzzle(player, p)
    player.post(f"/api/puzzles/{p.id}/move", {"moves": [], "uci": p.moves[1], "mode": "daily"})
    prefix = list(p.moves[1:3])
    shown = player.post(f"/api/puzzles/{p.id}/reveal", {"moves": prefix, "level": 1, "mode": "daily"}).json()
    assert shown["solution"] == list(p.moves[3:])
    stored = player.client.get("/api/training/position").json()
    assert (stored["result"], stored["attempt"], stored["prefix"]) == ("failed", None, prefix)
    lesson = player.post("/api/training/position/explain").json()
    assert lesson["headline"].startswith("První tah máš správně.")
    assert not any("attempt" in b["roles"] for b in lesson["branches"])


@pytest.mark.parametrize("lang, headline", [
    ("cs", "První tah máš správně. Řešení úlohy je"), ("en", "Your first move was right. The puzzle’s solution is"),
])
def test_unconfirmed_continuation_gets_no_verdict_and_is_retried(player, monkeypatch, lang, headline):
    set_language(player, lang)
    p = BANK.get("G353c")
    use_puzzle(player, p)
    ranked = asyncio.run(potd.rank(Scripted({"a7d7": -700}, []), p, 1200))
    edit_plan(player, lambda plan, doc: potd.apply_rank(plan["position"], ranked))
    prefix = list(p.moves[1:3])
    player.post(f"/api/puzzles/{p.id}/move", {"moves": prefix, "uci": "g8h8", "mode": "daily"})
    at = potd.start_board(p)
    for uci in prefix:
        at.push_uci(uci)
    # Simulate a conflicting evaluation for Black after the prefix, not a missing line.
    with monkeypatch.context() as patch:
        patch.setattr(player.engines, "deep_eval", Scripted({"g8h8": -700, "g8f7": 0}, []).deep_eval)
        lesson = player.post("/api/training/position/explain").json()
    assert lesson["headline"].startswith(headline) and lesson["engine"] is False
    assert [b["line"]["moves"] for b in lesson["branches"]] == [["g8f7"], ["g8h8"]]
    assert lesson["branches"][0]["line"]["id"] == "potd-solution"
    assert all(b["line"]["fen"] == at.fen() and b["cls"] is None and b["outcome"] is None for b in lesson["branches"])
    assert not asyncio.run(store_of(player).load("sub-player"))["daily"]["position"]["texts"]
    verified = player.post("/api/training/position/explain").json()
    assert verified["branches"][0]["cls"] == "best"


def test_without_stockfish_the_lesson_tells_the_puzzle_solution_without_a_verdict_and_is_not_kept(player, monkeypatch):
    p = late_puzzle()
    use_puzzle(player, p)
    fail(player, {"id": p.id}, mode="daily")
    engines = player.app.state.position_of_day.engines

    async def asleep(timeout=None):
        return False

    monkeypatch.setattr(engines, "ensure_ready", asleep)
    lesson = player.post("/api/training/position/explain")
    assert lesson.status_code == 200, lesson.text
    lesson = lesson.json()
    text = " ".join([lesson["headline"]] + [b["text"] for b in lesson["branches"]])
    assert lesson["headline"].startswith("Řešení úlohy je") and "Podle počítače" not in text
    assert "bez jeho hodnocení" in text and "nebyl řešením úlohy" in text
    assert all(b["cls"] is None and b["outcome"] is None for b in lesson["branches"])
    assert lesson["tempting"] is None
    doc = asyncio.run(store_of(player).load("sub-player"))
    assert doc["daily"]["position"]["texts"] == {} and not doc["daily"]["position"]["lines"]

    monkeypatch.undo()
    again = player.post("/api/training/position/explain").json()
    assert not again["headline"].startswith("Řešení úlohy je")


def test_the_coach_never_gets_an_invented_evaluation(coached, monkeypatch):
    h = coached
    pid = h.client.get("/api/training/position").json()["puzzle"]["id"]
    solve(h, {"id": pid}, mode="daily")

    async def asleep(timeout=None):
        return False

    monkeypatch.setattr(h.app.state.position_of_day.engines, "ensure_ready", asleep)
    answer = h.post("/api/training/position/ask", {"moves": [], "question": "Proč je tohle nejlepší?"})
    assert answer.status_code == 503 and answer.json()["error"] == "engines_not_ready"


@pytest.mark.parametrize("fen, cs, en", [
    ("4k3/3b4/8/8/2Q5/8/8/R5K1 b - - 0 1", "Soupeř právě táhl střelcem na e6 a napadá tvou dámu.",
     "Your opponent just moved their bishop to e6, attacking your queen."),
    # The bishop blocks the rook's check and stays pinned to its king: it cannot take the queen.
    ("4k3/3b4/8/8/2Q5/8/8/4R1K1 b - - 0 1", "Soupeř právě táhl střelcem na e6.",
     "Your opponent just moved their bishop to e6."),
])
def test_the_prompt_never_threatens_with_a_pinned_piece(fen, cs, en):
    p = Puzzle("t-pin", fen, ("d7e6", "c4e6"), 1200, 80, frozenset({"pin"}))
    assert potd.prompt(p, "cs")["lead"] == cs and potd.prompt(p, "en")["lead"] == en


def test_a_theme_is_only_named_when_the_puzzle_or_stockfish_supports_it():
    fork = Puzzle("t-fork", BASE, LESSON.moves, 1200, 80, frozenset({"fork", "long"}))
    plain = Puzzle("t-plain", BASE, LESSON.moves, 1200, 80, frozenset({"long", "advantage"}))
    assert potd.category_of(fork) == "double" and potd.category_of(plain) is None
    planned = {"category": "poisoned", "reason": None}
    assert potd.shown_category(planned, fork) == "double" and potd.shown_category(planned, plain) is None
    assert potd.shown_category({"category": "poisoned", "reason": {"poisoned": True}}, plain) == "poisoned"
    assert potd.shown_category({"category": "quiet", "reason": None}, plain) == "quiet"
