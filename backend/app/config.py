import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from .passwords import parse_verifier

ROOT = Path(__file__).resolve().parents[2]
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
LOCAL_ORIGINS = (
    "http://localhost:8000", "http://127.0.0.1:8000",
    "http://localhost:5173", "http://127.0.0.1:5173",
)
HOSTNAME = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*"
                      r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def values(name, default=()):
    raw = os.getenv(name)
    return default if raw is None else tuple(value.strip() for value in raw.split(",") if value.strip())


def public_enabled():
    value = os.getenv("RELEASERELAY_PUBLIC_MODE", "false").strip().lower()
    if value not in {"true", "false"}:
        raise RuntimeError("RELEASERELAY_PUBLIC_MODE must be true or false.")
    return value == "true"


@dataclass(frozen=True)
class Config:
    key: str = field(repr=False)
    data_dir: Path
    frontend_dir: Path
    origins: tuple[str, ...] = LOCAL_ORIGINS
    hosts: tuple[str, ...] = LOCAL_HOSTS
    public: bool = False
    admin_username: str = ""
    admin_password_hash: str = field(default="", repr=False)
    trusted_proxies: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.public:
            if not self.hosts or any(host not in LOCAL_HOSTS for host in self.hosts):
                raise RuntimeError("Non-loopback hosts require RELEASERELAY_PUBLIC_MODE=true.")
            return

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}", self.admin_username):
            raise RuntimeError("Set RELEASERELAY_ADMIN_USERNAME to a valid administrator name.")
        parse_verifier(self.admin_password_hash)
        if not self.hosts or any(not HOSTNAME.fullmatch(host) or host in LOCAL_HOSTS for host in self.hosts):
            raise RuntimeError("Set RELEASERELAY_ALLOWED_HOSTS to explicit public hostnames.")
        if not self.origins:
            raise RuntimeError("Set RELEASERELAY_ALLOWED_ORIGINS to explicit HTTPS origins.")
        for origin in self.origins:
            try:
                url = urlsplit(origin)
                port = url.port
                canonical = f"https://{url.hostname}" + (f":{port}" if port not in {443, None} else "")
            except ValueError:
                raise RuntimeError("Use exact HTTPS origins for the allowed public hostnames.") from None
            if origin != canonical or url.hostname not in self.hosts or port == 0:
                raise RuntimeError("Use exact HTTPS origins for the allowed public hostnames.")
        try:
            proxies = tuple(str(ip_address(proxy)) for proxy in self.trusted_proxies)
        except ValueError:
            raise RuntimeError("Set RELEASERELAY_TRUSTED_PROXIES to individual IP addresses.") from None
        object.__setattr__(self, "trusted_proxies", proxies)

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env")
        public = public_enabled()
        return cls(
            key=os.getenv("RELEASERELAY_SECRET_KEY", ""),
            data_dir=Path(os.getenv("RELEASERELAY_DATA_DIR", str(ROOT / "data"))).resolve(),
            frontend_dir=Path(os.getenv("RELEASERELAY_FRONTEND_DIR", str(ROOT / "frontend/dist"))).resolve(),
            origins=values("RELEASERELAY_ALLOWED_ORIGINS", () if public else LOCAL_ORIGINS),
            hosts=tuple(host.lower() for host in values("RELEASERELAY_ALLOWED_HOSTS", () if public else LOCAL_HOSTS)),
            public=public,
            admin_username=os.getenv("RELEASERELAY_ADMIN_USERNAME", ""),
            admin_password_hash=os.getenv("RELEASERELAY_ADMIN_PASSWORD_HASH", ""),
            trusted_proxies=values("RELEASERELAY_TRUSTED_PROXIES"),
        )
