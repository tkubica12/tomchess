"""Bounded, incremental review preparation shared by the queue worker and review API.

The teaching engine writes a verified template for every move and for the game story. For the story and the
key moments the model may rewrite that template into more natural prose, citing the template's facts for
every sentence (see ``formulate``); anything it cannot ground falls back to the template.
"""

from __future__ import annotations

import logging
import re
import uuid

import chess

from ..analysis.classify import BAD, variant
from ..analysis.evaluate import ANALYSIS_VERSION
from ..storage import Conflict, NotFound
from . import formulate, story, teaching
from .notation import to_czech

log = logging.getLogger(__name__)

VERSION = 7
BATCH_SIZE = 8
MAX_BATCH_CALLS = 3
MAX_FORMULATED = 12
LEASE_MS = 120_000
STORY_SENTENCES = {"intro": 2, "start": 3, "plans": 3, "end": 3}
_BETTER = re.compile(r"^(Lepší|Better|Mohl jsi|You could|Vyhráváš dál|You are still winning|Šlo víc|Soupeř mohl|"
                     r"Your opponent could|Podle enginu bylo lepší|The engine prefer|The stronger|"
                     r"Taking on \S+ with .* was better|Pro soupeře bylo lepší|For your opponent|Soupeř měl|"
                     r"Your opponent should|Your opponent had|Tvůj tah|Soupeřův tah|Your move|"
                     r"Your opponent[’']s move|Místo tahu|Instead of)")


class CoachError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def _extra(analysis: dict, ply: int) -> list[dict]:
    """A deviation after the played move that the existing four board controls don't already cover."""
    lines = analysis["positions"][ply]["lines"]
    if not lines:
        return []
    line = lines[0]
    m = analysis["moves"][ply]
    played = m["mine"]["moves"]
    split = next((i for i, (x, y) in enumerate(zip(played, line["pv"])) if x != y), len(played))
    if not split or split > 3:
        return []
    extra = variant(f"{ply}-alternative", "Jiná možnost", analysis["positions"][ply + split]["fen"],
                    line["pv"][split:], line["pvSan"][split:])
    refutation = m.get("refutation")
    if not extra["moves"] or (refutation and split == 1 and refutation["moves"] == extra["moves"]):
        return []
    return [extra]


def _text(analysis: dict, ply: int, text: str) -> dict:
    return {"text": text, "variants": _extra(analysis, ply), "tier": "main"}


def _label(analysis: dict, ply: int, lang: str) -> str:
    board = chess.Board(analysis["positions"][ply]["fen"])
    san = analysis["moves"][ply]["san"]
    san = san if lang == "en" else to_czech(san)
    return f"{board.fullmove_number}{'.' if board.turn == chess.WHITE else '…'}{san}"


def key_moment(analysis: dict, ply: int, human: str) -> bool:
    """Moves whose card the model may formulate: the player's real decisions and the opponent's errors."""
    m = analysis["moves"][ply]
    if m["color"] == human:
        return m["cls"] in BAD or m["cls"] in ("brilliant", "great", "more") or bool(m.get("missedMate"))
    return m["cls"] in ("blunder", "mistake", "miss")


def move_group(analysis: dict, ply: int, human: str, lesson: teaching.Lesson, lang: str) -> formulate.Group | None:
    parts = formulate.sentences(lesson.point)
    if not parts:
        return None
    mine = analysis["moves"][ply]["color"] == human
    label = _label(analysis, ply, lang)
    if lang == "en":
        who = f"You played {label}." if mine else f"Your opponent played {label}."
    else:
        who = f"Tah {label} jsi zahrál ty." if mine else f"Tah {label} zahrál soupeř."
    must = [0] + [i for i, s in enumerate(parts) if i and _BETTER.match(s)]
    return formulate.group(str(ply), "move", lesson.point, [who], max(2, min(len(parts), 4)), must)


