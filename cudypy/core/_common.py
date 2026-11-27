"""Shared validation, RPC envelope parsing, and model helpers for sync/async clients."""

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, TypeVar
from urllib.parse import urlparse

from ..exceptions.api_exceptions import (
    CudyAPIError,
    CudyAuthError,
    CudyUnsupportedError,
)
from ..models.device import Device
from ..models.records import FirmwareRecord, validate_record
from ..models.status import (
    EthernetPort,
    InterfaceStatus,
    LanConfig,
    RateLimit,
    SystemStatus,
    WirelessInterface,
)

R = TypeVar("R")

AUTH_PATH = "/cgi-bin/luci/rpc/auth"
API_PATH = "/cgi-bin/luci/rpc/app"
DEFAULT_MDNS_TIMEOUT = 7
DEFAULT_REQUEST_TIMEOUT: float = 10

# Only source-confirmed reads may be replayed after authentication rejection.
READ_METHODS = frozenset(
    {
        "system.info",
        "devices.get_devlist_ex",
        "net.iface_status",
        "feature.supported",
        "eth.getstatus",
        "mesh.get_clients",
        "mesh.get_devices",
        "net.traffic_stat",
        "conf.get_workmodes",
        "wifi.get_schedule",
        "wifi.get_wds_status",
        "wifi.get_wps_status",
        "vpn.get_status",
        "conf.get_rate_limit",
        "conf.get_internet_schedule",
        "devices.get_devinfo",
        "conf.get_all",
        "conf.get_system",
        "conf.get_ipv6",
        "conf.get_defaults",
        "conf.get_ddns",
        "conf.get_pingcheck",
        "conf.get_autoreboot",
        "conf.get_qos",
        "devices.get_name",
        "devices.traffic_stat",
        "wifi.get_freqlist",
        "wifi.get_aplist",
        "iptv.get_conf",
        "easymesh.get_conf",
        "multi_ssid.get_all_multi_ssid_iface",
        "multi_ssid.get_conf",
        "parental_control.get_conf",
        "net.online_interfaces",
        "vpn.get_conf",
        "vpn.get_connection",
        "adshield.get_providers",
        "adshield.get_conf",
        "cellular.getstatus",
        "cellular.get_data",
        "cellular.get_statistics",
        "devices.get_devlist",
        "system.upgrade_fwinfo",
        "system.upgrade_checkstatus",
        "apply_status",
    }
)


def validate_init_args(
    base_url: str,
    password: Optional[str],
    auth_token: Optional[str],
    salt: Optional[str],
    timeout: float,
) -> Tuple[str, str]:
    """Validate router constructor arguments and return (normalized_base_url, hostname)."""
    if not isinstance(base_url, str) or not base_url or not (password or auth_token):
        raise ValueError("Base URL and a password or authentication token are required")
    if password is not None and not isinstance(password, str):
        raise ValueError("password must be a string")
    if salt is not None and (not isinstance(salt, str) or not salt):
        raise ValueError("salt must be a nonempty string")
    if auth_token is not None and (not isinstance(auth_token, str) or not auth_token.strip()):
        raise ValueError("auth_token must be a nonempty string")
    parsed = urlparse(base_url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Base URL must be an HTTP(S) origin without credentials")
    # Accessing port also validates malformed or out-of-range port numbers.
    _ = parsed.port
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not 0 < timeout < float("inf")
    ):
        raise ValueError("timeout must be a finite positive number")
    return base_url.rstrip("/"), parsed.hostname


def validate_rpc_envelope(data: Any) -> Dict[str, Any]:
    """Validate a decoded JSON-RPC envelope and map firmware error codes."""
    if not isinstance(data, dict):
        raise CudyAPIError("Router returned a non-object RPC response")
    error = data.get("error")
    if error is not None:
        if not isinstance(error, dict):
            raise CudyAPIError("Router returned a malformed RPC error")
        code = error.get("code")
        if not isinstance(code, int) or isinstance(code, bool):
            raise CudyAPIError("Router returned a malformed RPC error code")
        if code == -32003:
            raise CudyAuthError("Router rejected authentication", code=code)
        if code == -32601:
            raise CudyUnsupportedError(
                "RPC method is not supported by this firmware", code=code
            )
        raise CudyAPIError(f"Router RPC failed (Code: {code})", code=code)
    if "result" not in data:
        raise CudyAPIError("Router RPC response is missing result")
    return data


