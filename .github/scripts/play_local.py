"""Play only on a fresh disposable Compose project, then check the same data after recreation."""

import json
import sys
import time
from http.client import HTTPConnection

ORIGIN = "http://localhost:8080"


def request(path, method="GET", data=None, headers=None, expected=200):
    conn = HTTPConnection("127.0.0.1", 8080, timeout=40)
    try:
        conn.request(method, path, json.dumps(data) if data is not None else None,
                     {"Host": "localhost:8080", "Content-Type": "application/json", **(headers or {})})
        response = conn.getresponse()
        if response.status != expected:
            raise SystemExit(f"Unexpected HTTP {response.status}, expected {expected} for {method}")
        if expected < 400:
            return json.load(response)
    finally:
        conn.close()


me = request("/api/me")
assert me["user"]["local"] and me["source"]["revision"] == sys.argv[1]
assert request("/api/ready")["ready"]
request("/api/me", headers={"Host": "other.test:8080"}, expected=403)
request("/api/me", headers={"Origin": "https://other.test"}, expected=403)
request("/auth/login", expected=404)
headers = {"Origin": ORIGIN, "X-CSRF-Token": me["user"]["csrfToken"]}
games = request("/api/games")["games"]
if "--restored" in sys.argv:
    assert me["settings"]["language"] == "en" and len(games) == 1 and games[0]["moveCount"] == 2
    path = "/api/games/" + games[0]["id"]
else:
    assert not games and me["settings"]["language"] == "cs"
    request("/api/me/settings", "PUT", {}, {"Origin": ORIGIN}, expected=403)
    request("/api/me/settings", "PUT", {}, {**headers, "Origin": "null"}, expected=403)
    request("/api/me/settings", "PUT", {"language": "en"}, headers)
    assert request("/api/training")["daily"]
    puzzle = request("/api/puzzles/next")
    assert request("/api/puzzles/" + puzzle["id"] + "/hint", "POST", {}, headers)
    game = request("/api/games", "POST", {"mode": "training", "color": "white", "levelId": "maia-800"}, headers, 201)
    path = "/api/games/" + game["id"]
    move = {"uci": "e2e4", "requestId": "first-move", "expectedRevision": game["revision"]}
    played = request(path + "/moves", "POST", move, headers)
    reply = request(path + f"?after={played['revision']}&wait=15")
    assert [m["by"] for m in reply["moves"]] == ["human", "bot"]
    request(path + "/resign", "POST", {"requestId": "end-game"}, headers)
    for _ in range(90):
        if request(path)["analysis"]["status"] == "done":
            break
        time.sleep(1)
review = request(path + "/analysis")
assert review["status"] == "done" and len(review["analysis"]["positions"]) == 3
engine = review["analysis"]["engine"]
assert engine["maia"] == "maia3-5m" and "Stockfish 19" in engine["stockfish"]
coach = review["analysis"]["coach"]
assert coach["status"] == "disabled" and coach["summary"]["text"]
print("Restored profile, history and review." if games else "Played against Maia-3, trained and reviewed with Stockfish 19.")
