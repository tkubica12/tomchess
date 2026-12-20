"""Import of public chess.com games into the player's profile (IMP-1 … IMP-5).

Games come from the read-only Published-Data API, are checked (standard chess only, player colour, tempo,
clock availability) and stored as finished ``imported`` games. They feed the weakness profile through the
normal analysis queue, never the TomChess rating. Usernames stay in the player's own database items.
"""

from __future__ import annotations

import io
import logging
import re
import time

import chess
import chess.pgn
import httpx

from ..games.service import GameError, game_item_id
from ..storage import Conflict, NotFound

log = logging.getLogger(__name__)

API = "https://api.chess.com/pub/player"
USER_AGENT = "TomChess (+https://github.com/tkubica12/tomchess)"
IMPORT_ID = "import:chesscom"
MAX_GAMES = 300
MAX_ANALYSE = 50
CACHE_S = 600
USERNAME = re.compile(r"^[A-Za-z0-9_-]{2,50}$")
TIME_CLASSES = ("bullet", "blitz", "rapid", "daily")
# chess.com result codes of the side that did not win -> TomChess result reasons.
REASONS = {
    "checkmated": "checkmate", "resigned": "resign", "timeout": "timeout", "abandoned": "abandoned",
    "agreed": "draw_agreed", "repetition": "threefold_repetition", "stalemate": "stalemate",
    "insufficient": "insufficient_material", "50move": "fifty_moves", "timevsinsufficient": "timeout_insufficient",
}


def parse_time_control(value: str) -> dict | None:
    """``"600+5"`` -> milliseconds; daily games (``"1/86400"``) are not supported."""
    match = re.fullmatch(r"(\d+)(?:\+(\d+))?", value or "")
    if not match:
        return None
    return {"initialMs": int(match[1]) * 1000, "incrementMs": int(match[2] or 0) * 1000}


def _game_id(raw: dict) -> str | None:
    uuid = raw.get("uuid")
    if isinstance(uuid, str) and re.fullmatch(r"[A-Za-z0-9-]{8,60}", uuid):
        return f"cc-{uuid}"
    match = re.search(r"/game/(live|daily)/(\d+)", raw.get("url") or "")
    return f"cc-{match[1]}-{match[2]}" if match else None


def check(raw: dict, username: str) -> str:
    """``ok``, ``variant`` (not standard chess) or ``other`` (not the player, daily, unreadable)."""
    if raw.get("rules") != "chess":
        return "variant"
    if (raw.get("initial_setup") or chess.STARTING_FEN) != chess.STARTING_FEN:
        return "variant"
    names = {(raw.get("white") or {}).get("username", "").lower(), (raw.get("black") or {}).get("username", "").lower()}
    if username.lower() not in names or parse_time_control(raw.get("time_control", "")) is None:
        return "other"
    if not raw.get("pgn") or not _game_id(raw) or not raw.get("end_time"):
        return "other"
    return "ok"


