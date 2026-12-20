import base64
import re
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from tomchess.app import create_app
from tomchess.auth import GoogleKeys
from tomchess.config import Settings
from tomchess.engines.core import EngineManager, FakeEngines
from tomchess.jobqueue import LocalQueue
from tomchess.lessons.tablebase import FakeTablebase
from tomchess.storage import MemoryRepository

CLIENT_ID = "test-client.apps.googleusercontent.com"
FRONTEND = "http://localhost:5173"
PLAYER = "player@example.test"
OTHER = "other@example.test"


def _b64(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class TokenFactory:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-kid"
        pub = self.key.public_key().public_numbers()
        self.jwks = {"keys": [{"kty": "RSA", "kid": self.kid, "alg": "RS256", "use": "sig", "n": _b64(pub.n), "e": _b64(pub.e)}]}

    def keys(self) -> GoogleKeys:
        async def fetch():
            return self.jwks, 3600

        return GoogleKeys(fetch)

    def token(self, *, sub="sub-player", email=PLAYER, nonce="", aud=CLIENT_ID, iss="https://accounts.google.com",
              exp_delta=600, email_verified=True, key=None, kid=None) -> str:
        now = int(time.time())
        claims = {"iss": iss, "aud": aud, "sub": sub, "email": email, "email_verified": email_verified,
                  "iat": now, "exp": now + exp_delta, "nonce": nonce, "given_name": "Hráč"}
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": kid or self.kid})


class Clock:
    def __init__(self):
        self.t = 1_800_000_000_000

    def __call__(self) -> int:
        return self.t

    def advance(self, ms: int) -> None:
        self.t += ms


def make_settings(**overrides) -> Settings:
    base = dict(google_client_id=CLIENT_ID, allowed_emails=frozenset({PLAYER, OTHER}), frontend_origin=FRONTEND,
                session_secret="s" * 40, engine_mode="fake", bot_min_think_ms=0, bot_max_think_ms=0)
    base.update(overrides)
    return Settings(**base)


class Harness:
    def __init__(self, settings=None, repo=None, llm=None, chesscom=None):
        self.tokens = TokenFactory()
        self.clock = Clock()
        self.repo = repo or MemoryRepository()
        self.queue = LocalQueue()
        self.settings = settings or make_settings()
        self.fake = FakeEngines()
        self.engines = EngineManager(self.settings, fake=self.fake)
        self.tablebase = FakeTablebase()

        async def no_sleep(_s):
            return None

        self.app = create_app(self.settings, repo=self.repo, engines=self.engines, queue=self.queue, llm=llm,
                              google_keys=self.tokens.keys(), now=self.clock, sleep=no_sleep,
                              chesscom=chesscom, tablebase=self.tablebase)
        self.client = TestClient(self.app, base_url="https://localhost:8000")
        self.client.__enter__()
        self.csrf = None

    def close(self):
        self.client.__exit__(None, None, None)

    def start_login(self, next_path="/"):
        resp = self.client.get("/auth/login", params={"next": next_path})
        assert resp.status_code == 200
        nonce = re.search(r'data-nonce="([^"]+)"', resp.text).group(1)
        return nonce

    def callback(self, credential, csrf="csrf-123", cookie_csrf="csrf-123"):
        if cookie_csrf is not None:
            self.client.cookies.set("g_csrf_token", cookie_csrf)
        return self.client.post("/auth/google/callback", data={"credential": credential, "g_csrf_token": csrf},
                                follow_redirects=False)

    def login(self, sub="sub-player", email=PLAYER):
        nonce = self.start_login()
        resp = self.callback(self.tokens.token(sub=sub, email=email, nonce=nonce))
        assert resp.status_code == 303, resp.text
        me = self.client.get("/api/me")
        assert me.status_code == 200
        self.csrf = me.json()["user"]["csrfToken"]
        return me.json()

    def post(self, path, json=None, **kw):
        headers = {"X-CSRF-Token": self.csrf or "", "Origin": FRONTEND}
        return self.client.post(path, json=json if json is not None else {}, headers=headers, **kw)

    def new_game(self, **body):
        payload = {"mode": "rated", "color": "white", "levelId": "maia-800", "timeControl": "10+5"}
        payload.update(body)
        resp = self.post("/api/games", payload)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def move(self, state, uci, request_id=None):
        rid = request_id or uuid.uuid4().hex
        return self.post(f"/api/games/{state['id']}/moves",
                         {"requestId": rid, "expectedRevision": state["revision"], "uci": uci})

    def wait_bot(self, state):
        resp = self.client.get(f"/api/games/{state['id']}", params={"after": state["revision"], "wait": 5})
        assert resp.status_code == 200
        return resp.json()


@pytest.fixture
def harness():
    h = Harness()
    yield h
    h.close()


@pytest.fixture
def player(harness):
    harness.login()
    return harness
