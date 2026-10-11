"""Selected network observations; credentials and complete RPC payloads stay out."""

import asyncio
import time
from dataclasses import fields, is_dataclass
from collections.abc import Mapping

from cudypy import CudyUnsupportedError, EthernetPort, LanConfig, WirelessInterface

PUBLIC_FIELDS = {
    "name",
    "hostname",
    "model",
    "mac",
    "macaddr",
    "ip",
    "ipaddr",
    "interface",
    "ifname",
    "iface",
    "online",
    "is_up",
    "status",
    "enabled",
    "mode",
    "proto",
    "type",
    "ssid",
    "channel",
    "frequency",
    "band",
    "signal",
    "rssi",
    "speed",
    "link",
    "rx_bytes",
    "tx_bytes",
    "rxbyte",
    "txbyte",
    "down",
    "up",
    "ddrate",
    "uurate",
    "inact",
    "devcnt",
    "total_cnt",
    "count",
    "uptime",
    "device",
    "parent",
    "mesh",
    "clients",
    "devices",
    "devlist",
    "nodes",
    "connection_list",
    "traffic",
    "list",
    "data",
    "result",
    "protocol",
    "connected",
    "handshake",
    "last_handshake",
    "netmask",
    "gateway",
    "gwaddr",
    "dns",
    "mtu",
    "bssid",
    "parent_mac",
    "mac_address",
    "ip_address",
    "rx_packets",
    "tx_packets",
    "rx_errors",
    "tx_errors",
    "rx_dropped",
    "tx_dropped",
    "upspeed",
    "downspeed",
    "inbytes",
    "outbytes",
    "download",
    "upload",
    "version",
    "encryption",
    "hidden",
    "channel_width",
    "htmode",
    "hwmode",
    "txpower",
    "beacon_int",
    "wmm",
    "ieee80211r",
    "ieee80211w",
    "isolate",
    "maxassoc",
}

PRIVATE_FIELDS = {
    "raw",
    "key",
    "keys",
    "private_key",
    "public_key",
    "password",
    "passwd",
    "pwd",
    "passphrase",
    "psk",
    "token",
    "auth_token",
    "sysauth",
    "stok",
    "cookie",
    "cookies",
    "salt",
    "secret",
    "secrets",
    "credentials",
    "auth",
    "authentication",
}
WRAPPER_FIELDS = {
    "clients",
    "devices",
    "devlist",
    "nodes",
    "connection_list",
    "traffic",
    "list",
    "data",
    "result",
}


def selected(value):
    if is_dataclass(value):
        result = {
            f.name: selected(getattr(value, f.name)) for f in fields(value) if f.name != "raw"
        }
        consumed = (
            {"port", "label", "link", "speed", "duplex", "autoneg", "auto", "txbyte", "rxbyte"}
            if isinstance(value, EthernetPort)
            else (
                {"ssid", "encryption", "disabled", "hidden", "device", "mode"}
                if isinstance(value, WirelessInterface)
                else (
                    {"proto", "ipaddr", "netmask", "gateway", "ifname"}
                    if isinstance(value, LanConfig)
                    else None
                )
            )
        )
        if consumed is not None:
            result.update(
                selected(
                    {
                        key: item
                        for key, item in value.raw.items()
                        if key not in consumed and key not in result
                    }
                )
            )
        return result
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if key.lower() in PRIVATE_FIELDS:
                continue
            nested = isinstance(item, (Mapping, list, tuple))
            if key in WRAPPER_FIELDS and not nested:
                continue
            if key in PUBLIC_FIELDS:
                result[key] = selected(item)
            elif nested:
                # Preserve interface/profile containers around selected public fields.
                public = selected(item)
                if public and (not isinstance(public, list) or any(public)):
                    result[key] = public
        return result
    if isinstance(value, (list, tuple)):
        return [selected(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return None


async def read_network(client):
    readers = {
        "ports": "get_ethernet_ports",
        "lan": "get_lan_config",
        "wireless": "get_wireless_config",
        "features": "get_supported_features",
        "work_modes": "get_work_modes",
        "mesh": "get_mesh_clients",
        "mesh_nodes": "get_mesh_devices",
        "vpn": "get_vpn_status",
        "traffic": "get_traffic_stats",
    }

    async def read(key, method):
        if not callable(getattr(client, method, None)):
            return key, {"state": "unsupported", "data": None}
        try:
            value = await getattr(client, method)()
            if key == "wireless":
                value = [
                    WirelessInterface.from_api_response(k, dict(v))
                    for k, v in value.items()
                    if isinstance(v, Mapping) and "ssid" in v
                ]
            elif key == "features" and isinstance(value, Mapping):
                # Feature names vary by firmware; only boolean flags are exposed.
                value = {
                    k: v
                    for k, v in value.items()
                    if type(v) is bool or type(v) is int and v in (0, 1)
                }
                return key, {"state": "ready", "data": value}
            return key, {
                "state": "unavailable" if value is None else "ready",
                "data": selected(value),
            }
        except CudyUnsupportedError:
            return key, {"state": "unsupported", "data": None}
        except Exception:
            return key, {"state": "error", "data": None}

    results = await asyncio.gather(*(read(k, m) for k, m in readers.items()))
    return {"time": time.time(), "sections": dict(results)}
