import pytest
from fastapi.testclient import TestClient

from standalone import create_local_app
from tomchess.app import create_app

ORIGIN = "http://localhost:8080"


@pytest.fixture
def local(monkeypatch, tmp_path):
    for name in ("GOOGLE_CLIENT_ID", "SESSION_SECRET", "ALLOWED_EMAILS", "CHESSCOM_LINKS", "PUBLIC_API_URL",
                 "COSMOS_ENDPOINT", "STORAGE_ACCOUNT_URL", "AZURE_OPENAI_ENDPOINT", "CONTAINER_APP_NAME",
                 "CONTAINER_APP_JOB_NAME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FRONTEND_ORIGIN", ORIGIN)
    monkeypatch.setenv("LOCAL_DATA_FILE", str(tmp_path / "data.json"))
    monkeypatch.setenv("ENGINE_MODE", "fake")
    monkeypatch.setenv("BOT_MIN_THINK_MS", "0")
    monkeypatch.setenv("BOT_MAX_THINK_MS", "0")


def test_missing_credentials_do_not_enable_standalone(local, monkeypatch):
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        create_app()
    monkeypatch.setenv("SESSION_SECRET", "s" * 40)
    with pytest.raises(RuntimeError, match="GOOGLE_CLIENT_ID"):
        create_app()
    with pytest.raises(RuntimeError, match="hosted"):
        create_local_app()


@pytest.mark.parametrize("name", ["COSMOS_ENDPOINT", "STORAGE_ACCOUNT_URL", "FRONTEND_ORIGIN", "CONTAINER_APP_NAME"])
def test_local_rejects_hosted_data_or_origins(local, monkeypatch, name):
    monkeypatch.setenv(name, "https://example.invalid")
    with pytest.raises(RuntimeError, match="standalone|Standalone"):
        create_local_app()


def test_local_host_origin_and_csrf(local):
    with TestClient(create_local_app(), base_url=ORIGIN) as client:
        for headers in ({"Host": "other.test:8080"}, {"Host": "localhost:5173"}, {"Origin": "null"},
                        {"Sec-Fetch-Site": "same-site"}, [("Origin", ORIGIN), ("Origin", "https://other.test")]):
            assert client.get("/api/me", headers=headers).status_code == 403
        me = client.get("/api/me")
        assert me.json()["user"]["local"] and "set-cookie" not in me.headers
        token = me.json()["user"]["csrfToken"]
        for headers in ({"Origin": ORIGIN}, {"X-CSRF-Token": token},
                        {"Origin": ORIGIN, "X-CSRF-Token": "wrong"},
                        {"Origin": "http://localhost:5173", "X-CSRF-Token": token}):
            assert client.put("/api/me/settings", headers=headers, json={"theme": "dark"}).status_code == 403
        assert client.get("/auth/login").status_code == 404
        for path in ("/auth/google/callback", "/auth/logout"):
            assert client.post(path, headers={"Origin": ORIGIN, "X-CSRF-Token": token}).status_code == 404


def test_local_profile_and_game_survive_restart(local):
    with TestClient(create_local_app(), base_url=ORIGIN) as client:
        me = client.get("/api/me").json()
        assert me["settings"]["language"] == "cs"
        headers = {"Origin": ORIGIN, "X-CSRF-Token": me["user"]["csrfToken"]}
        assert client.put("/api/me/settings", json={"language": "en"}, headers=headers).status_code == 200
        game = client.post("/api/games", json={"mode": "training"}, headers=headers).json()
    with TestClient(create_local_app(), base_url=ORIGIN) as client:
        assert client.get("/api/me").json()["settings"]["language"] == "en"
        assert client.get("/api/games/active").json()["game"]["id"] == game["id"]
        assert client.put("/api/me/settings", json={"language": "cs"}, headers=headers).status_code == 403


def test_interrupted_local_review_is_requeued(local, monkeypatch):
    async def interrupt(_body):
        pass

    app = create_local_app()
    with TestClient(app, base_url=ORIGIN) as client:
        headers = {"Origin": ORIGIN, "X-CSRF-Token": client.get("/api/me").json()["user"]["csrfToken"]}
        game = client.post("/api/games", json={"mode": "training", "color": "white"}, headers=headers).json()
        path = f"/api/games/{game['id']}"
        move = {"requestId": "first-move", "expectedRevision": game["revision"], "uci": "e2e4"}
        assert client.post(path + "/moves", json=move, headers=headers).status_code == 200
        monkeypatch.setattr(app.state.queue, "send", interrupt)
        finished = client.post(path + "/resign", json={}, headers=headers).json()
        assert finished["analysis"]["status"] == "queued"
    restarted = create_local_app()
    with TestClient(restarted, base_url=ORIGIN):
        assert [message["gameId"] for message in restarted.state.queue.sent] == [game["id"]]
