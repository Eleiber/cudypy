"""Persistent monitor contracts, with synthetic router responses only."""

import asyncio
from dataclasses import replace
import json
import time
from unittest.mock import AsyncMock, patch

import pytest
from cudypy import (
    AsyncCudyRouter,
    CudyAPIError,
    CudyAuthError,
    CudyDiscoveryError,
    Device,
    InterfaceStatus,
    SystemStatus,
)

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from dashboard.app import create_app
from dashboard.collector import Collector, system_data
from dashboard.settings import Settings, normalize_router_url
from dashboard.store import Store
from dashboard.demo import DemoRouter
from dashboard.network import read_network, selected
from dashboard.session import BrowserConnection, COOKIE_NAME, REMEMBER_SECONDS


class Router:
    def __init__(self, url, password=None, auth_token=None, salt=None):
        self.base_url = url.rstrip("/")
        self.auth_token = auth_token or "synthetic-authenticated-token"
        self.devices = [
            Device(
                "02:00:00:00:00:01",
                "192.0.2.10",
                device_name="Laptop",
                bandwidth_up=10,
                bandwidth_down=20,
                signal_strength=-50,
            )
        ]
        self.system = SystemStatus.from_api_response(
            {
                "model": "Example",
                "uptime": 100,
                "memory": {"total": 100, "used": 40},
                "password": "synthetic-private-payload",
            }
        )
        self.wan = InterfaceStatus.from_api_response(
            {"is_up": True, "ifname": "eth1", "rx_bytes": 1000, "tx_bytes": 100}
        )
        self.closed = False
        self.calls = 0

    async def get_devices(self):
        self.calls += 1
        if isinstance(self.devices, Exception):
            raise self.devices
        return self.devices

    async def get_system_status(self):
        if isinstance(self.system, Exception):
            raise self.system
        return self.system

    async def get_interface_status(self, interface):
        if isinstance(self.wan, Exception):
            raise self.wan
        return self.wan

    async def close(self):
        self.closed = True

    async def authenticate(self, force=False, *, raise_errors=False):
        return True


@pytest.fixture
def monitor(tmp_path):
    settings = Settings(
        url="http://192.0.2.1", token="synthetic-token", database=tmp_path / "monitor.sqlite3"
    )
    store = Store(settings.database)
    collector = Collector(settings, store, Router)
    yield collector
    asyncio.run(collector.stop())
    store.close()


def test_history_survives_process_restart_and_excludes_raw_credentials(monitor):
    asyncio.run(monitor.collect(now=1000))
    reopened = Store(monitor.settings.database)
    snapshot = reopened.latest(monitor.settings.url)
    assert snapshot["devices"][0]["name"] == "Laptop"
    assert snapshot["system"]["memory_percent"] == 40
    assert "synthetic-private-payload" not in json.dumps(snapshot)
    assert "synthetic-token" not in json.dumps(snapshot)
    assert reopened.summary(monitor.settings.url, 900, 1100)["samples"] == 1
    assert reopened.inventory(monitor.settings.url, 900, 1100)[0]["last_seen"] == 1000
    reopened.close()


