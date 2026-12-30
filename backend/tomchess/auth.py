"""Google sign-in (GIS redirect mode on the API origin), sessions and CSRF.

Flow: ``GET /auth/login`` renders the Google Identity Services button with
``ux_mode=redirect``. GIS sets the ``g_csrf_token`` cookie on this host and
Google POSTs ``credential`` + ``g_csrf_token`` to ``/auth/google/callback``.
The server checks the double-submit token, verifies the ID token (signature,
issuer, audience, expiry, verified e-mail, nonce), enforces the allowlist and
sets an HttpOnly session cookie. No Google client secret is involved.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import secrets
import time
from dataclasses import dataclass
from typing import Awaitable, Callable
from urllib.parse import parse_qs

import httpx
import jwt
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import Settings

SESSION_COOKIE = "tc_session"
LOGIN_COOKIE = "tc_login"
GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class AuthError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SessionUser:
    sub: str
    email: str
    nonce: str

    @property
    def user_id(self) -> str:
        return self.sub


class GoogleKeys:
    """Google's JWKS, cached according to ``Cache-Control: max-age``."""

    def __init__(self, fetch: Callable[[], Awaitable[tuple[dict, int]]] | None = None):
        self._fetch = fetch or self._fetch_http
        self._keys: dict[str, dict] = {}
        self._expires = 0.0

    @staticmethod
    async def _fetch_http() -> tuple[dict, int]:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(GOOGLE_CERTS_URL)
            resp.raise_for_status()
            max_age = 3600
            for part in resp.headers.get("cache-control", "").split(","):
                name, _, value = part.strip().partition("=")
                if name == "max-age" and value.isdigit():
                    max_age = int(value)
            return resp.json(), max_age

    async def get(self, kid: str) -> dict | None:
        if kid not in self._keys or time.time() > self._expires:
            jwks, max_age = await self._fetch()
            self._keys = {k["kid"]: k for k in jwks.get("keys", [])}
            self._expires = time.time() + max_age
        return self._keys.get(kid)


async def verify_id_token(token: str, client_id: str, keys: GoogleKeys, nonce: str) -> dict:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise AuthError("malformed_token") from exc
    jwk = await keys.get(header.get("kid", ""))
    if jwk is None or header.get("alg") != "RS256":
        raise AuthError("unknown_key")
    try:
        claims = jwt.decode(
            token,
            jwt.PyJWK(jwk).key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=30,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("expired_token") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("invalid_token") from exc
    if claims.get("iss") not in ISSUERS:
        raise AuthError("invalid_issuer")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise AuthError("email_not_verified")
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise AuthError("nonce_mismatch")
    return claims


class Sessions:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._session = URLSafeTimedSerializer(settings.session_secret, salt="tc-session")
        self._login = URLSafeTimedSerializer(settings.session_secret, salt="tc-login")

    def issue(self, sub: str, email: str) -> str:
        return self._session.dumps({"sub": sub, "email": email.lower(), "n": secrets.token_urlsafe(12)})

    def read(self, raw: str | None) -> SessionUser | None:
        if not raw:
            return None
        try:
            data = self._session.loads(raw, max_age=self.settings.session_max_age_s)
        except (BadSignature, SignatureExpired):
            return None
        user = SessionUser(sub=data["sub"], email=data["email"], nonce=data["n"])
        if user.email not in self.settings.allowed_emails:
            return None
        return user

    def csrf_token(self, user: SessionUser) -> str:
        msg = f"csrf|{user.sub}|{user.nonce}".encode()
        return hmac.new(self.settings.session_secret.encode(), msg, hashlib.sha256).hexdigest()

    def login_state(self, nonce: str, next_path: str) -> str:
        return self._login.dumps({"nonce": nonce, "next": next_path})

    def read_login_state(self, raw: str | None) -> dict | None:
        if not raw:
            return None
        try:
            return self._login.loads(raw, max_age=900)
        except (BadSignature, SignatureExpired):
            return None


def safe_next(value: str | None) -> str:
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value[:200]


def public_api_base(request: Request, settings: Settings) -> str:
    if settings.public_api_url:
        return settings.public_api_url
    return f"{request.url.scheme}://{request.url.netloc}"


def parse_form(body: bytes) -> dict[str, str]:
    parsed = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items() if v}


