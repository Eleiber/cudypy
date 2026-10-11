import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Dropdown, Modal } from './ui';
import type { Preferences } from './types';

export default function MonitoringSettings({
  onClose,
  onSaved,
}: {
  onClose: () => void;
  onSaved: () => void;
}) {
  const [interval, setInterval] = useState('6');
  const [retention, setRetention] = useState('unlimited');
  const [days, setDays] = useState('30');
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    void fetch('/api/preferences', { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error('Monitoring settings unavailable');
        const config = (await response.json()) as Preferences;
        setInterval(String(config.interval));
        setRetention(config.retention_days === null ? 'unlimited' : 'limited');
        if (config.retention_days !== null) setDays(String(config.retention_days));
        setLoaded(true);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, []);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const response = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          interval: Number(interval),
          retention_days: retention === 'unlimited' ? null : Number(days),
        }),
      });
      if (!response.ok) throw new Error('Monitoring settings could not be saved');
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Monitoring settings could not be saved');
    } finally {
      setSaving(false);
    }
  }
  return (
    <Modal
      open
      onClose={onClose}
      title="Monitoring settings"
      description="Collection and storage preferences are saved locally and survive restarts."
    >
      <form onSubmit={submit}>
        <label>
          Collection interval (seconds)
          <input
            type="number"
            min="5"
            max="300"
            step="1"
            required
            value={interval}
            onChange={(e) => setInterval(e.target.value)}
          />
        </label>
        <p className="muted">
          Traffic, clients and router health are sampled every {interval || '—'} seconds. Network
          configuration is refreshed once per minute.
        </p>
        <label>
          History retention
          <Dropdown aria-label="History retention" value={retention} onValueChange={setRetention}>
            <option value="unlimited">Unlimited</option>
            <option value="limited">Limit by age</option>
          </Dropdown>
        </label>
        {retention === 'limited' ? (
          <>
            <label>
              Retain history (days)
              <input
                type="number"
                min="1"
                step="1"
                required
                value={days}
                onChange={(e) => setDays(e.target.value)}
              />
            </label>
            <p className="muted">
              Samples, events and devices last seen before this limit are removed during collection.
              Removed history cannot be restored.
            </p>
          </>
        ) : (
          <p className="muted">
            History is kept until removed manually. Storage grows as collection continues.
          </p>
        )}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="modal-actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary" disabled={saving || !loaded}>
            {saving ? 'Saving…' : 'Save monitoring settings'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
