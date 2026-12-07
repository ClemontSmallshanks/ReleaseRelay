import asyncio
import hashlib
import hmac
import math
import secrets
import time
from collections import deque
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from starlette.concurrency import run_in_threadpool

from .passwords import MAX_PASSWORD_BYTES, derive, parse_verifier

COOKIE = "__Host-releaserelay_session"
SESSION_SECONDS = 8 * 60 * 60
LOGIN_WINDOW = 5 * 60
CSRF_HEADER = "X-CSRF-Token"
MAX_SESSIONS = 32
router = APIRouter(prefix="/auth", tags=["Authentication"])


@dataclass(frozen=True)
class Session:
    csrf: str
    expires: float


class AdminAuth:
    def __init__(self, config):
        self.username = config.admin_username.encode()
        self.salt, self.verifier = parse_verifier(config.admin_password_hash)
        self.sessions = {}
        self.attempts = deque()
        self.per_client = {}
        self.verifying = asyncio.Lock()

    def admit(self, client, now):
        cutoff = now - LOGIN_WINDOW
        while self.attempts and self.attempts[0] <= cutoff:
            self.attempts.popleft()
        for ip, attempts in list(self.per_client.items()):
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if not attempts:
                del self.per_client[ip]
        if len(self.attempts) >= 30:
            return math.ceil(self.attempts[0] + LOGIN_WINDOW - now)
        attempts = self.per_client.setdefault(client, deque())
        if len(attempts) >= 5:
            return math.ceil(attempts[0] + LOGIN_WINDOW - now)
        if self.verifying.locked():
            return 1
        self.attempts.append(now)
        attempts.append(now)
        return 0

    def verify(self, login):
        try:
            candidate = login.password.get_secret_value().encode("utf-8")
            username = login.username.encode("utf-8")
        except UnicodeEncodeError:
            return False
        if len(candidate) > MAX_PASSWORD_BYTES:
            return False
        digest = derive(candidate, self.salt)
        return hmac.compare_digest(self.username, username) & hmac.compare_digest(self.verifier, digest)

    @staticmethod
    def token_key(token):
        return hashlib.sha256(token.encode()).digest() if token and len(token) == 43 else None

    def session(self, token):
        key = self.token_key(token)
        session = self.sessions.get(key)
        if session and session.expires <= time.monotonic():
            del self.sessions[key]
            return None
        return session

    def revoke(self, token):
        self.sessions.pop(self.token_key(token), None)

    def issue(self, old_token):
        self.revoke(old_token)
        now = time.monotonic()
        self.sessions = {key: value for key, value in self.sessions.items() if value.expires > now}
        if len(self.sessions) >= MAX_SESSIONS:
            self.sessions.pop(next(iter(self.sessions)))
        token = secrets.token_urlsafe(32)
        session = Session(secrets.token_urlsafe(32), now + SESSION_SECONDS)
        self.sessions[self.token_key(token)] = session
        return token, session


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=64, repr=False)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_BYTES, repr=False)


class AuthStatus(BaseModel):
    required: bool
    authenticated: bool
    csrf_token: str | None = None


@router.get("/session", response_model=AuthStatus, response_model_exclude_none=True)
async def session_status(request: Request):
    auth = request.app.state.admin_auth
    session = auth.session(request.cookies.get(COOKIE)) if auth else None
    return AuthStatus(required=auth is not None, authenticated=auth is None or session is not None,
                      csrf_token=session.csrf if session else None)


@router.post("/login", response_model=AuthStatus)
async def login(request: Request, response: Response, data: Login):
    auth = request.app.state.admin_auth
    if auth is None:
        raise HTTPException(404, "Administrator login is disabled in local mode.")
    retry = auth.admit(request.client.host if request.client else "unknown", time.monotonic())
    if retry:
        raise HTTPException(429, "Too many login attempts. Try again later.", headers={"Retry-After": str(retry)})
    async with auth.verifying:
        verified = await run_in_threadpool(auth.verify, data)
    if not verified:
        raise HTTPException(401, "Invalid username or password.")
    token, session = auth.issue(request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="strict", path="/")
    return AuthStatus(required=True, authenticated=True, csrf_token=session.csrf)


@router.post("/logout", status_code=204)
async def logout(request: Request):
    auth = request.app.state.admin_auth
    if auth is None:
        raise HTTPException(404, "Administrator login is disabled in local mode.")
    auth.revoke(request.cookies.get(COOKIE))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return response
