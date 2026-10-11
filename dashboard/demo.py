"""Synthetic data for exploring the monitor without a router."""

import math
import time

from cudypy import AsyncCudyRouter, Device, EthernetPort, InterfaceStatus, LanConfig, SystemStatus
from cudypy.models import ConfigurationSections, FirmwareRecord, WorkMode

from .collector import device_data, system_data, wan_data
from .events import observation_details


class DemoRouter(AsyncCudyRouter):
    base_url = "demo://router"

    def __init__(self, *args, **kwargs):
        self.names = {}
        self.blocked = {}
        self.limits = {}
        self.boot = None
        self.wireless = {
            "wlan0": {
                "ssid": "Cudy Studio",
                "encryption": "psk2",
                "disabled": False,
                "hidden": False,
                "device": "radio0",
                "mode": "ap",
            },
            "wlan1": {
                "ssid": "Cudy Studio 5G",
                "encryption": "sae",
                "disabled": False,
                "hidden": False,
                "device": "radio1",
                "mode": "ap",
            },
        }

    async def close(self):
        pass

    async def authenticate(self, force=False, *, raise_errors=False):
        return True

    async def get_devices(self):
        devices = demo_devices(time.time())
        for device in devices:
            device.device_name = self.names.get(device.mac_address, device.device_name)
            device.has_internet = not self.blocked.get(device.mac_address, False)
            device.reported_online_seconds = 5400
            device.reported_upbytes = 234000000
            device.reported_downbytes = 1800000000
        return devices

    async def get_system_status(self):
        system = demo_system(time.time())
        if self.boot:
            system.uptime_seconds = int(time.time() - self.boot)
        return system

    async def get_interface_status(self, interface="wan"):
        return demo_wan(time.time())

    async def call_api(self, method, params=None, **kwargs):
        params = params or []
        if method == "devices.set_name":
            self.names[params[0]] = params[1]
        elif method == "devices.internet_block":
            self.blocked[params[1]] = bool(params[0])
        elif method == "devices.rate_limit":
            if len(params) == 2:
                self.limits[params[0]] = params[1]
            else:
                self.limits.pop(params[0], None)
        elif method == "wifi.set_conf":
            for section, changes in params[0].get("iface", {}).items():
                self.wireless.setdefault(section, {}).update(changes)
        elif method == "system.reboot":
            self.boot = time.time()
        else:
            raise ValueError("Unsupported demo operation")
        return {"result": True}

    async def get_client_rate_limit(self, mac):
        from cudypy import RateLimit

        value = self.limits.get(mac)
        return RateLimit.from_api_response(value) if value else None

    async def get_ethernet_ports(self):
        return [
            EthernetPort.from_api_response(
                {
                    "port": i,
                    "label": "WAN" if i == 0 else f"LAN {i}",
                    "link": i < 3,
                    "speed": 1000 if i < 3 else 0,
                    "duplex": True,
                    "txbyte": 1290000 * i,
                    "rxbyte": 9400000 * i,
                }
            )
            for i in range(5)
        ]

    async def get_lan_config(self):
        return LanConfig.from_api_response(
            {
                "proto": "static",
                "ipaddr": "192.0.2.1",
                "netmask": "255.255.255.0",
                "ifname": "br-lan",
            }
        )

    async def get_wireless_config(self):
        return ConfigurationSections(self.wireless)

    async def get_supported_features(self):
        return FirmwareRecord(
            {"mesh": True, "vpn": True, "qos": True, "ipv6": True, "cellular": False}
        )

    async def get_work_modes(self):
        return [
            WorkMode({"mode": "router", "name": "Router"}),
            WorkMode({"mode": "ap", "name": "Access point"}),
        ]

    async def get_mesh_clients(self):
        return FirmwareRecord(
            {
                "nodes": [
                    {"name": "Main router", "ip": "192.0.2.1", "online": True},
                    {"name": "Office node", "ip": "192.0.2.2", "online": True, "signal": -56},
                ]
            }
        )

    async def get_vpn_status(self):
        return FirmwareRecord(
            {
                "protocol": "WireGuard",
                "connected": True,
                "interface": "wg0",
                "rx_bytes": 45900000,
                "tx_bytes": 12900000,
            }
        )

    async def get_mesh_devices(self):
        return FirmwareRecord(
            {
                "nodes": [
                    {
                        "name": "Main router",
                        "model": "WR3000 · demo",
                        "ip": "192.0.2.1",
                        "online": True,
                    },
                    {
                        "name": "Office node",
                        "model": "WR3000 · demo",
                        "ip": "192.0.2.2",
                        "online": True,
                        "parent_mac": "02:00:00:00:00:01",
                    },
                ]
            }
        )

    async def get_traffic_stats(self):
        return FirmwareRecord({"rx_bytes": 12900000000, "tx_bytes": 2340000000, "uptime": 86400})