def convert(raw: dict, username: str, user_id: str, now: int) -> dict | None:
    """chess.com game JSON -> finished TomChess game document (None when it cannot be read)."""
    if check(raw, username) != "ok":
        return None
    white, black = raw["white"], raw["black"]
    color = "white" if white.get("username", "").lower() == username.lower() else "black"
    me, opp = (white, black) if color == "white" else (black, white)
    tc = parse_time_control(raw["time_control"])
    try:
        pgn = chess.pgn.read_game(io.StringIO(raw["pgn"]))
    except (ValueError, IndexError):
        return None
    if pgn is None or pgn.errors:
        return None
    board = pgn.board()
    if board.fen() != chess.STARTING_FEN:
        return None
    moves = []
    remaining: dict[str, int | None] = {"white": tc["initialMs"], "black": tc["initialMs"]}
    for node in pgn.mainline():
        side = "white" if board.turn == chess.WHITE else "black"
        clock = node.clock()
        clock_ms = None if clock is None else int(round(clock * 1000))
        spent = None
        if clock_ms is not None and remaining[side] is not None:
            spent = max(0, remaining[side] - clock_ms + tc["incrementMs"])
        remaining[side] = clock_ms
        moves.append({"uci": node.move.uci(), "san": board.san(node.move), "by": "human" if side == color else "bot",
                      "at": None, "clockMs": clock_ms, "spentMs": spent})
        board.push(node.move)
    if not moves:
        return None
    end = int(raw["end_time"]) * 1000
    other = "black" if color == "white" else "white"
    if me.get("result") == "win":
        winner, reason = color, REASONS.get(opp.get("result"), "other")
    elif opp.get("result") == "win":
        winner, reason = other, REASONS.get(me.get("result"), "other")
    else:
        winner, reason = None, REASONS.get(me.get("result"), "draw_agreed")
    score = "1/2-1/2" if winner is None else ("1-0" if winner == "white" else "0-1")
    game_id = _game_id(raw)
    return {
        "id": game_item_id(game_id),
        "type": "game",
        "userId": user_id,
        "gameId": game_id,
        "createdAt": end,
        "updatedAt": now,
        "mode": "imported",
        "humanColor": color,
        "opponent": {"id": "chesscom", "engine": "human", "label": f"chess.com · {opp.get('rating', '?')}",
                     "description": "", "rating": opp.get("rating")},
        "timeControl": tc,
        "initialFen": None,
        "setupMoves": [],
        "moves": moves,
        "clock": None,
        "status": "finished",
        "result": {"winner": winner, "reason": reason, "score": score, "at": end},
        "endedAt": end,
        "revision": 1,
        "requests": [],
        "paused": False,
        "coachComments": False,
        "source": {"kind": "chesscom", "url": raw.get("url")},
        "external": {"timeClass": raw.get("time_class"), "rating": me.get("rating"), "rated": bool(raw.get("rated"))},
        "analysis": {"status": "none"},
    }


