import { Dropdown, Modal } from './ui';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  Cable,
  CalendarRange,
  ChevronRight,
  Clock3,
  Download,
  HardDrive,
  History as HistoryIcon,
  LayoutDashboard,
  Monitor,
  Pause,
  Play,
  Radio,
  RefreshCw,
  Settings,
  Signal,
  Wifi,
  X,
  Pencil,
  SlidersHorizontal,
  Shield,
  Palette,
  Power,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  Brush,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { Config, Device, Event, History, Status, Summary } from './types';
import Network from './Network';
import Controls from './Controls';
import MonitoringSettings from './MonitoringSettings';
import DateRange from './DateRange';
import { routerOrigin, sameRouter } from './connection';
import type { Operation } from './Controls';
import { Appearance, themes, useTheme } from './themes';
import { useTraffic, trafficUnits } from './traffic';
import { duration, fullTimestamp, bootTime } from './format';
import Timeline from './Events';
import DeviceFilters from './DeviceFilters';
import Pagination, { usePagination } from './Pagination';

import { useNavigation } from './navigation';
const ranges = [
  { label: '1 hour', seconds: 3600 },
  { label: '24 hours', seconds: 86400 },
  { label: '7 days', seconds: 604800 },
  { label: '30 days', seconds: 2592000 },
];
const labels: Record<string, string> = {
  connected: 'Collecting',
  degraded: 'Partial data',
  offline: 'Router unavailable',
  auth_required: 'Authentication required',
  starting: 'Connecting',
  unconfigured: 'Connect a router',
  stale: 'Collection delayed',
  collector_error: 'Collection failed',
};
const date = (time: number) =>
  new Date(time * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
const clock = (time: number) =>
  new Date(time * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
class APIError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}
async function api<T>(path: string, init?: RequestInit, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, { ...init, signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error('Monitor server unavailable. Check that it is running and try again.');
  }
  const body = await response.json();
  if (!response.ok)
    throw new APIError(
      typeof body.detail === 'string' ? body.detail : 'Request failed',
      response.status,
    );
  return body as T;
}

function Chart({
  history,
  wan = false,
  health = false,
  cpu = false,
  signal = false,
}: {
  history: History | null;
  wan?: boolean;
  health?: boolean;
  cpu?: boolean;
  signal?: boolean;
}) {
  const { rate } = useTraffic();
  const points = history?.points || [];
  const fields = signal
    ? ['signal']
    : health
      ? [cpu ? 'cpu' : 'memory']
      : wan
        ? ['wan_up', 'wan_down']
        : ['up', 'down'];
  const available = points.some((p) => fields.some((field) => p[field as keyof typeof p] != null));
  if (!points.length || !available)
    return (
      <div className="chart-empty">
        <HistoryIcon size={30} />
        <strong>{points.length ? 'No values for this metric' : 'No samples in this period'}</strong>
        <span>
          {points.length
            ? 'The router has not supplied usable values in this period.'
            : 'History builds while the monitor is running.'}
        </span>
      </div>
    );
  const common = (
    <>
      <CartesianGrid strokeDasharray="3 5" vertical={false} stroke="var(--border)" />
      <XAxis
        dataKey="time"
        type="number"
        domain={['dataMin', 'dataMax']}
        tickFormatter={history!.end - history!.start > 86400 ? date : clock}
        tick={{ fontSize: 13, fill: 'var(--muted)' }}
        tickLine={false}
        axisLine={false}
        minTickGap={50}
      />
      <YAxis
        width={85}
        domain={signal ? [-100, -20] : [0, 'auto']}
        tickFormatter={signal ? (v) => `${v} dBm` : health ? (v) => (cpu ? `${v}` : `${v}%`) : rate}
        tick={{ fontSize: 13, fill: 'var(--muted)' }}
        tickLine={false}
        axisLine={false}
      />
      <Tooltip
        labelFormatter={(v) => date(Number(v))}
        formatter={(v, name) => [
          signal
            ? `${Number(v).toFixed(0)} dBm`
            : health
              ? `${Number(v).toFixed(1)}${cpu ? '' : '%'}`
              : rate(Number(v)),
          name,
        ]}
        contentStyle={{
          borderRadius: 10,
          border: '1px solid var(--border)',
          background: 'var(--surface)',
          color: 'var(--text)',
          fontSize: 14,
        }}
      />
      <Brush
        dataKey="time"
        height={22}
        stroke="var(--border)"
        fill="var(--surface)"
        travellerWidth={6}
        tickFormatter={clock}
      />
    </>
  );
  return (
    <div className="chart" data-testid="history-chart">
      <ResponsiveContainer width="100%" height="100%">
        {health || signal ? (
          <LineChart data={points} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
            {common}
            <Line
              type="linear"
              dataKey={signal ? 'signal' : cpu ? 'cpu' : 'memory'}
              name={signal ? 'Signal' : cpu ? 'CPU usage' : 'Memory used'}
              stroke="var(--chart-primary)"
              strokeWidth={2}
              dot={points.length < 3 ? { r: 3 } : false}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        ) : (
          <AreaChart data={points} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="downGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-primary)" stopOpacity={0.2} />
                <stop offset="100%" stopColor="var(--chart-primary)" stopOpacity={0.01} />
              </linearGradient>
            </defs>
            {common}
            <Area
              type="linear"
              dataKey={wan ? 'wan_down' : 'down'}
              name="Download"
              stroke="var(--chart-primary)"
              fill="url(#downGradient)"
              dot={points.length < 3 ? { r: 3 } : false}
              strokeWidth={2}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Area
              type="linear"
              dataKey={wan ? 'wan_up' : 'up'}
              name="Upload"
              stroke="var(--chart-secondary)"
              fill="transparent"
              dot={points.length < 3 ? { r: 3 } : false}
              strokeWidth={2}
              connectNulls={false}
              isAnimationActive={false}
            />
          </AreaChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

function Metric({
  label,
  value,
  note,
  icon,
  accent = false,
  onClick,
}: {
  label: string;
  value: string;
  note: string;
  icon: ReactNode;
  accent?: boolean;
  onClick?: () => void;
}) {
  const Tag = onClick ? 'button' : 'div';
  return (
    <Tag
      className={`metric ${accent ? 'accent' : ''} ${onClick ? 'metric-link' : ''}`}
      onClick={onClick}
    >
      <div className="metric-top">
        {label}
        <span>{icon}</span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-note">{note}</div>
    </Tag>
  );
}
function ConnectionIcon({ device }: { device: Device }) {
  return (
    <span className={`device-icon ${device.connection === 'wifi' ? 'wireless' : ''}`}>
      {device.connection === 'wifi' ? (
        <Wifi size={18} />
      ) : device.connection === 'ethernet' ? (
        <Cable size={18} />
      ) : (
        <Monitor size={18} />
      )}
    </span>
  );
}
function DeviceTable({
  devices,
  onSelect,
  onAction,
  resetKey,
}: {
  devices: Device[];
  onSelect: (mac: string) => void;
  onAction: (mac: string, operation: Operation) => void;
  resetKey?: string;
}) {
  const { rate } = useTraffic();
  const pager = usePagination(devices.length, 10, resetKey);
  return (
    <>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Device</th>
              <th>Observation</th>
              <th>Download</th>
              <th>Upload</th>
              <th>Signal</th>
              <th>Last seen</th>
              <th>
                <span className="sr-only">Details</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {devices.slice(pager.offset, pager.offset + pager.size).map((d) => (
              <tr
                key={d.mac}
                onClick={(e) => {
                  if (!(e.target as HTMLElement).closest('button')) onSelect(d.mac);
                }}
              >
                <td>
                  <button className="device-name" onClick={() => onSelect(d.mac)}>
                    <ConnectionIcon device={d} />
                    <span>
                      <strong>{d.name}</strong>
                      <small>{d.ip}</small>
                    </span>
                  </button>
                </td>
                <td>
                  <span className={`tag ${d.present === true ? 'good' : ''}`}>
                    {d.present === null
                      ? 'Unknown'
                      : d.present
                        ? 'In client list'
                        : 'Previously seen'}
                  </span>
                </td>
                <td className="numeric">{d.present ? rate(d.down) : '—'}</td>
                <td className="numeric">{d.present ? rate(d.up) : '—'}</td>
                <td className="numeric">{d.signal == null ? '—' : `${d.signal} dBm`}</td>
                <td className="muted">{date(d.last_seen)}</td>
                <td>
                  <div className="row-actions" onClick={(e) => e.stopPropagation()}>
                    <button
                      className="icon-button"
                      aria-label={`Rename ${d.name}`}
                      title="Rename"
                      onClick={() => onAction(d.mac, 'rename')}
                    >
                      <Pencil size={15} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label={`${d.has_internet === false ? 'Unblock' : 'Block'} ${d.name}`}
                      title="Internet access"
                      onClick={() => onAction(d.mac, 'internet')}
                    >
                      <Shield size={15} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label={`Limit ${d.name}`}
                      title="Rate limits"
                      onClick={() => onAction(d.mac, 'limit')}
                    >
                      <SlidersHorizontal size={15} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!devices.length && <div className="empty">No matching devices.</div>}
      </div>
      <Pagination pager={pager} label="Devices" />
    </>
  );
}

export default function App() {
  const { rate, unit, setUnit } = useTraffic();
  const { view, setView, selected, setSelected } = useNavigation();
  const { theme, setTheme } = useTheme();
  const [appearanceOpen, setAppearanceOpen] = useState(false);
  const [infoOpen, setInfoOpen] = useState<'connection' | null>(null);
  const [monitoringOpen, setMonitoringOpen] = useState(false);
  const [rangeOpen, setRangeOpen] = useState(false);
  const [deviceTab, setDeviceTab] = useState('overview');
  const [deviceOperation, setDeviceOperation] = useState<Operation>('rename');
  const [routerAction, setRouterAction] = useState<{
    operation: Operation;
    section?: string;
  } | null>(null);
  const [toast, setToast] = useState('');
  const [period, setPeriod] = useState(86400);
  const [frozen, setFrozen] = useState<number | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [savedDevices, setDevices] = useState<Device[]>([]);
  const [events, setEvents] = useState<Event[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('name');
  const [filter, setFilter] = useState('all');
  const [source, setSource] = useState('clients');
  const [error, setError] = useState('');
  const [statusError, setStatusError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const [health, setHealth] = useState(false);
  const activeMac = ''; // Device history loads inside the side panel.

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const load = async () => {
      try {
        const next = await api<Status>('status', undefined, controller.signal);
        if (!stopped) {
          setStatus(next);
          setStatusError('');
        }
      } catch (e) {
        if (!stopped) setStatusError(e instanceof Error ? e.message : 'Monitor unavailable');
      } finally {
        if (!stopped) timer = setTimeout(load, 1000);
      }
    };
    void load();
    return () => {
      stopped = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [revision]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const load = async () => {
      const end = frozen || Date.now() / 1000;
      const query = `start=${end - period}&end=${end}`;
      try {
        const [nextHistory, inventory, timeline, nextSummary] = await Promise.all([
          api<History>(
            `history?${query}${activeMac ? `&mac=${encodeURIComponent(activeMac)}` : ''}`,
            undefined,
            controller.signal,
          ),
          api<{ devices: Device[] }>(`devices?${query}`, undefined, controller.signal),
          api<{ events: Event[] }>(
            `events?${query}${activeMac ? `&mac=${encodeURIComponent(activeMac)}` : ''}`,
            undefined,
            controller.signal,
          ),
          api<Summary>(`summary?${query}`, undefined, controller.signal),
        ]);
        if (stopped) return;
        setHistory(nextHistory);
        setDevices(inventory.devices);
        setEvents(timeline.events);
        setSummary(nextSummary);
        setError('');
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : 'Monitor unavailable');
      } finally {
        if (!stopped) timer = setTimeout(load, 5000);
      }
    };
    setHistory(null);
    void load();
    return () => {
      stopped = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [period, frozen, activeMac, revision]);

  const chooseDevice = useCallback(
    (mac: string) => {
      setSelected(mac);
      setDeviceTab('overview');
      setDeviceOperation('rename');
    },
    [setSelected],
  );
  const openDeviceAction = (mac: string, operation: Operation) => {
    setSelected(mac);
    setDeviceOperation(operation);
    setDeviceTab('manage');
  };
  const submitted = () => {
    setRevision((v) => v + 1);
    setToast(status?.demo ? 'Demo change applied' : 'Operation submitted');
  };
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(''), 5000);
    return () => clearTimeout(timer);
  }, [toast]);
  const refresh = async () => {
    setRefreshing(true);
    try {
      await api('refresh', { method: 'POST' });
      setTimeout(() => setRevision((v) => v + 1), 500);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Refresh unavailable');
    } finally {
      setRefreshing(false);
    }
  };
  const snapshot = status?.snapshot;
  const lastRead = snapshot?.collected_at.devices;
  const liveDevices = new Map(snapshot?.devices.map((d) => [d.mac, d]));
  const devices = savedDevices.map((d) => {
    const live = liveDevices.get(d.mac);
    if (!lastRead || lastRead < d.last_seen) return d;
    return {
      ...d,
      ...(live || {}),
      last_seen: live ? lastRead : d.last_seen,
      present: snapshot?.errors.devices ? null : !!live,
    };
  });
  const device = devices.find((d) => d.mac === selected);
  const loadError = statusError || error;
  const system = snapshot?.system;
  const wan = snapshot?.wan;
  const metrics = snapshot?.metrics;
  const listed = devices.filter((d) => d.present === true).length;
  const lastGood = snapshot?.collected_at.devices;
  const clientStale = !!loadError || !!snapshot?.errors.devices || !!status?.stale;
  const visibleDevices = devices
    .filter((d) => `${d.name} ${d.ip} ${d.mac}`.toLowerCase().includes(search.toLowerCase()))
    .filter(
      (d) =>
        filter === 'all' || (filter === 'present' ? d.present === true : d.connection === filter),
    )
    .sort((a, b) =>
      sort === 'name'
        ? a.name.localeCompare(b.name)
        : sort === 'last_seen'
          ? b.last_seen - a.last_seen
          : (b[sort as 'down' | 'up'] ?? -1) - (a[sort as 'down' | 'up'] ?? -1),
    );
  const query = history
    ? `start=${history.start}&end=${history.end}${activeMac ? `&mac=${encodeURIComponent(activeMac)}` : ''}`
    : '';

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a
          className="brand"
          href="#"
          onClick={(e) => {
            e.preventDefault();
            setView('overview');
          }}
        >
          <span className="brand-mark">
            <Radio size={23} />
          </span>
          <span>
            Cudy<span className="brand-sub">MONITOR</span>
          </span>
        </a>
        <button
          className="workspace"
          onClick={() => setView('network')}
          title="View router and network details"
        >
          <span className="workspace-dot" />
          <span>
            {system?.model || 'Your router'}
            <small>Local network</small>
          </span>
          <ChevronRight size={14} />
        </button>
        <span className="nav-label">WORKSPACE</span>
        <nav aria-label="Main navigation">
          {(
            [
              ['overview', LayoutDashboard, 'Overview'],
              ['devices', Monitor, 'Devices'],
              ['history', HistoryIcon, 'History'],
              ['events', Activity, 'Events'],
              ['network', Cable, 'Network'],
              ['controls', Settings, 'Router settings'],
            ] as const
          ).map(([key, Icon, label]) => (
            <button
              key={key}
              title={label}
              className={`sidebar-link ${view === key ? 'active' : ''}`}
              aria-current={view === key ? 'page' : undefined}
              onClick={() => setView(key)}
            >
              <Icon size={19} />
              {label}
              {key === 'devices' && <span className="nav-count">{devices.length}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <button
            className="sidebar-link"
            title="Connection settings"
            onClick={() => setSettingsOpen(true)}
          >
            <Settings size={19} />
            Connection settings
          </button>
          <button
            className="sidebar-link"
            title="Monitoring settings"
            onClick={() => setMonitoringOpen(true)}
          >
            <HardDrive size={19} />
            Monitoring settings
          </button>
          <button
            className="sidebar-link"
            title="Appearance"
            onClick={() => setAppearanceOpen(true)}
          >
            <Palette size={19} />
            Appearance
          </button>
          <a
            className="sidebar-footer"
            href="https://github.com/Eleiber/cudypy"
            target="_blank"
            rel="noopener noreferrer"
          >
            CudyPy <ArrowUpRight size={15} />
          </a>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <span className="breadcrumb">
            <button onClick={() => setView('overview')}>Overview</button> <ChevronRight size={13} />{' '}
            <strong>
              {view === 'controls' ? 'Router settings' : view[0].toUpperCase() + view.slice(1)}
            </strong>
          </span>
          <div className="topbar-right">
            <div
              className="traffic-unit-control"
              title="Traffic rate units: Mbps uses bits; MB/s and MiB/s use bytes."
            >
              <Dropdown
                aria-label="Traffic units"
                value={unit}
                onValueChange={(value) => setUnit(value as typeof unit)}
              >
                {trafficUnits.map((option) => (
                  <option value={option} key={option}>
                    {option}
                  </option>
                ))}
              </Dropdown>
            </div>
            <Dropdown aria-label="Color theme" value={theme} onValueChange={(e) => setTheme(e)}>
              {themes.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </Dropdown>
            {status?.demo && <span className="tag demo">Demo · synthetic data</span>}
            <button
              onClick={() => setInfoOpen('connection')}
              title="View collection status"
              aria-label="View collection status"
              className={`collector-status ${status?.state === 'connected' && !status.stale && !loadError ? 'healthy' : 'attention'}`}
            >
              <i />
              {loadError ? 'Monitor unavailable' : labels[status?.state || 'starting']}
            </button>
            <button
              className="button"
              aria-label="Connection settings"
              onClick={() => setSettingsOpen(true)}
            >
              <Settings size={15} />
            </button>
          </div>
        </header>
        <div className="page-content" key={view}>
          <div className="page-heading">
            <div>
              <h1>
                {view === 'overview'
                  ? 'Network overview'
                  : view === 'devices'
                    ? 'Devices'
                    : view === 'history'
                      ? 'History'
                      : view === 'network'
                        ? 'Network details'
                        : view === 'controls'
                          ? 'Router settings'
                          : 'Event timeline'}
              </h1>
              <p>
                {view === 'overview'
                  ? 'Traffic, router health, and history collected in the background.'
                  : view === 'devices'
                    ? 'Current clients and saved device inventory.'
                    : view === 'history'
                      ? 'Recorded traffic and router health.'
                      : view === 'network'
                        ? 'Ethernet, wireless, LAN, mesh, and VPN observations.'
                        : view === 'controls'
                          ? 'Wireless configuration and router maintenance.'
                          : 'Connection, client and router events.'}
              </p>
            </div>
            <button className="button" onClick={refresh} disabled={refreshing}>
              <RefreshCw size={15} className={refreshing ? 'spin' : ''} />
              Refresh
            </button>
          </div>
          {(loadError ||
            (status &&
              (status.stale ||
                status.state === 'auth_required' ||
                status.state === 'offline' ||
                status.state === 'unconfigured' ||
                status.state === 'degraded'))) && (
            <div className="notice" role="status">
              <Activity size={18} />
              <div>
                <strong>{loadError || snapshot?.connection_error || labels[status!.state]}</strong>
                <p>
                  {snapshot
                    ? `Last client read: ${lastGood ? date(lastGood) : 'not available'}. Saved history remains available.`
                    : 'Configure a router connection to start collection.'}
                  {!snapshot?.connection_error &&
                    snapshot?.errors &&
                    Object.entries(snapshot.errors).map(([k, v]) => (
                      <span key={k}>
                        {' '}
                        {k}: {v}.
                      </span>
                    ))}
                </p>
              </div>
              <button onClick={() => setSettingsOpen(true)}>
                Settings
                <ArrowUpRight size={14} />
              </button>
            </div>
          )}
          {view !== 'network' && view !== 'controls' && (
            <div className="range-toolbar">
              <div className="range-tabs" aria-label="History range">
                {ranges.map((r) => (
                  <button
                    key={r.seconds}
                    className={period === r.seconds ? 'selected' : ''}
                    onClick={() => setPeriod(r.seconds)}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
              <div className="range-actions">
                <button
                  className="icon-button"
                  aria-label="Custom date range"
                  title="Custom date range"
                  onClick={() => setRangeOpen(true)}
                >
                  <CalendarRange size={19} />
                </button>
                <button
                  className={`live-button ${frozen ? 'paused' : ''}`}
                  onClick={() => setFrozen(frozen ? null : Date.now() / 1000)}
                >
                  {frozen ? <Play size={13} /> : <Pause size={13} />}
                  {frozen ? 'Resume live view' : 'Live view'}
                </button>
                <a className="export" href={`/api/export?${query}`}>
                  <Download size={14} />
                  Export CSV
                </a>
              </div>
            </div>
          )}
          {frozen && view !== 'network' && view !== 'controls' && (
            <p className="freeze-note">
              Viewing history through {date(frozen)}. Background collection continues.
            </p>
          )}

          {view === 'overview' && (
            <>
              <div className="metrics-grid">
                <Metric
                  label="Client download"
                  onClick={() => {
                    setSource('clients');
                    setHealth(false);
                    setView('history');
                  }}
                  value={clientStale ? '—' : rate(metrics?.down)}
                  note={`Observed peak ${rate(summary?.peak_down)}`}
                  icon={<ArrowDown size={18} />}
                  accent
                />
                <Metric
                  label="Client upload"
                  onClick={() => {
                    setSource('clients');
                    setHealth(false);
                    setView('history');
                  }}
                  value={clientStale ? '—' : rate(metrics?.up)}
                  note={`Observed peak ${rate(summary?.peak_up)}`}
                  icon={<ArrowUp size={18} />}
                />
                <Metric
                  label="Clients in list"
                  onClick={() => {
                    setView('devices');
                    setFilter('present');
                  }}
                  value={clientStale ? '—' : String(listed)}
                  note={`${devices.length} devices in saved inventory`}
                  icon={<Monitor size={18} />}
                />
                <Metric
                  label="Successful client reads"
                  onClick={() => setView('events')}
                  value={
                    summary?.samples
                      ? `${Math.round(((summary.successful_samples || 0) / summary.samples) * 100)}%`
                      : '—'
                  }
                  note={`${summary?.samples || 0} samples in selected period`}
                  icon={<Activity size={18} />}
                />
              </div>
              <div className="overview-grid">
                <section className="panel traffic-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>Traffic history</h2>
                      <p>
                        {source === 'wan'
                          ? 'WAN counter changes per second'
                          : 'Combined reported client rates'}
                      </p>
                    </div>
                    <Dropdown
                      aria-label="Traffic source"
                      value={source}
                      onValueChange={(e) => setSource(e)}
                    >
                      <option value="clients">Client rates</option>
                      <option value="wan">WAN interface</option>
                    </Dropdown>
                  </div>
                  <div className="chart-legend">
                    <span>
                      <i className="download-dot" />
                      Download
                    </span>
                    <span>
                      <i className="upload-dot" />
                      Upload
                    </span>
                    <small>Drag the handles to zoom</small>
                  </div>
                  <Chart history={history} wan={source === 'wan'} />
                  <p className="chart-caption">
                    Traffic units: {unit}. Mbps = megabits/s; MB/s = megabytes/s; MiB/s =
                    mebibytes/s.{' '}
                    {source === 'wan'
                      ? 'Rates need consecutive WAN counters. Resets and interrupted reads create gaps.'
                      : 'Client rates include router-reported traffic; they are not total Internet usage.'}
                  </p>
                </section>
                <section className="panel health-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>Router health</h2>
                      <p>
                        {snapshot?.collected_at.system
                          ? `Read ${clock(snapshot.collected_at.system)}`
                          : 'Waiting for a system read'}
                      </p>
                    </div>
                    <Radio size={20} />
                  </div>
                  <div className="wan-status">
                    <span
                      className={`link-indicator ${wan?.is_up && !snapshot?.errors.wan ? 'up' : ''}`}
                    />
                    <div>
                      <strong>
                        {snapshot?.errors.wan
                          ? 'WAN status unavailable'
                          : wan?.is_up === true
                            ? 'WAN link up'
                            : wan?.is_up === false
                              ? 'WAN link down'
                              : 'WAN status unknown'}
                      </strong>
                      <small>
                        {wan?.protocol?.toUpperCase() || 'Protocol unknown'} ·{' '}
                        {wan?.interface || '—'}
                      </small>
                    </div>
                  </div>
                  <dl className="health-list">
                    <div>
                      <dt>Router uptime</dt>
                      <dd>{duration(system?.uptime)}</dd>
                    </div>
                    <div>
                      <dt>Estimated boot time</dt>
                      <dd className="boot-timestamp">
                        {fullTimestamp(
                          system?.boot_time ??
                            bootTime(system?.uptime, snapshot?.collected_at.system),
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>
                        <button
                          className="inline-link"
                          onClick={() => {
                            setHealth(true);
                            setSource('cpu');
                            setView('history');
                          }}
                        >
                          Reported CPU <ArrowUpRight size={12} />
                        </button>
                      </dt>
                      <dd>{system?.cpu == null ? '—' : system.cpu.toFixed(1)}</dd>
                    </div>
                    <div>
                      <dt>
                        <button
                          className="inline-link"
                          onClick={() => {
                            setHealth(true);
                            setSource('health');
                            setView('history');
                          }}
                        >
                          Memory used <ArrowUpRight size={12} />
                        </button>
                      </dt>
                      <dd>
                        {system?.memory_percent == null
                          ? '—'
                          : `${system.memory_percent.toFixed(0)}%`}
                      </dd>
                    </div>
                  </dl>
                  <div className="memory-track">
                    <span style={{ width: `${system?.memory_percent || 0}%` }} />
                  </div>
                  <dl className="health-list identity">
                    <div>
                      <dt>LAN address</dt>
                      <dd>{system?.lan_ip || '—'}</dd>
                    </div>
                    <div>
                      <dt>WAN address</dt>
                      <dd>{wan?.ip || '—'}</dd>
                    </div>
                    <div>
                      <dt>Firmware</dt>
                      <dd>{system?.firmware || '—'}</dd>
                    </div>
                  </dl>
                  <p className="muted small">
                    Missing fields stay unknown. CPU retains the reported value.
                  </p>
                  <button className="text-button" onClick={() => setView('network')}>
                    Network details <ArrowUpRight size={14} />
                  </button>
                </section>
              </div>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>Devices</h2>
                    <p>Current client readings</p>
                  </div>
                  <span className="tag">{visibleDevices.length} devices</span>
                </div>
                <DeviceFilters
                  search={search}
                  setSearch={setSearch}
                  filter={filter}
                  setFilter={setFilter}
                  sort={sort}
                  setSort={setSort}
                />
                <DeviceTable
                  devices={visibleDevices}
                  resetKey={`${search}:${filter}:${sort}`}
                  onSelect={chooseDevice}
                  onAction={openDeviceAction}
                />
              </section>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>Recent events</h2>
                    <p>Collection, WAN changes, and client-list observations</p>
                  </div>
                  <span className="tag">{events.length} events</span>
                </div>
                <Timeline events={events} onDevice={chooseDevice} />
              </section>
            </>
          )}

          {view === 'devices' && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Device inventory</h2>
                  <p>Previously seen devices remain available for historical review.</p>
                </div>
                <span className="tag">{visibleDevices.length} devices</span>
              </div>
              <DeviceFilters
                search={search}
                setSearch={setSearch}
                filter={filter}
                setFilter={setFilter}
                sort={sort}
                setSort={setSort}
              />
              <DeviceTable
                devices={visibleDevices}
                resetKey={`${search}:${filter}:${sort}`}
                onSelect={chooseDevice}
                onAction={openDeviceAction}
              />
            </section>
          )}

          {view === 'history' && (
            <>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <h2>
                      {health
                        ? source === 'cpu'
                          ? 'CPU history'
                          : 'Memory history'
                        : 'Traffic history'}
                    </h2>
                    <p>
                      {history?.bucket_seconds || '—'} second buckets · missing reads remain gaps
                    </p>
                  </div>
                  <Dropdown
                    aria-label="History metric"
                    value={health && source !== 'cpu' ? 'health' : source}
                    onValueChange={(e) => {
                      setHealth(['health', 'cpu'].includes(e));
                      setSource(e);
                    }}
                  >
                    <option value="clients">Client rates</option>
                    <option value="wan">WAN interface rates</option>
                    <option value="health">Memory used</option>
                    <option value="cpu">CPU usage</option>
                  </Dropdown>
                </div>
                <div className="chart-legend">
                  <span>
                    <i className="download-dot" />
                    {health ? (source === 'cpu' ? 'CPU usage' : 'Memory used') : 'Download'}
                  </span>
                  {!health && (
                    <span>
                      <i className="upload-dot" />
                      Upload
                    </span>
                  )}
                  <small>Drag the handles to zoom</small>
                </div>
                <Chart
                  history={history}
                  wan={source === 'wan'}
                  health={health}
                  cpu={source === 'cpu'}
                />
                <p className="chart-caption">
                  CSV exports use up to 1,000 time buckets; rate values are bytes per second.
                </p>
              </section>
              <div className="metrics-grid">
                <Metric
                  label="Average client download"
                  value={rate(summary?.avg_down)}
                  note="Successful samples in this period"
                  icon={<ArrowDown size={18} />}
                />
                <Metric
                  label="Peak client download"
                  value={rate(summary?.peak_down)}
                  note="Highest original sample"
                  icon={<Signal size={18} />}
                />
                <Metric
                  label="Stored samples"
                  value={String(summary?.samples || 0)}
                  note="Including failed reads"
                  icon={<HardDrive size={18} />}
                />
                <Metric
                  label="Failed client reads"
                  value={String((summary?.samples || 0) - (summary?.successful_samples || 0))}
                  note="Counted as gaps, not zero traffic"
                  icon={<Activity size={18} />}
                />
              </div>
            </>
          )}
          {view === 'events' && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Observed changes</h2>
                  <p>Router access, WAN status, client-list changes and submitted operations.</p>
                </div>
                <span className="tag">{events.length} events</span>
              </div>
              <Timeline events={events} onDevice={chooseDevice} pageSize={25} />
            </section>
          )}
          {view === 'network' && (
            <Network
              status={status}
              onDevice={chooseDevice}
              onWifi={(section) => setRouterAction({ operation: 'wifi', section })}
              onHistory={() => {
                setSource('wan');
                setHealth(false);
                setView('history');
              }}
              onHealthHistory={(metric) => {
                setSource(metric);
                setHealth(true);
                setView('history');
              }}
            />
          )}
          {view === 'controls' && (
            <div className="router-action-grid">
              <button
                className="panel action-card"
                onClick={() => setRouterAction({ operation: 'wifi' })}
              >
                <Wifi size={25} />
                <h2>Wi-Fi configuration</h2>
                <p>Change a network name or enabled state. Advanced configuration is available.</p>
                <span>
                  Configure Wi-Fi <ArrowUpRight size={15} />
                </span>
              </button>
              <button
                className="panel action-card"
                onClick={() => setRouterAction({ operation: 'reboot' })}
              >
                <Power size={25} />
                <h2>Reboot router</h2>
                <p>Restart the router with a confirmation step. All clients will disconnect.</p>
                <span>
                  Review reboot <ArrowUpRight size={15} />
                </span>
              </button>
              <button className="panel action-card" onClick={() => setSettingsOpen(true)}>
                <Settings size={25} />
                <h2>Connection</h2>
                <p>Change the monitored router or update its session credentials.</p>
                <span>
                  Connection settings <ArrowUpRight size={15} />
                </span>
              </button>
              <button className="panel action-card" onClick={() => setView('devices')}>
                <Monitor size={25} />
                <h2>Client controls</h2>
                <p>Open a device to rename it, manage Internet access, or set bandwidth limits.</p>
                <span>
                  Choose a device <ArrowUpRight size={15} />
                </span>
              </button>
            </div>
          )}
          <footer className="page-footer">
            <span>
              <span className="tiny-dot" />
              Background collection every {status?.interval || 6}s
            </span>
            <span>
              {snapshot ? `Last sample ${clock(snapshot.time)}` : 'Waiting for the first sample'} ·
              Saved locally
            </span>
          </footer>
        </div>
      </main>
      <Appearance
        open={appearanceOpen}
        onClose={() => setAppearanceOpen(false)}
        theme={theme}
        onChange={setTheme}
      />
      <Modal
        open={!!selected}
        onClose={() => setSelected('')}
        title={device?.name || 'Device details'}
        description={
          device
            ? `${device.ip} · ${device.mac}`
            : 'This device is outside the current retained inventory.'
        }
        sheet
      >
        {device && (
          <DevicePanel
            device={device}
            demo={status?.demo || false}
            period={period}
            frozen={frozen}
            revision={revision}
            tab={deviceTab}
            setTab={setDeviceTab}
            operation={deviceOperation}
            setOperation={setDeviceOperation}
            onSubmitted={submitted}
            onDevice={chooseDevice}
            onNetwork={() => setView('network')}
          />
        )}
      </Modal>
      <Modal
        open={!!routerAction}
        onClose={() => setRouterAction(null)}
        title={routerAction?.operation === 'reboot' ? 'Reboot router' : 'Wi-Fi configuration'}
        description={
          status?.demo
            ? 'Changes are simulated using synthetic data.'
            : 'Review configuration changes before submission.'
        }
      >
        {routerAction && (
          <Controls
            devices={devices}
            demo={status?.demo || false}
            scope="router"
            initialOperation={routerAction.operation}
            initialSection={routerAction.section}
            onSubmitted={submitted}
          />
        )}
      </Modal>
      <Modal
        open={!!infoOpen}
        onClose={() => setInfoOpen(null)}
        title="Collection status"
        description="The collector runs independently of the browser."
      >
        <dl className="readings">
          <div>
            <dt>Collection</dt>
            <dd>{labels[status?.state || 'starting']}</dd>
          </div>
          <div>
            <dt>Interval</dt>
            <dd>{status?.interval || 6} seconds</dd>
          </div>
          <div>
            <dt>Samples in this period</dt>
            <dd>{summary?.samples || 0}</dd>
          </div>
          {Object.entries(snapshot?.collected_at || {}).map(([name, time]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{snapshot?.errors[name] || `Last read ${date(time)}`}</dd>
            </div>
          ))}
        </dl>
        <p className="muted">
          History is saved locally in SQLite. Stopping the server pauses collection; browser tabs
          can be closed without stopping it.
        </p>
        <div className="dialog-actions">
          <button
            className="button"
            onClick={() => {
              setInfoOpen(null);
              setView('events');
            }}
          >
            View events <ArrowUpRight size={14} />
          </button>
          <button
            className="button"
            onClick={() => {
              setInfoOpen(null);
              setSettingsOpen(true);
            }}
          >
            Connection settings
          </button>
        </div>
      </Modal>
      {toast && (
        <div className="toast" role="status">
          <Activity size={17} />
          {toast}
          <button
            className="icon-button"
            aria-label="Dismiss notification"
            onClick={() => setToast('')}
          >
            <X size={16} />
          </button>
        </div>
      )}
      {settingsOpen && (
        <SettingsDialog
          onClose={() => setSettingsOpen(false)}
          onSaved={() => {
            setSettingsOpen(false);
            setSelected('');
            setRevision((v) => v + 1);
          }}
        />
      )}
      {monitoringOpen && (
        <MonitoringSettings
          onClose={() => setMonitoringOpen(false)}
          onSaved={() => {
            setMonitoringOpen(false);
            setRevision((v) => v + 1);
            setToast('Monitoring settings saved');
          }}
        />
      )}
      {rangeOpen && (
        <DateRange
          end={frozen || Date.now() / 1000}
          period={period}
          onClose={() => setRangeOpen(false)}
          onApply={(start, end) => {
            setPeriod(end - start);
            setFrozen(end);
            setRangeOpen(false);
          }}
        />
      )}
    </div>
  );
}

function SettingsDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [config, setConfig] = useState<Config | null>(null);
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [password, setPassword] = useState('');
  const [salt, setSalt] = useState('');
  const [method, setMethod] = useState<'password' | 'token'>('password');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [authenticationRejected, setAuthenticationRejected] = useState(false);
  const [remember, setRemember] = useState(false);
  const [notice, setNotice] = useState('');
  const credentialField = useRef<HTMLInputElement>(null);
  useEffect(() => {
    void api<Config>('config')
      .then((c) => {
        setConfig(c);
        setUrl(c.demo ? 'http://192.0.2.1' : c.url);
        setMethod(c.auth_method);
        setRemember(Boolean(c.remember_connection));
      })
      .catch((e) => setError(e.message));
  }, []);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError('');
    setAuthenticationRejected(false);
    setNotice('');
    try {
      const origin = routerOrigin(url);
      setUrl(origin);
      await api('config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          url: origin,
          auth_method: method,
          token: method === 'token' ? token || null : null,
          password: method === 'password' ? password || null : null,
          salt: method === 'password' ? salt || null : null,
          remember_connection: remember,
        }),
      });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Connection could not be saved');
      if (e instanceof APIError && e.status === 401) {
        setAuthenticationRejected(true);
        credentialField.current?.focus();
      }
    } finally {
      setSaving(false);
    }
  }
  async function forget() {
    setSaving(true);
    setError('');
    setNotice('');
    try {
      await api('config/credentials', { method: 'DELETE' });
      setRemember(false);
      setConfig((current) =>
        current
          ? {
              ...current,
              remember_connection: false,
              saved_connection: false,
            }
          : current,
      );
      setNotice('Saved browser session removed. Monitoring remains active.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Saved browser session could not be removed');
    } finally {
      setSaving(false);
    }
  }
  return (
    <Modal
      open
      onClose={onClose}
      title="Router connection"
      description="Sign in with your router password or an existing session token."
    >
      {config?.demo && (
        <div className="notice">
          Demo mode simulates connections. For live monitoring, start the server without --demo.
        </div>
      )}
      <form onSubmit={submit}>
        <label>
          Router URL
          <input
            autoFocus
            type="text"
            inputMode="url"
            required
            placeholder="192.168.1.1 or https://router.local"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={() => {
              try {
                setUrl(routerOrigin(url));
              } catch {
                /* Keep invalid input editable. */
              }
            }}
          />
        </label>
        <p className="muted">Addresses without a protocol use HTTP. Use https:// for HTTPS.</p>
        <label>
          Authentication
          <Dropdown
            aria-label="Authentication"
            value={method}
            onValueChange={(value) => {
              setMethod(value as 'password' | 'token');
              setAuthenticationRejected(false);
              setError('');
            }}
          >
            <option value="password">Router password</option>
            <option value="token">Session token</option>
          </Dropdown>
        </label>
        {method === 'password' ? (
          <>
            <label>
              Router password
              <input
                ref={credentialField}
                type="password"
                autoComplete="current-password"
                aria-invalid={authenticationRejected}
                aria-describedby={authenticationRejected ? 'connection-error' : undefined}
                required={
                  !config?.has_credentials ||
                  config.auth_method !== method ||
                  !sameRouter(url, config.url)
                }
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  setAuthenticationRejected(false);
                }}
                placeholder={
                  config?.has_credentials && config.auth_method === method
                    ? 'Leave blank to keep the current connection'
                    : 'Router administrator password'
                }
              />
            </label>
            <p className="muted">
              The login salt is discovered automatically on the local network.
            </p>
            <details className="advanced-auth">
              <summary>Advanced authentication</summary>
              <label>
                Login salt <span className="muted">(optional)</span>
                <input
                  type="password"
                  autoComplete="off"
                  value={salt}
                  onChange={(e) => setSalt(e.target.value)}
                  placeholder="Leave blank for automatic discovery"
                />
              </label>
              <p className="muted">
                Supply a known salt only when mDNS discovery is unavailable, such as across subnets
                or when multicast is blocked.
              </p>
            </details>
          </>
        ) : (
          <label>
            Session token
            <input
              ref={credentialField}
              type="password"
              autoComplete="off"
              aria-invalid={authenticationRejected}
              aria-describedby={authenticationRejected ? 'connection-error' : undefined}
              required={
                !config?.has_credentials ||
                config.auth_method !== method ||
                !sameRouter(url, config.url)
              }
              value={token}
              onChange={(e) => {
                setToken(e.target.value);
                setAuthenticationRejected(false);
              }}
              placeholder={
                config?.has_credentials && config.auth_method === method
                  ? 'Leave blank to keep the current token'
                  : 'Existing router session token'
              }
            />
          </label>
        )}
        <label className="remember-connection">
          <input
            type="checkbox"
            aria-label="Remember in this browser"
            checked={remember}
            disabled={saving || !config}
            onChange={(e) => setRemember(e.target.checked)}
          />
          <span>
            Remember in this browser
            <small>
              {config?.demo
                ? 'Simulated in demo mode.'
                : 'Keep the router session after closing this browser.'}
            </small>
          </span>
        </label>
        <p className="muted">
          The browser stores a session cookie. After a monitor restart, open this dashboard to
          resume collection. Sign in again if the router expires the session.
        </p>
        {config?.saved_connection && (
          <button type="button" className="button" disabled={saving} onClick={() => void forget()}>
            Forget browser session
          </button>
        )}
        {notice && (
          <p className="notice" role="status">
            {notice}
          </p>
        )}
        {error && (
          <p className="form-error" role="alert" id="connection-error">
            {error}
          </p>
        )}
        <div className="modal-actions">
          <button className="button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={saving || !config}>
            {saving ? 'Connecting…' : config?.demo ? 'Simulate connection' : 'Save connection'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function DevicePanel({
  device,
  demo,
  period,
  frozen,
  revision,
  tab,
  setTab,
  operation,
  setOperation,
  onSubmitted,
  onDevice,
  onNetwork,
}: {
  device: Device;
  demo: boolean;
  period: number;
  frozen: number | null;
  revision: number;
  tab: string;
  setTab: (tab: string) => void;
  operation: Operation;
  setOperation: (operation: Operation) => void;
  onSubmitted: () => void;
  onDevice: (mac: string) => void;
  onNetwork: () => void;
}) {
  const { rate } = useTraffic();
  const [history, setHistory] = useState<History | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [error, setError] = useState('');
  const [deviceMetric, setDeviceMetric] = useState('rates');
  useEffect(() => {
    const c = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    async function load() {
      const end = frozen || Date.now() / 1000;
      const query = `start=${end - period}&end=${end}&mac=${encodeURIComponent(device.mac)}`;
      try {
        const [h, e] = await Promise.all([
          api<History>(`history?${query}`, undefined, c.signal),
          api<{ events: Event[] }>(`events?${query}`, undefined, c.signal),
        ]);
        if (!stopped) {
          setHistory(h);
          setEvents(e.events);
          setError('');
        }
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : 'Device history unavailable');
      } finally {
        if (!stopped) timer = setTimeout(load, 5000);
      }
    }
    setHistory(null);
    void load();
    return () => {
      stopped = true;
      c.abort();
      clearTimeout(timer);
    };
  }, [device.mac, period, frozen, revision]);
  return (
    <div className="device-panel">
      <div className="detail-tabs" role="tablist" aria-label="Device sections">
        {['overview', 'history', 'manage'].map((t) => (
          <button
            key={t}
            id={`device-tab-${t}`}
            role="tab"
            aria-controls="device-tab-panel"
            aria-selected={t === tab}
            tabIndex={t === tab ? 0 : -1}
            onClick={() => setTab(t)}
            onKeyDown={(e) => {
              if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
              e.preventDefault();
              const tabs = ['overview', 'history', 'manage'];
              const next =
                e.key === 'Home'
                  ? tabs[0]
                  : e.key === 'End'
                    ? tabs[2]
                    : tabs[(tabs.indexOf(t) + (e.key === 'ArrowRight' ? 1 : 2)) % 3];
              setTab(next);
              document.getElementById(`device-tab-${next}`)?.focus();
            }}
          >
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>
      <div className="device-quick-actions">
        <button
          className="button"
          onClick={() => {
            setOperation('rename');
            setTab('manage');
          }}
        >
          <Pencil size={15} />
          Rename
        </button>
        <button
          className="button"
          onClick={() => {
            setOperation('internet');
            setTab('manage');
          }}
        >
          <Shield size={15} />
          {device.has_internet === false ? 'Unblock Internet' : 'Block Internet'}
        </button>
        <button
          className="button"
          onClick={() => {
            setOperation('limit');
            setTab('manage');
          }}
        >
          <SlidersHorizontal size={15} />
          Rate limits
        </button>
        <button className="text-button" onClick={onNetwork}>
          Network <ArrowUpRight size={14} />
        </button>
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div
        className="device-tab-content"
        id="device-tab-panel"
        role="tabpanel"
        aria-labelledby={`device-tab-${tab}`}
      >
        <section className="panel device-detail">
          <ConnectionIcon device={device} />
          <div>
            <h2>
              {device.connection === 'wifi'
                ? 'Wireless client'
                : device.connection === 'ethernet'
                  ? 'Wired client'
                  : 'Client connection'}
            </h2>
            <p>
              {device.interface || 'Interface not reported'} ·{' '}
              {device.present === true
                ? 'In current client list'
                : device.present === false
                  ? 'Previously seen'
                  : 'Presence unknown'}
            </p>
          </div>
          <span className="tag">{device.connection || 'Connection unknown'}</span>
        </section>
        {tab !== 'manage' && (
          <div className="metrics-grid">
            <Metric
              label={tab === 'history' ? 'Average download' : 'Download'}
              value={rate(
                tab === 'history' ? device.avg_down : device.present ? device.down : null,
              )}
              note={tab === 'history' ? 'Observed samples in this period' : 'Latest client rate'}
              icon={<ArrowDown size={18} />}
              accent
            />
            <Metric
              label={tab === 'history' ? 'Peak download' : 'Upload'}
              value={rate(tab === 'history' ? device.peak_down : device.present ? device.up : null)}
              note={tab === 'history' ? 'Highest observed rate' : 'Latest client rate'}
              icon={tab === 'history' ? <Signal size={18} /> : <ArrowUp size={18} />}
            />
            <Metric
              label="Signal"
              value={device.signal == null ? '—' : `${device.signal} dBm`}
              note="Last reported signal"
              icon={<Wifi size={18} />}
            />
            <Metric
              label="Last seen"
              value={clock(device.last_seen)}
              note={date(device.last_seen)}
              icon={<Clock3 size={18} />}
            />
          </div>
        )}
        {tab !== 'manage' && (
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>
                  {deviceMetric === 'signal' ? 'Device signal history' : 'Device rate history'}
                </h2>
                <p>{device.observations} observations in this period · absent clients leave gaps</p>
              </div>
              <Dropdown
                aria-label="Device history metric"
                value={deviceMetric}
                onValueChange={(e) => setDeviceMetric(e)}
              >
                <option value="rates">Traffic rates</option>
                <option value="signal">Wi-Fi signal</option>
              </Dropdown>
            </div>
            <div className="chart-legend">
              <span>
                <i className="download-dot" />
                {deviceMetric === 'signal' ? 'Signal' : 'Download'}
              </span>
              {deviceMetric !== 'signal' && (
                <span>
                  <i className="upload-dot" />
                  Upload
                </span>
              )}
            </div>
            <Chart history={history} signal={deviceMetric === 'signal'} />
          </section>
        )}
        {tab === 'overview' && (
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>Device observations</h2>
                <p>
                  First seen {date(device.first_seen)} ·{' '}
                  {device.active == null
                    ? 'Activity unknown'
                    : device.active
                      ? 'Recently active'
                      : 'Not recently active'}{' '}
                  (router activity heuristic)
                </p>
              </div>
              <button className="button" onClick={() => setTab('manage')}>
                Manage client
              </button>
            </div>
            <div className="network-body">
              <dl className="readings">
                <div>
                  <dt>Internet access</dt>
                  <dd>
                    {device.has_internet == null
                      ? 'Not reported'
                      : device.has_internet
                        ? 'Allowed'
                        : 'Blocked'}
                  </dd>
                </div>
                <div>
                  <dt>VPN client</dt>
                  <dd>{device.is_vpn == null ? 'Not reported' : device.is_vpn ? 'Yes' : 'No'}</dd>
                </div>
                <div>
                  <dt>Reported online duration</dt>
                  <dd>{duration(device.online_seconds)}</dd>
                </div>
                <div>
                  <dt>Reported upload counter</dt>
                  <dd>{device.reported_upbytes?.toLocaleString() ?? 'Not reported'} bytes</dd>
                </div>
                <div>
                  <dt>Reported download counter</dt>
                  <dd>{device.reported_downbytes?.toLocaleString() ?? 'Not reported'} bytes</dd>
                </div>
              </dl>
            </div>
            <Timeline events={events} onDevice={onDevice} />
          </section>
        )}

        {tab === 'manage' && (
          <Controls
            key={device.mac}
            devices={[device]}
            selectedMac={device.mac}
            demo={demo}
            scope="client"
            initialOperation={operation}
            onOperationChange={setOperation}
            onSubmitted={onSubmitted}
          />
        )}
        {tab === 'history' && history && (
          <a
            className="button export"
            href={`/api/export?start=${history.start}&end=${history.end}&mac=${encodeURIComponent(device.mac)}`}
          >
            <Download size={15} />
            Export device history
          </a>
        )}
      </div>
    </div>
  );
}