def demo_devices(now):
    names = [
        ("Studio laptop", "wifi", -48),
        ("Media server", "ethernet", None),
        ("Living room TV", "wifi", -63),
        ("Phone", "wifi", -52),
        ("Office workstation", "ethernet", None),
        ("Kitchen speaker", "wifi", -70),
    ]
    values = []
    for i, (name, connection, signal) in enumerate(names):
        wave = (math.sin(now / (75 + i * 11) + i) + 1) / 2
        values.append(
            Device(
                mac_address=f"02:00:00:00:00:{i + 1:02x}",
                ip_address=f"192.0.2.{10 + i}",
                device_name=name,
                connection_type=connection,
                signal_strength=signal,
                is_online=wave > 0.15,
                bandwidth_down=int(wave * (i + 1) * 185000),
                bandwidth_up=int(wave * (7 - i) * 13000),
                interface="wlan0" if signal else "eth0",
            )
        )
    return values


def demo_system(now):
    return SystemStatus.from_api_response(
        dict(
            model="WR3000 · demo",
            firmware="Synthetic firmware",
            uptime=int(now % 86400) + 3600,
            cpu_usage=round(8 + 4 * math.sin(now / 120), 1),
            processor="Dual-core",
            board_name="Demo board",
            revision="Demo V2",
            country="US",
            timestamp=int(now),
            memory=dict(total=256000, used=112000, available=144000, free=128000, cached=16000),
            swap=dict(total=0, used=0, free=0),
            root=dict(total=32000, used=16000, free=16000),
            tmp=dict(total=128000, used=8000, free=120000),
            lan_ip="192.0.2.1",
        )
    )


def demo_wan(now):
    return InterfaceStatus.from_api_response(
        dict(
            is_up=True,
            proto="dhcp",
            ifname="eth1",
            ipaddr="198.51.100.20",
            gwaddr="198.51.100.1",
            uptime=int(now % 86400),
            rx_bytes=int(now * 2100000),
            tx_bytes=int(now * 130000),
        )
    )


def seed(store, settings):
    if store.latest(settings.url):
        return
    now = time.time()
    previous = {}
    for index in range(1441):
        timestamp = now - (1440 - index) * 60
        devices = [device_data(d) for d in demo_devices(timestamp)]
        system = system_data(demo_system(timestamp), timestamp)
        outage = 920 <= index <= 938
        metrics = dict(
            up=None if outage else sum(d["up"] for d in devices),
            down=None if outage else sum(d["down"] for d in devices),
            wan_up=None if outage else 130000,
            wan_down=None if outage else 2100000,
            cpu=None if outage else system["cpu"],
            memory=None if outage else 43.75,
        )
        errors = (
            dict(
                devices="Router read failed", system="Router read failed", wan="Router read failed"
            )
            if outage
            else {}
        )
        snapshot = dict(
            time=timestamp,
            devices=devices,
            system=system,
            wan=wan_data(demo_wan(timestamp)),
            errors=errors,
            state="offline" if outage else "connected",
            metrics=metrics,
            collected_at=dict(devices=timestamp, system=timestamp, wan=timestamp),
        )
        events = []
        if index == 920:
            events.append(dict(kind="connection", message="Router reads unavailable"))
        elif index == 939:
            events.append(dict(kind="connection", message="Router reads recovered"))
        elif index == 1200:
            events.append(
                dict(kind="device_seen", message="Client appeared in list", mac=devices[0]["mac"])
            )
        for event in events:
            event["details"] = observation_details(event, snapshot, previous, settings.interval)
        store.record(settings.url, snapshot, metrics, events)
        previous = snapshot
