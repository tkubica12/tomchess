"""Bounded, incremental review preparation shared by the queue worker and review API."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

from ..analysis.classify import variant
from ..analysis.evaluate import ANALYSIS_VERSION
from ..storage import Conflict, NotFound
from . import teaching

log = logging.getLogger(__name__)

VERSION = 3
BATCH_SIZE = 10
MAX_BATCH_CALLS = 4
LEASE_MS = 90_000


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


class Study:
    def __init__(self, coach, user_id: str, game: dict, analysis: dict, lang: str):
        self.coach, self.user_id, self.game, self.analysis, self.lang = coach, user_id, game, analysis, lang
        version = analysis.get("version", ANALYSIS_VERSION)
        self.id = f"study:{game['gameId']}:{game['revision']}:{version}:{VERSION}:{lang}"
        self.owner = uuid.uuid4().hex
        self.selected = teaching.important(analysis)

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
            result["summary"] = {"text": doc["summary"], "variants": []}
        elif status == "disabled":
            story = teaching.overview(self.game, self.analysis, self.lang)
            result["summary"] = {"text": "\n\n".join(options[0] for options in story.values()), "variants": []}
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

    async def _choose(self, groups: dict[str, list[str]], purpose: str, use_model: bool) -> tuple[dict[str, str], bool]:
        # A reference is valid only within its own paragraph or ply. Never interpolate model text.
        choices = {}
        serial = 1
        for key, options in groups.items():
            choices[key] = {f"[T{serial + n}]": text for n, text in enumerate(options)}
            serial += len(options)
        selected = {}
        if use_model and any(len(options) > 1 for options in choices.values()):
            try:
                async with asyncio.timeout(30):
                    raw = await self.coach._complete(purpose, choices, "main", 1600, self.lang)
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    selected = parsed
            except (CoachError, TimeoutError, ValueError) as exc:
                log.warning("study selection unavailable: %s", type(exc).__name__)
                use_model = False
        answers = {}
        for key, options in choices.items():
            ref = selected.get(key)
            if isinstance(ref, str) and ref in options:
                answers[key] = options[ref]
            else:
                if use_model and len(options) > 1:
                    log.info("study selection rejected: invalid or missing reference")
                answers[key] = next(iter(options.values()))
        return answers, use_model

    async def prepare(self) -> None:
        doc, _ = await self._read()
        if doc["locks"].get("review", {}).get("owner") != self.owner:
            return
        waiting = [i for i in self.selected if str(i) not in doc["moments"]]
        use_model = True
        for batch, offset in enumerate(range(0, max(1, len(waiting)), BATCH_SIZE)):
            keys = waiting[offset:offset+BATCH_SIZE]
            story = {} if doc.get("summary") else teaching.overview(self.game, self.analysis, self.lang)
            groups = {**story, **{str(i): teaching.lesson(self.analysis, i, self.lang).readings() for i in keys}}
            answers, use_model = await self._choose(groups, "review", use_model and batch < MAX_BATCH_CALLS)

            def save(current):
                if current["locks"].get("review", {}).get("owner") != self.owner:
                    return False
                if story:
                    current["summary"] = "\n\n".join(answers[k] for k in story)
                for i in keys:
                    current["moments"][str(i)] = answers[str(i)]
                if offset + BATCH_SIZE >= len(waiting):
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
