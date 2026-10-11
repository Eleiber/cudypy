import { Dropdown, Modal } from './ui';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { Device } from './types';

const operations = {
  rename: 'Rename client',
  internet: 'Internet access',
  limit: 'Set rate limits',
  clear_limit: 'Remove rate limits',
  wifi: 'Wi-Fi configuration',
  reboot: 'Reboot router',
};
export type Operation = keyof typeof operations;
export default function Controls({
  devices,
  demo,
  selectedMac = '',
  onSubmitted,
  scope = 'all',
  initialOperation,
  initialSection = '',
  onOperationChange,
}: {
  devices: Device[];
  demo: boolean;
  selectedMac?: string;
  onSubmitted: () => void;
  scope?: 'all' | 'client' | 'router';
  initialOperation?: Operation;
  initialSection?: string;
  onOperationChange?: (operation: Operation) => void;
}) {
  const [operation, setOperation] = useState<Operation>(
    initialOperation || (scope === 'router' ? 'wifi' : 'rename'),
  );
  const [mac, setMac] = useState(selectedMac || devices[0]?.mac || '');
  const [name, setName] = useState(devices.find((d) => d.mac === selectedMac)?.name || '');
  const [deviceType, setDeviceType] = useState('other');
  const [brand, setBrand] = useState('undefined');
  const [blocked, setBlocked] = useState(
    devices.find((d) => d.mac === selectedMac)?.has_internet === false ? 'false' : 'true',
  );
  const [download, setDownload] = useState('');
  const [upload, setUpload] = useState('');
  const [section, setSection] = useState(initialSection);
  const [ssid, setSsid] = useState('');
  const [disabled, setDisabled] = useState('keep');
  const [advanced, setAdvanced] = useState(false);
  const [json, setJson] = useState(
    '{\n  "iface": {\n    "wlan0": { "ssid": "My network" }\n  }\n}',
  );
  const [review, setReview] = useState<Record<string, unknown> | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [limits, setLimits] = useState('');
  useEffect(() => {
    if (initialOperation) setOperation(initialOperation);
  }, [initialOperation]);
  useEffect(() => {
    setReview(null);
    setConfirmed(false);
  }, [
    mac,
    operation,
    name,
    deviceType,
    brand,
    blocked,
    download,
    upload,
    section,
    ssid,
    disabled,
    advanced,
    json,
  ]);
  useEffect(() => {
    setLimits('');
    if (!mac) return;
    const c = new AbortController();
    fetch(`/api/clients/${encodeURIComponent(mac)}/limits`, { signal: c.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        const value = await r.json();
        setLimits(
          value.download_mbps == null && value.upload_mbps == null
            ? 'No configured rate limits.'
            : `Configured: ${value.download_mbps ?? 'unknown'} Mbps down / ${value.upload_mbps ?? 'unknown'} Mbps up.`,
        );
      })
      .catch(() => {
        if (!c.signal.aborted) setLimits('Configured rate limits unavailable.');
      });
    return () => c.abort();
  }, [mac, message]);
  function prepare(e: FormEvent) {
    e.preventDefault();
    setError('');
    setMessage('');
    try {
      if (['rename', 'internet', 'limit', 'clear_limit'].includes(operation) && !mac)
        throw new Error('Select a client first.');
      const command: Record<string, unknown> = { operation, confirmed: true };
      if (['rename', 'internet', 'limit', 'clear_limit'].includes(operation)) command.mac = mac;
      if (operation === 'rename') Object.assign(command, { name, device_type: deviceType, brand });
      if (operation === 'internet')
        Object.assign(command, {
          blocked: blocked === 'true',
          name: devices.find((d) => d.mac === mac)?.name || '',
        });
      if (operation === 'limit')
        Object.assign(command, { download_mbps: Number(download), upload_mbps: Number(upload) });
      if (operation === 'wifi') {
        if (advanced) command.config = JSON.parse(json);
        else {
          const changes: Record<string, unknown> = {};
          if (ssid.trim()) changes.ssid = ssid;
          if (disabled !== 'keep') changes.disabled = disabled === 'true' ? '1' : '0';
          if (!Object.keys(changes).length) throw new Error('Change the SSID or enabled setting.');
          command.config = { iface: { [section]: changes } };
        }
      }
      setReview(command);
      setConfirmed(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Invalid configuration');
    }
  }
  async function submit() {
    if (!review || !confirmed || busy) return;
    setBusy(true);
    setError('');
    try {
      const r = await fetch('/api/actions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(review),
      });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || 'Operation failed');
      setMessage(
        body.status === 'simulated'
          ? 'Demo operation applied. No router was contacted.'
          : 'Operation submitted. Check the refreshed router state.',
      );
      setReview(null);
      setConfirmed(false);
      onSubmitted();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operation failed');
      setConfirmed(false);
    } finally {
      setBusy(false);
    }
  }
  const clientOperation = !['wifi', 'reboot'].includes(operation);
  return (
    <section className="panel control-panel">
      <div className="panel-heading">
        <div>
          <h2>{scope === 'client' ? 'Manage this device' : 'Router controls'}</h2>
          <p>
            {demo
              ? 'All controls are available. Changes affect this demo session only.'
              : 'Changes are sent to your router once, after confirmation.'}
          </p>
        </div>
        <span className="tag">{demo ? 'Simulation' : 'Configuration writes'}</span>
      </div>
      <form
        className="control-form"
        onSubmit={prepare}
        onChange={() => {
          setReview(null);
          setConfirmed(false);
        }}
      >
        {scope !== 'router' && (
          <label>
            Operation
            <Dropdown
              aria-label="Operation"
              value={operation}
              onValueChange={(e) => {
                setOperation(e as Operation);
                onOperationChange?.(e as Operation);
              }}
            >
              {Object.entries(operations)
                .filter(
                  ([key]) =>
                    scope === 'all' ||
                    (scope === 'client'
                      ? !['wifi', 'reboot'].includes(key)
                      : ['wifi', 'reboot'].includes(key)),
                )
                .map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
            </Dropdown>
          </label>
        )}
        {clientOperation && scope !== 'client' && (
          <>
            <label>
              Client
              <Dropdown aria-label="Client" required value={mac} onValueChange={(e) => setMac(e)}>
                <option value="">Select a client</option>
                {devices.map((d) => (
                  <option value={d.mac} key={d.mac}>
                    {d.name} · {d.mac}
                  </option>
                ))}
              </Dropdown>
            </label>
            <p className="muted">{limits}</p>
          </>
        )}
        {clientOperation && scope === 'client' && <p className="muted">{limits}</p>}
        {operation === 'rename' && (
          <>
            <label>
              New name
              <input
                required
                maxLength={128}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <div className="control-columns">
              <label>
                Device type
                <input
                  required
                  value={deviceType}
                  onChange={(e) => setDeviceType(e.target.value)}
                />
              </label>
              <label>
                Brand
                <input required value={brand} onChange={(e) => setBrand(e.target.value)} />
              </label>
            </div>
            <p className="muted">
              Type and brand are sent with the name; the defaults replace existing metadata.
            </p>
          </>
        )}
        {operation === 'internet' && (
          <label>
            Internet access
            <Dropdown
              aria-label="Internet access"
              value={blocked}
              onValueChange={(e) => setBlocked(e)}
            >
              <option value="true">Block</option>
              <option value="false">Unblock</option>
            </Dropdown>
          </label>
        )}
        {operation === 'limit' && (
          <>
            <div className="control-columns">
              <label>
                Download (Mbps)
                <input
                  required
                  type="number"
                  min="0"
                  max="100000"
                  step="0.001"
                  value={download}
                  onChange={(e) => setDownload(e.target.value)}
                />
              </label>
              <label>
                Upload (Mbps)
                <input
                  required
                  type="number"
                  min="0"
                  max="100000"
                  step="0.001"
                  value={upload}
                  onChange={(e) => setUpload(e.target.value)}
                />
              </label>
            </div>
            <p className="muted">
              Zero is sent literally. Use Remove rate limits to clear a configuration.
            </p>
          </>
        )}
        {operation === 'wifi' && (
          <>
            <label className="check-label">
              <input
                type="checkbox"
                checked={advanced}
                onChange={(e) => setAdvanced(e.target.checked)}
              />
              Advanced JSON configuration
            </label>
            {advanced ? (
              <label>
                Wi-Fi configuration JSON
                <textarea
                  required
                  rows={9}
                  value={json}
                  onChange={(e) => setJson(e.target.value)}
                  spellCheck={false}
                />
              </label>
            ) : (
              <>
                <label>
                  Wireless section
                  <input
                    required
                    placeholder="e.g. wlan0 — use the section from Network"
                    value={section}
                    onChange={(e) => setSection(e.target.value)}
                  />
                </label>
                <label>
                  New SSID (optional)
                  <input value={ssid} onChange={(e) => setSsid(e.target.value)} />
                </label>
                <label>
                  Wireless interface
                  <Dropdown
                    aria-label="Wireless interface"
                    value={disabled}
                    onValueChange={(e) => setDisabled(e)}
                  >
                    <option value="keep">Keep current enabled setting</option>
                    <option value="false">Enable</option>
                    <option value="true">Disable</option>
                  </Dropdown>
                </label>
              </>
            )}
            <p className="muted">
              Only supplied fields are sent. Advanced configuration accepts iface, radio, mld, and
              access_filter groups supported by the library.
            </p>
          </>
        )}
        {operation === 'reboot' && (
          <div className="notice">
            Reboot disconnects all clients and interrupts monitoring until the router returns.
          </div>
        )}
        {operation === 'clear_limit' && (
          <p>Remove both configured bandwidth limits for this client.</p>
        )}
        <button className="button primary" disabled={busy}>
          Review operation
        </button>
      </form>
      <Modal
        open={!!review}
        onClose={() => {
          if (!busy) setReview(null);
        }}
        title={`Review: ${operations[operation]}`}
        description={
          demo
            ? 'This changes synthetic data only.'
            : 'This can interrupt Internet access or disconnect your session. Router writes have not been verified on live hardware.'
        }
      >
        {review && (
          <div className="operation-review">
            <dl className="readings">
              <div>
                <dt>Target</dt>
                <dd>{String(review.mac || 'Router')}</dd>
              </div>
              {Object.entries(review)
                .filter(([k]) => !['confirmed', 'operation', 'mac', 'config'].includes(k))
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k.replaceAll('_', ' ')}</dt>
                    <dd>{String(v)}</dd>
                  </div>
                ))}
            </dl>
            {review.config != null && (
              <p>
                Wi-Fi payload prepared. Review the configuration in the form above before
                submitting.
              </p>
            )}
            <label className="check-label">
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              {demo ? 'Apply to this demo session' : 'I confirm this router configuration change'}
            </label>
            <button
              className="button primary"
              type="button"
              disabled={!confirmed || busy}
              onClick={submit}
            >
              {busy ? 'Submitting…' : demo ? 'Apply demo operation' : 'Submit to router'}
            </button>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
          </div>
        )}
      </Modal>
      {message && (
        <div className="notice" role="status">
          {message}
        </div>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
