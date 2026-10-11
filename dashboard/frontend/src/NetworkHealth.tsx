import { ArrowUpRight } from 'lucide-react';
import type { Status, ResourceCounters } from './types';
import { fullTimestamp, duration, bootTime, byteCount } from './format';
import { Reading, fieldLabel } from './Readings';
import { useTraffic } from './traffic';

function Counters({ title, value }: { title: string; value: ResourceCounters | null | undefined }) {
  const percent =
    value?.total && value.used != null ? Math.min(100, (value.used / value.total) * 100) : null;
  return (
    <section className="panel network-panel">
      <div className="panel-heading">
        <h2>{title}</h2>
        {percent != null && <span className="tag">{percent.toFixed(1)}% used</span>}
      </div>
      <div className="network-body">
        {value ? (
          <Reading value={value} />
        ) : (
          <p className="muted">Not reported by this firmware.</p>
        )}
      </div>
    </section>
  );
}
export default function NetworkHealth({
  status,
  onHealthHistory,
  onWanHistory,
}: {
  status: Status | null;
  onHealthHistory: (metric: 'cpu' | 'health') => void;
  onWanHistory: () => void;
}) {
  const { rate } = useTraffic();
  const snapshot = status?.snapshot;
  const system = snapshot?.system;
  const wan = snapshot?.wan;
  const identity = {
    model: system?.model,
    firmware: system?.firmware,
    revision: system?.revision,
    board_name: system?.board_name,
    rom: system?.rom,
    processor: system?.processor,
    country: system?.country,
    device_type: system?.device_type,
    serial_number: system?.serial_number,
    mac_address: system?.mac_address,
    lan_ip: system?.lan_ip,
  };
  return (
    <>
      <section className="panel network-panel">
        <div className="panel-heading">
          <h2>Router information</h2>
        </div>
        <div className="network-body">
          <dl className="readings">
            {Object.entries(identity)
              .filter(
                ([name, value]) => ['model', 'firmware', 'lan_ip'].includes(name) || value != null,
              )
              .map(([name, value]) => (
                <div key={name}>
                  <dt>{fieldLabel(name)}</dt>
                  <dd>
                    <Reading value={value} name={name} />
                  </dd>
                </div>
              ))}
          </dl>
        </div>
      </section>
      <section className="panel network-panel">
        <div className="panel-heading">
          <h2>Router health</h2>
          <span className="tag">
            {snapshot?.errors.system ? 'Read failed' : system ? 'Latest sample' : 'Waiting'}
          </span>
        </div>
        <div className="network-body">
          <dl className="readings">
            <div>
              <dt>Uptime</dt>
              <dd>{duration(system?.uptime)}</dd>
            </div>
            <div>
              <dt>Estimated boot time</dt>
              <dd>
                {fullTimestamp(
                  system?.boot_time ?? bootTime(system?.uptime, snapshot?.collected_at.system),
                )}
              </dd>
            </div>
            <div>
              <dt>Reported CPU</dt>
              <dd>
                <Reading value={system?.cpu} />
                <button className="text-button detail-link" onClick={() => onHealthHistory('cpu')}>
                  CPU history <ArrowUpRight size={13} />
                </button>
              </dd>
            </div>
            <div>
              <dt>Memory used</dt>
              <dd>
                <Reading value={system?.memory_percent} name="memory_percent" />
                <button
                  className="text-button detail-link"
                  onClick={() => onHealthHistory('health')}
                >
                  Memory history <ArrowUpRight size={13} />
                </button>
              </dd>
            </div>
            <div>
              <dt>System load</dt>
              <dd>{system?.load?.join(' / ') || 'Not reported'}</dd>
            </div>
            <div>
              <dt>Last system read</dt>
              <dd>{fullTimestamp(snapshot?.collected_at.system)}</dd>
            </div>
            {system?.timestamp != null && (
              <div>
                <dt>Router timestamp</dt>
                <dd>{String(system.timestamp)}</dd>
              </div>
            )}
            {system?.localtime != null && (
              <div>
                <dt>Router local-time counter</dt>
                <dd>{String(system.localtime)}</dd>
              </div>
            )}
          </dl>
          <p className="muted detail-note">
            Boot time is estimated from the monitor's sample time and reported uptime. CPU and load
            retain the reported values.
          </p>
        </div>
      </section>
      <section className="panel network-panel wan-panel">
        <div className="panel-heading">
          <h2>WAN interface</h2>
          <button className="text-button" onClick={onWanHistory}>
            Traffic history <ArrowUpRight size={13} />
          </button>
        </div>
        <div className="network-body">
          <dl className="readings">
            <div>
              <dt>Link state</dt>
              <dd>
                {snapshot?.errors.wan
                  ? 'Read failed'
                  : wan?.is_up == null
                    ? 'Not reported'
                    : wan.is_up
                      ? 'Up'
                      : 'Down'}
              </dd>
            </div>
            <div>
              <dt>Interface</dt>
              <dd>{wan?.interface || 'Not reported'}</dd>
            </div>
            <div>
              <dt>Protocol</dt>
              <dd>{wan?.protocol?.toUpperCase() || 'Not reported'}</dd>
            </div>
            <div>
              <dt>IP address</dt>
              <dd>{wan?.ip || 'Not reported'}</dd>
            </div>
            <div>
              <dt>Gateway</dt>
              <dd>{wan?.gateway || 'Not reported'}</dd>
            </div>
            <div>
              <dt>Connection uptime</dt>
              <dd>{duration(wan?.uptime)}</dd>
            </div>
            <div>
              <dt>Estimated connection start</dt>
              <dd>{fullTimestamp(bootTime(wan?.uptime, snapshot?.collected_at.wan))}</dd>
            </div>
            <div>
              <dt>Download rate</dt>
              <dd>{snapshot?.errors.wan ? '—' : rate(snapshot?.metrics.wan_down)}</dd>
            </div>
            <div>
              <dt>Upload rate</dt>
              <dd>{snapshot?.errors.wan ? '—' : rate(snapshot?.metrics.wan_up)}</dd>
            </div>
            <div>
              <dt>Received counter</dt>
              <dd
                title={wan?.rx_bytes != null ? `${wan.rx_bytes.toLocaleString()} bytes` : undefined}
              >
                {byteCount(wan?.rx_bytes)}
              </dd>
            </div>
            <div>
              <dt>Sent counter</dt>
              <dd
                title={wan?.tx_bytes != null ? `${wan.tx_bytes.toLocaleString()} bytes` : undefined}
              >
                {byteCount(wan?.tx_bytes)}
              </dd>
            </div>
            <div>
              <dt>Last WAN read</dt>
              <dd>{fullTimestamp(snapshot?.collected_at.wan)}</dd>
            </div>
          </dl>
        </div>
      </section>
      <div className="network-resource-heading">
        <h2>Resource counters</h2>
        <p className="muted">
          Counters use the firmware's reported units, which can differ between resources.
        </p>
      </div>
      <Counters title="Memory" value={system?.memory} />
      <Counters title="Swap" value={system?.swap} />
      <Counters title="Root filesystem" value={system?.root} />
      <Counters title="Temporary filesystem" value={system?.tmp} />
    </>
  );
}