def validate_call_api_args(method: Any, params: Any) -> None:
    """Validate generic call_api arguments before hitting the network."""
    if not isinstance(method, str) or not method.strip():
        raise ValueError("method must be a nonempty string")
    if params is not None and not isinstance(params, list):
        raise TypeError("params must be a list or None")


def validate_challenge(challenge: Any) -> str:
    """Validate the authentication challenge returned by the router."""
    if not isinstance(challenge, str) or not challenge or not challenge.strip("0"):
        raise CudyAPIError(
            "Router returned invalid challenge token. "
            "This may indicate the router is busy or the API has changed."
        )
    return challenge


def compute_auth_digest(password: str, salt: str, challenge: str) -> str:
    """Calculate the two-stage SHA-256 authentication hash."""
    first = hashlib.sha256(f"{password}{salt}".encode()).hexdigest()
    return hashlib.sha256(f"{first}{challenge}".encode()).hexdigest()


def extract_auth_token(cookie_values: Sequence[Optional[str]], body_result: Any) -> str:
    """Extract a validated session token from cookies or login response body."""
    token: Any = None
    for candidate in cookie_values:
        if isinstance(candidate, str) and candidate:
            token = candidate
            break
    if token is None:
        token = body_result
    if not isinstance(token, str) or len(token) < 10:
        raise CudyAuthError("Password login rejected; check the router password and login salt")
    return token


def validate_nonempty_text(value: Any, message: str) -> str:
    """Ensure value is a nonempty, non-whitespace string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(message)
    return value


def validate_positive_page(page: Any) -> int:
    """Ensure page is a strictly positive integer (excluding booleans)."""
    if type(page) is not int or page < 1:
        raise ValueError("page must be a positive integer")
    return page


def page_bounds(page: int) -> List[int]:
    """Return inclusive 1-based start/end bounds for a 100-item page."""
    validate_positive_page(page)
    return [(page - 1) * 100 + 1, page * 100]


def normalize_client_mac(mac: Any) -> str:
    """Validate and normalize a client MAC address to lowercase colon notation."""
    if not isinstance(mac, str):
        raise ValueError("MAC address must be a string")
    if re.fullmatch(r"[0-9a-fA-F]{12}", mac):
        return ":".join(mac[i : i + 2].lower() for i in range(0, 12, 2))
    if not re.fullmatch(r"[0-9a-fA-F]{2}([:-])[0-9a-fA-F]{2}(?:\1[0-9a-fA-F]{2}){4}", mac):
        raise ValueError("Invalid MAC address")
    return mac.lower().replace("-", ":")


def normalize_lookup_mac(mac: Any) -> str:
    """Validate and strip separators from a MAC address for local device search."""
    if not isinstance(mac, str) or not mac.strip():
        raise ValueError("MAC address must be a nonempty string")
    return mac.lower().replace(":", "").replace("-", "").replace(".", "")


def format_rate_limit_mbps(value: Any) -> str:
    """Validate and format a finite nonnegative Mbps limit (up to 3 decimal places)."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("rate must be a nonnegative finite Mbps value")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("rate must be a nonnegative finite Mbps value") from None
    if not number.is_finite() or number < 0:
        raise ValueError("rate must be a nonnegative finite Mbps value")
    # Match the app's three-decimal wire precision without silent rounding.
    result = format(number, "f")
    if "." in result:
        result = result.rstrip("0").rstrip(".")
    if "." in result and len(result.split(".")[1]) > 3:
        raise ValueError("rate supports at most three decimal places in Mbps")
    return "0" if number == 0 else result


