"""Native asyncio transport for the local Cudy app RPC interface."""

import asyncio
import json
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar

from zeroconf import ServiceStateChange

from ..exceptions.api_exceptions import (
    CudyAPIError,
    CudyAuthError,
    CudyDiscoveryError,
)
from ..models.device import Device
from ..models.records import (
    AccessPoint,
    ClientName,
    ClientTraffic,
    Configuration,
    ConfigurationSections,
    FirmwareRecord,
    ParentalGroup,
    ProviderCatalog,
    ResponsePage,
    ResponseValue,
    WdsStatus,
    WorkMode,
    deserialize,
)
from ..models.status import (
    EthernetPort,
    InterfaceStatus,
    LanConfig,
    RateLimit,
    SystemStatus,
    WirelessInterface,
)
from ._common import (
    API_PATH,
    AUTH_PATH,
    DEFAULT_MDNS_TIMEOUT,
    DEFAULT_REQUEST_TIMEOUT,
    READ_METHODS,
    compute_auth_digest,
    convert_model,
    extract_auth_token,
    find_device_by_hostname,
    find_device_by_ip,
    find_device_by_mac,
    format_rate_limit_mbps,
    normalize_client_mac,
    normalize_lookup_mac,
    page_bounds,
    parse_devices,
    parse_ethernet_ports,
    parse_interface_status,
    parse_lan_config,
    parse_optional_device,
    parse_optional_rate_limit,
    parse_system_status,
    parse_wireless_interface,
    validate_call_api_args,
    validate_challenge,
    validate_client_block_args,
    validate_client_name_args,
    validate_devices_page,
    validate_init_args,
    validate_list_result,
    validate_nonempty_text,
    validate_object_result,
    validate_optional_firmware_object,
    validate_page_result,
    validate_rpc_envelope,
    validate_string_list,
    validate_string_or_none,
    validate_wifi_config_payload,
)
from .router import logger

T = TypeVar("T", bound=FirmwareRecord)
R = TypeVar("R")

aiohttp: Any
_URL: Any
try:
    import aiohttp as _aiohttp
    from yarl import URL as _YarlURL

    aiohttp = _aiohttp
    _URL = _YarlURL
except ImportError:  # The synchronous package remains usable without the async extra.
    aiohttp = None
    _URL = None


