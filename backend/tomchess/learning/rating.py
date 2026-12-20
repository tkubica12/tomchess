"""TomChess rating: Glicko-2 per tempo from rated games against the calibrated bot ladder.

Each finished rated game is its own rating period. The bot strength comes from ``provisionalRating`` in
``opponents.json`` until the calibration study replaces it. Training, continued and imported games never
change the rating (PROF-5, IMP-5).
"""

from __future__ import annotations

import math

from ..storage import Conflict, NotFound

RATING_ID = "rating"
START_RATING = 600.0
START_RD = 300.0
START_VOL = 0.06
TAU = 0.5
MIN_RD = 50.0
BOT_RD = 80.0
PROVISIONAL_RD = 110.0
PROVISIONAL_GAMES = 5
HISTORY = 100
APPLIED = 300
SCALE = 173.7178


def time_class(tc: dict | None) -> str:
    """chess.com style buckets from the estimated duration (initial + 40 × increment)."""
    if not tc:
        return "untimed"
    seconds = tc["initialMs"] / 1000 + 40 * tc["incrementMs"] / 1000
    if seconds < 180:
        return "bullet"
    if seconds < 600:
        return "blitz"
    if seconds < 3600:
        return "rapid"
    return "classical"


def glicko2(rating: float, rd: float, vol: float, games: list[tuple[float, float, float]],
            tau: float = TAU) -> tuple[float, float, float]:
    """One Glicko-2 rating period; ``games`` holds (opponent rating, opponent RD, score) tuples.

    Follows Glickman's "Example of the Glicko-2 system" step by step.
    """
    mu, phi = (rating - 1500) / SCALE, rd / SCALE
    terms = []
    for opp_rating, opp_rd, score in games:
        mu_j, phi_j = (opp_rating - 1500) / SCALE, opp_rd / SCALE
        g = 1 / math.sqrt(1 + 3 * phi_j ** 2 / math.pi ** 2)
        expected = 1 / (1 + math.exp(-g * (mu - mu_j)))
        terms.append((g, expected, score))
    v = 1 / sum(g ** 2 * e * (1 - e) for g, e, _ in terms)
    gain = sum(g * (score - e) for g, e, score in terms)
    delta = v * gain

    a = math.log(vol ** 2)

    def f(x: float) -> float:
        ex = math.exp(x)
        return ex * (delta ** 2 - phi ** 2 - v - ex) / (2 * (phi ** 2 + v + ex) ** 2) - (x - a) / tau ** 2

    lo = a
    if delta ** 2 > phi ** 2 + v:
        hi = math.log(delta ** 2 - phi ** 2 - v)
    else:
        k = 1
        while f(a - k * tau) < 0:
            k += 1
        hi = a - k * tau
    f_lo, f_hi = f(lo), f(hi)
    while abs(hi - lo) > 1e-6:
        c = lo + (lo - hi) * f_lo / (f_hi - f_lo)
        f_c = f(c)
        if f_c * f_hi <= 0:
            lo, f_lo = hi, f_hi
        else:
            f_lo /= 2
        hi, f_hi = c, f_c
    new_vol = math.exp(lo / 2)

    phi_star = math.sqrt(phi ** 2 + new_vol ** 2)
    new_phi = 1 / math.sqrt(1 / phi_star ** 2 + 1 / v)
    new_mu = mu + new_phi ** 2 * gain
    return new_mu * SCALE + 1500, new_phi * SCALE, new_vol


def outcome(game: dict) -> str | None:
    result = game.get("result") or {}
    if result.get("reason") == "aborted" or "winner" not in result:
        return None
    if result["winner"] is None:
        return "draw"
    return "win" if result["winner"] == game["humanColor"] else "loss"


def counts_for_rating(game: dict) -> bool:
    return (game.get("mode") == "rated" and game.get("status") == "finished" and not game.get("initialFen")
            and not game.get("setupMoves") and outcome(game) is not None
            and any(m["by"] == "human" for m in game.get("moves", []))
            and game.get("opponent", {}).get("provisionalRating") is not None)


def empty_doc(user_id: str) -> dict:
    return {"id": RATING_ID, "type": "rating", "userId": user_id, "classes": {}, "applied": []}


def public_class(name: str, state: dict) -> dict:
    return {
        "timeClass": name,
        "rating": round(state["rating"]),
        "rd": round(state["rd"]),
        "provisional": state["rd"] > PROVISIONAL_RD or state["games"] < PROVISIONAL_GAMES,
        "games": state["games"],
        "history": state["history"],
    }


def apply_game(doc: dict, game: dict) -> bool:
    """Apply one finished rated game to the rating document; False when it does not count or was applied."""
    if not counts_for_rating(game) or game["gameId"] in doc["applied"]:
        return False
    result = outcome(game)
    score = {"win": 1.0, "draw": 0.5, "loss": 0.0}[result]
    name = time_class(game.get("timeControl"))
    state = doc["classes"].setdefault(name, {"rating": START_RATING, "rd": START_RD, "vol": START_VOL,
                                             "games": 0, "history": []})
    opp = float(game["opponent"]["provisionalRating"])
    rating, rd, vol = glicko2(state["rating"], state["rd"], state["vol"], [(opp, BOT_RD, score)])
    state["rating"], state["rd"], state["vol"] = rating, max(MIN_RD, rd), vol
    state["games"] += 1
    state["history"].append({"at": game.get("endedAt") or game.get("updatedAt"), "rating": round(state["rating"]),
                             "rd": round(state["rd"]), "gameId": game["gameId"], "result": result})
    state["history"] = state["history"][-HISTORY:]
    doc["applied"] = (doc["applied"] + [game["gameId"]])[-APPLIED:]
    return True


async def record_game(repo, user_id: str, game: dict) -> bool:
    """Idempotently fold a finished rated game into the player's rating (optimistic concurrency)."""
    if not counts_for_rating(game):
        return False
    for _ in range(5):
        loaded = await repo.get(user_id, RATING_ID)
        doc, etag = loaded if loaded else (empty_doc(user_id), None)
        if not apply_game(doc, game):
            return False
        try:
            if etag is None:
                await repo.create(doc)
            else:
                await repo.replace(doc, etag)
            return True
        except (Conflict, NotFound):
            continue
    return False


async def load(repo, user_id: str) -> list[dict]:
    loaded = await repo.get(user_id, RATING_ID)
    if not loaded:
        return []
    classes = loaded[0].get("classes", {})
    out = [public_class(name, state) for name, state in classes.items()]
    return sorted(out, key=lambda c: -c["games"])
