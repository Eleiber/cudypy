"""Context captured when a monitoring observation changes."""


def observation_details(event, snapshot, previous, interval):
    kind = event["kind"]
    if kind in ("device_seen", "device_absent"):
        source = snapshot if kind == "device_seen" else previous
        device = next((d for d in source.get("devices", []) if d["mac"] == event.get("mac")), {})
        return {
            "name": device.get("name"),
            "ip": device.get("ip"),
            "interface": device.get("interface"),
            "connection": device.get("connection"),
            "previous_client_read": previous.get("collected_at", {}).get("devices"),
            "in_client_list": kind == "device_seen",
        }
    if kind == "connection":
        return {
            "previous_state": previous.get("state"),
            "state": snapshot.get("state"),
            "read_errors": snapshot.get("errors", {}),
            "last_successful_reads": snapshot.get("collected_at", {}),
        }
    if kind == "wan":
        wan, old = snapshot.get("wan") or {}, previous.get("wan") or {}
        return {
            "previous_link_up": old.get("is_up"),
            "link_up": wan.get("is_up"),
            "interface": wan.get("interface"),
            "protocol": wan.get("protocol"),
            "ip": wan.get("ip"),
            "gateway": wan.get("gateway"),
            "previous_wan_read": previous.get("collected_at", {}).get("wan"),
        }
    if kind == "restart":
        system, old = snapshot.get("system") or {}, previous.get("system") or {}
        return {
            "previous_uptime_seconds": old.get("uptime"),
            "uptime_seconds": system.get("uptime"),
            "estimated_boot_time": system.get("boot_time"),
            "previous_system_read": previous.get("collected_at", {}).get("system"),
        }
    if kind == "gap":
        return {
            "gap_seconds": (
                snapshot["time"] - previous["time"] if previous.get("time") is not None else None
            ),
            "collection_interval_seconds": interval,
            "previous_sample_time": previous.get("time"),
        }
    return {}
