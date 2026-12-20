"""Deployment self-test: ``python -m tomchess.selftest [engines] [cosmos] [queue] [llm] [tablebase]``.

Runs inside the production image with the production environment and managed identity, so it
proves the real wiring: engines load and play, Cosmos DB and the queue accept the identity,
every configured Foundry deployment answers with a non-empty Czech sentence, and the endgame
tablebase is reachable and answers a known position correctly. Prints one JSON line
per check and exits non-zero when any check fails. It never prints secrets or user data.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time

import chess

from .config import Settings

CZECH = re.compile(r"[áčďéěíňóřšťúůýž]", re.IGNORECASE)


def _print(check: str, ok: bool, **info) -> None:
    print(json.dumps({"check": check, "ok": ok, **info}, ensure_ascii=False), flush=True)


async def check_engines(settings: Settings) -> bool:
    from .engines import opponents
    from .engines.core import EngineManager

    engines = EngineManager(settings)
    started = time.monotonic()
    try:
        if not await engines.ensure_ready(timeout=240):
            _print("engines", False, state=engines.status.state, error=engines.status.error)
            return False
        loaded_s = round(time.monotonic() - started, 1)
        board = chess.Board()
        level = opponents.get_level(None)
        move = await engines.choose_move(board, level)
        lines = await engines.deep_eval(board, depth=12, max_time_s=5, multipv=2)
        ok = move in board.legal_moves and bool(lines) and bool(lines[0].pv)
        _print("engines", ok, loadSeconds=loaded_s, maia=engines.status.details.get("maia"),
               stockfish=engines.status.details.get("stockfish"), level=level["id"], maiaMove=board.san(move),
               bestMove=board.san(chess.Move.from_uci(lines[0].pv[0])) if lines else None,
               wdl=list(lines[0].wdl) if lines else None)
        return ok
    except Exception as exc:  # noqa: BLE001 - reported as a failed check
        _print("engines", False, error=type(exc).__name__, detail=str(exc)[:200])
        return False
    finally:
        await engines.close()


async def check_cosmos(settings: Settings, platform) -> bool:
    if not settings.cosmos_endpoint:
        _print("cosmos", True, skipped="COSMOS_ENDPOINT not set")
        return True
    repo = platform.repository()
    probe = {"id": "selftest:probe", "type": "selftest", "userId": "selftest", "at": int(time.time() * 1000),
             "ttl": 3600}
    try:
        await repo.upsert(probe)
        loaded = await repo.get("selftest", "selftest:probe")
        await repo.delete("selftest", "selftest:probe")
        ok = loaded is not None and loaded[0]["at"] == probe["at"]
        _print("cosmos", ok, database=settings.cosmos_database, container=settings.cosmos_container)
        return ok
    except Exception as exc:  # noqa: BLE001
        _print("cosmos", False, error=type(exc).__name__, detail=str(exc)[:200])
        return False
    finally:
        await repo.close()


async def check_queue(settings: Settings, platform) -> bool:
    if not settings.storage_account_url:
        _print("queue", True, skipped="STORAGE_ACCOUNT_URL not set")
        return True
    queue = platform.queue()
    try:
        count = await queue.approximate_count()
        _print("queue", True, queue=settings.analysis_queue, approximateMessages=count)
        return True
    except Exception as exc:  # noqa: BLE001
        _print("queue", False, error=type(exc).__name__, detail=str(exc)[:200])
        return False
    finally:
        await queue.close()


async def check_llm(settings: Settings, platform) -> bool:
    from .coach.llm import LLM, TIERS

    if not settings.azure_openai_endpoint:
        _print("llm", True, skipped="AZURE_OPENAI_ENDPOINT not set")
        return True
    llm = LLM(settings, credential=platform.credential())
    all_ok = True
    tested: set[str] = set()
    try:
        for tier in TIERS:
            deployment = llm.deployment(tier)
            if deployment in tested:
                continue
            tested.add(deployment)
            started = time.monotonic()
            try:
                answer = await llm.complete(
                    "Jsi šachový trenér. Odpovídej česky, jednou krátkou větou, tykej.",
                    "Co je v šachu vidlička?",
                    tier=tier,
                    max_output_tokens=800,
                )
                ok = len(answer) >= 12 and bool(CZECH.search(answer))
                _print("llm", ok, tier=tier, deployment=deployment, seconds=round(time.monotonic() - started, 1),
                       chars=len(answer), answer=answer[:160])
            except Exception as exc:  # noqa: BLE001
                ok = False
                _print("llm", False, tier=tier, deployment=deployment, error=type(exc).__name__, detail=str(exc)[:200])
            all_ok = all_ok and ok
        return all_ok
    finally:
        llm._credential = None  # owned by the platform
        await llm.close()


async def check_tablebase(settings: Settings) -> bool:
    from .lessons.tablebase import LichessTablebase

    tablebase = LichessTablebase(settings.tablebase_url)
    started = time.monotonic()
    try:
        # King and pawn against king, White to move: a known win; Kd2 and Kf2 lose it, e3 keeps it.
        board = chess.Board("8/8/4k3/8/4K3/8/4P3/8 w - - 0 1")
        probe = await tablebase.probe(board)
        ok = probe is not None and probe.wdl == 1 and \
            {m.san for m in probe.moves if m.wdl == 1} == {"e3", "Kd4", "Kf4"}
        _print("tablebase", ok, url=settings.tablebase_url, seconds=round(time.monotonic() - started, 1),
               result=None if probe is None else probe.wdl,
               winning=None if probe is None else sorted(m.san for m in probe.moves if m.wdl == 1))
        return ok
    except Exception as exc:  # noqa: BLE001
        _print("tablebase", False, error=type(exc).__name__, detail=str(exc)[:200])
        return False
    finally:
        await tablebase.close()


async def run(selected: set[str]) -> int:
    from .platform import Platform

    settings = Settings.from_env()
    platform = Platform(settings)
    results = []
    try:
        if "engines" in selected:
            results.append(await check_engines(settings))
        if "cosmos" in selected:
            results.append(await check_cosmos(settings, platform))
        if "queue" in selected:
            results.append(await check_queue(settings, platform))
        if "llm" in selected:
            results.append(await check_llm(settings, platform))
        if "tablebase" in selected:
            results.append(await check_tablebase(settings))
    finally:
        await platform.close()
    ok = all(results)
    _print("summary", ok, checks=sorted(selected))
    return 0 if ok else 1


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    checks = {"engines", "cosmos", "queue", "llm", "tablebase"}
    selected = set(sys.argv[1:]) or checks
    unknown = selected - checks
    if unknown:
        print(f"unknown checks: {', '.join(sorted(unknown))}", file=sys.stderr)
        sys.exit(2)
    sys.exit(asyncio.run(run(selected)))


if __name__ == "__main__":
    main()