def validate_wifi_config_payload(config: Any) -> Dict[str, Any]:
    """Validate a nested wifi.set_conf payload and return a detached JSON snapshot."""
    allowed = {"iface", "radio", "mld", "access_filter"}
    if not isinstance(config, dict) or not config or not set(config) <= allowed:
        raise ValueError("Expected a nonempty Wi-Fi configuration object")
    for key, value in config.items():
        if key == "access_filter":
            if type(value) is not int:
                raise ValueError("access_filter must be an integer")
        elif not isinstance(value, dict) or not value:
            raise ValueError("Wi-Fi configuration groups must be nonempty objects")
        else:
            for section, fields in value.items():
                if not isinstance(section, str) or not section.strip():
                    raise ValueError("Wi-Fi section names must be nonempty text")
                if not isinstance(fields, dict) or not fields:
                    raise ValueError("Wi-Fi sections must contain configuration fields")
    try:

        def validate_keys(value: Any) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise ValueError("Configuration keys must be strings")
                    validate_keys(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    validate_keys(item)

        # JSON otherwise silently converts integer/boolean keys to text.
        validate_keys(config)
        snapshot: Dict[str, Any] = json.loads(json.dumps(config, allow_nan=False))
        return snapshot
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ValueError("Wi-Fi configuration must contain finite JSON values") from None


def validate_client_name_args(
    mac: str, name: str, device_type: str, brand: str
) -> List[Any]:
    """Validate and build positional parameters for devices.set_name."""
    normalized_mac = normalize_client_mac(mac)
    for label, value in (("name", name), ("device_type", device_type), ("brand", brand)):
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError(f"{label} must be nonempty text without control characters")
    return [normalized_mac, name, device_type, brand]


def validate_client_block_args(mac: str, blocked: bool, name: str) -> List[Any]:
    """Validate and build positional parameters for devices.internet_block."""
    normalized_mac = normalize_client_mac(mac)
    if type(blocked) is not bool:
        raise ValueError("blocked must be a boolean")
    if not isinstance(name, str) or any(ord(c) < 32 for c in name):
        raise ValueError("name must be text without control characters")
    return [int(blocked), normalized_mac, name]


def validate_devices_page(
    response: Dict[str, Any],
    expected_count: Optional[int],
    records: List[Any],
) -> Tuple[Optional[int], Optional[List[int]]]:
    """Validate one devices.get_devlist_ex page and compute the next page range if needed."""
    result = response["result"]
    if not isinstance(result, dict) or not isinstance(result.get("devlist"), list):
        raise CudyAPIError("Device response must contain a devlist array")
    count = result.get("devcnt")
    if count is not None and (type(count) is not int or count < 0):
        raise CudyAPIError("Device count must be a nonnegative integer")
    if expected_count is not None and count != expected_count:
        raise CudyAPIError("Device count changed during pagination; retry the read")
    batch = result["devlist"]
    records.extend(batch)
    if count is None or len(records) == count:
        return count, None
    if len(records) > count or not batch:
        raise CudyAPIError("Device list does not match its reported count")
    # The app uses inclusive, one-based start/end indexes.
    return count, [len(records) + 1, min(len(records) + 100, count)]


def parse_devices(records: List[Any]) -> List[Device]:
    """Parse raw device objects into Device models and reject duplicate clients."""
    devices: List[Device] = []
    seen = set()
    for index, item in enumerate(records):
        if not isinstance(item, dict):
            raise CudyAPIError(f"Device entry {index} must be an object")
        try:
            device = Device.from_api_response(item)
        except (TypeError, ValueError, OverflowError):
            raise CudyAPIError(f"Invalid device entry at index {index}") from None
        if device.mac_address != "unknown":
            if device.mac_address in seen:
                raise CudyAPIError("Repeated client in device list; retry the read")
            seen.add(device.mac_address)
        devices.append(device)
    return devices


def validate_object_result(method: str, result: Any) -> Dict[str, Any]:
    """Ensure an RPC result is a JSON object."""
    if not isinstance(result, dict):
        raise CudyAPIError("Expected an object from " + method)
    return result


def validate_list_result(method: str, result: Any) -> List[Dict[str, Any]]:
    """Ensure an RPC result is null (converted to []) or a list of objects."""
    if result is None:
        return []
    if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
        raise CudyAPIError("Expected an array of objects from " + method)
    return result


def validate_optional_firmware_object(method: str, result: Any) -> Optional[Dict[str, Any]]:
    """Convert an empty-array firmware sentinel to None; otherwise require an object."""
    if isinstance(result, list) and not result:
        return None
    if not isinstance(result, dict):
        raise CudyAPIError("Expected an object or empty array from " + method)
    return result


def validate_string_or_none(result: Any, message: str) -> Optional[str]:
    """Ensure an RPC result is a string or null."""
    if result is not None and not isinstance(result, str):
        raise CudyAPIError(message)
    return result


def validate_string_list(result: Any, message: str) -> List[str]:
    """Ensure an RPC result is null (converted to []) or a list of strings."""
    if result is None:
        return []
    if not isinstance(result, list) or not all(isinstance(item, str) for item in result):
        raise CudyAPIError(message)
    return result


def validate_page_result(
    result: Any,
    entries_key: str,
    count_key: str,
    entries_err: str,
    count_err: str,
) -> Dict[str, Any]:
    """Validate a paged RPC object with an entries array and optional nonnegative count."""
    if (
        not isinstance(result, dict)
        or not isinstance(result.get(entries_key), list)
        or not all(isinstance(item, dict) for item in result[entries_key])
    ):
        raise CudyAPIError(entries_err)
    count = result.get(count_key)
    if count is not None and (type(count) is not int or count < 0):
        raise CudyAPIError(count_err)
    return result


def parse_ethernet_ports(data: Any) -> List[EthernetPort]:
    """Parse eth.getstatus array into EthernetPort models."""
    if not isinstance(data, list):
        raise CudyAPIError("Ethernet status must be an array")
    try:
        return [EthernetPort.from_api_response(item) for item in data]
    except (ValueError, TypeError):
        raise CudyAPIError("Malformed Ethernet port status") from None


def parse_system_status(data: Dict[str, Any]) -> SystemStatus:
    """Parse system.info object into SystemStatus."""
    try:
        return SystemStatus.from_api_response(data)
    except (TypeError, ValueError):
        raise CudyAPIError("Malformed system status") from None


def parse_interface_status(data: Dict[str, Any]) -> InterfaceStatus:
    """Parse net.iface_status object into InterfaceStatus."""
    try:
        return InterfaceStatus.from_api_response(data)
    except (TypeError, ValueError):
        raise CudyAPIError("Malformed interface status") from None


def parse_lan_config(data: Dict[str, Any]) -> LanConfig:
    """Parse LAN configuration object into LanConfig."""
    try:
        return LanConfig.from_api_response(data)
    except (TypeError, ValueError):
        raise CudyAPIError("Malformed LAN configuration") from None


def parse_wireless_interface(
    section: str, config: Dict[str, Any]
) -> Optional[WirelessInterface]:
    """Select and parse one wireless section from a wireless configuration object."""
    if section not in config:
        return None
    try:
        return WirelessInterface.from_api_response(section, config[section])
    except (TypeError, ValueError):
        raise CudyAPIError("Malformed wireless interface configuration") from None


def parse_optional_device(result: Any) -> Optional[Device]:
    """Parse devices.get_devinfo result into an optional Device."""
    if result is None:
        return None
    try:
        return Device.from_api_response(result)
    except (TypeError, ValueError, OverflowError):
        raise CudyAPIError("Malformed client information") from None


def parse_optional_rate_limit(result: Any) -> Optional[RateLimit]:
    """Parse conf.get_rate_limit result into an optional RateLimit."""
    if result is None:
        return None
    try:
        return RateLimit.from_api_response(result)
    except (TypeError, ValueError):
        raise CudyAPIError("Malformed client rate limit") from None


def convert_model(value: Any, factory: Callable[[Any], R]) -> R:
    """Convert raw data via factory, eagerly validating FirmwareRecord subclasses."""
    try:
        result = factory(value)
        if isinstance(result, FirmwareRecord):
            validate_record(result)
        return result
    except (ValueError, TypeError):
        raise CudyAPIError("Malformed response model") from None


def find_device_by_mac(devices: Sequence[Device], mac: str) -> Optional[Device]:
    """Find the first device matching a normalized MAC address."""
    normalized_mac = normalize_lookup_mac(mac)
    for device in devices:
        device_mac = (
            device.mac_address.lower().replace(":", "").replace("-", "").replace(".", "")
        )
        if device_mac == normalized_mac:
            return device
    return None


def find_device_by_ip(devices: Sequence[Device], ip: str) -> Optional[Device]:
    """Find the first device matching an IP address."""
    validate_nonempty_text(ip, "IP address must be a nonempty string")
    for device in devices:
        if device.ip_address == ip:
            return device
    return None


def find_device_by_hostname(
    devices: Sequence[Device], hostname: str, case_sensitive: bool = False
) -> Optional[Device]:
    """Find the first device matching hostname or fallback device_name."""
    if not isinstance(hostname, str):
        raise ValueError("hostname must be a string")
    if not hostname:
        return None
    target = hostname if case_sensitive else hostname.lower()
    for device in devices:
        device_hostname = device.hostname or device.device_name or ""
        if not device_hostname:
            continue
        candidate = device_hostname if case_sensitive else device_hostname.lower()
        if candidate == target:
            return device
    return None