class ChessCom:
    """Minimal client for the public, read-only chess.com Published-Data API (sequential requests)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, clock=time.monotonic):
        self._client = httpx.AsyncClient(timeout=20, transport=transport, headers={"User-Agent": USER_AGENT},
                                         follow_redirects=True)
        self._cache: dict[str, tuple[float, dict]] = {}
        self._clock = clock

    async def _get(self, url: str) -> dict:
        hit = self._cache.get(url)
        if hit and self._clock() - hit[0] < CACHE_S:
            return hit[1]
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            log.warning("chess.com request failed: %s", type(exc).__name__)
            raise GameError(502, "chesscom_unavailable") from exc
        if response.status_code in (404, 410):
            raise GameError(404, "chesscom_user_not_found")
        if response.status_code != 200:
            log.warning("chess.com answered %s", response.status_code)
            raise GameError(502, "chesscom_unavailable")
        data = response.json()
        self._cache[url] = (self._clock(), data)
        return data

    async def games(self, username: str, months: int, now_ms: int) -> list[dict]:
        archives = (await self._get(f"{API}/{username.lower()}/games/archives")).get("archives", [])
        now = time.gmtime(now_ms / 1000)
        index = now.tm_year * 12 + now.tm_mon - 1 - (months - 1)
        cutoff = (index // 12, index % 12 + 1)
        out = []
        for url in archives:
            match = re.search(r"/(\d{4})/(\d{2})$", url)
            if match and (int(match[1]), int(match[2])) >= cutoff:
                out.extend((await self._get(url)).get("games", []))
        return out

    async def close(self) -> None:
        await self._client.aclose()


class Importer:
    def __init__(self, repo, client: ChessCom, enqueue, now):
        self.repo = repo
        self.client = client
        self.enqueue = enqueue
        self.now = now

    async def _record(self, user_id: str) -> tuple[dict | None, str | None]:
        found = await self.repo.get(user_id, IMPORT_ID)
        return found if found else (None, None)

    @staticmethod
    def public_status(doc: dict | None) -> dict | None:
        if not doc:
            return None
        return {"source": "chesscom", "username": doc["username"], "lastImportAt": doc["lastImportAt"],
                "games": doc.get("games", 0), "queued": doc.get("queued", 0)}

    @staticmethod
    def external(doc: dict | None) -> dict | None:
        if not doc or not doc.get("ratings"):
            return None
        return {"source": "chesscom", "username": doc["username"], "ratings": doc["ratings"],
                "at": doc.get("ratingsAt", doc["lastImportAt"])}

    async def status(self, user_id: str) -> dict | None:
        doc, _ = await self._record(user_id)
        return self.public_status(doc)

    @staticmethod
    def resolve_username(username: str | None, profile: dict) -> str:
        name = (username or profile.get("settings", {}).get("chesscomUsername") or "").strip()
        if not name:
            raise GameError(422, "username_required")
        if not USERNAME.fullmatch(name):
            raise GameError(422, "invalid_username")
        return name

    async def preview(self, user_id: str, username: str, months: int) -> dict:
        raws = await self.client.games(username, months, self.now())
        doc, _ = await self._record(user_id)
        known = set(doc.get("ids", [])) if doc and doc.get("username", "").lower() == username.lower() else set()
        classes: dict[str, int] = {}
        skipped = {"variant": 0, "other": 0}
        total = new = 0
        ends = []
        for raw in raws:
            verdict = check(raw, username)
            if verdict != "ok":
                skipped[verdict] += 1
                continue
            total += 1
            if _game_id(raw) in known:
                continue
            new += 1
            classes[raw.get("time_class") or "other"] = classes.get(raw.get("time_class") or "other", 0) + 1
            ends.append(int(raw["end_time"]) * 1000)
        return {"source": "chesscom", "username": username, "months": months, "total": total, "newCount": new,
                "firstAt": min(ends) if ends else None, "lastAt": max(ends) if ends else None,
                "timeClasses": classes, "skipped": skipped}

    async def run(self, user_id: str, username: str, months: int, time_classes: list[str], analyse: int) -> dict:
        now = self.now()
        raws = await self.client.games(username, months, now)
        doc, etag = await self._record(user_id)
        same_user = bool(doc) and doc.get("username", "").lower() == username.lower()
        known = set(doc.get("ids", [])) if same_user else set()
        latest: dict[str, tuple[int, int]] = {}
        fresh = []
        for raw in raws:
            if check(raw, username) != "ok":
                continue
            me = raw["white"] if raw["white"].get("username", "").lower() == username.lower() else raw["black"]
            tclass = raw.get("time_class") or "other"
            if isinstance(me.get("rating"), int) and raw["end_time"] >= latest.get(tclass, (0, 0))[0]:
                latest[tclass] = (raw["end_time"], me["rating"])
            if tclass in time_classes and _game_id(raw) not in known:
                fresh.append(raw)
        if len(fresh) > MAX_GAMES:
            raise GameError(422, "import_too_large", detail={"max": MAX_GAMES, "count": len(fresh)})
        fresh.sort(key=lambda r: -int(r["end_time"]))
        imported = duplicates = queued = 0
        created_ids, to_queue = [], []
        for raw in fresh:
            game = convert(raw, username, user_id, now)
            if game is None:
                continue
            if queued < analyse:
                game["analysis"] = {"status": "queued", "requestedAt": now}
            try:
                await self.repo.create(game)
            except Conflict:
                duplicates += 1
                created_ids.append(game["gameId"])
                continue
            imported += 1
            created_ids.append(game["gameId"])
            if game["analysis"]["status"] == "queued":
                queued += 1
                to_queue.append(game)
        for game in to_queue:
            try:
                await self.enqueue(game["userId"], game)
            except Exception:  # noqa: BLE001 - the game stays queued and can be requested again
                log.exception("could not enqueue imported game")

        for _ in range(5):
            if doc is None or not same_user:
                base = {"id": IMPORT_ID, "type": "import", "userId": user_id, "source": "chesscom", "username": username,
                        "games": 0, "queued": 0, "ids": [], "ratings": {}}
                base.update({k: v for k, v in (doc or {}).items() if k in ("id", "type", "userId")})
                record = base
            else:
                record = doc
            record["username"] = username
            record["lastImportAt"] = now
            record["games"] = record.get("games", 0) + imported
            record["queued"] = record.get("queued", 0) + queued
            record["ids"] = list(dict.fromkeys(record.get("ids", []) + created_ids))[-5000:]
            if latest:
                record["ratings"] = {**record.get("ratings", {}), **{k: v[1] for k, v in latest.items()}}
                record["ratingsAt"] = now
            try:
                if etag is None:
                    await self.repo.create(record)
                else:
                    await self.repo.replace(record, etag)
                break
            except (Conflict, NotFound):
                doc, etag = await self._record(user_id)
                same_user = bool(doc) and doc.get("username", "").lower() == username.lower()
        return {"imported": imported, "duplicates": duplicates, "queued": queued,
                "status": self.public_status(record)}
