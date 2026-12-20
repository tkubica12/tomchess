"""Lessons API (stage 3c): opening repertoire, mates and endgames (VYU-3, VYU-4, VYU-5, GAM-3).

Content comes from :mod:`catalog`; every verdict comes from an engine: Stockfish grades single "find" moves, the
endgame tablebase judges goal runs, the repertoire tree checks practice moves, Maia-3 predicts what people play.
Progress lives in the player's ``progress`` item under ``lessons``.
"""

from __future__ import annotations

import os
import random
import uuid

import chess
from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field

from ..analysis.evaluate import line_dict
from ..analysis.grade import grade_move
from ..analysis.opening_names import localized
from ..auth import SessionUser, require_user
from ..coach.notation import UCI_TOKEN
from ..engines import opponents
from ..games.service import GameError
from ..i18n import account_lang
from ..storage import Conflict, NotFound
from ..training.api import merge_gains
from ..training.progress import ProgressStore
from ..training.puzzles import check_move, view
from . import runs
from .catalog import Catalog, Lesson, catalog as default_catalog

RUNS_REMEMBERED = 50
FIND_DEPTH, FIND_TIME_S, FIND_MULTIPV = 18, 3.0, 5
HUMAN_MOVES = 4


class UciIn(BaseModel):
    uci: str = Field(min_length=4, max_length=5)


class RunMoveIn(BaseModel):
    uci: str = Field(min_length=4, max_length=5)
    ply: int = Field(ge=0, le=400)


class LessonPuzzleMoveIn(BaseModel):
    moves: list[str] = Field(default_factory=list, max_length=40)
    uci: str = Field(min_length=4, max_length=5)


def _state(doc: dict, lesson_id: str) -> dict:
    return doc.setdefault("lessons", {}).setdefault(lesson_id, {"steps": {}, "lines": {}, "done": False, "runs": []})


def _peek(doc: dict, lesson_id: str) -> dict:
    return doc.get("lessons", {}).get(lesson_id) or {"steps": {}, "lines": {}, "done": False, "runs": []}


def summary(lesson: Lesson, doc: dict) -> dict:
    st = _peek(doc, lesson.id)
    if lesson.kind == "repertoire":
        done = sum(1 for ln in lesson.lines if st["lines"].get(ln.id, 0) >= 1)
    else:
        done = sum(1 for s in lesson.steps if st["steps"].get(s["id"], {}).get("done"))
    return {"id": lesson.id, "course": lesson.course, "kind": lesson.kind, "title": lesson.title,
            "summary": lesson.summary, "side": lesson.side, "total": lesson.total, "done": done,
            "complete": bool(st.get("done"))}


def step_public(lesson: Lesson, step: dict, doc: dict) -> dict:
    st = _peek(doc, lesson.id)["steps"].get(step["id"], {})
    out = {"id": step["id"], "type": step["type"], "title": step["title"], "prompt": step["prompt"],
           "done": bool(st.get("done"))}
    if step["type"] in ("find", "goal"):
        out.update(fen=step["fen"], side=step["side"])
    if step["type"] == "find":
        out["mate"] = bool(step.get("mate"))
    if step["type"] == "goal":
        out.update(goal=step["goal"], maxMoves=step.get("maxMoves"), holdMoves=step.get("holdMoves"),
                   tip=step.get("tip"))
    if step["type"] == "puzzles":
        out.update(themes=list(step["themes"]), count=int(step["count"]), solved=len(st.get("solved", [])))
    else:
        out["explain"] = step["explain"] if out["done"] else None
    return out


def detail(lesson: Lesson, doc: dict, lang: str = "cs") -> dict:
    out = {**summary(lesson, doc), "intro": lesson.intro}
    if lesson.kind == "steps":
        out["steps"] = [step_public(lesson, s, doc) for s in lesson.steps]
    else:
        clean = _peek(doc, lesson.id)["lines"]
        out["repertoire"] = {
            "side": lesson.side,
            "roots": lesson.roots,
            "nodes": [{"id": n.id, "parent": n.parent, "san": n.san, "uci": n.uci, "fen": n.fen,
                       "purpose": n.purpose, "mover": n.mover, "opening": localized(n.opening, lang), "children": n.children}
                      for n in lesson.nodes.values()],
            "lines": [{"id": ln.id, "title": ln.title, "nodes": ln.nodes, "clean": clean.get(ln.id, 0)}
                      for ln in lesson.lines],
        }
    return out


