import { useEffect, useState } from 'react';
import type { Status } from './types';
import { Modal } from './ui';
import { ArrowUpRight, Wifi } from 'lucide-react';
import { Reading } from './Readings';
import { byteCount } from './format';
import NetworkHealth from './NetworkHealth';

type Value = string | number | boolean | null | Value[] | { [key: string]: Value };
interface Section {
  state: string;
  data: Value;
}
interface NetworkData {
  time: number | null;
  sections: Record<string, Section>;
}
const titles: Record<string, string> = {
  ports: 'Ethernet links',
  wireless: 'Wi-Fi networks',
  lan: 'LAN configuration',
  features: 'Firmware capabilities',
  work_modes: 'Operating modes',
  mesh: 'Mesh clients',
  mesh_nodes: 'Mesh devices',
  vpn: 'VPN status',
  traffic: 'Router traffic counters',
};
function Ports({ value }: { value: Value }) {
  if (!Array.isArray(value)) return <Reading value={value} />;
  return (
    <div className="port-list">
      {value.map((entry, i) => {
        if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
        return (
          <div className="port-row" key={i}>
            <strong>{String(entry.label || `Port ${entry.port ?? i}`)}</strong>
            <span className="tag">
              {entry.link_up == null ? 'Unknown' : entry.link_up ? 'Link up' : 'Link down'}
            </span>
            <span>{entry.speed_mbps == null ? 'Speed unknown' : `${entry.speed_mbps} Mbps`}</span>
            <small className="muted">
              {entry.full_duplex == null
                ? 'Duplex unknown'
                : entry.full_duplex
                  ? 'Full duplex'
                  : 'Half duplex'}{' '}
              · RX {byteCount(entry.rx_bytes == null ? null : Number(entry.rx_bytes))} · TX{' '}
              {byteCount(entry.tx_bytes == null ? null : Number(entry.tx_bytes))}
              {entry.auto_negotiation != null &&
                ` · Auto negotiation ${entry.auto_negotiation ? 'on' : 'off'}`}
            </small>
          </div>
        );
      })}
    </div>
  );
}
export default function Network({
  status,
  onDevice,
  onWifi,
  onHistory,
  onHealthHistory,
}: {
  status: Status | null;
  onDevice: (mac: string) => void;
  onWifi: (section: string) => void;
  onHistory: () => void;
  onHealthHistory: (metric: 'cpu' | 'health') => void;
}) {
  const [data, setData] = useState<NetworkData | null>(null);
  const [error, setError] = useState('');
  const [detail, setDetail] = useState<{ title: string; data: Value } | null>(null);
  function clients(
    predicate: (device: NonNullable<Status['snapshot']>['devices'][number]) => boolean,
  ) {
    const matches = status?.snapshot?.devices.filter(predicate) || [];
    return matches.length
      ? matches.map((d) => (
          <button key={d.mac} className="text-button" onClick={() => onDevice(d.mac)}>
            {d.name}
            {d.signal != null && ` · ${d.signal} dBm`}
            <ArrowUpRight size={13} />
          </button>
        ))
      : 'None reported';
  }
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/network', { signal: controller.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error('Network observations unavailable');
        setData(await r.json());
        setError('');
      })
      .catch((e) => {
        if (e.name !== 'AbortError') setError(e.message);
      });
    return () => controller.abort();
  }, [status?.snapshot?.time]);
  return (
    <>
      <div className="notice">
        Router health and WAN readings update with each sample. Configuration and topology refresh
        every minute.
        {data?.time && <span> Last read {new Date(data.time * 1000).toLocaleTimeString()}.</span>}
        {status?.stale && <strong> Collection is delayed; displayed details may be stale.</strong>}
      </div>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <div className="network-grid">
        <NetworkHealth status={status} onHealthHistory={onHealthHistory} onWanHistory={onHistory} />
        <section className="panel network-panel">
          <div className="panel-heading">
            <h2>Network observations</h2>
          </div>
          <div className="network-body">
            <dl className="readings">
              <div>
                <dt>Weak Wi-Fi signals</dt>
                <dd>{clients((d) => d.signal != null && d.signal <= -70)}</dd>
              </div>
              <div>
                <dt>Internet blocked</dt>
                <dd>{clients((d) => d.has_internet === false)}</dd>
              </div>
              <div>
                <dt>VPN clients</dt>
                <dd>{clients((d) => d.is_vpn === true)}</dd>
              </div>
            </dl>
          </div>
        </section>
        {Object.entries(titles).map(([key, title]) => {
          const section = data?.sections[key];
          return (
            <section className="panel network-panel" key={key}>
              <div className="panel-heading">
                <h2>{title}</h2>
                <button
                  className="tag inspect-button"
                  disabled={section?.state !== 'ready'}
                  onClick={() => setDetail({ title, data: section!.data })}
                  title={`Inspect ${title.toLowerCase()}`}
                >
                  {section?.state || 'Waiting'} <ArrowUpRight size={12} />
                </button>
              </div>
              <div className="network-body">
                {section?.state === 'ready' ? (
                  key === 'ports' ? (
                    <Ports value={section.data} />
                  ) : key === 'wireless' && Array.isArray(section.data) ? (
                    <div className="wireless-list">
                      {section.data.map((item, i) => {
                        if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
                        return (
                          <div className="wireless-card" key={i}>
                            <Wifi size={20} />
                            <div>
                              <strong>{String(item.ssid || 'Unnamed network')}</strong>
                              <small>
                                {String(item.section)} ·{' '}
                                {String(item.encryption || 'Security not reported')}
                              </small>
                              <small>
                                {String(item.device || 'Radio not reported')} ·{' '}
                                {String(item.mode || 'Mode not reported')} ·{' '}
                                {item.hidden == null
                                  ? 'Visibility not reported'
                                  : item.hidden
                                    ? 'Hidden SSID'
                                    : 'Visible SSID'}
                              </small>
                            </div>
                            <button
                              className="button"
                              aria-label={`Configure ${item.ssid || item.section}`}
                              onClick={() => onWifi(String(item.section))}
                            >
                              Configure <ArrowUpRight size={13} />
                            </button>
                            <span className="tag">
                              {item.disabled == null
                                ? 'State unknown'
                                : item.disabled
                                  ? 'Disabled'
                                  : 'Enabled'}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <Reading value={section.data} />
                  )
                ) : (
                  <p className="muted">
                    {section?.state === 'unsupported'
                      ? 'Not supported by this firmware.'
                      : section?.state === 'error'
                        ? 'This read failed. Other monitoring continues.'
                        : 'No observation available yet.'}
                  </p>
                )}
              </div>
              {key === 'traffic' && (
                <button className="text-button network-link" onClick={onHistory}>
                  WAN history <ArrowUpRight size={14} />
                </button>
              )}
            </section>
          );
        })}
      </div>
      <Modal
        open={!!detail}
        onClose={() => setDetail(null)}
        title={detail?.title || 'Network observation'}
        description="Selected fields from the latest network read."
      >
        {detail && <Reading value={detail.data} />}
      </Modal>
    </>
  );
}