class AsyncCudyRouter:
    """Async local RPC client. One instance owns one aiohttp session and router token."""

    AUTH_PATH = AUTH_PATH
    API_PATH = API_PATH
    READ_METHODS = READ_METHODS
    DEFAULT_MDNS_TIMEOUT = DEFAULT_MDNS_TIMEOUT
    DEFAULT_REQUEST_TIMEOUT: float = DEFAULT_REQUEST_TIMEOUT

    def __init__(
        self,
        base_url: str,
        password: Optional[str] = None,
        *,
        auth_token: Optional[str] = None,
        salt: Optional[str] = None,
        timeout: float = 10,
    ):
        if aiohttp is None:
            raise ImportError("AsyncCudyRouter requires aiohttp; install cudypy[async]")
        normalized_url, hostname = validate_init_args(
            base_url, password, auth_token, salt, timeout
        )
        self.base_url = normalized_url
        self.router_ip = hostname
        self._password = password
        self.auth_token = auth_token
        self.salt = salt
        self.timeout = timeout
        self._session: Any = None
        self._auth_lock = asyncio.Lock()
        self._closed = False

    async def __aenter__(self) -> "AsyncCudyRouter":
        await self._get_session()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()

    async def _get_session(self) -> Any:
        if self._closed:
            raise CudyAPIError("Router session is closed")
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                cookie_jar=aiohttp.CookieJar(unsafe=True),
                trust_env=False,
                headers={"Connection": "close", "User-Agent": "CudyPy Client"},
            )
        return self._session

    async def close(self) -> None:
        """Close the HTTP session and discard local credentials."""
        if not self._closed:
            self._closed = True
            if self._session is not None:
                await self._session.close()
            self._session = None
            self.auth_token = None
            self._password = None

    async def _discover_salt(self, service_type: str = "_http._tcp.local.") -> None:
        if self.salt:
            return
        from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

        found = asyncio.Event()
        tasks: set[asyncio.Task[None]] = set()
        azc = AsyncZeroconf()

        async def inspect_service(type_: str, name: str) -> None:
            try:
                info = await azc.async_get_service_info(type_, name, timeout=1000)
                if info and self.router_ip in info.parsed_addresses():
                    raw_salt = info.properties.get(b"salt")
                    if raw_salt:
                        decoded = raw_salt.decode("utf-8")
                        if decoded:
                            self.salt = decoded
                            found.set()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("mDNS: Error processing service info: %s", exc)

        def on_change(
            zeroconf: Any, service_type: str, name: str, state_change: ServiceStateChange
        ) -> None:
            if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
                task = asyncio.create_task(inspect_service(service_type, name))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

        browser = AsyncServiceBrowser(azc.zeroconf, service_type, handlers=[on_change])
        try:
            await asyncio.wait_for(found.wait(), self.DEFAULT_MDNS_TIMEOUT)
            if not self.salt:
                raise CudyDiscoveryError("mDNS discovery completed but 'salt' was not found")
        except asyncio.TimeoutError:
            raise CudyDiscoveryError("mDNS discovery timed out") from None
        except CudyDiscoveryError:
            raise
        except Exception as exc:
            raise CudyDiscoveryError(f"mDNS discovery failed: {exc}") from exc
        finally:
            await browser.async_cancel()
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await azc.async_close()

    async def _rpc_request(
        self,
        path: str,
        method: str,
        params: Optional[List[Any]] = None,
        *,
        authenticated: bool = False,
    ) -> Dict[str, Any]:
        session = await self._get_session()
        payload = {"method": method, "params": params if params is not None else []}
        query = {"auth": self.auth_token} if authenticated else None
        try:
            async with session.post(
                self.base_url + path, json=payload, params=query, allow_redirects=False
            ) as response:
                if response.status in (401, 403):
                    raise CudyAuthError("Router rejected authentication")
                if 300 <= response.status < 400:
                    raise CudyAPIError("Router returned an unexpected redirect")
                if response.status >= 400:
                    raise CudyAPIError("Router HTTP request failed")
                data = await response.json(content_type=None)
        except asyncio.TimeoutError:
            raise CudyAPIError("Router request timed out; it was not retried") from None
        except (aiohttp.ClientError, OSError, ValueError, json.JSONDecodeError):
            raise CudyAPIError("Router HTTP request failed or returned invalid JSON") from None
        return validate_rpc_envelope(data)

    async def _authenticate_locked(self, *, raise_errors: bool = False) -> bool:
        try:
            await self._discover_salt()
            assert self._password is not None and self.salt is not None
            challenge = validate_challenge(
                (await self._rpc_request(self.AUTH_PATH, "token")).get("result")
            )
            digest = compute_auth_digest(self._password, self.salt, challenge)
            self.auth_token = None
            session = await self._get_session()
            session.cookie_jar.clear()
            try:
                result = (await self._rpc_request(self.AUTH_PATH, "login", ["admin", digest]))[
                    "result"
                ]
            except CudyAuthError as error:
                raise CudyAuthError(
                    "Password login rejected; check the router password and login salt",
                    code=error.code,
                ) from None
            cookies = session.cookie_jar.filter_cookies(_URL(self.base_url))
            sysauth = cookies.get("sysauth")
            stok = cookies.get("stok")
            self.auth_token = extract_auth_token(
                (
                    sysauth.value if sysauth is not None else None,
                    stok.value if stok is not None else None,
                ),
                result,
            )
            return True
        except (CudyAPIError, CudyDiscoveryError):
            self.auth_token = None
            if self._session is not None:
                self._session.cookie_jar.clear()
            if raise_errors:
                raise
            return False

    async def authenticate(self, force: bool = False, *, raise_errors: bool = False) -> bool:
        """Log in; return False on failure, or raise its cause with raise_errors=True."""
        if self._closed:
            raise CudyAPIError("Router session is closed")
        async with self._auth_lock:
            if self.auth_token and not force:
                return True
            if not self._password:
                raise CudyAuthError("A fresh token or password is required to authenticate")
            return await self._authenticate_locked(raise_errors=raise_errors)

    async def call_api(
        self, method: str, params: Optional[List[Any]] = None, retry_auth: bool = True
    ) -> Dict[str, Any]:
        """Return the full RPC envelope. Custom methods may mutate router state."""
        if self._closed:
            raise CudyAPIError("Router session is closed")
        validate_call_api_args(method, params)
        if not self.auth_token and not await self.authenticate(raise_errors=True):
            raise CudyAuthError("Authentication required but failed")
        token_used = self.auth_token
        try:
            return await self._rpc_request(self.API_PATH, method, params, authenticated=True)
        except CudyAuthError as error:
            if not (retry_auth and self._password and method in self.READ_METHODS):
                if self.auth_token == token_used:
                    self.auth_token = None
                    session = await self._get_session()
                    session.cookie_jar.clear()
                raise CudyAuthError(
                    "Authentication rejected; supply a fresh token or password", code=error.code
                ) from None
            async with self._auth_lock:
                if self.auth_token is None or self.auth_token == token_used:
                    self.auth_token = None
                    session = await self._get_session()
                    session.cookie_jar.clear()
                    if not await self._authenticate_locked(raise_errors=True):
                        raise CudyAuthError("Authentication required but failed") from None
                retried_token = self.auth_token
            try:
                return await self._rpc_request(self.API_PATH, method, params, authenticated=True)
            except CudyAuthError as retry_error:
                if self.auth_token == retried_token:
                    self.auth_token = None
                    session = await self._get_session()
                    session.cookie_jar.clear()
                raise CudyAuthError(
                    "Authentication rejected; supply a fresh token or password",
                    code=retry_error.code,
                ) from None

    @staticmethod
    def _client_mac(mac: str) -> str:
        return normalize_client_mac(mac)

    @staticmethod
    def _cellular_interface(interface: str) -> List[str]:
        return [validate_nonempty_text(interface, "interface must be a nonempty string")]

    @staticmethod
    def _rate_limit_text(value: Any) -> str:
        return format_rate_limit_mbps(value)

    @staticmethod
    def _convert(value: Any, factory: Callable[[Any], R]) -> R:
        return convert_model(value, factory)

    async def _record(self, model: Type[T], reader: str, *args: Any) -> T:
        return self._convert(await getattr(self, reader)(*args), model)

    async def _optional(self, model: Type[T], reader: str, *args: Any) -> Optional[T]:
        value = await getattr(self, reader)(*args)
        return None if value is None else self._convert(value, model)

    async def _records(self, model: Type[T], reader: str, *args: Any) -> List[T]:
        return [self._convert(value, model) for value in await getattr(self, reader)(*args)]

    async def _read_list(
        self, method: str, params: Optional[List[Any]] = None
    ) -> List[Dict[str, Any]]:
        return validate_list_result(method, (await self.call_api(method, params))["result"])

    async def _read_object(self, method: str, params: Optional[List[Any]] = None) -> Dict[str, Any]:
        return validate_object_result(method, (await self.call_api(method, params))["result"])

    async def _read_config(self, sections: List[str]) -> Dict[str, Any]:
        return await self._read_object("conf.get_all", sections)

    async def _read_optional_firmware_object(self, method: str) -> Optional[Dict[str, Any]]:
        return validate_optional_firmware_object(method, (await self.call_api(method))["result"])

    async def get_devices(self) -> List[Device]:
        """Return parsed clients; malformed responses raise CudyAPIError."""
        response = await self.call_api("devices.get_devlist_ex")
        records: List[Any] = []
        expected_count: Optional[int] = None
        while True:
            expected_count, next_range = validate_devices_page(response, expected_count, records)
            if next_range is None:
                break
            response = await self.call_api("devices.get_devlist_ex", next_range)
        return parse_devices(records)

    async def _read_supported_features(self) -> Any:
        """Return firmware feature declarations without guessing model capabilities."""
        return (await self.call_api("feature.supported"))["result"]

    async def _read_ethernet_status(self) -> Any:
        """Return raw Ethernet port status."""
        return (await self.call_api("eth.getstatus"))["result"]

    async def _read_mesh_clients(self) -> Any:
        """Return raw mesh client data; availability depends on firmware and mode."""
        return (await self.call_api("mesh.get_clients"))["result"]

    async def _read_traffic_stats(self) -> Any:
        """Return raw network traffic statistics."""
        return (await self.call_api("net.traffic_stat"))["result"]

    async def _read_client_names(self) -> List[Dict[str, Any]]:
        """Read raw named-client records; null means no records."""
        return await self._read_list("devices.get_name")

    async def _read_firmware_update_info(self) -> Optional[Dict[str, Any]]:
        """Read available firmware metadata; do not initiate an update check."""
        return await self._read_optional_firmware_object("system.upgrade_fwinfo")

    async def get_firmware_check_status(self, device_id: str) -> Optional[str]:
        """Read an existing firmware-check state once for a known target ID."""
        validate_nonempty_text(device_id, "device_id must be a nonempty string")
        return validate_string_or_none(
            (await self.call_api("system.upgrade_checkstatus", [device_id]))["result"],
            "Firmware check status must be a string or null",
        )

    async def get_apply_status(self) -> Optional[str]:
        """Read configuration-application state once; never apply or poll changes."""
        return validate_string_or_none(
            (await self.call_api("apply_status"))["result"],
            "Apply status must be a string or null",
        )

    async def _read_client_traffic_page(self, page: int = 1) -> Dict[str, Any]:
        """Read one traffic page of up to 100 clients, retaining raw metadata."""
        bounds = page_bounds(page)
        result = (await self.call_api("devices.traffic_stat", bounds))["result"]
        return validate_page_result(
            result,
            "devlist",
            "devcnt",
            "Client traffic page must contain a devlist array",
            "Client traffic count must be a nonnegative integer",
        )

    async def _read_wifi_frequencies(self) -> Dict[str, Any]:
        """Read raw per-interface frequency information without scanning."""
        return await self._read_object("wifi.get_freqlist")

    async def _read_wifi_scan_results(
        self, interface: Optional[str] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """Read existing AP results once; never trigger or wait for a scan."""
        if interface is not None:
            validate_nonempty_text(interface, "interface must be a nonempty string")
        result = (await self.call_api("wifi.get_aplist", [] if interface is None else [interface]))[
            "result"
        ]
        if result is not None and (
            not isinstance(result, list) or not all(isinstance(item, dict) for item in result)
        ):
            raise CudyAPIError("Wi-Fi scan results must be an array of objects or null")
        return result

    async def get_ethernet_ports(self) -> List[EthernetPort]:
        """Read typed port status, normalizing firmware auto/autoneg variants."""
        return parse_ethernet_ports(await self._read_ethernet_status())

    async def _read_work_modes(self) -> List[Dict[str, Any]]:
        """Return available mode/name entries, not the currently selected mode."""
        return await self._read_list("conf.get_workmodes")

    async def _read_wifi_schedule(self) -> List[Dict[str, Any]]:
        """Read Wi-Fi schedules without modifying them; null means no entries."""
        return await self._read_list("wifi.get_schedule")

    async def _read_wds_status(self, interface: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Read WDS status, optionally for one interface; null stays unknown/absent."""
        if interface is not None:
            validate_nonempty_text(interface, "interface must be a nonempty string")
        result = (await self.call_api("wifi.get_wds_status", [interface] if interface else []))[
            "result"
        ]
        if result is not None and not isinstance(result, dict):
            raise CudyAPIError("WDS status must be an object or null")
        return result

    async def get_wps_status(self) -> Optional[str]:
        """Read the firmware WPS state string; this does not start WPS."""
        return validate_string_or_none(
            (await self.call_api("wifi.get_wps_status"))["result"],
            "WPS status must be a string or null",
        )

    async def _read_vpn_status(self) -> Any:
        """Read firmware-specific VPN status; older firmware may reject the method."""
        return (await self.call_api("vpn.get_status"))["result"]

    async def get_online_interfaces(self) -> List[str]:
        """Read firmware-reported online interface names, without a reachability test."""
        return validate_string_list(
            (await self.call_api("net.online_interfaces"))["result"],
            "Online interfaces must be an array of strings",
        )

    async def _read_vpn_profiles(self, category: str = "clients") -> Dict[str, Any]:
        """Read a VPN configuration category, preserving its outer object."""
        validate_nonempty_text(category, "category must be a nonempty string")
        return await self._read_object("vpn.get_conf", [category])

    async def _read_vpn_client_config(self, client_id: str) -> Dict[str, Any]:
        """Read a known VPN client profile; retain the firmware response wrapper."""
        validate_nonempty_text(client_id, "client_id must be a nonempty string")
        return await self._read_object("vpn.get_conf", ["clients", client_id])

    async def _read_vpn_connection_page(self, vpn_type: str, page: int = 1) -> Dict[str, Any]:
        """Read one connection page of up to 100 entries; not historical usage."""
        validate_nonempty_text(vpn_type, "vpn_type must be a nonempty string")
        bounds = page_bounds(page)
        result = await self._read_object("vpn.get_connection", [vpn_type, *bounds])
        return validate_page_result(
            result,
            "connection_list",
            "total_cnt",
            "VPN connection page must contain a connection_list array",
            "VPN connection count must be a nonnegative integer",
        )

    async def _read_vpn_config(self) -> Dict[str, Any]:
        """Read VPN enabled/policy/protocol configuration; may contain private fields."""
        return await self._read_config(["vpn", "config"])

    async def _read_mesh_device_page(self, node_id: str, page: int = 1) -> Dict[str, Any]:
        """Read a mesh node's client page (up to 100), retaining devcnt metadata."""
        validate_nonempty_text(node_id, "node_id must be nonempty text")
        bounds = page_bounds(page)
        result = (await self.call_api("mesh.get_devices", [node_id, *bounds]))["result"]
        return validate_page_result(
            result,
            "devlist",
            "devcnt",
            "Mesh client page must contain a devlist array",
            "Mesh client count must be a nonnegative integer",
        )

    async def get_system_status(self) -> SystemStatus:
        """Read a system snapshot; alias of get_system_info."""
        return parse_system_status(await self._read_system_info())

    async def get_interface_status(self, interface: str = "wan") -> InterfaceStatus:
        """Read an interface snapshot; alias of get_network_status."""
        return parse_interface_status(await self._read_network_status(interface))

    async def _read_system_config(self) -> Dict[str, Any]:
        """Read system settings, not runtime system status; preserve raw fields."""
        return await self._read_object("conf.get_system")

    async def _read_ipv6_config(self) -> Dict[str, Any]:
        """Read IPv6 settings without testing connectivity or changing interfaces."""
        return await self._read_object("conf.get_ipv6")

    async def _read_default_config(self) -> Dict[str, Any]:
        """Read firmware defaults without restoring them; may contain credentials."""
        return await self._read_object("conf.get_defaults")

    async def _read_ddns_config(self) -> Dict[str, Any]:
        """Read DDNS settings; may include account credentials. Do not log them."""
        return await self._read_object("conf.get_ddns")

    async def _read_connectivity_check_config(self) -> Dict[str, Any]:
        """Read configured connectivity-check targets; does not run a check."""
        return await self._read_object("conf.get_pingcheck")

    async def _read_auto_reboot_config(self) -> Optional[Dict[str, Any]]:
        """Read reboot settings; empty-array responses become None (unavailable)."""
        return await self._read_optional_firmware_object("conf.get_autoreboot")

    async def _read_qos_config(self) -> Any:
        """Read firmware-defined QoS JSON; preserve null and all result shapes."""
        return (await self.call_api("conf.get_qos"))["result"]

    async def _read_iptv_config(self) -> Dict[str, Any]:
        """Read IPTV settings and available profiles without applying a profile."""
        return await self._read_object("iptv.get_conf")

    async def _read_cellular_status(self, interface: str) -> Dict[str, Any]:
        """Read raw modem status for a known interface; may contain SIM identifiers."""
        return await self._read_object("cellular.getstatus", self._cellular_interface(interface))

    async def _read_cellular_data_config(self, interface: str) -> List[Dict[str, Any]]:
        """Read raw data-plan settings as a list; null becomes no entries."""
        return await self._read_list("cellular.get_data", self._cellular_interface(interface))

    async def _read_cellular_statistics(self, interface: str) -> Dict[str, Any]:
        """Read native cellular statistics without clearing or converting counters."""
        return await self._read_object(
            "cellular.get_statistics", self._cellular_interface(interface)
        )

    async def _read_adshield_providers(self) -> Dict[str, Any]:
        """Read the raw provider-catalog object, retaining its providers field."""
        return await self._read_object("adshield.get_providers")

    async def _read_adshield_config(self) -> Dict[str, Any]:
        """Read ad-blocking settings; may contain account credentials. Do not log."""
        return await self._read_object("adshield.get_conf")

    async def _read_adshield_provider(self, method: str, provider: str) -> Dict[str, Any]:
        validate_nonempty_text(provider, "provider must be a nonempty string")
        result = (await self.call_api(method, [provider], retry_auth=False))["result"]
        return validate_object_result(method, result)

    async def _read_adshield_status(self, provider: str) -> Dict[str, Any]:
        """Read provider status once, retaining nested provider error codes."""
        return await self._read_adshield_provider("adshield.get_status", provider)

    async def _read_adshield_stats(self, provider: str) -> Dict[str, Any]:
        """Read raw provider statistics once; do not infer periods or reset counts."""
        return await self._read_adshield_provider("adshield.get_stats", provider)

    async def _read_easymesh_config(self) -> Dict[str, Any]:
        """Read EasyMesh settings, not topology; never initiate enrollment."""
        return await self._read_object("easymesh.get_conf")

    async def get_multi_ssid_interfaces(self) -> List[str]:
        """Read firmware multi-SSID section identifiers; null means no entries."""
        return validate_string_list(
            (await self.call_api("multi_ssid.get_all_multi_ssid_iface"))["result"],
            "Multi-SSID interfaces must be an array of strings",
        )

    async def _read_multi_ssid_config(self, section: str) -> Optional[Dict[str, Any]]:
        """Read one known multi-SSID section; null remains absent/unknown."""
        validate_nonempty_text(section, "section must be a nonempty string")
        result = (await self.call_api("multi_ssid.get_conf", ["wireless", section]))["result"]
        if result is not None and not isinstance(result, dict):
            raise CudyAPIError("Multi-SSID configuration must be an object or null")
        return result

    async def _read_parental_control_config(
        self, group: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Read raw parental groups, optionally selecting one by its name."""
        if group is not None:
            validate_nonempty_text(group, "group must be a nonempty string")
        return await self._read_list("parental_control.get_conf", [] if group is None else [group])

    async def get_lan_config(self) -> LanConfig:
        """Read configured LAN fields; this is not live interface status."""
        return parse_lan_config(await self._read_config(["network", "lan"]))

    async def _read_dhcp_config(self) -> Dict[str, Any]:
        """Read DHCP sections verbatim, including firmware-specific entries."""
        return await self._read_config(["dhcp"])

    async def _read_wireless_config(self) -> Dict[str, Any]:
        """Read wireless sections, including credentials when firmware returns them."""
        return await self._read_config(["wireless"])

    async def get_wireless_interface(self, section: str) -> Optional[WirelessInterface]:
        """Read one selected wireless section; absent sections return None."""
        validate_nonempty_text(section, "section must be nonempty text")
        return parse_wireless_interface(section, await self._read_wireless_config())

    async def set_wifi_config(self, config: Dict[str, Any]) -> Any:
        """Submit a firmware-specific Wi-Fi configuration object; never replay."""
        snapshot = validate_wifi_config_payload(config)
        return (await self.call_api("wifi.set_conf", [snapshot], retry_auth=False))["result"]

    async def get_client_info(self, mac: str) -> Optional[Device]:
        """Read one client's details directly, without downloading the full list."""
        result = (await self.call_api("devices.get_devinfo", [self._client_mac(mac)]))["result"]
        return parse_optional_device(result)

    async def get_client_rate_limit(self, mac: str) -> Optional[RateLimit]:
        """Read a client's configured Mbps limits; null means no configuration."""
        result = (await self.call_api("conf.get_rate_limit", [self._client_mac(mac)]))["result"]
        return parse_optional_rate_limit(result)

    async def _read_client_internet_schedule(self, mac: str) -> List[Dict[str, Any]]:
        """Read per-client schedules; unsupported firmware raises an RPC error."""
        return await self._read_list("conf.get_internet_schedule", [self._client_mac(mac)])

    async def set_client_name(
        self, mac: str, name: str, *, device_type: str = "other", brand: str = "undefined"
    ) -> Any:
        """Change client name and metadata. Defaults reset type/brand to app defaults."""
        params = validate_client_name_args(mac, name, device_type, brand)
        return (await self.call_api("devices.set_name", params, retry_auth=False))["result"]

    async def set_client_internet_blocked(self, mac: str, blocked: bool, *, name: str = "") -> Any:
        """Block/unblock a client's Internet access (a configuration write)."""
        params = validate_client_block_args(mac, blocked, name)
        return (await self.call_api("devices.internet_block", params, retry_auth=False))["result"]

    async def set_client_rate_limit(self, mac: str, *, download_mbps: Any, upload_mbps: Any) -> Any:
        """Write both Mbps limits, with up to three decimal places; never replay."""
        normalized_mac = self._client_mac(mac)
        limits = {
            "ddrate": self._rate_limit_text(download_mbps),
            "uurate": self._rate_limit_text(upload_mbps),
        }
        return (
            await self.call_api("devices.rate_limit", [normalized_mac, limits], retry_auth=False)
        )["result"]

    async def clear_client_rate_limit(self, mac: str) -> Any:
        """Remove the client's rate-limit configuration; never automatically replay."""
        return (
            await self.call_api("devices.rate_limit", [self._client_mac(mac)], retry_auth=False)
        )["result"]

    async def get_online_devices(self) -> List[Device]:
        """Get clients passing the legacy inactivity-below-30 heuristic."""
        return [device for device in await self.get_devices() if device.is_online is True]

    async def get_wifi_devices(self) -> List[Device]:
        """Get list of devices connected via WiFi."""
        return [device for device in await self.get_devices() if device.connection_type == "wifi"]

    async def get_ethernet_devices(self) -> List[Device]:
        """Get list of devices connected via Ethernet."""
        return [
            device for device in await self.get_devices() if device.connection_type == "ethernet"
        ]

    async def get_device_by_mac(self, mac: str) -> Optional[Device]:
        """Find a device by its MAC address."""
        normalize_lookup_mac(mac)
        return find_device_by_mac(await self.get_devices(), mac)

    async def get_device_by_ip(self, ip: str) -> Optional[Device]:
        """Find a device by its IP address."""
        validate_nonempty_text(ip, "IP address must be a nonempty string")
        return find_device_by_ip(await self.get_devices(), ip)

    async def get_device_by_hostname(
        self, hostname: str, case_sensitive: bool = False
    ) -> Optional[Device]:
        """Find a device by its hostname."""
        if not isinstance(hostname, str):
            raise ValueError("hostname must be a string")
        if not hostname:
            return None
        return find_device_by_hostname(
            await self.get_devices(), hostname, case_sensitive=case_sensitive
        )

    async def _read_system_info(self) -> Dict[str, Any]:
        """Get router system information."""
        response = await self.call_api("system.info")
        if not isinstance(response["result"], dict):
            raise CudyAPIError("System information must be an object")
        return response["result"]

    async def _read_network_status(self, interface: str = "wan") -> Dict[str, Any]:
        """Get network interface status."""
        validate_nonempty_text(interface, "interface must be a nonempty string")
        response = await self.call_api("net.iface_status", [interface])
        if not isinstance(response["result"], dict):
            raise CudyAPIError("Network status must be an object")
        return response["result"]

    async def reboot(self) -> bool:
        """Reboot the router."""
        logger.warning("Initiating router reboot")
        response = await self.call_api("system.reboot", retry_auth=False)
        return bool(response.get("result"))

    async def get_system_info(self) -> SystemStatus:
        """Read SystemStatus; see the model reference for fields and limits."""
        return await self.get_system_status()

    async def get_network_status(self, interface: str = "wan") -> InterfaceStatus:
        """Read InterfaceStatus; see the model reference for fields and limits."""
        return await self.get_interface_status(interface)

    async def get_ethernet_status(self) -> List[EthernetPort]:
        """Read List[EthernetPort]; see the model reference for fields and limits."""
        return await self.get_ethernet_ports()

    async def get_supported_features(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(await self._read_supported_features(), deserialize)

    async def get_mesh_clients(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(await self._read_mesh_clients(), deserialize)

    async def get_traffic_stats(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(await self._read_traffic_stats(), deserialize)

    async def get_vpn_status(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(await self._read_vpn_status(), deserialize)

    async def get_qos_config(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(await self._read_qos_config(), deserialize)

    async def get_client_names(self) -> List[ClientName]:
        """Read List[ClientName]; see the model reference for fields and limits."""
        return await self._records(ClientName, "_read_client_names")

    async def get_work_modes(self) -> List[WorkMode]:
        """Read List[WorkMode]; see the model reference for fields and limits."""
        return await self._records(WorkMode, "_read_work_modes")

    async def get_wifi_schedule(self) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return await self._records(Configuration, "_read_wifi_schedule")

    async def get_client_internet_schedule(self, mac: str) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return await self._records(Configuration, "_read_client_internet_schedule", mac)

    async def get_wifi_frequencies(self) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return await self._record(FirmwareRecord, "_read_wifi_frequencies")

    async def get_wifi_scan_results(
        self, interface: Optional[str] = None
    ) -> Optional[List[AccessPoint]]:
        """Read Optional[List[AccessPoint]]; see the model reference for fields and limits."""
        values = await self._read_wifi_scan_results(interface)
        return None if values is None else [self._convert(value, AccessPoint) for value in values]

    async def get_wds_status(self, interface: Optional[str] = None) -> Optional[WdsStatus]:
        """Read Optional[WdsStatus]; see the model reference for fields and limits."""
        return await self._optional(WdsStatus, "_read_wds_status", interface)

    async def get_firmware_update_info(self) -> Optional[FirmwareRecord]:
        """Read Optional[FirmwareRecord]; see the model reference for fields and limits."""
        return await self._optional(FirmwareRecord, "_read_firmware_update_info")

    async def get_client_traffic_page(self, page: int = 1) -> ResponsePage[ClientTraffic]:
        """Read ResponsePage[ClientTraffic]; see the model reference for fields and limits."""
        data = await self._read_client_traffic_page(page)
        return self._convert(
            data, lambda value: ResponsePage(value, "devlist", "devcnt", ClientTraffic)
        )

    async def get_mesh_device_page(
        self, node_id: str, page: int = 1
    ) -> ResponsePage[FirmwareRecord]:
        """Read ResponsePage[FirmwareRecord]; see the model reference for fields and limits."""
        data = await self._read_mesh_device_page(node_id, page)
        return self._convert(
            data, lambda value: ResponsePage(value, "devlist", "devcnt", FirmwareRecord)
        )

    async def get_vpn_connection_page(
        self, vpn_type: str, page: int = 1
    ) -> ResponsePage[FirmwareRecord]:
        """Read ResponsePage[FirmwareRecord]; see the model reference for fields and limits."""
        data = await self._read_vpn_connection_page(vpn_type, page)
        return self._convert(
            data, lambda value: ResponsePage(value, "connection_list", "total_cnt", FirmwareRecord)
        )

    async def get_system_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_system_config")

    async def get_ipv6_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_ipv6_config")

    async def get_default_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_default_config")

    async def get_ddns_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_ddns_config")

    async def get_connectivity_check_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_connectivity_check_config")

    async def get_auto_reboot_config(self) -> Optional[Configuration]:
        """Read Optional[Configuration]; see the model reference for fields and limits."""
        return await self._optional(Configuration, "_read_auto_reboot_config")

    async def get_iptv_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_iptv_config")

    async def get_easymesh_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_easymesh_config")

    async def get_multi_ssid_config(self, section: str) -> Optional[WirelessInterface]:
        """Read Optional[WirelessInterface]; see the model reference for fields and limits."""
        value = await self._read_multi_ssid_config(section)
        return (
            None
            if value is None
            else self._convert(
                value, lambda data: WirelessInterface.from_api_response(section, data)
            )
        )

    async def get_parental_control_config(self, group: Optional[str] = None) -> List[ParentalGroup]:
        """Read List[ParentalGroup]; see the model reference for fields and limits."""
        return await self._records(ParentalGroup, "_read_parental_control_config", group)

    async def get_vpn_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_vpn_config")

    async def get_vpn_profiles(self, category: str = "clients") -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_vpn_profiles", category)

    async def get_vpn_client_config(self, client_id: str) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_vpn_client_config", client_id)

    async def get_dhcp_config(self) -> ConfigurationSections:
        """Read ConfigurationSections; see the model reference for fields and limits."""
        return await self._record(ConfigurationSections, "_read_dhcp_config")

    async def get_wireless_config(self) -> ConfigurationSections:
        """Read ConfigurationSections; see the model reference for fields and limits."""
        return await self._record(ConfigurationSections, "_read_wireless_config")

    async def get_cellular_status(self, interface: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return await self._record(FirmwareRecord, "_read_cellular_status", interface)

    async def get_cellular_data_config(self, interface: str) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return await self._records(Configuration, "_read_cellular_data_config", interface)

    async def get_cellular_statistics(self, interface: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return await self._record(FirmwareRecord, "_read_cellular_statistics", interface)

    async def get_adshield_providers(self) -> ProviderCatalog:
        """Read ProviderCatalog; see the model reference for fields and limits."""
        return await self._record(ProviderCatalog, "_read_adshield_providers")

    async def get_adshield_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return await self._record(Configuration, "_read_adshield_config")

    async def get_adshield_status(self, provider: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return await self._record(FirmwareRecord, "_read_adshield_status", provider)

    async def get_adshield_stats(self, provider: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return await self._record(FirmwareRecord, "_read_adshield_stats", provider)
