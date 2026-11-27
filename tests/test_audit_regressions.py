"""Regression tests for sync/async parity, bug fixes, and branch coverage."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from zeroconf import ServiceStateChange

from cudypy import (
    AsyncCudyRouter,
    CudyAuthError,
    CudyDiscoveryError,
    CudyRouter,
    Device,
    EthernetPort,
    FirmwareRecord,
    InterfaceStatus,
    LanConfig,
    RateLimit,
    WirelessInterface,
)
from cudypy.core import AsyncCudyRouter as CoreAsyncCudyRouter


def run(coro):
    return asyncio.run(coro)


def test_core_package_exports_async_router():
    assert CoreAsyncCudyRouter is AsyncCudyRouter


@pytest.mark.parametrize("client_type", [CudyRouter, AsyncCudyRouter])
@pytest.mark.parametrize("bad_timeout", [True, False, 0, -1, float("inf"), float("nan"), "10"])
def test_constructor_rejects_boolean_and_invalid_timeouts(client_type, bad_timeout):
    with pytest.raises(ValueError, match="timeout"):
        client_type("http://192.0.2.1", auth_token="synthetic", timeout=bad_timeout)


@pytest.mark.parametrize("client_type", [CudyRouter, AsyncCudyRouter])
def test_constructor_exposes_timeout_attribute(client_type):
    router = client_type("http://192.0.2.1", auth_token="synthetic", timeout=15)
    assert router.timeout == 15
    if isinstance(router, CudyRouter):
        assert router.DEFAULT_REQUEST_TIMEOUT == 15
        router.close()
    else:
        run(router.close())


@pytest.mark.parametrize(
    "payload",
    [
        {"macaddr": "02:00:00:00:00:01", "ipaddr": "192.0.2.1", "iface": "mld0"},
        {"macaddr": "02:00:00:00:00:01", "ipaddr": "192.0.2.1", "interface": "mld0"},
    ],
)
def test_device_recognizes_wifi7_mlo_as_wifi(payload):
    device = Device.from_api_response(payload)
    assert device.connection_type == "wifi"


@pytest.mark.parametrize("bad_signal", [True, False, 1.5, "1.5", [], {}])
def test_device_signal_and_rssi_reject_bool_and_float(bad_signal):
    device = Device.from_api_response(
        {"macaddr": "02:00:00:00:00:01", "signal": bad_signal, "rssi": bad_signal}
    )
    assert device.signal_strength is None


def test_device_normalizes_firmware_false_hostname():
    device = Device.from_api_response({"macaddr": "02:00:00:00:00:01", "hostname": "false"})
    assert device.hostname is None


def test_device_uses_module_logger_not_root_logger(caplog):
    with caplog.at_level("WARNING"):
        Device.from_api_response({})
    assert any(record.name == "cudypy.models.device" for record in caplog.records)


def test_status_and_device_raw_are_deep_copies():
    nested = {"meta": {"nested": [1, 2]}}

    dev_src = {"macaddr": "02:00:00:00:00:01", **nested}
    dev = Device.from_api_response(dev_src)
    dev_src["meta"]["nested"].append(3)
    assert dev.raw["meta"]["nested"] == [1, 2]

    for factory in (
        InterfaceStatus.from_api_response,
        EthernetPort.from_api_response,
        LanConfig.from_api_response,
        RateLimit.from_api_response,
    ):
        src = {"meta": {"nested": [1]}}
        model = factory(src)
        src["meta"]["nested"].append(2)
        assert model.raw["meta"]["nested"] == [1]

    w_src = {"ssid": "Net", "meta": {"nested": [1]}}
    wifi = WirelessInterface.from_api_response("wlan00", w_src)
    w_src["meta"]["nested"].append(2)
    assert wifi.raw["meta"]["nested"] == [1]


def test_firmware_record_blocks_attribute_deletion():
    record = FirmwareRecord({"a": 1})
    with pytest.raises(AttributeError):
        del record._data


def test_lookup_helpers_validate_inputs_and_skip_empty_hostname():
    nameless = Device.from_api_response({"macaddr": "02:00:00:00:00:01", "ipaddr": "192.0.2.1"})
    named = Device.from_api_response(
        {"macaddr": "02:00:00:00:00:02", "ipaddr": "192.0.2.2", "hostname": "alpha"}
    )
    with CudyRouter("http://192.0.2.1", auth_token="synthetic") as router:
        with patch.object(router, "get_devices", return_value=[nameless, named]) as get_devs:
            assert router.get_device_by_hostname("") is None
            get_devs.assert_not_called()
            with pytest.raises(ValueError):
                router.get_device_by_mac(None)
            with pytest.raises(ValueError):
                router.get_device_by_mac("")
            with pytest.raises(ValueError):
                router.get_device_by_ip(None)
            with pytest.raises(ValueError):
                router.get_device_by_ip("   ")
            with pytest.raises(ValueError):
                router.get_device_by_hostname(None)
            get_devs.assert_not_called()
            assert router.get_device_by_hostname("ALPHA") == named


def test_sync_mdns_listener_handles_salt_empty_salt_and_errors():
    with CudyRouter("http://192.0.2.1", "password") as router:
        listener = router._CudyServiceListener(router)
        zc = Mock()

        # Non-matching IP is ignored
        zc.get_service_info.return_value = SimpleNamespace(
            parsed_addresses=lambda: ["192.0.2.99"],
            properties={b"salt": b"wrong-router"},
        )
        listener.add_service(zc, "_http._tcp.local.", "other.local.")
        assert router.salt is None
        assert not listener.wait_for_discovery(0)

        # Empty salt does not prematurely complete discovery
        zc.get_service_info.return_value = SimpleNamespace(
            parsed_addresses=lambda: ["192.0.2.1"],
            properties={b"salt": b""},
        )
        listener.update_service(zc, "_http._tcp.local.", "router.local.")
        assert router.salt is None
        assert not listener.wait_for_discovery(0)

        # Exception in get_service_info is caught and logged
        zc.get_service_info.side_effect = RuntimeError("mdns glitch")
        listener.add_service(zc, "_http._tcp.local.", "router.local.")
        assert router.salt is None
        listener.remove_service(zc, "_http._tcp.local.", "router.local.")

        # Valid salt sets event
        zc.get_service_info.side_effect = None
        zc.get_service_info.return_value = SimpleNamespace(
            parsed_addresses=lambda: ["192.0.2.1"],
            properties={b"salt": b"real-salt"},
        )
        listener.update_service(zc, "_http._tcp.local.", "router.local.")
        assert router.salt == "real-salt"
        assert listener.wait_for_discovery(0) is True


def test_async_retry_handles_concurrent_cleared_token_and_second_rejection():
    async def scenario():
        async with AsyncCudyRouter(
            "http://192.0.2.1", password="secret", auth_token="stale", salt="known"
        ) as router:
            # Simulate a concurrent failure clearing auth_token to None before lock acquisition.
            calls = []

            async def rpc_cleared(path, method, params=None, *, authenticated=False):
                calls.append((method, router.auth_token))
                if method == "system.info" and len(calls) == 1:
                    router.auth_token = None
                    raise CudyAuthError("expired", code=-32003)
                if method == "token":
                    return {"result": "challenge"}
                if method == "login":
                    return {"result": "fresh-session-token"}
                return {"result": {"model": "WR3000"}}

            with patch.object(router, "_rpc_request", side_effect=rpc_cleared):
                status = await router.get_system_info()
            assert status.model == "WR3000"
            assert router.auth_token == "fresh-session-token"
            assert calls[-1] == ("system.info", "fresh-session-token")

            # If the retried read is ALSO rejected, token is cleared and error is normalized.
            async def rpc_always_reject(path, method, params=None, *, authenticated=False):
                if method == "token":
                    return {"result": "challenge"}
                if method == "login":
                    return {"result": "second-session-token"}
                raise CudyAuthError("still rejected", code=-32003)

            with patch.object(router, "_rpc_request", side_effect=rpc_always_reject):
                with pytest.raises(CudyAuthError, match="supply a fresh token or password") as exc:
                    await router.get_system_info()
            assert exc.value.code == -32003
            assert router.auth_token is None

    run(scenario())


def test_async_empty_cookie_falls_back_to_body_token():
    from yarl import URL

    async def scenario():
        async with AsyncCudyRouter("http://192.0.2.1", password="secret", salt="known") as router:
            session = await router._get_session()

            async def rpc(path, method, params=None, *, authenticated=False):
                if method == "token":
                    return {"result": "challenge"}
                session.cookie_jar.update_cookies(
                    {"sysauth": ""}, response_url=URL("http://192.0.2.1")
                )
                return {"result": "body-session-token"}

            with patch.object(router, "_rpc_request", side_effect=rpc):
                assert await router.authenticate(raise_errors=True) is True
                assert router.auth_token == "body-session-token"

    run(scenario())


def test_async_mdns_ignores_inspect_errors_and_handles_timeout():
    class FailingZeroconf:
        zeroconf = object()
        closed = False

        async def async_get_service_info(self, type_, name, timeout):
            raise RuntimeError("transient mdns failure")

        async def async_close(self):
            self.closed = True

    class Browser:
        def __init__(self, zeroconf, type_, handlers):
            self.type_ = type_
            handlers[0](
                zeroconf=zeroconf,
                service_type=type_,
                name="router.local.",
                state_change=ServiceStateChange.Added,
            )

        async def async_cancel(self):
            return None

    async def scenario():
        router = AsyncCudyRouter("http://192.0.2.1", password="secret")
        router.DEFAULT_MDNS_TIMEOUT = 0.05
        zc = FailingZeroconf()
        with patch("zeroconf.asyncio.AsyncZeroconf", return_value=zc):
            with patch("zeroconf.asyncio.AsyncServiceBrowser", Browser):
                with pytest.raises(CudyDiscoveryError, match="timed out"):
                    await router._discover_salt("_custom._tcp.local.")
        assert zc.closed is True
        await router.close()

    run(scenario())


@pytest.mark.parametrize(
    "name,args,kwargs,result",
    [
        ("get_system_info", (), {}, {"model": "WR3000"}),
        ("get_network_status", ("wan",), {}, {"is_up": True}),
        ("get_ethernet_status", (), {}, [{"port": 1, "link": True}]),
        ("get_ethernet_ports", (), {}, [{"port": 1, "link": True}]),
        ("get_supported_features", (), {}, {"mesh": True}),
        ("get_mesh_clients", (), {}, []),
        ("get_traffic_stats", (), {}, {"rx": 1}),
        ("get_vpn_status", (), {}, {"up": False}),
        ("get_qos_config", (), {}, None),
        ("get_work_modes", (), {}, [{"mode": "router", "name": "Router"}]),
        ("get_wifi_schedule", (), {}, []),
        ("get_client_internet_schedule", ("020000000001",), {}, []),
        ("get_wifi_frequencies", (), {}, {"radio0": [1, 6, 11]}),
        ("get_wds_status", ("radio0",), {}, {"up": 1}),
        ("get_wps_status", (), {}, "idle"),
        ("get_online_interfaces", (), {}, ["wan"]),
        ("get_firmware_update_info", (), {}, []),
        ("get_firmware_check_status", ("000000000000",), {}, "done"),
        ("get_apply_status", (), {}, "idle"),
        ("get_client_traffic_page", (1,), {}, {"devlist": [{"macaddr": "02:00:00:00:00:01"}], "devcnt": 1}),
        ("get_mesh_device_page", ("node-1", 1), {}, {"devlist": [{}], "devcnt": 1}),
        ("get_vpn_connection_page", ("wireguard", 1), {}, {"connection_list": [{}], "total_cnt": 1}),
        ("get_ipv6_config", (), {}, {"enabled": "0"}),
        ("get_default_config", (), {}, {"ssid": "Cudy"}),
        ("get_ddns_config", (), {}, {"enabled": "0"}),
        ("get_connectivity_check_config", (), {}, {"enabled": "0"}),
        ("get_iptv_config", (), {}, {"iptv_mode": "bridge"}),
        ("get_easymesh_config", (), {}, {"disabled": "1"}),
        ("get_multi_ssid_interfaces", (), {}, ["wlan00"]),
        ("get_multi_ssid_config", ("wlan00",), {}, {"ssid": "Guest", "disabled": 0}),
        ("get_vpn_profiles", ("clients",), {}, {"clients": []}),
        ("get_vpn_client_config", ("cid",), {}, {"name": "c1"}),
        ("get_lan_config", (), {}, {"ipaddr": "192.168.10.1"}),
        ("get_dhcp_config", (), {}, {"lan": {"start": "100"}}),
        ("get_wireless_config", (), {}, {"wlan00": {"ssid": "Main"}}),
        ("get_wireless_interface", ("wlan00",), {}, {"wlan00": {"ssid": "Main"}}),
        ("get_cellular_data_config", ("4g",), {}, []),
        ("get_cellular_statistics", ("4g",), {}, {"cur_traffic": 0}),
        ("get_adshield_providers", (), {}, {"providers": ["adguard"]}),
        ("get_adshield_config", (), {}, {"enabled": "0"}),
        ("get_adshield_stats", ("adguard",), {}, {"blocked": 0}),
        ("get_client_info", ("020000000001",), {}, {"macaddr": "02:00:00:00:00:01"}),
        ("set_client_internet_blocked", ("020000000001", True), {"name": "Laptop"}, True),
        ("clear_client_rate_limit", ("020000000001",), {}, True),
    ],
)
def test_async_full_method_parity_with_sync(name, args, kwargs, result):
    with CudyRouter("http://192.0.2.1", auth_token="synthetic") as sync_router:
        with patch.object(sync_router, "call_api", return_value={"result": result}) as sync_call:
            sync_out = getattr(sync_router, name)(*args, **kwargs)

    async def scenario():
        async with AsyncCudyRouter("http://192.0.2.1", auth_token="synthetic") as async_router:
            with patch.object(
                async_router, "call_api", new_callable=AsyncMock, return_value={"result": result}
            ) as async_call:
                async_out = await getattr(async_router, name)(*args, **kwargs)
                return async_out, async_call.call_args_list

    async_out, async_calls = run(scenario())
    assert sync_out == async_out
    assert sync_call.call_args_list == async_calls


def test_async_device_filters_and_lookups():
    payload = {
        "devlist": [
            {
                "macaddr": "02:00:00:00:00:01",
                "ipaddr": "192.0.2.10",
                "hostname": "laptop",
                "iface": "mld0",
                "inactive": 5,
            },
            {
                "macaddr": "02:00:00:00:00:02",
                "ipaddr": "192.0.2.20",
                "hostname": "desktop",
                "iface": "eth",
                "inactive": 60,
            },
        ],
        "devcnt": 2,
    }

    async def scenario():
        async with AsyncCudyRouter("http://192.0.2.1", auth_token="synthetic") as router:
            with patch.object(
                router, "call_api", new_callable=AsyncMock, return_value={"result": payload}
            ):
                assert len(await router.get_online_devices()) == 1
                assert len(await router.get_wifi_devices()) == 1
                assert len(await router.get_ethernet_devices()) == 1
                assert (await router.get_device_by_mac("02-00-00-00-00-01")).hostname == "laptop"
                assert (await router.get_device_by_ip("192.0.2.20")).hostname == "desktop"
                assert (await router.get_device_by_hostname("LAPTOP")).ip_address == "192.0.2.10"
                assert await router.get_device_by_hostname("") is None
                with pytest.raises(ValueError):
                    await router.get_device_by_mac("")
                with pytest.raises(ValueError):
                    await router.get_device_by_ip("")
                with pytest.raises(ValueError):
                    await router.get_device_by_hostname(None)

    run(scenario())
