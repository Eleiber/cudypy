# Cudy Monitor

A local monitoring dashboard built with FastAPI, React, TypeScript, Vite and
SQLite. A background collector reads the router independently of browser tabs.
History survives page reloads and process restarts.

## Start

From the repository root, with Python 3.10+ and Node.js 22.18+:

```sh
python -m pip install -e ".[async]" -r dashboard/requirements.txt
npm --prefix dashboard/frontend ci
npm --prefix dashboard/frontend run build
python -m dashboard
```

Open `http://127.0.0.1:8000` and enter the router address and administrator password
in Connection settings. Password login discovers the router's salt over mDNS;
use a literal router IP on the local network. Session tokens are available as
an alternative authentication method. Advanced authentication accepts a known
salt when mDNS is unavailable, such as across subnets or with multicast blocked.
Alternatively, set `ROUTER_URL` and `ROUTER_PASSWORD` or `ROUTER_TOKEN` before
starting; `ROUTER_SALT` provides the advanced salt override.
Bare IP addresses and hostnames default to HTTP, including optional ports.
Use an explicit `https://` address for HTTPS.

Password login creates a router session. The browser keeps its token and router
address in an HttpOnly, SameSite=Strict cookie scoped to the monitor's API. Passwords
stay in server memory. Enable **Remember in this browser** to retain the cookie for
up to 30 days; otherwise it is a session cookie. The router can expire its token
earlier, requiring another login. **Forget browser session** removes the cookie
while keeping current monitoring active. Unchecking Remember and saving replaces
the persistent cookie with a session cookie.

After restarting the monitor, open the dashboard in that browser to restore the
router session and resume collection. An already running monitor continues
collecting when the browser is closed. For collection immediately after a server
restart with no browser open, use environment connection settings. Those settings
take precedence over a browser session; a matching router address without credentials
can reuse the browser token. Cookies belong to the browser and monitor address/port,
so another browser or port requires connecting there once.
Changing the router keeps each origin's history separate.
Connection settings are verified before saving. A rejected password or expired
token leaves the form open with an error; discovery and connection failures
have separate messages. A failed change preserves the active connection.

Explore synthetic data without a router:

```sh
python -m dashboard --demo
```

Demo mode seeds a day of samples and uses a separate `instance/demo.sqlite3`
database. The UI identifies demo data explicitly.
All six router controls and the connection form are available in demo mode.
Remembering a demo connection is simulated and does not create a router session cookie.
Client names, Internet access, limits, Wi-Fi settings and reboot effects are
simulated in memory and reset when the server restarts; no router is contacted.

For real router data, start without `--demo`. If the demo is already running,
start a separate monitor on another port:

```sh
python -m dashboard --port 8001
```

Open `http://127.0.0.1:8001`, then enter the router address and current password
in Connection settings. Leave `DASHBOARD_DEMO` unset or set to `0` for this
process. Collection starts after connecting; router configuration changes
require a separate action and confirmation. Real monitoring uses
`instance/monitor.sqlite3`, separate from the demo database.

Open Appearance to preview Graphite, Midnight, Ember, Light or System. Graphite
is the default, and the preference is saved in the browser. System follows the
operating system's light/dark preference. Page and dialog transitions respect
the operating system's reduced-motion setting.

## Monitoring

Click a client to open its Overview, History and Manage tabs in a side panel.
Client rows also have shortcuts for renaming, Internet access and rate limits.
Client links in events and network observations open the same panel. Page and
client links support browser Back/Forward and survive reloads.
The overview's device list supports search, filtering, sorting and pagination
in place; page size can be changed without navigating to another section.
Click any event to inspect its time, meaning and recorded context, including
device identity, state changes, failed reads and sampling gaps. Earlier events
can recover context from saved samples when those samples are still available.
The calendar button selects custom dates, including history older than the
preset ranges. Chart and CSV responses aggregate the selected period into a
bounded number of time buckets.

Traffic rates default to **Mbps** (megabits per second). The Traffic units
selector also offers **MB/s** (decimal megabytes per second) and **MiB/s**
(binary mebibytes per second), and saves the choice in the browser. Metrics,
device tables and chart axes/tooltips use the same preference. One byte is eight
bits; 111 MiB/s is approximately 931 Mbps. Stored samples and CSV rate values
remain in bytes per second. Byte counters represent accumulated data, not rates.

Uptime includes days, hours, minutes and seconds. Estimated boot time uses the
monitor's sample timestamp minus the router's reported uptime, displayed with
seconds and the browser's time zone. Network details includes the same router
health and identity fields as the overview, plus parsed memory, swap and
filesystem counters, WAN counters and selected radio/interface observations.

- Client upload/download rates, observed peaks and sampling success.
- WAN rates calculated from consecutive interface counters.
- Router uptime, reported CPU, memory utilization and interface addresses.
- CPU and memory history, Ethernet link speed/duplex/counters, configured Wi-Fi
  networks, LAN settings, firmware capabilities, operating modes and selected
  mesh clients/devices, VPN and traffic observations.
