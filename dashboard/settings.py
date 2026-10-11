"""Dashboard process configuration."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


def normalize_router_url(value: str) -> str:
    value = value.strip()
    if not value or any(character.isspace() for character in value):
        raise ValueError("Supply a router IP or HTTP(S) origin")
    if value.startswith("//"):
        value = "http:" + value
    elif "://" not in value:
        value = "http://" + value
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Supply a router HTTP(S) origin without credentials or a path")
    host = parsed.hostname.lower()
    authority = f"[{host}]" if ":" in host else host
    port = parsed.port
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        authority += f":{port}"
    return f"{parsed.scheme}://{authority}"


@dataclass(frozen=True)
class Settings:
    url: str = ""
    password: str | None = field(default=None, repr=False)
    token: str | None = field(default=None, repr=False)
    salt: str | None = field(default=None, repr=False)
    database: Path = Path("instance/monitor.sqlite3")
    interval: float = 6
    retention_days: int | None = None
    demo: bool = False

    def __post_init__(self):
        if self.url and not (self.demo and self.url == "demo://router"):
            object.__setattr__(self, "url", normalize_router_url(self.url))
        if not 5 <= self.interval <= 300:
            raise ValueError("Collection interval must be between 5 and 300 seconds")
        if self.retention_days is not None and (
            isinstance(self.retention_days, bool)
            or not isinstance(self.retention_days, int)
            or self.retention_days < 1
        ):
            raise ValueError("Retention must be a positive number of days or None")

    @classmethod
    def from_env(cls):
        return cls(
            url=os.getenv("ROUTER_URL", "").rstrip("/"),
            password=os.getenv("ROUTER_PASSWORD") or None,
            token=os.getenv("ROUTER_TOKEN") or None,
            salt=os.getenv("ROUTER_SALT") or None,
            database=Path(os.getenv("DASHBOARD_DATABASE", "instance/monitor.sqlite3")),
            interval=float(os.getenv("DASHBOARD_INTERVAL", "6")),
            retention_days=int(os.getenv("DASHBOARD_RETENTION_DAYS", "0")) or None,
            demo=os.getenv("DASHBOARD_DEMO") == "1",
        )
