export function fullTimestamp(time: number | null | undefined): string {
  if (time == null || !Number.isFinite(time)) return 'Not reported';
  return new Date(time * 1000).toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    timeZoneName: 'short',
  });
}
export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  const value = Math.max(0, Math.floor(seconds));
  const days = Math.floor(value / 86400);
  const hours = Math.floor((value % 86400) / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  return `${days ? `${days}d ` : ''}${days || hours ? `${hours}h ` : ''}${days || hours || minutes ? `${minutes}m ` : ''}${value % 60}s`;
}
export function byteCount(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return 'Not reported';
  if (value < 1024) return `${value.toLocaleString()} B`;
  const exponent = Math.min(4, Math.floor(Math.log(value) / Math.log(1024)));
  return `${(value / 1024 ** exponent).toLocaleString(undefined, { maximumSignificantDigits: 4 })} ${['B', 'KiB', 'MiB', 'GiB', 'TiB'][exponent]}`;
}
export function bootTime(uptime: number | null | undefined, observedAt: number | null | undefined) {
  return uptime != null && observedAt != null ? observedAt - uptime : null;
}