def email_binding_partition(email: str) -> str:
    return "invite:" + hashlib.sha256(email.lower().encode()).hexdigest()


async def require_user(request: Request) -> SessionUser:
    sessions: Sessions = request.app.state.sessions
    user = request.app.state.local_user or sessions.read(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    if request.method in UNSAFE_METHODS:
        settings: Settings = request.app.state.settings
        origin = request.headers.get("origin")
        if origin is not None and origin.rstrip("/") != settings.frontend_origin:
            raise HTTPException(status_code=403, detail="bad_origin")
        token = request.headers.get("x-csrf-token", "")
        if not hmac.compare_digest(token, sessions.csrf_token(user)):
            raise HTTPException(status_code=403, detail="bad_csrf")
    return user


_PAGE = """<!doctype html>
<html lang="cs"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="strict-origin-when-cross-origin">
<title>TomChess · {title}</title>
<style>
:root {{ color-scheme: dark; --drawer:#111418; --card:#e8ecef; --ink:#19222d; --ink2:#46525f; --rule:#c3d3e4;
  --head:#d4493d; --tab:#f2c94c; --tabink:#2b2200; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; min-height:100dvh; display:grid; place-items:center; padding:24px; background:var(--drawer);
  background-image:repeating-linear-gradient(90deg,rgba(255,255,255,.012) 0 1px,transparent 1px 3px);
  font:16px/1.5 "Segoe UI", system-ui, -apple-system, Roboto, sans-serif; color:var(--ink); }}
main {{ position:relative; width:min(420px,100%); margin-top:24px; background:var(--card); border-radius:6px;
  box-shadow:0 10px 24px -12px rgba(0,0,0,.75), 0 2px 4px rgba(0,0,0,.35); }}
.tab {{ position:absolute; top:-24px; left:16px; height:24px; padding:0 16px; display:inline-flex; align-items:center;
  background:var(--tab); color:var(--tabink); font-weight:800; font-size:13px;
  clip-path:polygon(8px 0,calc(100% - 8px) 0,100% 100%,0 100%); }}
h1 {{ margin:0; padding:14px 20px 12px; font-size:22px; line-height:1.15; letter-spacing:-.01em;
  border-bottom:2px solid var(--head); }}
.body {{ padding:20px; display:grid; gap:18px;
  background-image:repeating-linear-gradient(180deg,transparent 0 27px,var(--rule) 27px 28px); }}
p {{ margin:0; color:var(--ink2); }}
.g {{ display:flex; justify-content:center; min-height:44px; }}
a.btn {{ justify-self:start; display:inline-flex; align-items:center; justify-content:center; min-height:44px;
  padding:0 20px; border-radius:6px; background:var(--tab); color:var(--tabink); text-decoration:none; font-weight:800;
  box-shadow:0 3px 0 #b48f1d; }}
a.btn:focus-visible {{ outline:3px solid #5cc4d8; outline-offset:2px; }}
</style>{head}</head>
<body><main><span class="tab">TomChess</span><h1>{title}</h1><div class="body"><p>{text}</p>{body}</div></main></body>
</html>"""


def login_page(client_id: str, login_uri: str, nonce: str) -> str:
    head = '<script src="https://accounts.google.com/gsi/client" async></script>'
    body = (
        f'<div id="g_id_onload" data-client_id="{html.escape(client_id)}" data-ux_mode="redirect" '
        f'data-login_uri="{html.escape(login_uri)}" data-nonce="{html.escape(nonce)}" '
        'data-auto_prompt="false" data-itp_support="true"></div>'
        '<div class="g"><div class="g_id_signin" data-type="standard" data-size="large" data-theme="outline" '
        'data-text="signin_with" data-shape="pill" data-locale="cs" data-logo_alignment="left"></div></div>'
    )
    return _PAGE.format(title="Přihlášení", text="Přihlas se svým Google účtem. Přístup mají jen pozvaní hráči.",
                        head=head, body=body)


def message_page(title: str, text: str, link: str, link_text: str) -> str:
    body = f'<a class="btn" href="{html.escape(link)}">{html.escape(link_text)}</a>'
    return _PAGE.format(title=html.escape(title), text=html.escape(text), head="", body=body)