- Client Internet/VPN flags, reported online duration and byte counters, plus
  weak-signal observations on the Network page.
- Searchable device inventory, including previously seen clients, with individual
  rate and Wi-Fi signal history, and first/last-seen timestamps.
- One-hour, one-day, seven-day and thirty-day views, chart zoom and CSV exports.
- Events for failed/recovered reads, WAN link changes, uptime resets, client-list
  changes and collection gaps.

Pausing the live view freezes its time range; the collector continues running.
Closing the browser also leaves collection running. Stopping the server stops
collection. The next start resumes the history with a gap for the stopped period.

Client rates include router-reported traffic and do not establish cumulative
Internet usage. Client-list membership and the inactivity heuristic do not prove
reachability. Missing values, failed reads, counter resets and long sampling
pauses remain gaps rather than zero traffic. Chart buckets containing a missing
value retain that gap; peaks are calculated from original samples.

## Storage and collection

| Setting | Default | Meaning |
| --- | --- | --- |
| `DASHBOARD_DATABASE` | `instance/monitor.sqlite3` | SQLite database path; `--database` overrides it. |
| `DASHBOARD_INTERVAL` | `6` | Collection cadence in seconds, from 5 to 300. |
| `DASHBOARD_RETENTION_DAYS` | `0` | Unlimited retention by default. A positive value removes samples, observations, events and devices last seen before that age in days. |

Monitoring settings changes the collection interval and optional retention
limit. These preferences are saved in the database and take precedence over
the startup defaults above on subsequent runs. Expired records are removed
during collection; disabling a limit does not restore previously removed data.
With unlimited retention, disk usage grows as samples accumulate.

System status, WAN interface status and client-list reads are collected each
cycle, with a default six-second cadence measured from the start of each cycle.
The browser checks current readings every second and updates history, inventory
statistics and events every five seconds. Live client rates use the latest
sample, while averages and peaks cover the selected history range. Collection
duration and router response time can delay updates; failed reads back off.
Additional network reads run once per minute and report independent
availability. One client is shared by the collector and explicit controls;
monitoring views read saved observations. Opening Controls also reads the
selected client's configured bandwidth limits.
When all reads are unavailable, collection backs off to at most 60 seconds. Authentication rejection
pauses collection until credentials change or a refresh is requested.

The database stores selected monitoring fields and device identifiers, not raw
RPC payloads, configuration secrets or session tokens. Passwords stay in server
memory; browser cookies hold session tokens. Keep the database directory across
restarts to retain history.
For a live backup, use SQLite's backup API; copying an active database file alone
can miss its WAL contents.

Run one server process per database. The application binds to loopback and checks
Host/Origin headers. It is intended for local use. `--port` changes the listen
port.

## Router controls

The client panel and Router settings expose the library's existing write helpers:

| Control | Library method |
| --- | --- |
| Rename client and metadata | `set_client_name()` |
| Block or unblock Internet access | `set_client_internet_blocked()` |
| Set both Mbps limits | `set_client_rate_limit()` |
| Remove configured limits | `clear_client_rate_limit()` |
| Change SSID/enabled state or submit advanced Wi-Fi JSON | `set_wifi_config()` |
| Reboot | `reboot()` |

Review the target and parameters, then explicitly confirm submission. Commands
are sent once and never automatically retried. A timeout can leave the result
uncertain; inspect the router before submitting again. Wi-Fi changes, blocking
the current client and reboot can interrupt connectivity. Firmware support varies.

Request validation, helper dispatch, failure handling and demo behavior are
covered by automated tests. Configuration writes have not been tested against
live hardware. Action events store the operation and client MAC, without
configuration values or router acknowledgements. Advanced Wi-Fi JSON uses the
library's `iface`, `radio`, `mld` and `access_filter` format; it is not a copy of
the flat wireless read response.

Client controls stay attached to the selected client. Router settings opens
Wi-Fi and reboot dialogs; each wireless network also links to its Wi-Fi form
from the Network view.

## Development

Install backend test dependencies and start the API in one terminal:

```sh
python -m pip install -e ".[dev]" -r dashboard/requirements-dev.txt
python -m dashboard --demo
```

In another terminal:

```sh
npm --prefix dashboard/frontend run dev
```

Vite serves `http://127.0.0.1:5173` and proxies API requests to port 8000.

```sh
python -m pytest tests/test_dashboard.py -o addopts=
npm --prefix dashboard/frontend run check
npm --prefix dashboard/frontend run format:check
npm --prefix dashboard/frontend run build
cd dashboard/frontend
npx playwright install chromium
npm run test:e2e
```

Browser tests start the demo server and exercise desktop/mobile monitoring,
device history, saved history after reload, export, settings, API failures,
theme persistence and contrast, linked navigation, dialog focus, keyboard tabs,
reduced motion, network observations and confirmed simulated writes.
Set `DASHBOARD_PYTHON` to the virtual environment's Python executable if `python`
does not resolve to it. Test results and screenshots are written to
`dashboard/frontend/test-results/`.
