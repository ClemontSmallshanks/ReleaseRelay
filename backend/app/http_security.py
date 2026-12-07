import hmac
import re
from ipaddress import ip_address

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders

from .auth import COOKIE, CSRF_HEADER
from .config import LOCAL_HOSTS

HOST_HEADER = re.compile(r"([a-z0-9.-]+|\[::1\])(?::([0-9]{1,5}))?")
SAFE = {"GET", "HEAD", "OPTIONS"}
PUBLIC_READ = {"/", "/release-preview.jpg", "/api/health", "/api/auth/session"}
LOGIN_ROUTE = "/api/auth/login"


def client_ip(value):
    try:
        ip = ip_address(value)
    except ValueError:
        return None
    if getattr(ip, "scope_id", None):
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


class BrowserSecurity:
    def __init__(self, app, config, auth):
        self.app = app
        self.config = config
        self.auth = auth

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        host = HOST_HEADER.fullmatch(hosts[0].lower()) if len(hosts) == 1 else None
        peer = client_ip(scope["client"][0]) if scope.get("client") else None
        internal_probe = (path == "/api/health" and method in {"GET", "HEAD"} and peer and peer.is_loopback
                          and host and host[1] in LOCAL_HOSTS)

        def reject(status, message):
            return JSONResponse({"message": message}, status_code=status,
                                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

        if (not host or (host[2] is not None and not 1 <= int(host[2]) <= 65535)
                or (host[1] not in self.config.hosts and not internal_probe)):
            return await reject(400, "Invalid host.")(scope, receive, send)

        if self.auth is not None and not internal_probe:
            # Uvicorn ignores forwarding headers. Honor just Caddy's normalized values
            # from an explicitly trusted socket peer, never a client-supplied chain.
            if peer is not None and str(peer) in self.config.trusted_proxies:
                addresses = headers.getlist("x-forwarded-for")
                forwarded = client_ip(addresses[0]) if len(addresses) == 1 else None
                if headers.getlist("x-forwarded-proto") != ["https"] or forwarded is None:
                    return await reject(400, "Invalid HTTPS proxy headers.")(scope, receive, send)
                scope = dict(scope, scheme="https", client=(str(forwarded), 0))
            elif scope["scheme"] != "https":
                return await reject(400, "HTTPS is required.")(scope, receive, send)

        if method not in SAFE:
            origins = headers.getlist("origin")
            allowed_origin = len(origins) == 1 and origins[0] in self.config.origins
            if (headers.get("sec-fetch-site") == "cross-site" or
                    ((self.auth is not None or origins) and not allowed_origin)):
                return await reject(403, "This origin is not allowed.")(scope, receive, send)

        public_read = method in {"GET", "HEAD"} and (path in PUBLIC_READ or path.startswith("/assets/"))
        public_login = path == LOGIN_ROUTE and method == "POST"
        if self.auth is not None and method != "OPTIONS" and not public_read and not public_login:
            session = self.auth.session(Request(scope).cookies.get(COOKIE))
            if session is None:
                return await reject(401, "Sign in to continue.")(scope, receive, send)
            if method not in SAFE:
                tokens = headers.getlist(CSRF_HEADER)
                if len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode(), session.csrf.encode()):
                    return await reject(403, "Invalid CSRF token. Reload the page and try again.")(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                output = MutableHeaders(scope=message)
                output["X-Content-Type-Options"] = "nosniff"
                output["X-Frame-Options"] = "DENY"
                # Keep browser Origin headers usable on same-origin writes while
                # withholding referrers from external sites and image hosts.
                output["Referrer-Policy"] = "same-origin" if self.auth is not None else "no-referrer"
                if path.startswith("/api") or (self.auth is not None and path in {"/", "/docs", "/redoc", "/openapi.json"}):
                    output["Cache-Control"] = "no-store"
                if self.auth is not None or path not in {"/docs", "/redoc"}:
                    output["Content-Security-Policy"] = (
                        "default-src 'self'; img-src 'self' https://i.ytimg.com data:; "
                        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)
