"""Analysis worker: ``python -m tomchess.worker`` drains the analysis queue and exits when it is empty.

In Azure it runs as an event-driven Container Apps Job triggered by the queue length. Locally the API
runs the same ``AnalysisWorker`` in-process against an in-memory queue.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time

from .analysis.classify import summarise
from .analysis.evaluate import ANALYSIS_VERSION, analysis_item_id, evaluate_positions
from .coach.llm import LLM
from .coach.service import Coach
from .config import Settings
from .engines.core import EngineManager
from .games.service import game_item_id
from .games.settle import SETTLE_WINDOW_MS, settle_game
from .i18n import account_lang
from .learning.stats import game_stat
from .storage import Conflict, NotFound
from .training import drills
from .training.progress import ProgressStore

log = logging.getLogger("tomchess.worker")

MAX_ATTEMPTS = 5
VISIBILITY_TIMEOUT_S = 900


def _now_ms() -> int:
    return int(time.time() * 1000)


class AnalysisWorker:
    def __init__(self, repo, engines, settings, coach: Coach | None = None, now=_now_ms):
        self.repo = repo
        self.engines = engines
        self.settings = settings
        self.coach = coach
        self.now = now

    async def _set_game_analysis(self, user_id: str, game_id: str, analysis: dict) -> None:
        for _ in range(5):
            loaded = await self.repo.get(user_id, game_item_id(game_id))
            if loaded is None:
                return
            doc, etag = loaded
            doc["analysis"] = analysis
            try:
                await self.repo.replace(doc, etag)
                return
            except (Conflict, NotFound):
                continue

    async def handle(self, body: dict) -> str:
        """Analyse one finished game; safe to repeat for the same message.

        A redelivered message never recomputes a current analysis. It completes whatever an earlier attempt
        left unfinished (statistics, drill cards, game status, rating and XP, the coach review).
        """
        user_id, game_id = body.get("userId"), body.get("gameId")
        if body.get("kind") != "analysis" or not isinstance(user_id, str) or not isinstance(game_id, str):
            return "invalid"
        loaded = await self.repo.get(user_id, game_item_id(game_id))
        if loaded is None or loaded[0].get("type") != "game":
            return "missing"
        game = loaded[0]
        if game["status"] != "finished":
            return "not_finished"
        coach_ready = self.coach is not None and self.coach.enabled
        existing = await self.repo.get(user_id, analysis_item_id(game_id))
        prior = existing[0] if existing is not None else None
        if prior is not None and prior.get("version", 0) >= ANALYSIS_VERSION \
                and prior.get("gameRevision") == game["revision"]:
            analysis, outcome = prior, "already_done"
        else:
            analysis, outcome = await self._analyse(user_id, game, coach_ready), "done"
        await self._complete(user_id, game, analysis)
        if coach_ready and (analysis.get("coach") or {}).get("status") == "pending":
            status = await self._fill_coach(user_id, game)
            if outcome == "already_done" and status is not None:
                outcome = "coach_completed"
        return outcome

    async def _analyse(self, user_id: str, game: dict, coach_ready: bool) -> dict:
        game_id = game["gameId"]
        started = self.now()
        await self._set_game_analysis(user_id, game_id, {"status": "running", "startedAt": started})
        if not await self.engines.ensure_ready(timeout=180):
            raise RuntimeError("engines not ready")
        if game.get("mode") == "imported":
            # The player's own chess.com rating picks the Maia level for "common human move" hints.
            own = (game.get("external") or {}).get("rating") or 800
            human_elo = int(min(1800, max(400, round(own / 100) * 100)))
        else:
            human_elo = int(game.get("opponent", {}).get("oppoElo", 800))
        positions = await evaluate_positions(
            self.engines, game, depth=self.settings.analysis_depth, max_time_s=self.settings.analysis_max_time_s,
            human_elo=human_elo)
        completed = self.now()
        details = self.engines.status.details
        analysis = {
            "id": analysis_item_id(game_id),
            "type": "analysis",
            "userId": user_id,
            "gameId": game_id,
            "gameRevision": game["revision"],
            "version": ANALYSIS_VERSION,
            "status": "done",
            "engine": {"stockfish": details.get("stockfish", ""), "depth": self.settings.analysis_depth,
                       "maia": details.get("maia", ""), "humanElo": human_elo},
            "positions": positions,
            **summarise(positions, game["humanColor"]),
            "coach": {"status": "pending" if coach_ready else "disabled"},
            "createdAt": started,
            "completedAt": completed,
        }
        await self.repo.upsert(analysis)
        log.info("analysed game with %d plies in %.1f s", len(positions) - 1, (completed - started) / 1000)
        return analysis

    async def _complete(self, user_id: str, game: dict, analysis: dict) -> None:
        """Every step is idempotent, so a redelivery repeats them all instead of guessing which one failed."""
        game_id = game["gameId"]
        await self.repo.upsert(game_stat(game, analysis))
        progress = ProgressStore(self.repo, self.now)
        try:
            await drills.create_for_game(self.repo, game, analysis, analysis.get("completedAt") or self.now())
            await drills.mark_games(progress, user_id, [game_id])
        except Exception:  # noqa: BLE001 - drills are backfilled later; never fail the analysis
            log.exception("drill cards failed")
        await self._set_game_analysis(user_id, game_id, {
            "status": "done", "version": analysis["version"], "completedAt": analysis.get("completedAt")})
        if self.now() - (game.get("endedAt") or 0) <= SETTLE_WINDOW_MS:
            await settle_game(self.repo, progress, user_id, game)

    async def _fill_coach(self, user_id: str, game: dict) -> str | None:
        """Write the coach review only over a still pending one, so a retry from the API is never overwritten."""
        for _ in range(3):
            found = await self.repo.get(user_id, analysis_item_id(game["gameId"]))
            if found is None:
                return None
            analysis, etag = found
            if (analysis.get("coach") or {}).get("status") != "pending":
                return None
            started = self.now()
            analysis["coach"] = await self.coach.review(game, analysis, await account_lang(self.repo, user_id))
            try:
                await self.repo.replace(analysis, etag)
            except (Conflict, NotFound):
                continue
            log.info("coach review %s in %.1f s", analysis["coach"]["status"], (self.now() - started) / 1000)
            return analysis["coach"]["status"]
        return None

    async def give_up(self, body: dict) -> None:
        user_id, game_id = body.get("userId"), body.get("gameId")
        if isinstance(user_id, str) and isinstance(game_id, str):
            await self._set_game_analysis(user_id, game_id, {"status": "error", "at": self.now()})

    async def drain_forever(self, queue) -> None:
        """Local development: process the in-memory queue for the lifetime of the API."""
        while True:
            message = await queue.wait()
            try:
                await self.handle(message.body)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the local loop alive
                log.exception("local analysis failed")
                await self.give_up(message.body)


async def run_until_empty(settings: Settings) -> int:
    from .platform import Platform

    platform = Platform(settings)
    repo = platform.repository()
    queue = platform.queue()
    threads = settings.analysis_threads or max(1, os.cpu_count() or 1)
    engines = EngineManager(settings, stockfish_threads=threads, stockfish_hash_mb=settings.analysis_hash_mb)
    llm = LLM(settings, credential=platform.credential()) if settings.llm_enabled else None
    worker = AnalysisWorker(repo, engines, settings, coach=Coach(repo, llm, engines, settings))
    deadline = time.monotonic() + settings.worker_max_runtime_s
    processed = failed = 0
    try:
        engines.start()
        while time.monotonic() < deadline:
            message = await queue.receive(visibility_timeout=VISIBILITY_TIMEOUT_S)
            if message is None:
                break
            try:
                outcome = await worker.handle(message.body)
                await queue.delete(message)
                processed += 1
                log.info("message handled: %s", outcome)
            except Exception:  # noqa: BLE001 - the message returns to the queue for a retry
                failed += 1
                log.exception("analysis failed (attempt %d)", message.dequeue_count)
                if message.dequeue_count >= MAX_ATTEMPTS:
                    await worker.give_up(message.body)
                    await queue.delete(message)
    finally:
        await engines.close()
        if llm is not None:
            llm._credential = None  # owned by the platform
            await llm.close()
        await queue.close()
        await repo.close()
        await platform.close()
    log.info("worker finished: %d handled, %d failed", processed, failed)
    return 0 if failed == 0 else 1


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)
    sys.exit(asyncio.run(run_until_empty(Settings.from_env())))


if __name__ == "__main__":
    main()
