"""FastAPI monitor API and compiled React application."""

import asyncio
import csv
import io
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, field_validator

from cudypy import AsyncCudyRouter, CudyAPIError, CudyAuthError, CudyUnsupportedError

from .actions import Action, execute
from .errors import connection_failure

from .collector import Collector
from .session import BrowserConnection, cookie_name, forget_connection
from .settings import Settings, normalize_router_url
from .store import Store


class Connection(BaseModel):
    url: str = Field(min_length=1)
    password: str | None = Field(default=None, repr=False)
    token: str | None = Field(default=None, repr=False)
    salt: str | None = Field(default=None, repr=False)
    auth_method: Literal["password", "token"] | None = None
    remember_connection: bool | None = None

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value):
        return normalize_router_url(value)


class MonitorPreferences(BaseModel):
    interval: float = Field(ge=5, le=300, allow_inf_nan=False)
    retention_days: int | None = Field(default=None, gt=0, strict=True)


def create_app(settings=None, router_factory=AsyncCudyRouter, *, start_collector=True):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        store = Store(settings.database)
        factory = router_factory
        active_settings = replace(settings, **store.preferences())
        app.state.auth_method = "password" if settings.password or not settings.token else "token"
        app.state.connection_lock = asyncio.Lock()
        if settings.demo:
            from .demo import DemoRouter, seed

            active_settings = replace(active_settings, url="demo://router")
            factory = DemoRouter
            seed(store, active_settings)
        collector = Collector(active_settings, store, factory)
        app.state.store, app.state.collector = store, collector
        try:
            if start_collector:
                await collector.start()
            yield
        finally:
            await collector.stop()
            store.close()

    app = FastAPI(title="Cudy Monitor", version="1.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return JSONResponse({"detail": "Invalid request parameters"}, status_code=422)

    @app.middleware("http")
    async def local_access(request: Request, call_next):
        try:
            host = urlsplit("//" + request.headers.get("host", "")).hostname
        except ValueError:
            host = None
        if host not in ("localhost", "127.0.0.1", "::1", "testserver"):
            return JSONResponse({"detail": "Open the monitor on localhost"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Cross-origin access is not allowed"}, status_code=403)
        session_name = cookie_name(request)
        session = BrowserConnection.read(request.cookies.get(session_name))
        collector = request.app.state.collector
        if (
            session
            and request.url.path.startswith("/api/")
            and not collector.settings.demo
            and not (collector.settings.password or collector.settings.token)
            and (not collector.settings.url or collector.settings.url == session.url)
        ):
            async with request.app.state.connection_lock:
                async with collector.lock:
                    # Restore once; the background collector checks the router session.
                    if not (collector.settings.password or collector.settings.token) and (
                        not collector.settings.url or collector.settings.url == session.url
                    ):
                        collector.settings = replace(
                            collector.settings,
                            url=session.url,
                            token=session.token,
                            password=None,
                            salt=None,
                        )
                        collector.snapshot = collector.store.latest(session.url)
                        collector.state = "starting"
                        request.app.state.auth_method = session.auth_method
                        collector.wake.set()
        response = await call_next(request)
        if request.url.path.startswith("/api/") and request.method == "GET":
            if session_name in request.cookies and session is None:
                forget_connection(response, secure=request.url.scheme == "https", name=session_name)
            elif session and session.url == collector.settings.url and collector.client is not None:
                token = getattr(collector.client, "auth_token", None)
                if token and token != session.token and collector.state == "connected":
                    BrowserConnection(
                        session.url, token, request.app.state.auth_method, session.remember
                    ).write(response, secure=request.url.scheme == "https", name=session_name)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def window(start, end):
        now = time.time()
        end = now if end is None else end
        start = end - 3600 if start is None else start
        if not 0 <= start < end <= now + 60:
            raise HTTPException(422, "Select a valid time range")
        return start, end

    @app.get("/api/status")
    async def status(request: Request):
        collector = request.app.state.collector
        snapshot = collector.snapshot
        config = collector.settings
        age = time.time() - snapshot["time"] if snapshot else None
        return dict(
            state=(
                "stale"
                if collector.state == "connected"
                and age is not None
                and age > config.interval * 2.5
                else collector.state
            ),
            snapshot=snapshot,
            age_seconds=age,
            stale=age is None or age > config.interval * 2.5,
            interval=config.interval,
            retention_days=config.retention_days,
            demo=config.demo,
        )

    @app.get("/api/history")
    def history(
        request: Request,
        start: float | None = None,
        end: float | None = None,
        mac: str | None = Query(None, max_length=64),
        points: int = Query(500, ge=20, le=1000),
    ):
        start, end = window(start, end)
        router = request.app.state.collector.settings.url
        return request.app.state.store.history(router, start, end, mac, points)

    @app.get("/api/devices")
    def devices(request: Request, start: float | None = None, end: float | None = None):
        start, end = window(start, end)
        router = request.app.state.collector.settings.url
        return {"devices": request.app.state.store.inventory(router, start, end)}

    @app.get("/api/events")
    def events(
        request: Request,
        start: float | None = None,
        end: float | None = None,
        mac: str | None = Query(None, max_length=64),
    ):
        start, end = window(start, end)
        router = request.app.state.collector.settings.url
        return {"events": request.app.state.store.events(router, start, end, mac)}

    @app.get("/api/summary")
    def summary(request: Request, start: float | None = None, end: float | None = None):
        start, end = window(start, end)
        router = request.app.state.collector.settings.url
        return request.app.state.store.summary(router, start, end)

    @app.get("/api/events/{event_id}")
    def event(event_id: int, request: Request):
        router = request.app.state.collector.settings.url
        result = request.app.state.store.event(router, event_id)
        if result is None:
            raise HTTPException(404, "Event not found for this router")
        return result

    @app.get("/api/export")
    def export(
        request: Request,
        start: float | None = None,
        end: float | None = None,
        mac: str | None = Query(None, max_length=64),
    ):
        start, end = window(start, end)
        router = request.app.state.collector.settings.url
        data = request.app.state.store.history(router, start, end, mac, 1000)
        output = io.StringIO()
        writer = csv.DictWriter(
            output,
            fieldnames=[
                "time",
                "up",
                "down",
                "wan_up",
                "wan_down",
                "cpu",
                "memory",
                "signal",
                "samples",
            ],
        )
        writer.writeheader()
        writer.writerows(data["points"])
        return Response(
            output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="cudy-monitor.csv"',
                "X-Bucket-Seconds": str(data["bucket_seconds"]),
            },
        )

    @app.get("/api/config")
    async def configuration(request: Request):
        config = request.app.state.collector.settings
        session = BrowserConnection.read(request.cookies.get(cookie_name(request)))
        return dict(
            url=config.url,
            has_credentials=bool(config.password or config.token),
            auth_method=request.app.state.auth_method,
            interval=config.interval,
            retention_days=config.retention_days,
            demo=config.demo,
            remember_connection=bool(session and session.url == config.url and session.remember),
            saved_connection=bool(session),
        )

    @app.post("/api/config")
    async def configure(connection: Connection, request: Request):
        collector = request.app.state.collector
        if collector.settings.demo:
            return {"status": "simulated"}
        async with request.app.state.connection_lock:
            config = collector.settings
            same_router = connection.url == config.url
            password = connection.password or (config.password if same_router else None)
            token = connection.token or (config.token if same_router else None)
            if connection.password and not connection.token:
                token = None
            salt = connection.salt or (config.salt if same_router else None)
            if connection.auth_method == "password":
                # A restored browser session can be kept without re-entering its password.
                token = config.token if same_router and not password else None
                salt = connection.salt or (config.salt if same_router and config.password else None)
            elif connection.auth_method == "token":
                password = salt = None
            session = BrowserConnection.read(request.cookies.get(cookie_name(request)))
            remember = (
                connection.remember_connection
                if connection.remember_connection is not None
                else bool(session and session.url == connection.url and session.remember)
            )
            try:
                await collector.configure(connection.url, password, token, salt)
            except (TypeError, ValueError):
                raise HTTPException(
                    422, "Supply a router HTTP(S) origin and its token or password"
                ) from None
            except CudyAPIError as error:
                code, message = connection_failure(error, token=bool(token), manual_salt=bool(salt))
                raise HTTPException(code, message) from None
            method = connection.auth_method or ("password" if password else "token")
            request.app.state.auth_method = method
            response = JSONResponse({"status": "connecting"})
            session_token = getattr(collector.client, "auth_token", None) or token
            if session_token:
                BrowserConnection(collector.settings.url, session_token, method, remember).write(
                    response, secure=request.url.scheme == "https", name=cookie_name(request)
                )
        return response

    @app.delete("/api/config/credentials")
    async def forget_credentials(request: Request):
        response = JSONResponse({"status": "forgotten"})
        forget_connection(response, secure=request.url.scheme == "https", name=cookie_name(request))
        return response

    @app.get("/api/preferences")
    async def preferences(request: Request):
        config = request.app.state.collector.settings
        return {"interval": config.interval, "retention_days": config.retention_days}

    @app.post("/api/preferences")
    async def save_preferences(preferences: MonitorPreferences, request: Request):
        collector = request.app.state.collector
        async with collector.lock:
            await asyncio.to_thread(
                collector.store.save_preferences, preferences.interval, preferences.retention_days
            )
            collector.settings = replace(collector.settings, **preferences.model_dump())
        collector.wake.set()
        return preferences.model_dump()

    @app.post("/api/refresh", status_code=202)
    async def refresh(request: Request):
        request.app.state.collector.wake.set()
        return {"status": "requested"}

    @app.get("/api/network")
    async def network(request: Request):
        snapshot = request.app.state.collector.snapshot or {}
        return snapshot.get("network") or {"time": None, "sections": {}}

    @app.post("/api/actions")
    async def action(command: Action, request: Request):
        collector = request.app.state.collector
        async with collector.lock:
            if collector.client is None:
                if not collector.settings.url:
                    raise HTTPException(409, "Connect a router first")
                try:
                    collector.client = collector.factory(
                        collector.settings.url,
                        password=collector.settings.password,
                        auth_token=collector.settings.token,
                        salt=collector.settings.salt,
                    )
                except ValueError:
                    raise HTTPException(409, "Configure router credentials first") from None
            try:
                if not await collector.client.authenticate(raise_errors=True):
                    raise CudyAuthError("Authentication required")
                result = await execute(collector.client, command)
            except ValueError:
                raise HTTPException(422, "Invalid operation parameters") from None
            except CudyAuthError:
                raise HTTPException(
                    401, "Router authentication required; operation was not retried"
                ) from None
            except CudyUnsupportedError:
                raise HTTPException(409, "Operation unsupported by this firmware") from None
            except Exception:
                raise HTTPException(
                    502,
                    "Router did not acknowledge the operation; verify its state before trying again",
                ) from None
            if result is False:
                raise HTTPException(502, "Router rejected the operation")
            # Never expose or store firmware acknowledgements or operation arguments.
            collector.store.action_event(
                collector.settings.url,
                time.time(),
                command.operation,
                command.mac,
                demo=collector.settings.demo,
            )
            if collector.snapshot:
                collector.snapshot.pop("network", None)
            collector.wake.set()
            return {"status": "simulated" if collector.settings.demo else "submitted"}

    @app.get("/api/clients/{mac}/limits")
    async def client_limits(mac: str, request: Request):
        collector = request.app.state.collector
        try:
            mac = AsyncCudyRouter._client_mac(mac)
        except ValueError:
            raise HTTPException(422, "Invalid client MAC address") from None
        async with collector.lock:
            if not collector.client:
                raise HTTPException(409, "Wait for the router connection")
            try:
                limits = await collector.client.get_client_rate_limit(mac)
            except Exception:
                raise HTTPException(502, "Client limits unavailable") from None
            return {
                "download_mbps": (
                    float(limits.download_mbps)
                    if limits and limits.download_mbps is not None
                    else None
                ),
                "upload_mbps": (
                    float(limits.upload_mbps) if limits and limits.upload_mbps is not None else None
                ),
            }

    frontend = Path(__file__).parent / "frontend" / "dist"
    if (frontend / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/")
    async def index():
        if not (frontend / "index.html").is_file():
            raise HTTPException(
                503, "Build the frontend: cd dashboard/frontend && npm ci && npm run build"
            )
        return FileResponse(frontend / "index.html")

    return app


app = create_app()