def register_lessons(app: FastAPI, repo, engines, store: ProgressStore, now, training, tablebase,
                     lessons: Catalog | None = None) -> None:
    bank = training.bank
    find_cache: dict[tuple[str, str], tuple[dict, list[dict]]] = {}
    human_cache: dict[tuple[str, str], dict] = {}

    async def catalog_for(user_id: str) -> Catalog:
        """The lesson texts in the account language; tests may pin one catalog for every language."""
        return lessons or default_catalog(await account_lang(repo, user_id))

    async def get_lesson(user_id: str, lesson_id: str) -> Lesson:
        lesson = (await catalog_for(user_id)).get(lesson_id)
        if lesson is None:
            raise GameError(404, "not_found")
        return lesson

    def get_step(lesson: Lesson, step_id: str, kind: str) -> dict:
        step = lesson.step(step_id)
        if step is None or step["type"] != kind:
            raise GameError(404, "not_found")
        return step

    # ------------------------------------------------------------ progress

    def lesson_done(doc: dict, lesson: Lesson, gains: list) -> None:
        st = _state(doc, lesson.id)
        if st["done"]:
            return
        if lesson.kind == "repertoire":
            finished = all(st["lines"].get(ln.id, 0) >= 1 for ln in lesson.lines)
        else:
            finished = all(st["steps"].get(s["id"], {}).get("done") for s in lesson.steps)
        if not finished:
            return
        st["done"], st["doneAt"] = True, now()
        counters = {"lessonsDone": 1}
        if lesson.kind == "repertoire":
            counters["openingsMastered"] = 1
        gains.append(store.apply(doc, f"lesson:{lesson.id}", "opening" if lesson.kind == "repertoire" else "lesson",
                                 counters=counters))

    def step_done(doc: dict, lesson: Lesson, step_id: str, gains: list) -> bool:
        st = _state(doc, lesson.id)["steps"].setdefault(step_id, {})
        if st.get("done"):
            return False
        st["done"], st["at"] = True, now()
        gains.append(store.apply(doc, f"lessonStep:{lesson.id}:{step_id}", "lesson_step"))
        lesson_done(doc, lesson, gains)
        return True

    async def complete_step(user_id: str, lesson: Lesson, step_id: str) -> tuple[dict, dict | None]:
        def fn(doc: dict):
            gains: list = []
            changed = step_done(doc, lesson, step_id, gains)
            return changed, merge_gains(gains)

        return await store.update(user_id, fn)

    # ------------------------------------------------------------ overview

    @app.get("/api/lessons")
    async def list_lessons(user: SessionUser = Depends(require_user)):
        doc = await store.load(user.user_id)
        cat = await catalog_for(user.user_id)
        return {"courses": [{"id": c["id"], "title": c["title"], "summary": c["summary"],
                             "lessons": [summary(ls, doc) for ls in cat.lessons.values() if ls.course == c["id"]]}
                            for c in cat.courses]}

    @app.get("/api/lessons/{lesson_id}")
    async def lesson_detail(lesson_id: str, user: SessionUser = Depends(require_user)):
        lang = await account_lang(repo, user.user_id)
        lesson = (lessons or default_catalog(lang)).get(lesson_id)
        if lesson is None:
            raise GameError(404, "not_found")
        return detail(lesson, await store.load(user.user_id), lang)

    # ------------------------------------------------------------ find steps

    async def find_lines(lesson: Lesson, step: dict) -> tuple[dict, list[dict]]:
        key = (lesson.id, step["id"])
        if key not in find_cache:
            if not await engines.ensure_ready(timeout=30):
                raise GameError(503, "engines_not_ready")
            board = chess.Board(step["fen"])
            found = await engines.deep_eval(board, depth=FIND_DEPTH, max_time_s=FIND_TIME_S, multipv=FIND_MULTIPV)
            lines = [line_dict(board, f) for f in found if f.pv]
            if not lines:
                raise GameError(503, "engines_not_ready")
            find_cache[key] = ({k: lines[0][k] for k in ("cp", "mate", "wdl")}, lines)
        return find_cache[key]

    @app.post("/api/lessons/{lesson_id}/steps/{step_id}/move")
    async def find_move(lesson_id: str, step_id: str, body: UciIn, user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        step = get_step(lesson, step_id, "find")
        score, lines = await find_lines(lesson, step)
        result = await grade_move(engines, step["fen"], score, lines, body.uci, f"lesson-{step_id}")
        accepted = result["accepted"]
        not_mate = False
        if step.get("mate"):
            board = chess.Board(step["fen"])
            board.push_uci(body.uci)
            accepted = board.is_checkmate()
            not_mate = not accepted
        doc, xp = (await complete_step(user.user_id, lesson, step_id)) if accepted \
            else (await store.load(user.user_id), None)
        return {"accepted": accepted, "notMate": not_mate, "cls": result["cls"], "san": result["san"],
                "best": result["best"],
                "line": result["line"], "bestLine": result["bestLine"], "explain": step["explain"],
                "step": step_public(lesson, step, doc), "lesson": summary(lesson, doc), "xp": xp}

    # ------------------------------------------------------------ puzzle steps

    @app.get("/api/lessons/{lesson_id}/steps/{step_id}/puzzle")
    async def lesson_puzzle(lesson_id: str, step_id: str, user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        step = get_step(lesson, step_id, "puzzles")
        doc = await store.load(user.user_id)
        solved = _peek(doc, lesson.id)["steps"].get(step_id, {}).get("solved", [])
        exclude = set(doc["seen"]) | set(solved)
        picked = bank.pick(doc["puzzle"]["rating"], themes=tuple(step["themes"]), exclude=exclude,
                           seed=f"lesson:{lesson.id}:{step_id}:{user.user_id}:{len(solved)}:{now()}") \
            or bank.pick(doc["puzzle"]["rating"], themes=tuple(step["themes"]), exclude=set(solved),
                         seed=f"lesson-again:{lesson.id}:{step_id}:{now()}")
        if not picked:
            raise GameError(404, "not_found")
        return {"puzzle": view(picked[0], "lesson"), "solved": len(solved), "count": int(step["count"])}

    @app.post("/api/lessons/{lesson_id}/steps/{step_id}/puzzles/{puzzle_id}/move")
    async def lesson_puzzle_move(lesson_id: str, step_id: str, puzzle_id: str, body: LessonPuzzleMoveIn,
                                 user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        step = get_step(lesson, step_id, "puzzles")
        p = bank.get(puzzle_id)
        if p is None or not p.themes.intersection(step["themes"]):
            raise GameError(404, "not_found")
        result = check_move(p, body.moves, body.uci)
        result["outcome"] = None
        if not result["done"]:
            return result
        count = int(step["count"])

        def extra(doc: dict):
            gains: list = []
            st = _state(doc, lesson.id)["steps"].setdefault(step_id, {})
            solved = st.setdefault("solved", [])
            changed = False
            if result["correct"] and p.id not in solved:
                solved.append(p.id)
                changed = True
            if len(solved) >= count:
                changed = step_done(doc, lesson, step_id, gains) or changed
            info = {"solved": len(solved), "count": count, "stepDone": bool(st.get("done")),
                    "step": step_public(lesson, step, doc), "lesson": summary(lesson, doc)}
            return changed, gains, info

        result["outcome"] = await training.finish_puzzle(user.user_id, p, result["correct"], "lesson", extra=extra)
        return result

    # ------------------------------------------------------------ runs

    async def load_run(user_id: str, raw_id: str) -> tuple[dict, str]:
        if not raw_id.isalnum() or len(raw_id) > 64:
            raise GameError(404, "not_found")
        found = await repo.get(user_id, f"lessonrun:{raw_id}")
        if not found or found[0].get("type") != "lessonrun":
            raise GameError(404, "not_found")
        return found

    @app.post("/api/lessons/{lesson_id}/steps/{step_id}/run")
    async def start_goal(lesson_id: str, step_id: str, user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        step = get_step(lesson, step_id, "goal")
        run = runs.new_goal_run(uuid.uuid4().hex, user.user_id, lesson, step, now())
        await repo.create(run)
        return runs.public(run)

    @app.post("/api/lessons/{lesson_id}/practice")
    async def start_practice(lesson_id: str, user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        if lesson.kind != "repertoire":
            raise GameError(404, "not_found")
        clean = _peek(await store.load(user.user_id), lesson.id)["lines"]
        fewest = min(clean.get(ln.id, 0) for ln in lesson.lines)
        choices = [ln.id for ln in lesson.lines if clean.get(ln.id, 0) == fewest]
        line_id = random.Random(os.urandom(8)).choice(choices)
        run = runs.new_practice_run(uuid.uuid4().hex, user.user_id, lesson, line_id, now())
        await repo.create(run)
        return runs.public(run)

    @app.get("/api/lesson-runs/{raw_id}")
    async def get_run(raw_id: str, user: SessionUser = Depends(require_user)):
        run, _ = await load_run(user.user_id, raw_id)
        return runs.public(run)

    async def record_result(user_id: str, run: dict, lesson: Lesson) -> tuple[dict, dict | None]:
        def fn(doc: dict):
            gains: list = []
            st = _state(doc, lesson.id)
            if run["id"] in st["runs"]:
                return False, None
            st["runs"] = (st["runs"] + [run["id"]])[-RUNS_REMEMBERED:]
            if run["kind"] == "goal" and run["status"] == "won":
                step_done(doc, lesson, run["stepId"], gains)
            if run["kind"] == "practice" and run["status"] == "won" and run["mistakes"] == 0:
                st["lines"][run["lineId"]] = st["lines"].get(run["lineId"], 0) + 1
                lesson_done(doc, lesson, gains)
            return True, merge_gains(gains)

        return await store.update(user_id, fn)

    async def complete_move(user_id: str, run: dict, etag: str, lesson: Lesson) -> dict:
        """Credit a finished run (idempotent per run id) and remember the full answer for replays.

        The remembered answer is written only over the run's own write; if another tab moved or asked for a
        hint meanwhile, that newer state wins and this answer is simply not cached.
        """
        last = run["last"]
        if run["status"] != "running":
            doc, xp = await record_result(user_id, run, lesson)
        else:
            doc, xp = await store.load(user_id), None
        response = {**last["response"], "lesson": summary(lesson, doc), "xp": xp, "step": None}
        if run["stepId"]:
            response["step"] = step_public(lesson, lesson.step(run["stepId"]), doc)
        run["last"] = {**last, "response": response, "complete": True}
        try:
            await repo.replace(run, etag)
        except (Conflict, NotFound):
            pass
        return response

    @app.post("/api/lesson-runs/{raw_id}/move")
    async def run_move(raw_id: str, body: RunMoveIn, user: SessionUser = Depends(require_user)):
        for _ in range(4):
            run, etag = await load_run(user.user_id, raw_id)
            last = run.get("last")
            if last and last["ply"] == body.ply and last["uci"] == body.uci:
                if last.get("complete"):
                    return last["response"]
                # The earlier attempt stopped before crediting progress (crash, lost connection): finish it.
                return await complete_move(user.user_id, run, etag, await get_lesson(user.user_id, run["lessonId"]))
            if run["status"] != "running":
                raise GameError(409, "run_finished", detail={"run": runs.public(run)})
            if body.ply != len(run["moves"]) or not runs.player_to_move(run):
                raise GameError(409, "stale_run", detail={"run": runs.public(run)})
            board = chess.Board(run["fen"])
            move = chess.Move.from_uci(body.uci) if UCI_TOKEN.fullmatch(body.uci) else None
            if move is None or move not in board.legal_moves:
                raise GameError(422, "illegal_move")
            lesson = await get_lesson(user.user_id, run["lessonId"])
            if run["kind"] == "goal":
                result = await runs.goal_move(run, move, tablebase, engines)
                result.update(purpose=None, expected=None)
            else:
                result = runs.practice_move(run, move, lesson)
                result["best"] = None
            response = {**result, "run": runs.public(run), "step": None, "lesson": None, "xp": None}
            run["last"] = {"ply": body.ply, "uci": body.uci, "response": response, "complete": False}
            try:
                etag = await repo.replace(run, etag)
            except (Conflict, NotFound):
                continue
            return await complete_move(user.user_id, run, etag, lesson)
        raise GameError(409, "conflict")

    @app.post("/api/lesson-runs/{raw_id}/hint")
    async def run_hint(raw_id: str, user: SessionUser = Depends(require_user)):
        for _ in range(4):
            run, etag = await load_run(user.user_id, raw_id)
            if run["status"] != "running" or not runs.player_to_move(run):
                raise GameError(409, "run_finished", detail={"run": runs.public(run)})
            answer = await runs.hint(run, await get_lesson(user.user_id, run["lessonId"]), tablebase, engines)
            run["hints"] += 1
            try:
                await repo.replace(run, etag)
            except (Conflict, NotFound):
                continue
            return {**answer, "verifiedBy": run["verifiedBy"]}
        raise GameError(409, "conflict")

    # ------------------------------------------------------------ human moves

    @app.get("/api/lessons/{lesson_id}/human")
    async def human(lesson_id: str, node: str | None = Query(default=None, max_length=16),
                    user: SessionUser = Depends(require_user)):
        lesson = await get_lesson(user.user_id, lesson_id)
        if lesson.kind != "repertoire" or (node is not None and node not in lesson.nodes):
            raise GameError(404, "not_found")
        key = (lesson.id, node or "")
        if key not in human_cache:
            board = chess.Board(lesson.nodes[node].fen) if node else chess.Board()
            if board.is_game_over():
                raise GameError(404, "not_found")
            elo = int(opponents.get_level(None)["selfElo"])
            if not await engines.ensure_ready(timeout=30):
                raise GameError(503, "engines_not_ready")
            children = {lesson.nodes[c].uci: c for c in (lesson.nodes[node].children if node else lesson.roots)}
            predicted = await engines.human_moves(board, elo, k=HUMAN_MOVES)
            human_cache[key] = {"elo": elo, "moves": [
                {"uci": m.uci(), "san": board.san(m), "p": round(float(p), 3), "node": children.get(m.uci())}
                for m, p in predicted]}
        return human_cache[key]
