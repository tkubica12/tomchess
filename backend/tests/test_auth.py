from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import rsa

from tomchess import __version__
from tomchess.storage import MemoryRepository

from .conftest import FRONTEND, OTHER, PLAYER, Harness, make_settings


def test_login_sets_session_and_redirects(harness):
    nonce = harness.start_login("/play")
    resp = harness.callback(harness.tokens.token(nonce=nonce))
    assert resp.status_code == 303
    assert resp.headers["location"] == FRONTEND + "/play"
    cookie = resp.headers.get_list("set-cookie")
    assert any(c.startswith("tc_session=") and "HttpOnly" in c and "SameSite=lax" in c for c in cookie)
    me = harness.client.get("/api/me").json()
    assert me["user"]["name"] == "Hráč"
    assert me["user"]["csrfToken"]


def test_reports_the_release_version_of_the_repository(harness):
    version = (Path(__file__).resolve().parents[2] / "VERSION").read_text(encoding="utf-8").strip()
    assert __version__ == version
    assert harness.client.get("/healthz").json() == {"status": "ok", "version": version}
    harness.callback(harness.tokens.token(nonce=harness.start_login()))
    assert harness.client.get("/api/me").json()["source"]["version"] == version

def test_login_page_uses_gis_redirect_mode(harness):
    page = harness.client.get("/auth/login").text
    assert 'data-ux_mode="redirect"' in page
    assert 'data-login_uri="https://localhost:8000/auth/google/callback"' in page
    assert "accounts.google.com/gsi/client" in page


def test_rejects_missing_or_mismatched_csrf(harness):
    nonce = harness.start_login()
    token = harness.tokens.token(nonce=nonce)
    assert harness.callback(token, cookie_csrf=None).status_code == 400
    assert harness.callback(token, csrf="a", cookie_csrf="b").status_code == 400
    assert harness.client.get("/api/me").status_code == 401


def test_rejects_invalid_tokens(harness):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cases = [
        dict(key=other_key),
        dict(aud="someone-else"),
        dict(iss="https://evil.example"),
        dict(exp_delta=-3600),
        dict(email_verified=False),
        dict(kid="unknown"),
    ]
    for case in cases:
        nonce = harness.start_login()
        resp = harness.callback(harness.tokens.token(nonce=nonce, **case))
        assert resp.status_code == 400, case
    assert harness.client.get("/api/me").status_code == 401


def test_rejects_nonce_mismatch_and_missing_state(harness):
    harness.start_login()
    assert harness.callback(harness.tokens.token(nonce="forged")).status_code == 400
    harness.client.cookies.clear()
    assert harness.callback(harness.tokens.token(nonce="x")).status_code == 400


def test_rejects_uninvited_email(harness):
    nonce = harness.start_login()
    resp = harness.callback(harness.tokens.token(nonce=nonce, email="stranger@example.test", sub="sub-x"))
    assert resp.status_code == 403
    assert "pozvánk" in resp.text


def test_invitation_binds_to_first_google_identity(harness):
    harness.login(sub="sub-a")
    harness.client.cookies.clear()
    nonce = harness.start_login()
    resp = harness.callback(harness.tokens.token(nonce=nonce, sub="sub-b"))
    assert resp.status_code == 403


def test_api_requires_session_and_csrf(player):
    client = player.client
    assert client.post("/api/games", json={}).status_code == 403
    bad_origin = client.post("/api/games", json={}, headers={"X-CSRF-Token": player.csrf, "Origin": "https://evil.example"})
    assert bad_origin.status_code == 403
    client.cookies.clear()
    assert client.get("/api/games").status_code == 401


def test_removed_from_allowlist_invalidates_session():
    repo = MemoryRepository()
    h = Harness(repo=repo)
    try:
        h.login()
        cookie = h.client.cookies.get("tc_session")
    finally:
        h.close()
    h2 = Harness(settings=make_settings(allowed_emails=frozenset({OTHER})), repo=repo)
    try:
        h2.client.cookies.set("tc_session", cookie)
        assert h2.client.get("/api/me").status_code == 401
    finally:
        h2.close()


def test_players_cannot_see_each_others_games():
    repo = MemoryRepository()
    a = Harness(repo=repo)
    b = Harness(repo=repo)
    try:
        a.login(sub="sub-a", email=PLAYER)
        game = a.new_game()
        b.login(sub="sub-b", email=OTHER)
        assert b.client.get(f"/api/games/{game['id']}").status_code == 404
        assert b.client.get(f"/api/games/{game['id']}/pgn").status_code == 404
        assert b.move(game, "e2e4").status_code == 404
        assert b.client.get("/api/games").json()["games"] == []
    finally:
        a.close()
        b.close()
