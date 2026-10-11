export interface Device {
  mac: string;
  ip: string;
  name: string;
  hostname: string | null;
  connection: string | null;
  interface: string | null;
  signal: number | null;
  active: boolean | null;
  up: number | null;
  down: number | null;
  has_internet?: boolean;
  is_vpn?: boolean;
  inactive_time?: number | null;
  online_seconds?: number | null;
  reported_upbytes?: number | null;
  reported_downbytes?: number | null;
  first_seen: number;
  last_seen: number;
  present: boolean | null;
  avg_up: number | null;
  avg_down: number | null;
  peak_up: number | null;
  peak_down: number | null;
  observations: number;
}
export interface Metrics {
  up?: number | null;
  down?: number | null;
  wan_up?: number | null;
  wan_down?: number | null;
  cpu?: number | null;
  memory?: number | null;
}
export interface System {
  model: string | null;
  firmware: string | null;
  uptime: number | null;
  cpu: number | null;
  memory_percent: number | null;
  load: number[] | null;
  processor: string | null;
  lan_ip: string | null;
  boot_time?: number | null;
  country?: string | null;
  revision?: string | null;
  board_name?: string | null;
  rom?: string | null;
  device_type?: string | null;
  serial_number?: string | null;
  mac_address?: string | null;
  timestamp?: number | null;
  localtime?: number | null;
  memory?: ResourceCounters | null;
  swap?: ResourceCounters | null;
  root?: ResourceCounters | null;
  tmp?: ResourceCounters | null;
}
export interface ResourceCounters {
  total: number | null;
  used: number | null;
  free: number | null;
  available: number | null;
  shared: number | null;
  cached: number | null;
  buffered: number | null;
}
export interface Wan {
  is_up: boolean | null;
  protocol: string | null;
  interface: string | null;
  ip: string | null;
  gateway: string | null;
  uptime: number | null;
  rx_bytes?: number | null;
  tx_bytes?: number | null;
}
export interface Status {
  state: string;
  age_seconds: number | null;
  stale: boolean;
  interval: number;
  retention_days: number | null;
  demo: boolean;
  snapshot: {
    time: number;
    devices: Device[];
    system: System | null;
    wan: Wan | null;
    metrics: Metrics;
    errors: Record<string, string>;
    connection_error?: string | null;
    collected_at: Record<string, number>;
  } | null;
}
export interface Point extends Metrics {
  time: number;
  signal?: number | null;
  samples: number;
}
export interface History {
  points: Point[];
  bucket_seconds: number;
  start: number;
  end: number;
  mac: string | null;
}
export interface Event {
  id?: number;
  time: number;
  kind: string;
  message: string;
  mac: string | null;
  details?: Record<string, unknown>;
}
export interface Summary {
  samples: number;
  successful_samples: number | null;
  first_sample: number | null;
  last_sample: number | null;
  peak_up: number | null;
  peak_down: number | null;
  avg_up: number | null;
  avg_down: number | null;
}
export interface Config {
  url: string;
  has_credentials: boolean;
  auth_method: 'password' | 'token';
  remember_connection: boolean;
  saved_connection: boolean;
  demo: boolean;
}
export interface Preferences {
  interval: number;
  retention_days: number | null;
}
