from contextlib import asynccontextmanager
from dataclasses import replace
import time

import httpx
import pytest

from app.auth import COOKIE, LOGIN_WINDOW, MAX_SESSIONS, SESSION_SECONDS
from app.main import create_app
from app.passwords import hash_password

pytestmark = pytest.mark.anyio
HOST = "relay.example.com"
ORIGIN = f"https://{HOST}"
PROXY = "172.30.248.2"
PASSWORD = "a test passphrase with enough characters"
LOGIN = {"username": "operator", "password": PASSWORD}
AUTH = {"Origin": ORIGIN}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def password_hash():
    return hash_password(PASSWORD)


@pytest.fixture
def public_config(config, password_hash):
    return replace(config, public=True, hosts=(HOST,), origins=(ORIGIN,), trusted_proxies=(PROXY,),
                   admin_username="operator", admin_password_hash=password_hash)


@asynccontextmanager
async def client_for(app, *, base_url=ORIGIN, ip="198.51.100.12"):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 1234)),
                                     base_url=base_url) as client:
            yield client


async def test_authentication_disabled_in_local_mode(config, external):
    async with client_for(create_app(config, external.transport), base_url="http://localhost") as client:
        assert (await client.get("/api/auth/session")).json() == {"required": False, "authenticated": True}
        assert (await client.get("/api/settings")).status_code == 200
        assert (await client.post("/api/auth/login", json=LOGIN)).status_code == 404


@pytest.mark.parametrize("path", ["/api/channel", "/api/channels", "/api/destinations", "/api/settings",
                                  "/api/deliveries/export", "/api/scheduler/status", "/api/dashboard", "/docs",
                                  "/openapi.json", "/redoc", "/api/auth/session/"])
async def test_administrative_reads_require_session(public_config, external, path):
    async with client_for(create_app(public_config, external.transport)) as client:
        result = await client.get(path)
        assert result.status_code == 401
        assert result.headers["cache-control"] == "no-store"
        assert not external.calls


async def test_public_health_login_logout_and_session_rotation(public_config, external):
    app = create_app(public_config, external.transport)
    async with client_for(app) as client:
        health = await client.get("/api/health")
        assert health.json() == {"status": "ok"}
        assert health.headers["referrer-policy"] == "same-origin"
        assert (await client.get("/api/auth/session")).json() == {"required": True, "authenticated": False}
        assert (await client.patch("/api/settings", headers=AUTH, json={"demo_mode": True})).status_code == 401
        assert (await client.post("/api/auth/login", json=LOGIN)).status_code == 403
        assert (await client.post("/api/auth/login", json=LOGIN, headers={"Origin": "https://wrong.example"})).status_code == 403

        first = await client.post("/api/auth/login", json=LOGIN, headers=AUTH)
        assert first.status_code == 200, first.text
        first_token = client.cookies[COOKIE]
        first_csrf = first.json()["csrf_token"]
        header = first.headers["set-cookie"]
        assert COOKIE in header and "Secure" in header and "HttpOnly" in header
        assert "Path=/" in header and "SameSite=strict" in header and "Domain" not in header
        assert f"Max-Age={SESSION_SECONDS}" in header
        assert PASSWORD not in first.text and first_token not in first.text

        again = await client.post("/api/auth/login", json=LOGIN, headers=AUTH)
        token = client.cookies[COOKIE]
        csrf = again.json()["csrf_token"]
        assert token != first_token and csrf != first_csrf
        assert app.state.admin_auth.session(first_token) is None
        assert (await client.get("/api/auth/session")).json()["csrf_token"] == csrf
        assert (await client.get("/api/settings")).status_code == 200
        assert (await client.get("/api/deliveries/export")).status_code == 200
        assert (await client.get("/openapi.json")).status_code == 200
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404

        assert (await client.post("/api/auth/logout", headers=AUTH)).status_code == 403
        stale = await client.patch("/api/settings", json={"demo_mode": True}, headers={**AUTH, "X-CSRF-Token": first_csrf})
        assert stale.status_code == 403
        assert (await client.patch("/api/settings", json={"demo_mode": True}, headers={
            "Origin": ORIGIN, "X-CSRF-Token": "non-ascii-é".encode("latin-1")})).status_code == 403
        rejected = await client.patch("/api/settings", json={"demo_mode": True},
                                      headers={"Origin": "https://wrong.example", "X-CSRF-Token": csrf})
        assert rejected.status_code == 403
        assert (await client.patch("/api/settings", json={"demo_mode": True},
                                   headers={**AUTH, "X-CSRF-Token": csrf})).status_code == 200

        signed_out = await client.post("/api/auth/logout", headers={**AUTH, "X-CSRF-Token": csrf})
        assert signed_out.status_code == 204 and "Max-Age=0" in signed_out.headers["set-cookie"]
        assert (await client.get("/api/settings", headers={"Cookie": f"{COOKIE}={token}"})).status_code == 401
        assert not external.calls


