"""Lesson catalog (VYU-3…5): authored Czech content in ``data/lessons.json`` turned into checked structures.

Loading fails loudly on any illegal move, missing explanation or wrong side to move, so broken content can never
reach a player. Repertoire lines share their common beginning as one tree; every move has its purpose.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass, field
from pathlib import Path

import chess

from ..analysis import openings

DATA = Path(__file__).resolve().parent.parent / "data" / "lessons.json"
STEP_TYPES = ("find", "puzzles", "goal")
GOALS = ("mate", "promote", "hold")


@dataclass
class Node:
    id: str
    parent: str | None
    san: str
    uci: str
    fen: str
    purpose: str
    mover: str
    opening: dict | None
    children: list[str] = field(default_factory=list)


@dataclass
class Line:
    id: str
    title: str
    nodes: list[str]


@dataclass
class Lesson:
    id: str
    course: str
    kind: str
    title: str
    summary: str
    intro: list[str]
    side: str | None = None
    steps: list[dict] = field(default_factory=list)
    nodes: dict[str, Node] = field(default_factory=dict)
    roots: list[str] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)

    def step(self, step_id: str) -> dict | None:
        return next((s for s in self.steps if s["id"] == step_id), None)

    def line(self, line_id: str) -> Line | None:
        return next((ln for ln in self.lines if ln.id == line_id), None)

    @property
    def total(self) -> int:
        return len(self.lines) if self.kind == "repertoire" else len(self.steps)


@dataclass
class Catalog:
    courses: list[dict]
    lessons: dict[str, Lesson]

    def get(self, lesson_id: str) -> Lesson | None:
        return self.lessons.get(lesson_id)


def color_name(color: chess.Color) -> str:
    return "white" if color == chess.WHITE else "black"


def _named(board: chess.Board, inherited: dict | None) -> dict | None:
    found = openings.name_of(board)
    return {"eco": found.eco, "name": found.name} if found else inherited


def _repertoire(raw: dict, lesson: Lesson) -> None:
    by_key: dict[tuple[str | None, str], str] = {}
    for line_raw in raw["lines"]:
        board = chess.Board()
        parent: str | None = None
        path: list[str] = []
        inherited = None
        for item in line_raw["moves"]:
            san, purpose = (item, None) if isinstance(item, str) else (item[0], item[1])
            try:
                move = board.parse_san(san)
            except ValueError as exc:
                raise ValueError(f"{lesson.id}/{line_raw['id']}: illegal move {san}") from exc
            key = (parent, move.uci())
            mover = color_name(board.turn)
            standard_san = board.san(move)
            board.push(move)
            if key in by_key:
                node = lesson.nodes[by_key[key]]
                if purpose is not None and purpose != node.purpose:
                    raise ValueError(f"{lesson.id}/{line_raw['id']}: second purpose for {san}")
            else:
                if not purpose:
                    raise ValueError(f"{lesson.id}/{line_raw['id']}: missing purpose for {san}")
                node_id = f"n{len(lesson.nodes)}"
                node = Node(node_id, parent, standard_san, move.uci(), board.fen(), purpose, mover,
                            _named(board, inherited))
                lesson.nodes[node_id] = node
                by_key[key] = node_id
                (lesson.nodes[parent].children if parent else lesson.roots).append(node_id)
            inherited = node.opening
            parent = node.id
            path.append(node.id)
        if not any(lesson.nodes[n].mover == lesson.side for n in path):
            raise ValueError(f"{lesson.id}/{line_raw['id']}: line without a move of the player")
        lesson.lines.append(Line(line_raw["id"], line_raw["title"], path))
    if len({ln.id for ln in lesson.lines}) != len(lesson.lines):
        raise ValueError(f"{lesson.id}: duplicate line id")
    leaves = [ln.nodes[-1] for ln in lesson.lines]
    if len(set(leaves)) != len(leaves):
        raise ValueError(f"{lesson.id}: two lines end in the same position")
    # The player never has two answers to the same position: practice needs one right move.
    for node in [None, *lesson.nodes.values()]:
        children = lesson.roots if node is None else node.children
        player_children = [c for c in children if lesson.nodes[c].mover == lesson.side]
        if len(player_children) > 1:
            raise ValueError(f"{lesson.id}: two repertoire moves after {node.san if node else 'start'}")


def _step(raw: dict, lesson: Lesson) -> dict:
    step = dict(raw)
    if step.get("type") not in STEP_TYPES:
        raise ValueError(f"{lesson.id}/{raw.get('id')}: unknown step type")
    if not step.get("prompt") or not step.get("title"):
        raise ValueError(f"{lesson.id}/{raw['id']}: missing title or prompt")
    if step["type"] == "puzzles":
        if not step.get("themes") or int(step.get("count", 0)) < 1:
            raise ValueError(f"{lesson.id}/{raw['id']}: puzzles need themes and count")
        return step
    if "moves" in step:
        board = chess.Board()
        for san in step.pop("moves").split():
            board.push_san(san)
    else:
        board = chess.Board(step["fen"])
        if not board.is_valid():
            raise ValueError(f"{lesson.id}/{raw['id']}: invalid position")
    if board.is_game_over():
        raise ValueError(f"{lesson.id}/{raw['id']}: position is already over")
    step["fen"] = board.fen()
    step["side"] = color_name(board.turn)
    if not step.get("explain"):
        raise ValueError(f"{lesson.id}/{raw['id']}: missing explanation")
    if step["type"] == "goal":
        if step.get("goal") not in GOALS:
            raise ValueError(f"{lesson.id}/{raw['id']}: unknown goal")
        key = "holdMoves" if step["goal"] == "hold" else "maxMoves"
        if int(step.get(key, 0)) < 1:
            raise ValueError(f"{lesson.id}/{raw['id']}: missing {key}")
    return step


def build(raw: dict) -> Catalog:
    courses = raw["courses"]
    course_ids = {c["id"] for c in courses}
    lessons: dict[str, Lesson] = {}
    for item in raw["lessons"]:
        if item["id"] in lessons:
            raise ValueError(f"duplicate lesson {item['id']}")
        if item["course"] not in course_ids:
            raise ValueError(f"{item['id']}: unknown course")
        lesson = Lesson(item["id"], item["course"], item["kind"], item["title"], item["summary"], item["intro"],
                        side=item.get("side"))
        if lesson.kind == "repertoire":
            if lesson.side not in ("white", "black"):
                raise ValueError(f"{lesson.id}: repertoire needs a side")
            _repertoire(item, lesson)
        elif lesson.kind == "steps":
            lesson.steps = [_step(s, lesson) for s in item["steps"]]
            if len({s["id"] for s in lesson.steps}) != len(lesson.steps):
                raise ValueError(f"{lesson.id}: duplicate step id")
        else:
            raise ValueError(f"{lesson.id}: unknown kind")
        lessons[lesson.id] = lesson
    return Catalog(courses, lessons)


@functools.lru_cache(maxsize=1)
def catalog() -> Catalog:
    return build(json.loads(DATA.read_text(encoding="utf-8")))
