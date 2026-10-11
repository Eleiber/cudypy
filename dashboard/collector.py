"""One router client and a browser-independent sampling loop."""

import asyncio
import math
import time
from dataclasses import replace

from cudypy import AsyncCudyRouter, CudyAuthError, CudyDiscoveryError, CudyUnsupportedError

from .errors import connection_failure
from .events import observation_details


def number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def device_data(device):
    return dict(
        mac=device.mac_address.lower(),
        ip=device.ip_address,
        name=device.device_name or device.hostname or device.mac_address,
        hostname=device.hostname,
        connection=device.connection_type,
        interface=device.interface,
        signal=device.signal_strength,
        active=device.is_online,
        up=number(device.bandwidth_up),
        down=number(device.bandwidth_down),
        has_internet=device.has_internet,
        is_vpn=device.is_vpn,
        inactive_time=device.inactive_time,
        online_seconds=device.reported_online_seconds,
        reported_upbytes=device.reported_upbytes,
        reported_downbytes=device.reported_downbytes,
    )


def system_data(system, observed_at=None):
    memory = system.memory
    percent = None
    if memory and memory.total and memory.used is not None:
        percent = min(100, memory.used / memory.total * 100)
    return dict(
        model=system.model,
        firmware=system.firmware,
        uptime=system.uptime_seconds,
        cpu=system.cpu_usage,
        memory_percent=percent,
        load=system.load,
        processor=system.processor,
        lan_ip=system.lan_ip,
        country=system.country,
        revision=system.revision,
        localtime=system.localtime,
        timestamp=system.timestamp,
        board_name=system.board_name,
        rom=system.rom,
        device_type=system.device_type,
        serial_number=system.serial_number,
        mac_address=system.mac_address,
        boot_time=(
            observed_at - system.uptime_seconds
            if observed_at is not None and system.uptime_seconds is not None
            else None
        ),
        **{
            name: (
                {
                    key: getattr(resource, key)
                    for key in (
                        "total",
                        "used",
                        "free",
                        "available",
                        "shared",
                        "cached",
                        "buffered",
                    )
                }
                if (resource := getattr(system, name)) is not None
                else None
            )
            for name in ("memory", "swap", "root", "tmp")
        },
    )


def wan_data(wan):
    return dict(
        is_up=wan.is_up,
        protocol=wan.protocol,
        interface=wan.interface,
        ip=wan.ip_address,
        gateway=wan.gateway,
        uptime=wan.uptime_seconds,
        rx_bytes=wan.rx_bytes,
        tx_bytes=wan.tx_bytes,
    )


