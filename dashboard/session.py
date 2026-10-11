"""Browser-held router sessions for the local monitor."""

import base64
import json
from dataclasses import dataclass, field

from .settings import normalize_router_url

COOKIE_NAME = "cudy_monitor_connection"
COOKIE_PATH = "/api"
REMEMBER_SECONDS = 30 * 24 * 60 * 60


def cookie_name(request):
    # Cookies are shared across ports; use a distinct name per monitor instance.
    return COOKIE_NAME + (f"_{request.url.port}" if request.url.port is not None else "")


@dataclass(frozen=True)
class BrowserConnection:
    url: str
    token: str = field(repr=False)
    auth_method: str = "password"
    remember: bool = False

    @classmethod
    def read(cls, value):
        if not isinstance(value, str) or not 0 < len(value) <= 3500:
            return None
        try:
            payload = base64.b64decode(
                value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
            )
            data = json.loads(payload)
            if (
                not isinstance(data, dict)
                or data.get("version") != 1
                or data.get("auth_method") not in ("password", "token")
                or not isinstance(data.get("remember"), bool)
                or not isinstance(data.get("url"), str)
                or len(data["url"]) > 1024
                or not isinstance(data.get("token"), str)
                or not 10 <= len(data["token"]) <= 2048
            ):
                return None
            return cls(
                normalize_router_url(data["url"]),
                data["token"],
                data["auth_method"],
                data["remember"],
            )
        except (ValueError, TypeError, UnicodeError):
            return None

    def write(self, response, *, secure=False, name=COOKIE_NAME):
        payload = json.dumps(
            {
                "version": 1,
                "url": self.url,
                "token": self.token,
                "auth_method": self.auth_method,
                "remember": self.remember,
            },
            separators=(",", ":"),
        )
        value = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
        response.set_cookie(
            name,
            value,
            max_age=REMEMBER_SECONDS if self.remember else None,
            path=COOKIE_PATH,
            httponly=True,
            samesite="strict",
            secure=secure,
        )


def forget_connection(response, *, secure=False, name=COOKIE_NAME):
    response.delete_cookie(name, path=COOKIE_PATH, httponly=True, samesite="strict", secure=secure)