def story_groups(paragraphs: list[story.Paragraph]) -> list[formulate.Group]:
    """The rewritable story paragraphs; a rewrite must keep the lead, the link, what went wrong and why, the better
    move and the verdict (every sentence the paragraph marks as must), and stays within the paragraph's length."""
    groups = []
    for p in paragraphs:
        if p.key.startswith("lesson"):
            continue  # the lessons are chosen by code and shown word for word
        parts = formulate.sentences(p.text)
        keep = [" ".join(s.split()) for m in p.must for s in formulate.sentences(m)]
        must = [i for i, s in enumerate(parts)
                if i == 0 or _BETTER.match(s) or any(m in s or (s in m and len(s) > 20) for m in keep)]
        limit = max(STORY_SENTENCES.get(p.key, 4), len(must))
        groups.append(formulate.group(p.key, "story", p.text, None, limit, must))
    return groups


def summary_text(paragraphs: list[story.Paragraph], texts: dict[str, str]) -> tuple[str, list[dict]]:
    """The summary and the move each paragraph can be shown at (paragraph index among non-empty ones).

    A paragraph attached to another (a lesson tied to a moment) is appended to it and has no anchor of its own;
    no two anchors point at the same move.
    """
    body, anchors, index, shown = [], [], {}, set()
    for p in paragraphs:
        text = " ".join(texts.get(p.key, p.text).split())
        if not text:
            continue
        if p.attach is not None and p.attach in index:
            body[index[p.attach]] += " " + text
            continue
        if p.ply is not None and p.attach is None and p.ply not in shown:
            anchors.append({"paragraph": len(body), "ply": p.ply})
            shown.add(p.ply)
        index[p.key] = len(body)
        body.append(text)
    return "\n\n".join(body), anchors


