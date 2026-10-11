import { useEffect, useState } from 'react';
import { Activity, ArrowUpRight, ChevronRight } from 'lucide-react';
import type { Event } from './types';
import { Modal } from './ui';
import { fullTimestamp } from './format';
import { Reading } from './Readings';
import Pagination, { usePagination } from './Pagination';

const categories: Record<string, string> = {
  connection: 'Router connection',
  device_seen: 'Client appeared',
  device_absent: 'Client absent',
  wan: 'WAN link change',
  restart: 'Router restart',
  gap: 'Sampling gap',
  action: 'Router operation',
};
const explanations: Record<string, string> = {
  connection:
    'The collector observed a change in router access. The states and read errors below describe what was available at that time.',
  device_seen:
    'This client appeared in a successful router client-list read after being absent from the previous list. This records a change in the list, not the exact time the client connected.',
  device_absent:
    'This client was absent from a successful router client-list read after appearing in the previous list. The router may age inactive entries out of its list; this event alone does not establish that the device disconnected.',
  wan: 'The router reported a change in the WAN link state. A link being up does not by itself verify Internet access.',
  restart:
    'The reported router uptime decreased between successful reads. The estimated boot time is calculated from the sample time and new uptime.',
  gap: 'The interval between saved samples was longer than expected. No traffic values are inferred for the missing interval.',
  action:
    'A confirmed operation was acknowledged by the router or simulated in demo mode. Check subsequent readings to confirm the resulting router state.',
};
const operations: Record<string, string> = {
  rename: 'Rename client',
  internet: 'Change Internet access',
  limit: 'Set rate limits',
  clear_limit: 'Remove rate limits',
  wifi: 'Change Wi-Fi configuration',
  reboot: 'Reboot router',
};
export default function Timeline({
  events,
  onDevice,
  pageSize = 5,
}: {
  events: Event[];
  onDevice: (mac: string) => void;
  pageSize?: number;
}) {
  const pager = usePagination(events.length, pageSize);
  const [selected, setSelected] = useState<Event | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    setError('');
    setLoading(false);
    if (!selected?.id || Object.keys(selected.details || {}).length) return;
    const controller = new AbortController();
    const id = selected.id;
    setLoading(true);
    void fetch(`/api/events/${id}`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error('Additional event context could not be loaded.');
        const detail = (await response.json()) as Event;
        if (!controller.signal.aborted)
          setSelected((current) => (current?.id === id ? detail : current));
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [selected?.id]);
  const details = selected?.details || {};
  const context = { ...details };
  if (selected?.mac) delete context.name;
  if (typeof context.operation === 'string')
    context.operation = operations[context.operation] || context.operation;
  return (
    <>
      <div className="timeline">
        {events.length ? (
          events.slice(pager.offset, pager.offset + pager.size).map((event, index) => (
            <div className="event event-clickable" key={event.id || `${event.time}-${index}`}>
              <button
                className="event-summary"
                aria-label={`Event details: ${event.message}`}
                onClick={() => setSelected(event)}
              >
                <span
                  className={`event-icon ${event.kind === 'connection' ? 'connection-event' : ''}`}
                >
                  <Activity size={17} />
                </span>
                <span className="event-copy">
                  <strong>{event.message}</strong>
                  <small>
                    {typeof event.details?.name === 'string'
                      ? event.details.name
                      : categories[event.kind] || event.kind}
                  </small>
                </span>
                <time
                  dateTime={new Date(event.time * 1000).toISOString()}
                  title={fullTimestamp(event.time)}
                >
                  {new Date(event.time * 1000).toLocaleString([], {
                    month: 'short',
                    day: 'numeric',
                    hour: '2-digit',
                    minute: '2-digit',
                  })}
                </time>
                <ChevronRight size={16} />
              </button>
            </div>
          ))
        ) : (
          <div className="empty">No events recorded in this period.</div>
        )}
      </div>
      {events.length > 0 && <Pagination pager={pager} label="Events" />}
      <Modal
        open={!!selected}
        onClose={() => setSelected(null)}
        title="Event details"
        description={selected?.message || 'Monitoring observation'}
      >
        {selected && (
          <div className="event-details">
            <dl className="readings">
              <div>
                <dt>{selected.kind === 'action' ? 'Submitted at' : 'Observed at'}</dt>
                <dd>{fullTimestamp(selected.time)}</dd>
              </div>
              <div>
                <dt>Category</dt>
                <dd>{categories[selected.kind] || selected.kind}</dd>
              </div>
              {selected.mac && (
                <div>
                  <dt>Device</dt>
                  <dd>
                    <button
                      className="text-button"
                      onClick={() => {
                        setSelected(null);
                        onDevice(selected.mac!);
                      }}
                    >
                      {typeof details.name === 'string' ? details.name : selected.mac}{' '}
                      <ArrowUpRight size={14} />
                    </button>
                    <small className="muted mono">{selected.mac}</small>
                  </dd>
                </div>
              )}
            </dl>
            <p className="event-explanation">
              {explanations[selected.kind] || 'A saved router monitoring observation.'}
            </p>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            {loading ? (
              <p className="muted" role="status">
                Loading saved event context…
              </p>
            ) : Object.keys(context).length > 0 ? (
              <Reading value={context} />
            ) : (
              <p className="muted">No additional context was recorded for this saved event.</p>
            )}
          </div>
        )}
      </Modal>
    </>
  );
}