def test_failed_read_is_gap_and_preserves_last_device_observation(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        monitor.client.devices = CudyAPIError("synthetic router failure")
        await monitor.collect(now=1010)
        assert monitor.state == "degraded"
        assert monitor.snapshot["collected_at"]["devices"] == 1000
        inventory = monitor.store.inventory(monitor.settings.url, 900, 1200)
        assert inventory[0]["present"] is None
        assert inventory[0]["last_seen"] == 1000
        points = monitor.store.history(monitor.settings.url, 999, 1020)["points"]
        assert points[-1]["down"] is None
        assert points[-1]["memory"] == 40
        monitor.client.devices = []
        await monitor.collect(now=1020)
        assert monitor.snapshot["metrics"]["down"] == 0
        assert monitor.store.inventory(monitor.settings.url, 900, 1200)[0]["present"] is False
        assert any(
            e["kind"] == "device_absent"
            for e in monitor.store.events(monitor.settings.url, 900, 1200)
        )

    asyncio.run(scenario())


def test_aggregation_cannot_hide_failures_or_missing_device_rates(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        monitor.client.devices[0].bandwidth_down = None
        await monitor.collect(now=1010)
        result = monitor.store.history(monitor.settings.url, 0, 2000, points=20)
        assert len(result["points"]) == 1
        assert result["points"][0]["down"] is None
        assert result["points"][0]["up"] == 10

    asyncio.run(scenario())


def test_wan_rates_resets_and_long_gaps(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        assert "wan_down" not in monitor.snapshot["metrics"]
        monitor.client.wan.rx_bytes = 2000
        monitor.client.wan.tx_bytes = 300
        await monitor.collect(now=1010)
        assert monitor.snapshot["metrics"]["wan_down"] == 100
        assert monitor.snapshot["metrics"]["wan_up"] == 20
        monitor.client.wan.rx_bytes = 50
        await monitor.collect(now=1020)
        assert "wan_down" not in monitor.snapshot["metrics"]
        monitor.client.wan.rx_bytes = 2000
        await monitor.collect(now=1100)
        assert "wan_down" not in monitor.snapshot["metrics"]
        assert any(
            e["kind"] == "gap" for e in monitor.store.events(monitor.settings.url, 900, 1200)
        )

    asyncio.run(scenario())


def test_device_history_absence_and_retention(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        monitor.client.devices = []
        await monitor.collect(now=1010)
        points = monitor.store.history(monitor.settings.url, 999, 1020, "02:00:00:00:00:01")[
            "points"
        ]
        assert points[0]["signal"] == -50
        assert points[-1]["down"] is None
        monitor.store.prune(1005)
        assert monitor.store.summary(monitor.settings.url, 0, 2000)["samples"] == 1
        assert monitor.store.inventory(monitor.settings.url, 0, 2000) == []
        assert monitor.store.db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 0

    asyncio.run(scenario())


def test_router_histories_are_isolated(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        await monitor.configure("http://192.0.2.2", None, "other-synthetic-token", None)
        assert monitor.snapshot is None
        await monitor.collect(now=1010)
        assert monitor.store.summary("http://192.0.2.1", 0, 2000)["samples"] == 1
        assert monitor.store.summary("http://192.0.2.2", 0, 2000)["samples"] == 1

    asyncio.run(scenario())


def test_collector_runs_without_browser_and_pauses_after_auth_rejection(monitor):
    async def scenario():
        await monitor.collect()
        monitor.client.devices = CudyAuthError("expired synthetic token")
        monitor.client.system = CudyAuthError("expired synthetic token")
        monitor.client.wan = CudyAuthError("expired synthetic token")
        await monitor.start()
        for _ in range(100):
            if monitor.state == "auth_required":
                break
            await asyncio.sleep(0.01)
        assert monitor.state == "auth_required"
        count = monitor.client.calls
        await asyncio.sleep(0.05)
        assert monitor.client.calls == count
        assert monitor.store.summary(monitor.settings.url, 0, time.time() + 1)["samples"] >= 2
        await monitor.stop()
        assert monitor.client.closed
        monitor.task = None

    asyncio.run(scenario())


@pytest.fixture
def web(tmp_path):
    settings = Settings(
        url="http://192.0.2.1", token="synthetic-token", database=tmp_path / "api.sqlite3"
    )
    app = create_app(settings, Router, start_collector=False)
    with TestClient(app) as client:
        client.portal.call(app.state.collector.collect)
        yield client


def test_api_samples_devices_and_numeric_csv(web):
    assert web.get("/api/status").json()["state"] == "connected"
    assert web.get("/api/devices").json()["devices"][0]["name"] == "Laptop"
    assert web.get("/api/history").json()["points"][0]["down"] == 20
    assert web.get("/api/summary").json()["samples"] == 1
    export = web.get("/api/export")
    assert export.status_code == 200
    assert "wan_down" in export.text
    assert "Laptop" not in export.text
    assert web.get("/api/events").json()["events"]
    assert web.post("/api/refresh").status_code == 202


def test_history_queries_include_older_years_with_bounded_chart_points(web):
    collector = web.app.state.collector
    web.portal.call(collector.collect, 1000)
    response = web.get("/api/history", params={"start": 0, "points": 20})
    assert response.status_code == 200
    data = response.json()
    assert len(data["points"]) <= 41
    assert any(point["time"] == 1000 for point in data["points"])


def test_host_origin_and_validation_errors_do_not_expose_credentials(web):
    assert web.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    assert web.post("/api/refresh", headers={"origin": "https://evil.example"}).status_code == 403
    response = web.post("/api/config", json={"url": [], "password": "synthetic-private-value"})
    assert response.status_code == 422
    assert "synthetic-private-value" not in response.text
    assert "synthetic-token" not in web.get("/api/config").text
    for query in ("start=nan", "start=inf", "start=2&end=1", "points=1001"):
        assert web.get("/api/history?" + query).status_code == 422


def test_connection_change_requires_new_credentials_and_preserves_history(web):
    collector = web.app.state.collector
    # Validate using the real constructor without making network requests.
    collector.factory = AsyncCudyRouter
    assert web.post("/api/config", json={"url": "http://192.0.2.2"}).status_code == 422
    assert collector.settings.url == "http://192.0.2.1"
    collector.factory = Router
    assert (
        web.post(
            "/api/config", json={"url": "http://192.0.2.2", "token": "synthetic-new"}
        ).status_code
        == 200
    )
    assert collector.settings.url == "http://192.0.2.2"
    assert collector.snapshot is None
    assert web.app.state.store.latest("http://192.0.2.1") is not None


def test_password_replaces_expired_token(web):
    assert (
        web.post(
            "/api/config", json={"url": "http://192.0.2.1", "password": "synthetic-new-password"}
        ).status_code
        == 200
    )
    assert web.app.state.collector.settings.token is None


@pytest.mark.parametrize(
    "failure,method,salt,status,message",
    [
        (False, "password", None, 401, "Check the router password and try again"),
        (CudyAuthError("synthetic-private-value"), "password", "known", 401, "supplied login salt"),
        (
            CudyDiscoveryError("synthetic-private-value"),
            "password",
            None,
            503,
            "Could not discover",
        ),
        (CudyAPIError("synthetic-private-value"), "password", None, 502, "Could not connect"),
        (CudyAuthError("synthetic-private-value"), "token", None, 401, "Session token expired"),
    ],
)
def test_rejected_connection_keeps_active_settings_and_closes_candidate(
    web, failure, method, salt, status, message
):
    collector = web.app.state.collector
    old_client, old_settings, old_snapshot = (
        collector.client,
        collector.settings,
        collector.snapshot,
    )
    candidates = []

    class Candidate(Router):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            candidates.append(self)

        async def authenticate(self, force=False, *, raise_errors=False):
            assert raise_errors
            if method == "token":
                return True
            if isinstance(failure, Exception):
                raise failure
            return failure

        async def get_system_status(self):
            assert method == "token"
            raise failure

    collector.factory = Candidate
    credentials = {method: "synthetic-private-value"}
    response = web.post(
        "/api/config", json={"url": "192.0.2.2", "auth_method": method, "salt": salt, **credentials}
    )
    assert response.status_code == status
    assert message in response.json()["detail"]
    assert "synthetic-private-value" not in response.text
    assert candidates[0].closed
    assert collector.client is old_client and not old_client.closed
    assert collector.settings is old_settings
    assert collector.snapshot is old_snapshot
    assert collector.store.latest("http://192.0.2.2") is None
    collector.factory = Router
    assert web.post("/api/config", json={"url": "192.0.2.2", **credentials}).status_code == 200
    assert old_client.closed


def test_password_rejection_from_async_library_reaches_connection_form(web):
    collector = web.app.state.collector
    collector.factory = AsyncCudyRouter
    rpc = AsyncMock(side_effect=[{"result": "challenge"}, {"result": None}])
    with patch.object(AsyncCudyRouter, "_rpc_request", rpc):
        response = web.post(
            "/api/config",
            json={"url": "192.0.2.2", "password": "synthetic-password", "salt": "known"},
        )
    assert response.status_code == 401
    assert "Password login rejected" in response.json()["detail"]
    assert [call.args[1] for call in rpc.call_args_list] == ["token", "login"]
    assert collector.settings.url == "http://192.0.2.1"


@pytest.mark.parametrize(
    "failure,password,state,message",
    [
        (
            CudyAuthError("synthetic-private-value"),
            "synthetic-password",
            "auth_required",
            "Password login rejected",
        ),
        (CudyAuthError("synthetic-private-value"), None, "auth_required", "Session token expired"),
        (
            CudyDiscoveryError("synthetic-private-value"),
            "synthetic-password",
            "offline",
            "Could not discover",
        ),
    ],
)
def test_collector_status_preserves_safe_authentication_details(
    monitor, failure, password, state, message
):
    async def scenario():
        monitor.settings = replace(monitor.settings, password=password)
        monitor.client = Router(monitor.settings.url)
        monitor.client.authenticate = AsyncMock(side_effect=failure)
        await monitor.collect(now=1000)
        assert monitor.state == state
        assert message in monitor.snapshot["connection_error"]
        assert "synthetic-private-value" not in json.dumps(monitor.snapshot)
        assert monitor.client.calls == 0
        if state == "auth_required":
            assert message in monitor.store.events(monitor.settings.url, 900, 1100)[0]["message"]

    asyncio.run(scenario())


def test_browser_queries_do_not_trigger_router_reads(web):
    router = web.app.state.collector.client
    before = router.calls
    for _ in range(3):
        for endpoint in ("status", "devices", "history", "events", "summary"):
            assert web.get("/api/" + endpoint).status_code == 200
    assert router.calls == before


def test_stale_sample_status_is_explicit(web):
    web.app.state.collector.snapshot["time"] -= 60
    response = web.get("/api/status").json()
    assert response["stale"] is True
    assert response["state"] == "stale"


def test_rejected_login_is_attempted_once_per_cycle(monitor):
    from unittest.mock import AsyncMock

    async def scenario():
        monitor.client = Router(monitor.settings.url)
        monitor.client.authenticate = AsyncMock(return_value=False)
        await monitor.collect(now=1000)
        monitor.client.authenticate.assert_awaited_once()
        assert monitor.client.calls == 0
        assert monitor.state == "auth_required"

    asyncio.run(scenario())


def test_storage_failure_is_reported_without_killing_collector(monitor, monkeypatch):
    import sqlite3

    def failed(*args):
        raise sqlite3.OperationalError("synthetic storage failure")

    async def scenario():
        monkeypatch.setattr(monitor.store, "record", failed)
        await monitor.start()
        for _ in range(100):
            if monitor.state == "collector_error":
                break
            await asyncio.sleep(0.01)
        assert monitor.state == "collector_error"
        assert not monitor.task.done()
        await monitor.stop()
        monitor.task = None

    asyncio.run(scenario())


def test_demo_is_seeded_once_and_never_connects_router(tmp_path):
    settings = Settings(database=tmp_path / "demo.sqlite3", demo=True)
    app = create_app(settings, start_collector=False)
    with TestClient(app) as client:
        count = client.get("/api/summary", params={"start": time.time() - 90000}).json()["samples"]
        assert count == 1441
        assert client.get("/api/status").json()["demo"] is True
        assert client.post("/api/config", json={"url": "http://192.0.2.1"}).json() == {
            "status": "simulated"
        }
    with TestClient(create_app(settings, start_collector=False)) as client:
        assert (
            client.get("/api/summary", params={"start": time.time() - 90000}).json()["samples"]
            == count
        )


@pytest.mark.parametrize("kwargs", [{"interval": 0}, {"interval": 301}, {"retention_days": 0}])
def test_invalid_collection_settings(kwargs):
    with pytest.raises(ValueError):
        replace(Settings(), **kwargs)


def test_unlimited_retention_keeps_history_older_than_a_year(monitor):
    async def scenario():
        assert monitor.settings.retention_days is None
        await monitor.collect(now=1000)
        await monitor.collect(now=1000 + 400 * 86400)
        assert monitor.store.summary(monitor.settings.url, 0, 401 * 86400)["samples"] == 2

    asyncio.run(scenario())


def test_optional_retention_removes_expired_observations(monitor):
    async def scenario():
        monitor.settings = replace(monitor.settings, retention_days=1)
        await monitor.collect(now=1000)
        await monitor.collect(now=1000 + 2 * 86400)
        assert monitor.store.summary(monitor.settings.url, 0, 3 * 86400)["samples"] == 1
        assert monitor.store.history(monitor.settings.url, 0, 2000)["points"] == []

    asyncio.run(scenario())


def test_monitor_preferences_survive_restart_and_can_disable_retention(tmp_path):
    settings = Settings(database=tmp_path / "preferences.sqlite3")
    with TestClient(create_app(settings, start_collector=False)) as client:
        assert client.get("/api/preferences").json() == {"interval": 6, "retention_days": None}
        response = client.post("/api/preferences", json={"interval": 5, "retention_days": 700})
        assert response.status_code == 200
    with TestClient(create_app(settings, start_collector=False)) as client:
        assert client.get("/api/preferences").json() == {"interval": 5, "retention_days": 700}
        assert (
            client.post(
                "/api/preferences", json={"interval": 6, "retention_days": None}
            ).status_code
            == 200
        )
    with TestClient(create_app(settings, start_collector=False)) as client:
        assert client.get("/api/status").json()["retention_days"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"interval": 4},
        {"interval": 301},
        {"interval": 6, "retention_days": 0},
        {"interval": 6, "retention_days": -1},
        {"interval": 6, "retention_days": True},
        {"interval": 6, "retention_days": 1.5},
    ],
)
def test_monitor_preferences_reject_invalid_values(tmp_path, payload):
    with TestClient(
        create_app(
            Settings(database=tmp_path / "invalid-preferences.sqlite3"), start_collector=False
        )
    ) as client:
        assert client.post("/api/preferences", json=payload).status_code == 422
        assert client.get("/api/preferences").json() == {"interval": 6, "retention_days": None}


def test_environment_defaults_to_unlimited_and_allows_explicit_retention(monkeypatch):
    monkeypatch.delenv("DASHBOARD_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("DASHBOARD_INTERVAL", raising=False)
    assert Settings.from_env().retention_days is None
    assert Settings.from_env().interval == 6
    monkeypatch.setenv("DASHBOARD_RETENTION_DAYS", "0")
    assert Settings.from_env().retention_days is None
    monkeypatch.setenv("DASHBOARD_RETENTION_DAYS", "730")
    assert Settings.from_env().retention_days == 730


@pytest.mark.parametrize(
    "address,expected",
    [
        ("192.0.2.1", "http://192.0.2.1"),
        (" router.local:8080 ", "http://router.local:8080"),
        ("https://ROUTER.local:443/", "https://router.local"),
        ("http://192.0.2.1:80/", "http://192.0.2.1"),
        ("//router.local", "http://router.local"),
        ("[2001:db8::1]:8080", "http://[2001:db8::1]:8080"),
    ],
)
def test_router_addresses_accept_bare_hosts_and_preserve_explicit_protocols(address, expected):
    assert normalize_router_url(address) == expected
    assert Settings(url=address).url == expected


@pytest.mark.parametrize(
    "address",
    [
        "",
        "router local",
        "ftp://router.local",
        "http://user:secret@router.local",
        "http://router.local/admin",
        "http://router.local?auth=secret",
        "http://router.local#fragment",
        "router.local:invalid",
        "router.local:99999",
    ],
)
def test_router_addresses_reject_invalid_origins(address):
    with pytest.raises(ValueError):
        normalize_router_url(address)


def test_connection_api_normalizes_bare_addresses_before_configuration(web):
    response = web.post(
        "/api/config",
        json={"url": "192.0.2.2", "auth_method": "password", "password": "synthetic-password"},
    )
    assert response.status_code == 200
    assert web.get("/api/config").json()["url"] == "http://192.0.2.2"
    invalid = web.post("/api/config", json={"url": "http://user:synthetic-secret@router.local"})
    assert invalid.status_code == 422
    assert "synthetic-secret" not in invalid.text
    assert web.get("/api/config").json()["url"] == "http://192.0.2.2"


def test_environment_router_address_accepts_a_bare_ip(monkeypatch):
    monkeypatch.setenv("ROUTER_URL", "192.0.2.1")
    assert Settings.from_env().url == "http://192.0.2.1"


def test_explicit_authentication_method_replaces_previous_credentials(tmp_path):
    settings = Settings(
        url="http://192.0.2.1",
        token="synthetic-old-token",
        salt="synthetic-old-salt",
        database=tmp_path / "authentication.sqlite3",
    )
    app = create_app(settings, Router, start_collector=False)
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/config",
                json={
                    "url": settings.url,
                    "auth_method": "password",
                    "password": "synthetic-password",
                },
            ).status_code
            == 200
        )
        config = app.state.collector.settings
        assert config.password == "synthetic-password"
        assert config.token is None and config.salt is None
        assert client.get("/api/config").json()["auth_method"] == "password"
        assert (
            client.post(
                "/api/config",
                json={"url": settings.url, "auth_method": "token", "token": "synthetic-new-token"},
            ).status_code
            == 200
        )
        config = app.state.collector.settings
        assert config.token == "synthetic-new-token"
        assert config.password is None and config.salt is None
        assert client.get("/api/config").json()["auth_method"] == "token"


def test_demo_controls_apply_every_existing_write_helper(tmp_path):
    settings = Settings(database=tmp_path / "controls.sqlite3", demo=True)
    app = create_app(settings, start_collector=False)
    mac = "02:00:00:00:00:01"
    with TestClient(app) as client:

        def apply(operation, **kwargs):
            response = client.post(
                "/api/actions", json={"operation": operation, "confirmed": True, **kwargs}
            )
            assert response.status_code == 200, response.text
            assert response.json() == {"status": "simulated"}

        apply("rename", mac=mac, name="Renamed laptop", device_type="laptop", brand="generic")
        router = app.state.collector.client
        assert router.names[mac] == "Renamed laptop"
        apply("internet", mac=mac, blocked=True)
        assert router.blocked[mac] is True
        apply("internet", mac=mac, blocked=False)
        assert router.blocked[mac] is False
        apply("limit", mac=mac, download_mbps=100.125, upload_mbps=20)
        assert client.get(f"/api/clients/{mac}/limits").json() == {
            "download_mbps": 100.125,
            "upload_mbps": 20,
        }
        apply("clear_limit", mac=mac)
        assert client.get(f"/api/clients/{mac}/limits").json() == {
            "download_mbps": None,
            "upload_mbps": None,
        }
        apply(
            "wifi",
            config={"iface": {"wlan0": {"ssid": "Demo change", "key": "synthetic-wifi-secret"}}},
        )
        assert router.wireless["wlan0"]["ssid"] == "Demo change"
        apply("reboot")
        assert router.boot is not None
        client.portal.call(app.state.collector.collect)
        network = client.get("/api/network").json()
        assert "Demo change" in json.dumps(network)
        assert "synthetic-wifi-secret" not in json.dumps(network)
        assert "synthetic-wifi-secret" not in json.dumps(app.state.store.latest("demo://router"))
        assert len(client.get("/api/events").json()["events"]) >= 7


@pytest.mark.parametrize(
    "payload",
    [
        {"operation": "reboot", "confirmed": False},
        {"operation": "call_api", "confirmed": True},
        {"operation": "rename", "confirmed": True, "mac": "bad", "name": "A"},
        {
            "operation": "limit",
            "confirmed": True,
            "mac": "02:00:00:00:00:01",
            "download_mbps": -1,
            "upload_mbps": 2,
        },
        {"operation": "internet", "confirmed": True, "mac": "02:00:00:00:00:01", "blocked": "true"},
        {
            "operation": "wifi",
            "confirmed": True,
            "config": {"password": "synthetic-invalid-secret"},
        },
        {"operation": "reboot", "confirmed": True, "rpc": "system.reset"},
    ],
)
def test_controls_reject_invalid_or_unconfirmed_requests(tmp_path, payload):
    app = create_app(
        Settings(database=tmp_path / "invalid.sqlite3", demo=True), start_collector=False
    )
    with TestClient(app) as client:
        result = client.post("/api/actions", json=payload)
        assert result.status_code == 422
        assert "synthetic-invalid-secret" not in result.text
        assert not any(e["kind"] == "action" for e in client.get("/api/events").json()["events"])


def test_failed_write_is_never_replayed_or_recorded_as_success(tmp_path):
    class FailingDemo(DemoRouter):
        calls = 0

        async def call_api(self, *args, **kwargs):
            self.calls += 1
            raise CudyAPIError("synthetic-private-acknowledgement")

    app = create_app(
        Settings(
            url="http://192.0.2.1", token="synthetic-token", database=tmp_path / "failed.sqlite3"
        ),
        router_factory=FailingDemo,
        start_collector=False,
    )
    with TestClient(app) as client:
        response = client.post("/api/actions", json={"operation": "reboot", "confirmed": True})
        assert response.status_code == 502
        assert "synthetic-private-acknowledgement" not in response.text
        assert app.state.collector.client.calls == 1
        assert client.get("/api/events").json()["events"] == []


def test_network_reads_isolate_errors_and_select_public_fields():
    class PartialDemo(DemoRouter):
        async def get_mesh_clients(self):
            raise CudyAPIError("synthetic-private-read-error")

        async def get_wireless_config(self):
            from cudypy.models import ConfigurationSections

            return ConfigurationSections(
                {
                    "wlan0": {
                        "ssid": "Example",
                        "channel": 36,
                        "htmode": "VHT80",
                        "key": "synthetic-wifi-secret",
                        "password": "private",
                    }
                }
            )

    result = asyncio.run(read_network(PartialDemo()))
    assert result["sections"]["mesh"]["state"] == "error"
    assert result["sections"]["ports"]["state"] == "ready"
    assert result["sections"]["wireless"]["data"][0]["ssid"] == "Example"
    assert result["sections"]["wireless"]["data"][0]["channel"] == 36
    assert result["sections"]["wireless"]["data"][0]["htmode"] == "VHT80"
    assert "synthetic-wifi-secret" not in json.dumps(result)
    assert "private" not in json.dumps(result)


def test_system_snapshot_preserves_parsed_identity_resources_and_boot_time():
    system = SystemStatus.from_api_response(
        {
            "model": "Example",
            "firmware": "1.0",
            "board_name": "Example board",
            "uptime": 3605,
            "processor": "Example CPU",
            "revision": "V2",
            "rom": "ROM 1",
            "country": "US",
            "sn": "example-serial",
            "macaddr": "02:00:00:00:00:01",
            "type": "router",
            "memory": {"total": 1000, "used": 250, "free": 500, "available": 750, "cached": 25},
            "swap": {"total": 0, "used": 0, "free": 0},
            "root": {"total": 100, "used": 10},
            "tmp": {"total": 50, "used": 0},
            "password": "synthetic-private",
        }
    )
    data = system_data(system, 10000)
    assert data["boot_time"] == 6395
    assert data["board_name"] == "Example board" and data["revision"] == "V2"
    assert data["serial_number"] == "example-serial"
    assert data["memory"]["cached"] == 25 and data["memory_percent"] == 25
    assert data["swap"]["total"] == 0 and data["tmp"]["used"] == 0
    assert "synthetic-private" not in json.dumps(data)
    assert system_data(SystemStatus.from_api_response({}), 10000)["boot_time"] is None


def test_network_selection_keeps_interface_containers_and_excludes_credentials():
    value = {
        "interfaces": {
            "eth1": {
                "rx_bytes": 100,
                "tx_bytes": 50,
                "rx_packets": 3,
                "mtu": 1500,
                "password": "synthetic-private",
            }
        },
        "wireguard": {
            "wg0": {
                "connected": True,
                "private_key": "synthetic-private",
                "auth_token": "synthetic-private",
            }
        },
        "credentials": {"name": "synthetic-private"},
        "data": "synthetic-private",
        "username": "synthetic-private",
    }
    public = selected(value)
    assert public["interfaces"]["eth1"]["rx_packets"] == 3
    assert public["wireguard"]["wg0"] == {"connected": True}
    assert "synthetic-private" not in json.dumps(public)


def test_event_details_capture_device_wan_restart_and_sampling_context(monitor):
    async def scenario():
        await monitor.collect(now=1000)
        monitor.client.wan.is_up = False
        await monitor.collect(now=1006)
        monitor.client.devices = []
        monitor.client.system.uptime_seconds = 10
        await monitor.collect(now=1040)
        events = {
            event["kind"]: event for event in monitor.store.events(monitor.settings.url, 900, 1100)
        }
        assert events["device_absent"]["details"]["name"] == "Laptop"
        assert events["device_absent"]["details"]["previous_client_read"] == 1006
        assert events["wan"]["details"]["previous_link_up"] is True
        assert events["wan"]["details"]["link_up"] is False
        assert events["restart"]["details"]["previous_uptime_seconds"] == 100
        assert events["restart"]["details"]["estimated_boot_time"] == 1030
        assert events["gap"]["details"]["gap_seconds"] == 34
        reopened = Store(monitor.settings.database)
        assert (
            reopened.event(monitor.settings.url, events["device_absent"]["id"])["details"]["name"]
            == "Laptop"
        )
        reopened.close()

    asyncio.run(scenario())


def test_event_context_migrates_and_recovers_older_saved_observations(tmp_path):
    import sqlite3

    database = tmp_path / "older.sqlite3"
    with sqlite3.connect(database) as old:
        old.executescript("""
            CREATE TABLE events(id INTEGER PRIMARY KEY,router TEXT NOT NULL,time REAL NOT NULL,
                kind TEXT NOT NULL,message TEXT NOT NULL,mac TEXT);
            INSERT INTO events VALUES(7,'http://192.0.2.1',1000,'device_absent','Client absent from list','02:00:00:00:00:01');
            PRAGMA user_version=1;
        """)
    store = Store(database)
    try:
        before = {
            "time": 990,
            "state": "connected",
            "devices": [
                {
                    "mac": "02:00:00:00:00:01",
                    "name": "Laptop",
                    "ip": "192.0.2.10",
                    "up": 0,
                    "down": 0,
                    "signal": None,
                    "active": True,
                }
            ],
            "collected_at": {"devices": 990},
            "errors": {},
        }
        after = {**before, "time": 1000, "devices": [], "collected_at": {"devices": 1000}}
        store.record("http://192.0.2.1", before, {}, [])
        store.record("http://192.0.2.1", after, {}, [])
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert store.events("http://192.0.2.1", 900, 1100)[0]["id"] == 7
        recovered = store.event("http://192.0.2.1", 7)
        assert recovered["details"]["name"] == "Laptop"
        assert recovered["details"]["previous_client_read"] == 990
        assert store.event("http://192.0.2.2", 7) is None
    finally:
        store.close()


def test_event_detail_api_is_router_scoped_and_uses_saved_context(web):
    event = web.get("/api/events").json()["events"][0]
    router = web.app.state.collector.client
    before = router.calls
    response = web.get(f'/api/events/{event["id"]}')
    assert response.status_code == 200
    assert response.json()["details"]["state"] == "connected"
    assert web.get("/api/events/999999999").status_code == 404
    assert router.calls == before
    assert "synthetic-token" not in response.text


@pytest.mark.parametrize("method", ["password", "token"])
@pytest.mark.parametrize("remember", [False, True])
def test_router_session_cookie_contains_token_and_never_password(tmp_path, method, remember):
    settings = Settings(database=tmp_path / "session.sqlite3")
    app = create_app(settings, Router, start_collector=False)
    with TestClient(app) as client:
        response = client.post(
            "/api/config",
            json={
                "url": "192.0.2.1",
                "auth_method": method,
                method: "synthetic-private-secret",
                "remember_connection": remember,
            },
        )
        assert response.status_code == 200
        header = response.headers["set-cookie"]
        assert "HttpOnly" in header and "SameSite=strict" in header and "Path=/api" in header
        assert "Domain=" not in header
        assert (f"Max-Age={REMEMBER_SECONDS}" in header) is remember
        session = BrowserConnection.read(client.cookies[COOKIE_NAME])
        assert session.url == "http://192.0.2.1" and session.remember is remember
        assert session.auth_method == method
        assert session.token == (
            "synthetic-authenticated-token" if method == "password" else "synthetic-private-secret"
        )
        assert not hasattr(session, "password")
        assert "synthetic-private-secret" not in response.text
        assert "synthetic-private-secret" not in client.get("/api/config").text
        config = client.get("/api/config").json()
        assert config["saved_connection"] and config["remember_connection"] is remember
        client.portal.call(app.state.collector.collect)
    assert b"synthetic-private-secret" not in settings.database.read_bytes()


@pytest.mark.parametrize("remember", [False, True])
def test_browser_session_restores_monitor_after_restart_without_password(tmp_path, remember):
    settings = Settings(database=tmp_path / "restore.sqlite3")
    with TestClient(create_app(settings, Router, start_collector=False)) as client:
        assert (
            client.post(
                "/api/config",
                json={
                    "url": "192.0.2.1",
                    "password": "synthetic-password",
                    "remember_connection": remember,
                },
            ).status_code
            == 200
        )
        cookie = client.cookies[COOKIE_NAME]
        client.portal.call(client.app.state.collector.collect)
    app = create_app(settings, Router, start_collector=False)
    with TestClient(app) as client:
        assert client.get("/api/status").json()["state"] == "unconfigured"
        client.cookies.set(COOKIE_NAME, cookie, path="/api")
        config = client.get("/api/config").json()
        assert config["url"] == "http://192.0.2.1" and config["auth_method"] == "password"
        assert config["remember_connection"] is remember
        collector = app.state.collector
        assert collector.settings.password is None
        assert collector.settings.token == "synthetic-authenticated-token"
        assert client.get("/api/summary").json()["samples"] == 1
        client.portal.call(collector.collect)
        assert client.get("/api/status").json()["state"] == "connected"
        # Saving the preference can retain a restored session without requiring its password.
        assert (
            client.post(
                "/api/config",
                json={"url": "192.0.2.1", "auth_method": "password", "remember_connection": True},
            ).status_code
            == 200
        )


def test_forget_browser_session_keeps_current_monitoring_and_history(web):
    response = web.post(
        "/api/config",
        json={"url": "192.0.2.1", "password": "synthetic-password", "remember_connection": True},
    )
    assert response.status_code == 200
    collector = web.app.state.collector
    web.portal.call(collector.collect)
    original, old_settings = collector.client, collector.settings
    reads = original.calls
    # A refreshed token must not cause the middleware to undo cookie deletion.
    original.auth_token = "synthetic-refreshed-token"
    response = web.delete("/api/config/credentials")
    assert response.status_code == 200 and "Max-Age=0" in response.headers["set-cookie"]
    assert COOKIE_NAME not in web.cookies
    assert collector.client is original and not original.closed and original.calls == reads
    assert collector.settings is old_settings
    assert not web.get("/api/config").json()["saved_connection"]
    assert web.get("/api/summary").json()["samples"] >= 1


def test_unchecking_remember_replaces_persistent_cookie_with_session_cookie(web):
    assert (
        web.post(
            "/api/config",
            json={
                "url": "192.0.2.1",
                "password": "synthetic-password",
                "remember_connection": True,
            },
        ).status_code
        == 200
    )
    response = web.post(
        "/api/config",
        json={"url": "192.0.2.1", "auth_method": "password", "remember_connection": False},
    )
    assert response.status_code == 200
    assert "Max-Age=" not in response.headers["set-cookie"]
    assert not BrowserConnection.read(web.cookies[COOKIE_NAME]).remember


def test_failed_login_preserves_working_browser_session(web):
    assert (
        web.post(
            "/api/config",
            json={
                "url": "192.0.2.1",
                "password": "synthetic-password",
                "remember_connection": True,
            },
        ).status_code
        == 200
    )
    before = web.cookies[COOKIE_NAME]
    old_client = web.app.state.collector.client
    old_client.authenticate = AsyncMock(side_effect=CudyAuthError("synthetic-private-error"))
    with patch.object(
        Router, "authenticate", AsyncMock(side_effect=CudyAuthError("synthetic-private-error"))
    ):
        response = web.post("/api/config", json={"url": "192.0.2.2", "password": "synthetic-wrong"})
    assert response.status_code == 401 and "set-cookie" not in response.headers
    assert web.cookies[COOKIE_NAME] == before
    assert web.app.state.collector.client is old_client and not old_client.closed


def test_password_login_cookie_uses_session_returned_by_async_library(web):
    collector = web.app.state.collector
    collector.factory = AsyncCudyRouter
    rpc = AsyncMock(side_effect=[{"result": "challenge"}, {"result": "synthetic-real-login-token"}])
    with patch.object(AsyncCudyRouter, "_rpc_request", rpc):
        response = web.post(
            "/api/config",
            json={"url": "192.0.2.2", "password": "synthetic-password", "salt": "known"},
        )
    assert response.status_code == 200
    session = BrowserConnection.read(web.cookies[COOKIE_NAME])
    assert session.token == "synthetic-real-login-token" and session.auth_method == "password"
    assert "synthetic-password" not in repr(session)


def test_refreshed_router_token_updates_browser_cookie(web):
    assert (
        web.post(
            "/api/config",
            json={
                "url": "192.0.2.1",
                "password": "synthetic-password",
                "remember_connection": True,
            },
        ).status_code
        == 200
    )
    collector = web.app.state.collector
    web.portal.call(collector.collect)
    collector.client.auth_token = "synthetic-refreshed-token"
    response = web.get("/api/status")
    assert "set-cookie" in response.headers
    assert BrowserConnection.read(web.cookies[COOKIE_NAME]).token == "synthetic-refreshed-token"
    assert BrowserConnection.read(web.cookies[COOKIE_NAME]).remember


@pytest.mark.parametrize("value", ["not-a-session", "e30", "@@@", "a" * 3501])
def test_malformed_browser_session_is_ignored_and_cleared(tmp_path, value):
    app = create_app(
        Settings(database=tmp_path / "malformed.sqlite3"), Router, start_collector=False
    )
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, value, domain="testserver.local", path="/api")
        response = client.get("/api/status")
        assert response.json()["state"] == "unconfigured"
        assert "Max-Age=0" in response.headers["set-cookie"]
        assert value not in response.text


def test_environment_credentials_take_precedence_over_browser_session(tmp_path):
    settings = Settings(
        url="http://192.0.2.2",
        token="synthetic-environment",
        database=tmp_path / "environment.sqlite3",
    )
    with TestClient(create_app(settings, Router, start_collector=False)) as client:
        client.post("/api/config", json={"url": "192.0.2.1", "password": "synthetic-password"})
        cookie = client.cookies[COOKIE_NAME]
    with TestClient(create_app(settings, Router, start_collector=False)) as client:
        client.cookies.set(COOKIE_NAME, cookie, path="/api")
        assert client.get("/api/config").json()["url"] == settings.url
        assert client.app.state.collector.settings.token == settings.token


def test_matching_environment_address_can_resume_browser_session_without_credentials(tmp_path):
    settings = Settings(database=tmp_path / "address.sqlite3")
    with TestClient(create_app(settings, Router, start_collector=False)) as client:
        client.post("/api/config", json={"url": "192.0.2.1", "password": "synthetic-password"})
        cookie = client.cookies[COOKIE_NAME]
    with TestClient(
        create_app(replace(settings, url="192.0.2.1"), Router, start_collector=False)
    ) as client:
        client.cookies.set(COOKIE_NAME, cookie, path="/api")
        assert client.get("/api/config").json()["has_credentials"]
        assert client.app.state.collector.settings.token == "synthetic-authenticated-token"


def test_demo_connections_never_create_router_session_cookies(tmp_path):
    settings = Settings(database=tmp_path / "demo-cookie.sqlite3", demo=True)
    with TestClient(create_app(settings, start_collector=False)) as client:
        response = client.post(
            "/api/config",
            json={"url": "192.0.2.1", "password": "synthetic-demo", "remember_connection": True},
        )
        assert response.json()["status"] == "simulated"
        assert "set-cookie" not in response.headers
        assert COOKIE_NAME not in client.cookies


def test_https_session_cookie_has_secure_attribute(tmp_path):
    with TestClient(
        create_app(Settings(database=tmp_path / "https.sqlite3"), Router, start_collector=False),
        base_url="https://testserver",
    ) as client:
        response = client.post(
            "/api/config", json={"url": "192.0.2.1", "password": "synthetic-password"}
        )
        assert "; Secure" in response.headers["set-cookie"]


def test_expired_browser_session_reports_authentication_and_does_not_repeat_logins(tmp_path):
    settings = Settings(database=tmp_path / "expired-cookie.sqlite3")
    with TestClient(create_app(settings, Router, start_collector=False)) as client:
        client.post("/api/config", json={"url": "192.0.2.1", "password": "synthetic-password"})
        cookie = client.cookies[COOKIE_NAME]

    class ExpiredRouter(Router):
        async def get_devices(self):
            self.calls += 1
            raise CudyAuthError("synthetic-private-error")

        async def get_system_status(self):
            raise CudyAuthError("synthetic-private-error")

        async def get_interface_status(self, interface):
            raise CudyAuthError("synthetic-private-error")

    app = create_app(settings, ExpiredRouter, start_collector=False)
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, cookie, path="/api")
        client.get("/api/status")
        client.portal.call(app.state.collector.collect)
        for _ in range(3):
            status = client.get("/api/status")
            assert status.json()["state"] == "auth_required"
            assert "Session token expired" in status.json()["snapshot"]["connection_error"]
            assert "synthetic-private-error" not in status.text
        assert app.state.collector.client.calls == 1


def test_browser_sessions_on_different_monitor_ports_do_not_interfere(tmp_path):
    settings = Settings(database=tmp_path / "ports.sqlite3")
    with TestClient(
        create_app(settings, Router, start_collector=False), base_url="http://testserver:8001"
    ) as client:
        assert (
            client.post(
                "/api/config", json={"url": "192.0.2.1", "password": "synthetic-password"}
            ).status_code
            == 200
        )
        cookies = client.cookies
        assert f"{COOKIE_NAME}_8001" in cookies
    with TestClient(
        create_app(settings, Router, start_collector=False), base_url="http://testserver:8002"
    ) as client:
        client.cookies.update(cookies)
        assert client.get("/api/status").json()["state"] == "unconfigured"
        assert client.delete("/api/config/credentials").status_code == 200
        assert f"{COOKIE_NAME}_8001" in client.cookies
    with TestClient(
        create_app(settings, Router, start_collector=False), base_url="http://testserver:8001"
    ) as client:
        client.cookies.update(cookies)
        assert client.get("/api/config").json()["url"] == "http://192.0.2.1"