class Study:
    def __init__(self, coach, user_id: str, game: dict, analysis: dict, lang: str):
        self.coach, self.user_id, self.game, self.analysis, self.lang = coach, user_id, game, analysis, lang
        version = analysis.get("version", ANALYSIS_VERSION)
        self.id = f"study:{game['gameId']}:{game['revision']}:{version}:{VERSION}:{lang}"
        self.owner = uuid.uuid4().hex
        self.selected = teaching.important(analysis)
        human = game["humanColor"]
        self.formulated = [i for i in self.selected if key_moment(analysis, i, human)][:MAX_FORMULATED]

    async def _read(self) -> tuple[dict, str | None]:
        existing = await self.coach.repo.get(self.user_id, self.id)
        return existing or ({"id": self.id, "userId": self.user_id, "gameId": self.game["gameId"],
                             "type": "study", "moments": {}, "locks": {}}, None)

    async def _update(self, mutate) -> dict:
        for _ in range(6):
            doc, etag = await self._read()
            if not mutate(doc):
                return doc
            try:
                if etag:
                    await self.coach.repo.replace(doc, etag)
                else:
                    await self.coach.repo.create(doc)
                return doc
            except (Conflict, NotFound):
                continue
        raise CoachError(409, "write_conflict")

    def _busy(self, doc: dict, key: str) -> bool:
        lock = doc["locks"].get(key)
        return bool(lock and self.coach.now() - lock["at"] < LEASE_MS)

    def _lock(self, doc: dict, key: str) -> None:
        doc["locks"][key] = {"owner": self.owner, "at": self.coach.now()}

    def _public(self, doc: dict) -> dict:
        waiting = [i for i in self.selected if str(i) not in doc["moments"]]
        if not self.coach.enabled:
            status = "disabled"
        elif self._busy(doc, "review"):
            status = "pending"
        elif doc.get("summary") and not waiting:
            status = "done"
        elif "review" in doc["locks"] or doc.get("summary"):
            status = "error"
        else:
            status = "missing"
        # Browsing never waits on a model or starts per-ply generation. A pending batch can
        # replace the default only with another complete reading grounded in the same position.
        result = {"status": status, "lang": self.lang, "preparing": waiting if status in ("pending", "missing") else [],
                  "moments": {str(i): self._card(doc, i) for i in range(len(self.analysis["moves"]))}}
        if doc.get("summary"):
            result["summary"] = {"text": doc["summary"], "variants": [], "anchors": doc.get("anchors", [])}
        elif status == "disabled":
            text, anchors = summary_text(story.story(self.game, self.analysis, self.lang), {})
            result["summary"] = {"text": text, "variants": [], "anchors": anchors}
        return result

    def _card(self, doc: dict, ply: int) -> dict:
        text = doc["moments"].get(str(ply)) or teaching.lesson(self.analysis, ply, self.lang).readings()[0]
        return _text(self.analysis, ply, text)

    async def state(self) -> dict:
        return self._public((await self._read())[0])

    async def reserve(self) -> tuple[dict, bool]:
        def claim(doc):
            if self._busy(doc, "review") or (doc.get("summary") and all(str(i) in doc["moments"] for i in self.selected)):
                return False
            self._lock(doc, "review")
            return True

        doc = await self._update(claim)
        return self._public(doc), doc["locks"].get("review", {}).get("owner") == self.owner

    async def prepare(self) -> None:
        doc, _ = await self._read()
        if doc["locks"].get("review", {}).get("owner") != self.owner:
            return
        human = self.game["humanColor"]
        waiting = [i for i in self.selected if str(i) not in doc["moments"]]
        modelled = [i for i in waiting if i in self.formulated]
        templated = [i for i in waiting if i not in self.formulated]
        paragraphs = [] if doc.get("summary") else story.story(self.game, self.analysis, self.lang)
        batches = [modelled[o:o + BATCH_SIZE] for o in range(0, len(modelled), BATCH_SIZE)] or [[]]
        use_model = self.coach.enabled
        for n, keys in enumerate(batches):
            first, last = n == 0, n == len(batches) - 1
            lessons = {i: teaching.lesson(self.analysis, i, self.lang) for i in keys}
            groups = story_groups(paragraphs) if first else []
            groups += [g for i in keys if (g := move_group(self.analysis, i, human, lessons[i], self.lang))]
            outcome = formulate.Outcome({g.key: g.template for g in groups}, set())
            if use_model and groups and n < MAX_BATCH_CALLS:
                outcome = await formulate.formulate(self.coach.llm, groups, self.lang)
                use_model = outcome.calls > 0
                log.info("study formulation calls=%d formulated=%d/%d rejected=%d repaired=%d", outcome.calls,
                         len(outcome.formulated), len(groups), outcome.rejected, outcome.repaired)

            def save(current, first=first, last=last, keys=keys, lessons=lessons, outcome=outcome):
                if current["locks"].get("review", {}).get("owner") != self.owner:
                    return False
                if first and paragraphs:
                    current["summary"], current["anchors"] = summary_text(paragraphs, outcome.texts)
                if first:
                    for i in templated:
                        current["moments"][str(i)] = teaching.lesson(self.analysis, i, self.lang).readings()[0]
                for i in keys:
                    lesson = lessons[i]
                    point = outcome.texts.get(str(i), lesson.point)
                    current["moments"][str(i)] = point + ("\n\n" + lesson.habit if lesson.habit else "")
                usage = current.setdefault("llm", {"calls": 0, "formulated": 0, "rejected": 0, "groups": 0})
                usage["calls"] += outcome.calls
                usage["formulated"] += len(outcome.formulated)
                usage["rejected"] += outcome.rejected
                usage["groups"] += len(outcome.texts)
                if last:
                    del current["locks"]["review"]
                else:
                    self._lock(current, "review")
                return True

            doc = await self._update(save)
            if doc["locks"].get("review", {}).get("owner") != self.owner:
                break

    async def explain(self, ply: int) -> dict:
        """Read-only compatibility endpoint for clients with the old explain button."""
        if not 0 <= ply < len(self.analysis["moves"]):
            raise CoachError(422, "invalid_ply")
        return self._card((await self._read())[0], ply)
