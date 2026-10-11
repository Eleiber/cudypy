import { useState } from 'react';
import type { FormEvent } from 'react';
import { Modal } from './ui';

const localDate = (seconds: number) => {
  const date = new Date(seconds * 1000);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

export default function DateRange({
  end,
  period,
  onClose,
  onApply,
}: {
  end: number;
  period: number;
  onClose: () => void;
  onApply: (start: number, end: number) => void;
}) {
  const [start, setStart] = useState(localDate(end - period));
  const [finish, setFinish] = useState(localDate(end));
  const [error, setError] = useState('');
  function submit(e: FormEvent) {
    e.preventDefault();
    const startTime = new Date(start).getTime() / 1000;
    const endTime = new Date(finish).getTime() / 1000;
    if (!(0 <= startTime && startTime < endTime && endTime <= Date.now() / 1000 + 60)) {
      setError('Select a start before the end, with no future dates.');
      return;
    }
    onApply(startTime, endTime);
  }
  return (
    <Modal
      open
      onClose={onClose}
      title="Custom date range"
      description="Select any period in stored history. Dates use the browser's local time zone."
    >
      <form onSubmit={submit}>
        <label>
          Start date and time
          <input
            type="datetime-local"
            required
            min="1970-01-02T00:00"
            max={localDate(Date.now() / 1000)}
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label>
          End date and time
          <input
            type="datetime-local"
            required
            min={start}
            max={localDate(Date.now() / 1000)}
            value={finish}
            onChange={(e) => setFinish(e.target.value)}
          />
        </label>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="modal-actions">
          <button className="button" type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="button primary">Apply date range</button>
        </div>
      </form>
    </Modal>
  );
}