async def test_only_trusted_proxy_can_establish_https_and_client_ip(public_config, external):
    app = create_app(public_config, external.transport)
    forwarded = {"X-Forwarded-For": "198.51.100.10", "X-Forwarded-Proto": "https"}
    async with client_for(app, base_url=f"http://{HOST}", ip="198.51.100.20") as client:
        assert (await client.get("/api/health", headers=forwarded)).status_code == 400
    async with client_for(app, base_url=f"http://{HOST}", ip=PROXY) as client:
        valid = await client.get("/api/health", headers=forwarded)
        assert valid.status_code == 200
        for invalid in [
            {**forwarded, "X-Forwarded-For": "garbage"}, {**forwarded, "X-Forwarded-For": "1.2.3.4, 2.3.4.5"},
            {**forwarded, "X-Forwarded-Proto": "http"}, {**forwarded, "X-Forwarded-Proto": "https, http"},
        ]:
            assert (await client.get("/api/health", headers=invalid)).status_code == 400
        assert (await client.get("/api/health", headers={**forwarded, "Host": "wrong.example",
                                                         "X-Forwarded-Host": HOST})).status_code == 400
        wrong = await client.post("/api/auth/login", json={**LOGIN, "username": "wrong"}, headers={**forwarded, **AUTH})
        assert wrong.status_code == 401
        assert "198.51.100.10" in app.state.admin_auth.per_client
        assert PROXY not in app.state.admin_auth.per_client

    async with client_for(app, base_url="http://127.0.0.1:8000", ip="127.0.0.1") as client:
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        assert (await client.get("/api/settings")).status_code == 400


async def test_rate_limit_cannot_be_bypassed_with_forwarded_header(public_config, external, monkeypatch):
    app = create_app(public_config, external.transport)
    auth = app.state.admin_auth
    call_count = 0

    def verify(_):
        nonlocal call_count
        call_count += 1
        return False

    monkeypatch.setattr(auth, "verify", verify)
    async with client_for(app) as client:
        for attempt in range(5):
            response = await client.post("/api/auth/login", json=LOGIN, headers={
                **AUTH, "X-Forwarded-For": f"203.0.113.{attempt + 1}",
            })
            assert response.status_code == 401
        limited = await client.post("/api/auth/login", json=LOGIN, headers=AUTH)
        assert limited.status_code == 429 and 1 <= int(limited.headers["Retry-After"]) <= LOGIN_WINDOW
        assert call_count == 5
    for index in range(25):
        auth.admit(f"192.0.2.{index}", time.monotonic())
    assert auth.admit("192.0.2.100", time.monotonic()) > 0
    assert auth.admit("192.0.2.100", time.monotonic() + LOGIN_WINDOW + 1) == 0


def test_sessions_are_bounded_and_expire(public_config, external, monkeypatch):
    auth = create_app(public_config, external.transport).state.admin_auth
    first, _ = auth.issue(None)
    for _ in range(MAX_SESSIONS):
        latest, _ = auth.issue(None)
    assert auth.session(first) is None
    assert auth.session(latest) is not None
    now = time.monotonic()
    monkeypatch.setattr("app.auth.time.monotonic", lambda: now + SESSION_SECONDS + 1)
    assert auth.session(latest) is None


@pytest.mark.parametrize("fields", [
    {"admin_password_hash": "plaintext-password"},
    {"hosts": ("*",)},
    {"origins": ("http://relay.example.com",)},
    {"origins": ("https://relay.example.com:99999",)},
    {"origins": ("https://other.example.com",)},
    {"trusted_proxies": ("172.30.248.0/24",)},
    {"admin_username": ""},
])
def test_insecure_public_configuration_fails_closed(public_config, fields):
    with pytest.raises((ValueError, RuntimeError)):
        replace(public_config, **fields)


def test_local_mode_cannot_accept_a_public_host(config):
    with pytest.raises(RuntimeError):
        replace(config, hosts=(HOST,))
