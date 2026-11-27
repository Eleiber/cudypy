# Feature coverage and limits

See the [model reference](models.md) for getter return types and the
[read-method checklist](read-coverage.md) for RPC coverage.

CudyPy covers core status reads, selected configuration reads, and a small set
of client/Wi-Fi writes rather than complete router-panel parity. Request and
response structures follow the Cudy app RPC and web interface; firmware support
varies by model and version.

| Area | Present | Work remaining |
| --- | --- | --- |
| Transport/auth | Token sessions, bounded read retries, numeric/unsupported errors | Preserve behavior as coverage expands |
| System/network | System/interface models, Ethernet ports, work modes, LAN configuration and DHCP section models | Hardware/model variation retained through optional fields and `.raw` exports |
| Clients | Full list, filters, direct details, rate-limit and schedule reads; offline-tested controls; explicit unknown activity, elapsed seconds and native counters | Counter viewpoint/reset semantics and hardware write behavior remain explicitly unverified |
| Wi-Fi | WDS/WPS status, schedule/configuration records, typed selected interface, advanced source-backed configuration writes | Hardware write compatibility intentionally unverified; firmware-specific setting constraints remain caller-managed |
| Mesh/VPN | Structured topology/status/configuration and explicit client/connection page models with distinct capability handling | Detailed field schemas and node-specific mesh hardware compatibility remain unverified; no guessed node IDs or topology mutations |
| Diagnostics/maintenance | Traffic read, firmware/apply status reads, reboot | Active scans, upgrades, ping tests, and factory resets are not wrapped |
| Packaging/docs | Offline suite, installable package, expanded examples, protocol/live evidence and compatibility guide | See explicit compatibility limits in the compatibility guide |

## What is not full panel parity

Current write helpers cover basic client controls, advanced Wi-Fi configuration,
and reboot. They do not provide a complete firewall/NAT editor, all
VPN-profile management, every WAN/LAN/DHCP write, firmware maintenance workflow,
mesh enrollment/roaming, or every browser form. The dashboard exposes the
library's six existing write helpers through explicit review and confirmation,
with synthetic demo behavior and offline tests. Hardware writes remain unverified.

Mutation envelopes, positional arguments and known primitive fields follow
the inspected APK callers and are tested offline. Typed models cover selected
read fields, while raw mappings preserve firmware-specific structures. In
particular, the advanced Wi-Fi writer does not validate every possible setting
or guarantee identical behavior across firmware versions. See the operation
guides for exact contracts, side effects and validation boundaries.

## Dashboard and async

The [dashboard](../dashboard/README.md) provides background collection, persistent
SQLite history, per-client graphs, router health, events and CSV exports.
It monitors one active router and retains separate histories when the connection
changes. Multi-router collection, alerts and broader router configuration remain
future work. [AsyncCudyRouter](async.md) provides native
asyncio transport for the same named operations as the synchronous client.