class Collector:
    def __init__(self, settings, store, router_factory=AsyncCudyRouter):
        self.settings = settings
        self.store = store
        self.factory = router_factory
        self.client = None
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.task = None
        self.snapshot = store.latest(settings.url)
        self.state = "starting" if settings.url else "unconfigured"
        self.failures = 0
        self.previous_wan = None
        self.previous_wan_time = None
        self.previous_clients = None
        self.previous_uptime = None

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        if self.client:
            await self.client.close()

    async def configure(self, url, password, token, salt):
        async with self.lock:
            candidate = self.factory(url, password=password, auth_token=token, salt=salt)
            try:
                if not await candidate.authenticate(raise_errors=True):
                    raise CudyAuthError("Password login rejected")
                # authenticate() accepts an existing token without a network request.
                if token:
                    await candidate.get_system_status()
            except BaseException:
                await candidate.close()
                raise
            if self.client:
                await self.client.close()
            self.client = candidate
            self.settings = replace(
                self.settings, url=candidate.base_url, password=password, token=token, salt=salt
            )
            self.snapshot = self.store.latest(candidate.base_url)
            self.previous_wan = self.previous_clients = self.previous_uptime = None
            self.previous_wan_time = None
            self.state = "starting"
            self.failures = 0
        self.wake.set()

    async def run(self):
        while True:
            started = asyncio.get_running_loop().time()
            if self.settings.url:
                try:
                    await self.collect()
                except Exception:
                    self.state = "collector_error"
                    self.failures += 1
            cadence = min(
                max(60, self.settings.interval), self.settings.interval * 2 ** min(self.failures, 3)
            )
            delay = max(0, cadence - (asyncio.get_running_loop().time() - started))
            try:
                if self.state in ("auth_required", "unconfigured"):
                    await self.wake.wait()
                else:
                    await asyncio.wait_for(self.wake.wait(), delay)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()

    async def collect(self, now=None):
        async with self.lock:
            now = time.time() if now is None else now
            try:
                if self.client is None:
                    try:
                        self.client = self.factory(
                            self.settings.url,
                            password=self.settings.password,
                            auth_token=self.settings.token,
                            salt=self.settings.salt,
                        )
                    except ValueError:
                        raise CudyAuthError("Router connection needs configuration") from None
                if not await self.client.authenticate(raise_errors=True):
                    raise CudyAuthError("Password login rejected")
            except Exception as error:
                results = [error, error, error]
            else:
                results = await asyncio.gather(
                    self.client.get_devices(),
                    self.client.get_system_status(),
                    self.client.get_interface_status("wan"),
                    return_exceptions=True,
                )
            old = self.snapshot or {}
            snapshot = dict(
                time=now,
                devices=old.get("devices", []),
                system=old.get("system"),
                wan=old.get("wan"),
                collected_at=dict(old.get("collected_at", {})),
                errors={},
            )
            metrics = {}
            events = []
            for name, result in zip(("devices", "system", "wan"), results):
                if isinstance(result, Exception):
                    error = (
                        connection_failure(
                            result,
                            token=not self.settings.password,
                            manual_salt=bool(self.settings.salt),
                        )[1]
                        if isinstance(result, (CudyAuthError, CudyDiscoveryError))
                        else (
                            "Not supported by this firmware"
                            if isinstance(result, CudyUnsupportedError)
                            else "Router read failed"
                        )
                    )
                    snapshot["errors"][name] = error
                    continue
                snapshot["collected_at"][name] = now
                if name == "devices":
                    snapshot[name] = [device_data(d) for d in result]
                    for direction in ("up", "down"):
                        values = [d[direction] for d in snapshot[name]]
                        metrics[direction] = (
                            sum(values) if all(v is not None for v in values) else None
                        )
                    current = {d["mac"] for d in snapshot[name] if d["mac"] != "unknown"}
                    if self.previous_clients is not None:
                        for mac in current - self.previous_clients:
                            events.append(
                                dict(kind="device_seen", message="Client appeared in list", mac=mac)
                            )
                        for mac in self.previous_clients - current:
                            events.append(
                                dict(
                                    kind="device_absent", message="Client absent from list", mac=mac
                                )
                            )
                    self.previous_clients = current
                elif name == "system":
                    snapshot[name] = system_data(result, now)
                    metrics.update(
                        cpu=number(result.cpu_usage), memory=snapshot[name]["memory_percent"]
                    )
                    if (
                        self.previous_uptime is not None
                        and result.uptime_seconds is not None
                        and result.uptime_seconds < self.previous_uptime
                    ):
                        events.append(
                            dict(kind="restart", message="Router uptime counter restarted")
                        )
                        self.previous_wan = None
                    self.previous_uptime = result.uptime_seconds
                else:
                    wan = wan_data(result)
                    if self.previous_wan is not None:
                        prev = self.previous_wan
                        elapsed = now - self.previous_wan_time
                        uninterrupted = 0 < elapsed <= self.settings.interval * 2.5
                        uptime_ok = (
                            wan["uptime"] is None
                            or prev["uptime"] is None
                            or wan["uptime"] >= prev["uptime"]
                        )
                        if uninterrupted and uptime_ok and wan["interface"] == prev["interface"]:
                            for direction, counter in (("up", "tx_bytes"), ("down", "rx_bytes")):
                                a, b = wan[counter], prev[counter]
                                if a is not None and b is not None and a >= b:
                                    metrics["wan_" + direction] = (a - b) / elapsed
                        if wan["is_up"] is not None and wan["is_up"] != prev["is_up"]:
                            events.append(
                                dict(
                                    kind="wan",
                                    message="WAN link up" if wan["is_up"] else "WAN link down",
                                )
                            )
                    self.previous_wan, self.previous_wan_time = wan, now
                    snapshot[name] = wan
            errors = snapshot["errors"]
            network = old.get("network")
            if not errors and (network is None or now - network["time"] >= 60):
                from .network import read_network

                network = await read_network(self.client)
                network["time"] = now
            snapshot["network"] = network
            state = (
                "auth_required"
                if any(isinstance(r, CudyAuthError) for r in results)
                else "offline" if len(errors) == 3 else "degraded" if errors else "connected"
            )
            connection_error = next(
                (
                    errors[name]
                    for name, result in zip(("devices", "system", "wan"), results)
                    if isinstance(result, (CudyAuthError, CudyDiscoveryError))
                ),
                None,
            )
            snapshot["connection_error"] = connection_error if state == "auth_required" else None
            if len(errors) == 3 and isinstance(results[0], CudyDiscoveryError):
                snapshot["connection_error"] = connection_error
            if state != old.get("state"):
                messages = {
                    "auth_required": connection_error,
                    "offline": "Router reads unavailable",
                    "degraded": "Some router reads unavailable",
                    "connected": "Router reads recovered" if old else "Monitoring started",
                }
                events.append(dict(kind="connection", message=messages[state]))
            if old and now - old["time"] > self.settings.interval * 2.5:
                events.append(dict(kind="gap", message="Collection resumed after a sampling gap"))
            snapshot.update(state=state, metrics=metrics)
            for event in events:
                event["details"] = observation_details(event, snapshot, old, self.settings.interval)
            await asyncio.to_thread(self.store.record, self.settings.url, snapshot, metrics, events)
            if self.settings.retention_days is not None:
                await asyncio.to_thread(
                    self.store.prune, now - self.settings.retention_days * 86400
                )
            self.snapshot = snapshot
            self.state = state
            self.failures = self.failures + 1 if state == "offline" else 0
