"""Core router implementation for interacting with Cudy routers."""

import logging
import threading
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar
from urllib.parse import urlparse

import requests
from zeroconf import ServiceBrowser, ServiceListener, Zeroconf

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

T = TypeVar("T", bound=FirmwareRecord)
R = TypeVar("R")

# Libraries must not change the application's logging configuration.
logger = logging.getLogger(__name__)


class CudyRouter:
    """Main class for interacting with a Cudy router's local API."""

    AUTH_PATH = AUTH_PATH
    API_PATH = API_PATH
    DEFAULT_MDNS_TIMEOUT = DEFAULT_MDNS_TIMEOUT
    DEFAULT_REQUEST_TIMEOUT: float = DEFAULT_REQUEST_TIMEOUT
    READ_METHODS = READ_METHODS

    class _CudyServiceListener(ServiceListener):
        """Internal mDNS service discovery listener."""

        def __init__(self, router_instance: "CudyRouter"):
            self._router = router_instance
            self._found_event = threading.Event()

        def wait_for_discovery(self, timeout: float) -> bool:
            """Wait for service discovery."""
            return self._found_event.wait(timeout)

        def _process_service_info(self, zc: Zeroconf, type_: str, name: str) -> None:
            """Process discovered service information."""
            try:
                info = zc.get_service_info(type_, name, timeout=1000)
                if not info or self._router.router_ip not in info.parsed_addresses():
                    return

                properties = {
                    k.decode("utf-8"): v.decode("utf-8") if v else ""
                    for k, v in info.properties.items()
                }

                salt = properties.get("salt")
                if salt:
                    self._router.salt = salt
                    self._found_event.set()

            except Exception as exc:  # noqa: BLE001
                logger.warning("mDNS: Error processing service info: %s", exc)

        def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            self._process_service_info(zc, type_, name)

        def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            self._process_service_info(zc, type_, name)

        def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            pass

    def __init__(
        self,
        base_url: str,
        password: Optional[str] = None,
        *,
        auth_token: Optional[str] = None,
        salt: Optional[str] = None,
        timeout: float = 10,
    ):
        """Initialize the router connection.

        Args:
            base_url: Base URL of the router (e.g., 'http://192.168.10.1')
            password: Optional router admin password
            auth_token: Existing session token; bypasses password login and mDNS
            salt: Known authentication salt; bypasses discovery for password login
            timeout: HTTP request timeout in seconds

        Raises:
            ValueError: If arguments are invalid
        """
        normalized_url, hostname = validate_init_args(
            base_url, password, auth_token, salt, timeout
        )
        self.base_url = normalized_url
        self._password = password
        self.router_ip = hostname
        self.salt = salt
        self.auth_token = auth_token
        self.timeout = timeout
        self.DEFAULT_REQUEST_TIMEOUT = timeout
        self._closed = False

        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({"Connection": "close", "User-Agent": "CudyPy Client"})

    def __enter__(self) -> "CudyRouter":
        """Context manager entry - allows using 'with' statement."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit - ensures proper cleanup."""
        self.close()

    def close(self) -> None:
        """Close the session and cleanup resources.

        This should be called when you're done with the router instance,
        or use the router in a 'with' statement for automatic cleanup.
        """
        if not self._closed and self.session:
            self.session.close()
            self.session.cookies.clear()
            self.auth_token = None
            self._password = None
            self._closed = True
            logger.debug("Router session closed")

    def _extract_ip(self, url: str) -> str:
        """Extract hostname/IP address from URL."""
        try:
            hostname = urlparse(url).hostname
            if not hostname:
                raise ValueError(f"No hostname found in URL: {url}")
            return hostname
        except Exception as exc:
            raise ValueError(f"Invalid base URL: {url}") from exc

    def _discover_salt(self, service_type: str = "_http._tcp.local.") -> bool:
        """Discover router salt via mDNS.

        Args:
            service_type: mDNS service type to search for

        Returns:
            True if discovery was successful

        Raises:
            CudyDiscoveryError: If mDNS discovery fails or times out
        """
        if self.salt:
            logger.debug("Salt already discovered")
            return True

        zeroconf = None
        browser = None
        try:
            logger.info("Starting mDNS discovery for %s", self.router_ip)
            zeroconf = Zeroconf()
            listener = self._CudyServiceListener(self)
            browser = ServiceBrowser(zeroconf, service_type, listener)

            if not listener.wait_for_discovery(self.DEFAULT_MDNS_TIMEOUT):
                raise CudyDiscoveryError(
                    f"mDNS discovery timed out after {self.DEFAULT_MDNS_TIMEOUT}s for "
                    f"{self.router_ip}. Ensure the router is on the same network and mDNS "
                    "is not blocked."
                )

            if not self.salt:
                raise CudyDiscoveryError("mDNS discovery completed but 'salt' was not found")

            logger.info("Successfully discovered salt")
            return True

        except CudyDiscoveryError:
            raise
        except Exception as exc:
            raise CudyDiscoveryError(f"Unexpected error during mDNS discovery: {exc}") from exc
        finally:
            if browser:
                browser.cancel()
            if zeroconf:
                zeroconf.close()

    def _rpc_request(
        self, path: str, method: str, params: Optional[List[Any]], authenticated: bool = False
    ) -> Dict[str, Any]:
        """Send one local RPC request. Never follow redirects or retry transport failures."""
        if self._closed:
            raise CudyAPIError("Router session is closed")
        payload = {"method": method, "params": params if params is not None else []}
        # The app omits the device ID from local transport requests.
        query = {"auth": self.auth_token} if authenticated else None
        try:
            response = self.session.post(
                self.base_url + path,
                json=payload,
                params=query,
                timeout=self.DEFAULT_REQUEST_TIMEOUT,
                allow_redirects=False,
            )
            if response.status_code in (401, 403):
                raise CudyAuthError("Router rejected authentication")
            if isinstance(response.status_code, int) and 300 <= response.status_code < 400:
                raise CudyAPIError("Router returned an unexpected redirect")
            response.raise_for_status()
            data = response.json()
        except requests.exceptions.Timeout:
            raise CudyAPIError("Router request timed out; it was not retried") from None
        except ValueError:
            raise CudyAPIError("Router returned invalid JSON") from None
        except requests.exceptions.RequestException:
            # requests exceptions can contain the full URL including the auth token.
            raise CudyAPIError("Router HTTP request failed") from None
        return validate_rpc_envelope(data)

    def _make_auth_request(
        self, method: str, params: Optional[List[Any]] = None
    ) -> Dict[str, Any]:
        """Send an authentication RPC request."""
        return self._rpc_request(self.AUTH_PATH, method, params)

    def authenticate(self, force: bool = False, *, raise_errors: bool = False) -> bool:
        """Authenticate with the router.

        Args:
            force: If True, force re-authentication even if already authenticated
            raise_errors: Raise the original login, discovery or transport error on failure

        Returns:
            True if authentication succeeds, False on failure unless raise_errors is set
        """
        if self._closed:
            raise CudyAPIError("Router session is closed")
        if self.auth_token and not force:
            logger.debug("Already authenticated")
            return True

        if not self._password:
            raise CudyAuthError("A fresh token or password is required to authenticate")

        try:
            logger.info("Authenticating with router...")
            self._discover_salt()
            assert self.salt is not None

            challenge = validate_challenge(self._make_auth_request("token").get("result"))
            final_hash = compute_auth_digest(self._password, self.salt, challenge)

            self.auth_token = None
            self.session.cookies.clear()
            try:
                login_response = self._make_auth_request("login", ["admin", final_hash])
            except CudyAuthError as error:
                raise CudyAuthError(
                    "Password login rejected; check the router password and login salt",
                    code=error.code,
                ) from None

            self.auth_token = extract_auth_token(
                (self.session.cookies.get("sysauth"), self.session.cookies.get("stok")),
                login_response.get("result"),
            )

            logger.info("Authentication successful")
            return True

        except (CudyAPIError, CudyAuthError, CudyDiscoveryError) as exc:
            logger.error("Authentication failed: %s", exc)
            self.auth_token = None
            self.session.cookies.clear()
            if raise_errors:
                raise
            return False

    def _ensure_authenticated(self) -> None:
        """Ensure we have a valid auth token, authenticate if needed."""
        if not self.auth_token:
            logger.info("No auth token, authenticating...")
            if not self.authenticate(raise_errors=True):
                raise CudyAuthError("Authentication required but failed")

    def call_api(
        self, method: str, params: Optional[List[Any]] = None, retry_auth: bool = True
    ) -> Dict[str, Any]:
        """Return the RPC envelope. Custom methods may mutate router state.

        Only known reads are retried, once, after an authentication rejection.
        Timeouts, network failures and mutation requests are never replayed.
        """
        if self._closed:
            raise CudyAPIError("Router session is closed")
        validate_call_api_args(method, params)
        self._ensure_authenticated()
        try:
            return self._rpc_request(self.API_PATH, method, params, authenticated=True)
        except CudyAuthError as error:
            self.auth_token = None
            self.session.cookies.clear()
            if retry_auth and self._password and method in self.READ_METHODS:
                if self.authenticate(raise_errors=True):
                    return self.call_api(method, params, retry_auth=False)
            raise CudyAuthError(
                "Authentication rejected; supply a fresh token or password", code=error.code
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

    def _record(self, model: Type[T], reader: str, *args: Any) -> T:
        return self._convert(getattr(self, reader)(*args), model)

    def _optional(self, model: Type[T], reader: str, *args: Any) -> Optional[T]:
        value = getattr(self, reader)(*args)
        return None if value is None else self._convert(value, model)

    def _records(self, model: Type[T], reader: str, *args: Any) -> List[T]:
        return [self._convert(value, model) for value in getattr(self, reader)(*args)]

    def _read_list(self, method: str, params: Optional[List[Any]] = None) -> List[Dict[str, Any]]:
        return validate_list_result(method, self.call_api(method, params)["result"])

    def _read_object(self, method: str, params: Optional[List[Any]] = None) -> Dict[str, Any]:
        return validate_object_result(method, self.call_api(method, params)["result"])

    def _read_config(self, sections: List[str]) -> Dict[str, Any]:
        return self._read_object("conf.get_all", sections)

    def _read_optional_firmware_object(self, method: str) -> Optional[Dict[str, Any]]:
        return validate_optional_firmware_object(method, self.call_api(method)["result"])

    def get_devices(self) -> List[Device]:
        """Return parsed clients; malformed responses raise CudyAPIError."""
        response = self.call_api("devices.get_devlist_ex")
        records: List[Any] = []
        expected_count: Optional[int] = None
        while True:
            expected_count, next_range = validate_devices_page(response, expected_count, records)
            if next_range is None:
                break
            response = self.call_api("devices.get_devlist_ex", next_range)
        return parse_devices(records)

    def _read_supported_features(self) -> Any:
        """Return firmware feature declarations without guessing model capabilities."""
        return self.call_api("feature.supported")["result"]

    def _read_ethernet_status(self) -> Any:
        """Return raw Ethernet port status."""
        return self.call_api("eth.getstatus")["result"]

    def _read_mesh_clients(self) -> Any:
        """Return raw mesh client data; availability depends on firmware and mode."""
        return self.call_api("mesh.get_clients")["result"]

    def _read_traffic_stats(self) -> Any:
        """Return raw network traffic statistics."""
        return self.call_api("net.traffic_stat")["result"]

    def _read_client_names(self) -> List[Dict[str, Any]]:
        """Read raw named-client records; null means no records."""
        return self._read_list("devices.get_name")

    def _read_firmware_update_info(self) -> Optional[Dict[str, Any]]:
        """Read available firmware metadata; do not initiate an update check."""
        return self._read_optional_firmware_object("system.upgrade_fwinfo")

    def get_firmware_check_status(self, device_id: str) -> Optional[str]:
        """Read an existing firmware-check state once for a known target ID.

        Does not initiate a check, poll, download or upgrade. No target is guessed.
        """
        validate_nonempty_text(device_id, "device_id must be a nonempty string")
        return validate_string_or_none(
            self.call_api("system.upgrade_checkstatus", [device_id])["result"],
            "Firmware check status must be a string or null",
        )

    def get_apply_status(self) -> Optional[str]:
        """Read configuration-application state once; never apply or poll changes."""
        return validate_string_or_none(
            self.call_api("apply_status")["result"],
            "Apply status must be a string or null",
        )

    def _read_client_traffic_page(self, page: int = 1) -> Dict[str, Any]:
        """Read one traffic page of up to 100 clients, retaining raw metadata."""
        bounds = page_bounds(page)
        result = self.call_api("devices.traffic_stat", bounds)["result"]
        return validate_page_result(
            result,
            "devlist",
            "devcnt",
            "Client traffic page must contain a devlist array",
            "Client traffic count must be a nonnegative integer",
        )

    def _read_wifi_frequencies(self) -> Dict[str, Any]:
        """Read raw per-interface frequency information without scanning."""
        return self._read_object("wifi.get_freqlist")

    def _read_wifi_scan_results(
        self, interface: Optional[str] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """Read existing AP results once; never trigger or wait for a scan."""
        if interface is not None:
            validate_nonempty_text(interface, "interface must be a nonempty string")
        result = self.call_api("wifi.get_aplist", [] if interface is None else [interface])[
            "result"
        ]
        if result is not None and (
            not isinstance(result, list) or not all(isinstance(item, dict) for item in result)
        ):
            raise CudyAPIError("Wi-Fi scan results must be an array of objects or null")
        return result

    def get_ethernet_ports(self) -> List[EthernetPort]:
        """Read typed port status, normalizing firmware auto/autoneg variants."""
        return parse_ethernet_ports(self._read_ethernet_status())

    def _read_work_modes(self) -> List[Dict[str, Any]]:
        """Return available mode/name entries, not the currently selected mode."""
        return self._read_list("conf.get_workmodes")

    def _read_wifi_schedule(self) -> List[Dict[str, Any]]:
        """Read Wi-Fi schedules without modifying them; null means no entries."""
        return self._read_list("wifi.get_schedule")

    def _read_wds_status(self, interface: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Read WDS status, optionally for one interface; null stays unknown/absent."""
        if interface is not None:
            validate_nonempty_text(interface, "interface must be a nonempty string")
        result = self.call_api("wifi.get_wds_status", [interface] if interface else [])["result"]
        if result is not None and not isinstance(result, dict):
            raise CudyAPIError("WDS status must be an object or null")
        return result

    def get_wps_status(self) -> Optional[str]:
        """Read the firmware WPS state string; this does not start WPS."""
        return validate_string_or_none(
            self.call_api("wifi.get_wps_status")["result"],
            "WPS status must be a string or null",
        )

    def _read_vpn_status(self) -> Any:
        """Read firmware-specific VPN status; older firmware may reject the method."""
        return self.call_api("vpn.get_status")["result"]

    def get_online_interfaces(self) -> List[str]:
        """Read firmware-reported online interface names, without a reachability test."""
        return validate_string_list(
            self.call_api("net.online_interfaces")["result"],
            "Online interfaces must be an array of strings",
        )

    def _read_vpn_profiles(self, category: str = "clients") -> Dict[str, Any]:
        """Read a VPN configuration category, preserving its outer object."""
        validate_nonempty_text(category, "category must be a nonempty string")
        return self._read_object("vpn.get_conf", [category])

    def _read_vpn_client_config(self, client_id: str) -> Dict[str, Any]:
        """Read a known VPN client profile; retain the firmware response wrapper."""
        validate_nonempty_text(client_id, "client_id must be a nonempty string")
        return self._read_object("vpn.get_conf", ["clients", client_id])

    def _read_vpn_connection_page(self, vpn_type: str, page: int = 1) -> Dict[str, Any]:
        """Read one connection page of up to 100 entries; not historical usage."""
        validate_nonempty_text(vpn_type, "vpn_type must be a nonempty string")
        bounds = page_bounds(page)
        result = self._read_object("vpn.get_connection", [vpn_type, *bounds])
        return validate_page_result(
            result,
            "connection_list",
            "total_cnt",
            "VPN connection page must contain a connection_list array",
            "VPN connection count must be a nonnegative integer",
        )

    def _read_vpn_config(self) -> Dict[str, Any]:
        """Read VPN enabled/policy/protocol configuration; may contain private fields."""
        return self._read_config(["vpn", "config"])

    def _read_mesh_device_page(self, node_id: str, page: int = 1) -> Dict[str, Any]:
        """Read a mesh node's client page (up to 100), retaining devcnt metadata."""
        validate_nonempty_text(node_id, "node_id must be nonempty text")
        bounds = page_bounds(page)
        result = self.call_api("mesh.get_devices", [node_id, *bounds])["result"]
        return validate_page_result(
            result,
            "devlist",
            "devcnt",
            "Mesh client page must contain a devlist array",
            "Mesh client count must be a nonnegative integer",
        )

    def get_system_status(self) -> SystemStatus:
        """Read a system snapshot; alias of get_system_info."""
        return parse_system_status(self._read_system_info())

    def get_interface_status(self, interface: str = "wan") -> InterfaceStatus:
        """Read an interface snapshot; alias of get_network_status."""
        return parse_interface_status(self._read_network_status(interface))

    def _read_system_config(self) -> Dict[str, Any]:
        """Read system settings, not runtime system status; preserve raw fields."""
        return self._read_object("conf.get_system")

    def _read_ipv6_config(self) -> Dict[str, Any]:
        """Read IPv6 settings without testing connectivity or changing interfaces."""
        return self._read_object("conf.get_ipv6")

    def _read_default_config(self) -> Dict[str, Any]:
        """Read firmware defaults without restoring them; may contain credentials."""
        return self._read_object("conf.get_defaults")

    def _read_ddns_config(self) -> Dict[str, Any]:
        """Read DDNS settings; may include account credentials. Do not log them."""
        return self._read_object("conf.get_ddns")

    def _read_connectivity_check_config(self) -> Dict[str, Any]:
        """Read configured connectivity-check targets; does not run a check."""
        return self._read_object("conf.get_pingcheck")

    def _read_auto_reboot_config(self) -> Optional[Dict[str, Any]]:
        """Read reboot settings; empty-array responses become None (unavailable)."""
        return self._read_optional_firmware_object("conf.get_autoreboot")

    def _read_qos_config(self) -> Any:
        """Read firmware-defined QoS JSON; preserve null and all result shapes."""
        return self.call_api("conf.get_qos")["result"]

    def _read_iptv_config(self) -> Dict[str, Any]:
        """Read IPTV settings and available profiles without applying a profile."""
        return self._read_object("iptv.get_conf")

    def _read_cellular_status(self, interface: str) -> Dict[str, Any]:
        """Read raw modem status for a known interface; may contain SIM identifiers."""
        return self._read_object("cellular.getstatus", self._cellular_interface(interface))

    def _read_cellular_data_config(self, interface: str) -> List[Dict[str, Any]]:
        """Read raw data-plan settings as a list; null becomes no entries."""
        return self._read_list("cellular.get_data", self._cellular_interface(interface))

    def _read_cellular_statistics(self, interface: str) -> Dict[str, Any]:
        """Read native cellular statistics without clearing or converting counters."""
        return self._read_object("cellular.get_statistics", self._cellular_interface(interface))

    def _read_adshield_providers(self) -> Dict[str, Any]:
        """Read the raw provider-catalog object, retaining its providers field."""
        return self._read_object("adshield.get_providers")

    def _read_adshield_config(self) -> Dict[str, Any]:
        """Read ad-blocking settings; may contain account credentials. Do not log."""
        return self._read_object("adshield.get_conf")

    def _read_adshield_provider(self, method: str, provider: str) -> Dict[str, Any]:
        validate_nonempty_text(provider, "provider must be a nonempty string")
        # Provider services may be contacted; never automatically replay these reads.
        result = self.call_api(method, [provider], retry_auth=False)["result"]
        return validate_object_result(method, result)

    def _read_adshield_status(self, provider: str) -> Dict[str, Any]:
        """Read provider status once, retaining nested provider error codes."""
        return self._read_adshield_provider("adshield.get_status", provider)

    def _read_adshield_stats(self, provider: str) -> Dict[str, Any]:
        """Read raw provider statistics once; do not infer periods or reset counts."""
        return self._read_adshield_provider("adshield.get_stats", provider)

    def _read_easymesh_config(self) -> Dict[str, Any]:
        """Read EasyMesh settings, not topology; never initiate enrollment."""
        return self._read_object("easymesh.get_conf")

    def get_multi_ssid_interfaces(self) -> List[str]:
        """Read firmware multi-SSID section identifiers; null means no entries."""
        return validate_string_list(
            self.call_api("multi_ssid.get_all_multi_ssid_iface")["result"],
            "Multi-SSID interfaces must be an array of strings",
        )

    def _read_multi_ssid_config(self, section: str) -> Optional[Dict[str, Any]]:
        """Read one known multi-SSID section; null remains absent/unknown."""
        validate_nonempty_text(section, "section must be a nonempty string")
        result = self.call_api("multi_ssid.get_conf", ["wireless", section])["result"]
        if result is not None and not isinstance(result, dict):
            raise CudyAPIError("Multi-SSID configuration must be an object or null")
        return result

    def _read_parental_control_config(self, group: Optional[str] = None) -> List[Dict[str, Any]]:
        """Read raw parental groups, optionally selecting one by its name."""
        if group is not None:
            validate_nonempty_text(group, "group must be a nonempty string")
        return self._read_list("parental_control.get_conf", [] if group is None else [group])

    def get_lan_config(self) -> LanConfig:
        """Read configured LAN fields; this is not live interface status."""
        return parse_lan_config(self._read_config(["network", "lan"]))

    def _read_dhcp_config(self) -> Dict[str, Any]:
        """Read DHCP sections verbatim, including firmware-specific entries."""
        return self._read_config(["dhcp"])

    def _read_wireless_config(self) -> Dict[str, Any]:
        """Read wireless sections, including credentials when firmware returns them."""
        return self._read_config(["wireless"])

    def get_wireless_interface(self, section: str) -> Optional[WirelessInterface]:
        """Read one selected wireless section; absent sections return None."""
        validate_nonempty_text(section, "section must be nonempty text")
        return parse_wireless_interface(section, self._read_wireless_config())

    def set_wifi_config(self, config: Dict[str, Any]) -> Any:
        """Submit a firmware-specific Wi-Fi configuration object; never replay.

        APK format: {"iface": {section: fields}, "radio": {...}, "mld": {...},
        optionally "access_filter"}. Only supplied fields are transmitted; no
        merge or firmware validation is implied. Do not pass the flat result
        of get_wireless_config directly. Changes can disconnect this session.
        """
        snapshot = validate_wifi_config_payload(config)
        return self.call_api("wifi.set_conf", [snapshot], retry_auth=False)["result"]

    def get_client_info(self, mac: str) -> Optional[Device]:
        """Read one client's details directly, without downloading the full list."""
        result = self.call_api("devices.get_devinfo", [self._client_mac(mac)])["result"]
        return parse_optional_device(result)

    def get_client_rate_limit(self, mac: str) -> Optional[RateLimit]:
        """Read a client's configured Mbps limits; null means no configuration."""
        result = self.call_api("conf.get_rate_limit", [self._client_mac(mac)])["result"]
        return parse_optional_rate_limit(result)

    def _read_client_internet_schedule(self, mac: str) -> List[Dict[str, Any]]:
        """Read per-client schedules; unsupported firmware raises an RPC error."""
        return self._read_list("conf.get_internet_schedule", [self._client_mac(mac)])

    def set_client_name(
        self, mac: str, name: str, *, device_type: str = "other", brand: str = "undefined"
    ) -> Any:
        """Change client name and metadata. Defaults reset type/brand to app defaults.

        This mutates router configuration and is never automatically replayed.
        Returns the firmware result verbatim, including null acknowledgements.
        """
        params = validate_client_name_args(mac, name, device_type, brand)
        return self.call_api("devices.set_name", params, retry_auth=False)["result"]

    def set_client_internet_blocked(self, mac: str, blocked: bool, *, name: str = "") -> Any:
        """Block/unblock a client's Internet access (a configuration write).

        The optional name is sent as client metadata, as in the app.
        Blocking your own client can interrupt access. No automatic replay.
        """
        params = validate_client_block_args(mac, blocked, name)
        return self.call_api("devices.internet_block", params, retry_auth=False)["result"]

    def set_client_rate_limit(self, mac: str, *, download_mbps: Any, upload_mbps: Any) -> Any:
        """Write both Mbps limits, with up to three decimal places; never replay.

        Zero is sent literally, as in the app. Use clear_client_rate_limit to
        remove the configuration rather than assuming zero clears it.
        """
        normalized_mac = self._client_mac(mac)
        limits = {
            "ddrate": self._rate_limit_text(download_mbps),
            "uurate": self._rate_limit_text(upload_mbps),
        }
        return self.call_api("devices.rate_limit", [normalized_mac, limits], retry_auth=False)[
            "result"
        ]

    def clear_client_rate_limit(self, mac: str) -> Any:
        """Remove the client's rate-limit configuration; never automatically replay."""
        return self.call_api("devices.rate_limit", [self._client_mac(mac)], retry_auth=False)[
            "result"
        ]

    def get_online_devices(self) -> List[Device]:
        """Get clients passing the legacy inactivity-below-30 heuristic."""
        return [device for device in self.get_devices() if device.is_online is True]

    def get_wifi_devices(self) -> List[Device]:
        """Get list of devices connected via WiFi."""
        return [device for device in self.get_devices() if device.connection_type == "wifi"]

    def get_ethernet_devices(self) -> List[Device]:
        """Get list of devices connected via Ethernet."""
        return [device for device in self.get_devices() if device.connection_type == "ethernet"]

    def get_device_by_mac(self, mac: str) -> Optional[Device]:
        """Find a device by its MAC address."""
        normalize_lookup_mac(mac)
        return find_device_by_mac(self.get_devices(), mac)

    def get_device_by_ip(self, ip: str) -> Optional[Device]:
        """Find a device by its IP address."""
        validate_nonempty_text(ip, "IP address must be a nonempty string")
        return find_device_by_ip(self.get_devices(), ip)

    def get_device_by_hostname(
        self, hostname: str, case_sensitive: bool = False
    ) -> Optional[Device]:
        """Find a device by its hostname."""
        if not isinstance(hostname, str):
            raise ValueError("hostname must be a string")
        if not hostname:
            return None
        return find_device_by_hostname(self.get_devices(), hostname, case_sensitive=case_sensitive)

    def _read_system_info(self) -> Dict[str, Any]:
        """Get router system information."""
        response = self.call_api("system.info")
        if not isinstance(response["result"], dict):
            raise CudyAPIError("System information must be an object")
        return response["result"]

    def _read_network_status(self, interface: str = "wan") -> Dict[str, Any]:
        """Get network interface status."""
        validate_nonempty_text(interface, "interface must be a nonempty string")
        response = self.call_api("net.iface_status", [interface])
        if not isinstance(response["result"], dict):
            raise CudyAPIError("Network status must be an object")
        return response["result"]

    def reboot(self) -> bool:
        """Reboot the router."""
        logger.warning("Initiating router reboot")
        response = self.call_api("system.reboot", retry_auth=False)
        return bool(response.get("result"))

    def get_system_info(self) -> SystemStatus:
        """Read SystemStatus; see the model reference for fields and limits."""
        return self.get_system_status()

    def get_network_status(self, interface: str = "wan") -> InterfaceStatus:
        """Read InterfaceStatus; see the model reference for fields and limits."""
        return self.get_interface_status(interface)

    def get_ethernet_status(self) -> List[EthernetPort]:
        """Read List[EthernetPort]; see the model reference for fields and limits."""
        return self.get_ethernet_ports()

    def get_supported_features(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(self._read_supported_features(), deserialize)

    def get_mesh_clients(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(self._read_mesh_clients(), deserialize)

    def get_traffic_stats(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(self._read_traffic_stats(), deserialize)

    def get_vpn_status(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(self._read_vpn_status(), deserialize)

    def get_qos_config(self) -> ResponseValue:
        """Read ResponseValue; see the model reference for fields and limits."""
        return self._convert(self._read_qos_config(), deserialize)

    def get_client_names(self) -> List[ClientName]:
        """Read List[ClientName]; see the model reference for fields and limits."""
        return self._records(ClientName, "_read_client_names")

    def get_work_modes(self) -> List[WorkMode]:
        """Read List[WorkMode]; see the model reference for fields and limits."""
        return self._records(WorkMode, "_read_work_modes")

    def get_wifi_schedule(self) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return self._records(Configuration, "_read_wifi_schedule")

    def get_client_internet_schedule(self, mac: str) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return self._records(Configuration, "_read_client_internet_schedule", mac)

    def get_wifi_frequencies(self) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return self._record(FirmwareRecord, "_read_wifi_frequencies")

    def get_wifi_scan_results(self, interface: Optional[str] = None) -> Optional[List[AccessPoint]]:
        """Read Optional[List[AccessPoint]]; see the model reference for fields and limits."""
        values = self._read_wifi_scan_results(interface)
        return None if values is None else [self._convert(value, AccessPoint) for value in values]

    def get_wds_status(self, interface: Optional[str] = None) -> Optional[WdsStatus]:
        """Read Optional[WdsStatus]; see the model reference for fields and limits."""
        return self._optional(WdsStatus, "_read_wds_status", interface)

    def get_firmware_update_info(self) -> Optional[FirmwareRecord]:
        """Read Optional[FirmwareRecord]; see the model reference for fields and limits."""
        return self._optional(FirmwareRecord, "_read_firmware_update_info")

    def get_client_traffic_page(self, page: int = 1) -> ResponsePage[ClientTraffic]:
        """Read ResponsePage[ClientTraffic]; see the model reference for fields and limits."""
        data = self._read_client_traffic_page(page)
        return self._convert(
            data, lambda value: ResponsePage(value, "devlist", "devcnt", ClientTraffic)
        )

    def get_mesh_device_page(self, node_id: str, page: int = 1) -> ResponsePage[FirmwareRecord]:
        """Read ResponsePage[FirmwareRecord]; see the model reference for fields and limits."""
        data = self._read_mesh_device_page(node_id, page)
        return self._convert(
            data, lambda value: ResponsePage(value, "devlist", "devcnt", FirmwareRecord)
        )

    def get_vpn_connection_page(self, vpn_type: str, page: int = 1) -> ResponsePage[FirmwareRecord]:
        """Read ResponsePage[FirmwareRecord]; see the model reference for fields and limits."""
        data = self._read_vpn_connection_page(vpn_type, page)
        return self._convert(
            data, lambda value: ResponsePage(value, "connection_list", "total_cnt", FirmwareRecord)
        )

    def get_system_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_system_config")

    def get_ipv6_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_ipv6_config")

    def get_default_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_default_config")

    def get_ddns_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_ddns_config")

    def get_connectivity_check_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_connectivity_check_config")

    def get_auto_reboot_config(self) -> Optional[Configuration]:
        """Read Optional[Configuration]; see the model reference for fields and limits."""
        return self._optional(Configuration, "_read_auto_reboot_config")

    def get_iptv_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_iptv_config")

    def get_easymesh_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_easymesh_config")

    def get_multi_ssid_config(self, section: str) -> Optional[WirelessInterface]:
        """Read Optional[WirelessInterface]; see the model reference for fields and limits."""
        value = self._read_multi_ssid_config(section)
        return (
            None
            if value is None
            else self._convert(
                value, lambda data: WirelessInterface.from_api_response(section, data)
            )
        )

    def get_parental_control_config(self, group: Optional[str] = None) -> List[ParentalGroup]:
        """Read List[ParentalGroup]; see the model reference for fields and limits."""
        return self._records(ParentalGroup, "_read_parental_control_config", group)

    def get_vpn_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_vpn_config")

    def get_vpn_profiles(self, category: str = "clients") -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_vpn_profiles", category)

    def get_vpn_client_config(self, client_id: str) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_vpn_client_config", client_id)

    def get_dhcp_config(self) -> ConfigurationSections:
        """Read ConfigurationSections; see the model reference for fields and limits."""
        return self._record(ConfigurationSections, "_read_dhcp_config")

    def get_wireless_config(self) -> ConfigurationSections:
        """Read ConfigurationSections; see the model reference for fields and limits."""
        return self._record(ConfigurationSections, "_read_wireless_config")

    def get_cellular_status(self, interface: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return self._record(FirmwareRecord, "_read_cellular_status", interface)

    def get_cellular_data_config(self, interface: str) -> List[Configuration]:
        """Read List[Configuration]; see the model reference for fields and limits."""
        return self._records(Configuration, "_read_cellular_data_config", interface)

    def get_cellular_statistics(self, interface: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return self._record(FirmwareRecord, "_read_cellular_statistics", interface)

    def get_adshield_providers(self) -> ProviderCatalog:
        """Read ProviderCatalog; see the model reference for fields and limits."""
        return self._record(ProviderCatalog, "_read_adshield_providers")

    def get_adshield_config(self) -> Configuration:
        """Read Configuration; see the model reference for fields and limits."""
        return self._record(Configuration, "_read_adshield_config")

    def get_adshield_status(self, provider: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return self._record(FirmwareRecord, "_read_adshield_status", provider)

    def get_adshield_stats(self, provider: str) -> FirmwareRecord:
        """Read FirmwareRecord; see the model reference for fields and limits."""
        return self._record(FirmwareRecord, "_read_adshield_stats", provider)
