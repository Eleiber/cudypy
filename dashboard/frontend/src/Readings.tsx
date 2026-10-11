import { fullTimestamp, byteCount, duration } from './format';
import { useTraffic } from './traffic';

const names: Record<string, string> = {
  ip: 'IP address',
  ip_address: 'IP address',
  ipaddr: 'IP address',
  mac: 'MAC address',
  mac_address: 'MAC address',
  macaddr: 'MAC address',
  parent_mac: 'Parent MAC address',
  ssid: 'SSID',
  bssid: 'BSSID',
  rx_bytes: 'Received bytes',
  tx_bytes: 'Sent bytes',
  rxbyte: 'Received bytes',
  txbyte: 'Sent bytes',
  rx_packets: 'Received packets',
  tx_packets: 'Sent packets',
  speed_mbps: 'Link speed',
  full_duplex: 'Full duplex',
  auto_negotiation: 'Auto negotiation',
  cpu: 'Reported CPU',
  memory_percent: 'Memory used',
  lan_ip: 'LAN address',
  board_name: 'Board',
  device_type: 'Device type',
  rom: 'ROM version',
  serial_number: 'Serial number',
  boot_time: 'Estimated boot time',
  uptime: 'Uptime',
  timestamp: 'Router timestamp',
  localtime: 'Router local-time counter',
  ddrate: 'Download limit (Mbps)',
  uurate: 'Upload limit (Mbps)',
  previous_client_read: 'Previous client read',
  previous_wan_read: 'Previous WAN read',
  previous_system_read: 'Previous system read',
  last_successful_reads: 'Last successful reads',
  previous_uptime_seconds: 'Previous uptime',
  uptime_seconds: 'Observed uptime',
  estimated_boot_time: 'Estimated boot time',
  collection_interval_seconds: 'Collection interval',
  previous_sample_time: 'Previous sample',
  gap_seconds: 'Sampling gap',
  previous_link_up: 'Previous WAN link',
  link_up: 'WAN link',
  previous_state: 'Previous state',
  read_errors: 'Read errors',
  in_client_list: 'In client list',
};
export const fieldLabel = (name: string) => {
  const label = name.replaceAll('_', ' ');
  return names[name] || label.charAt(0).toUpperCase() + label.slice(1);
};
const timestamps = new Set([
  'boot_time',
  'estimated_boot_time',
  'previous_sample_time',
  'previous_client_read',
  'previous_wan_read',
  'previous_system_read',
]);
const counters = new Set(['rx_bytes', 'tx_bytes', 'rxbyte', 'txbyte', 'inbytes', 'outbytes']);
const states: Record<string, string> = {
  starting: 'Connecting',
  connected: 'Collecting',
  offline: 'Router unavailable',
  degraded: 'Partial data',
  auth_required: 'Authentication required',
  collector_error: 'Collection failed',
};
export function Reading({ value, name = '' }: { value: unknown; name?: string }) {
  const { rate } = useTraffic();
  if (value == null) return <span className="muted">Not reported</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <p className="muted">No entries reported.</p>;
    return (
      <div className="reading-list">
        {value.map((v, i) => (
          <div className="reading-item" key={i}>
            <Reading value={v} name={name} />
          </div>
        ))}
      </div>
    );
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value);
    if (!entries.length) return <p className="muted">No additional fields reported.</p>;
    return (
      <dl className="readings">
        {entries.map(([key, v]) => (
          <div key={key}>
            <dt>{fieldLabel(key)}</dt>
            <dd>
              {name === 'last_successful_reads' && typeof v === 'number' ? (
                fullTimestamp(v)
              ) : (
                <Reading value={v} name={key} />
              )}
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  if (typeof value === 'boolean')
    return (
      <span>
        {name === 'link_up' || name === 'previous_link_up'
          ? value
            ? 'Up'
            : 'Down'
          : name === 'in_client_list'
            ? value
              ? 'Present'
              : 'Absent'
            : value
              ? 'Yes'
              : 'No'}
      </span>
    );
  if (typeof value === 'number') {
    if (timestamps.has(name)) return <span>{fullTimestamp(value)}</span>;
    if (name.endsWith('_seconds') || name === 'uptime') return <span>{duration(value)}</span>;
    if (counters.has(name))
      return <span title={`${value.toLocaleString()} bytes`}>{byteCount(value)}</span>;
    if (name === 'upspeed' || name === 'downspeed' || name.endsWith('_bytes_per_second'))
      return <span>{rate(value)}</span>;
    if (name === 'signal' || name === 'rssi') return <span>{value} dBm</span>;
    if (name === 'speed_mbps') return <span>{value.toLocaleString()} Mbps</span>;
    if (name === 'memory_percent') return <span>{value.toFixed(1)}%</span>;
    return <span>{value.toLocaleString()}</span>;
  }
  if (typeof value === 'string')
    return <span>{name.endsWith('state') ? states[value] || value : value}</span>;
  return <span>{String(value)}</span>;
}
