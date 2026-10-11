import { createContext, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';

export type TrafficUnit = 'Mbps' | 'MB/s' | 'MiB/s';
export const trafficUnits: TrafficUnit[] = ['Mbps', 'MB/s', 'MiB/s'];
const divisors = { Mbps: 1_000_000 / 8, 'MB/s': 1_000_000, 'MiB/s': 1_048_576 };
export function formatRate(value: number | null | undefined, unit: TrafficUnit): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${(value / divisors[unit]).toLocaleString(undefined, { maximumSignificantDigits: 4 })} ${unit}`;
}
const TrafficContext = createContext<{
  unit: TrafficUnit;
  setUnit: (unit: TrafficUnit) => void;
}>({ unit: 'Mbps', setUnit: () => {} });

export function TrafficProvider({ children }: { children: ReactNode }) {
  const [unit, setUnit] = useState<TrafficUnit>(() => {
    try {
      const saved = localStorage.getItem('cudy-traffic-unit') as TrafficUnit;
      if (trafficUnits.includes(saved)) return saved;
    } catch {
      /* Preferences still work for the current page. */
    }
    return 'Mbps';
  });
  useEffect(() => {
    try {
      localStorage.setItem('cudy-traffic-unit', unit);
    } catch {
      /* Storage is optional. */
    }
  }, [unit]);
  return <TrafficContext.Provider value={{ unit, setUnit }}>{children}</TrafficContext.Provider>;
}
export function useTraffic() {
  const context = useContext(TrafficContext);
  return {
    ...context,
    rate: (value: number | null | undefined) => formatRate(value, context.unit),
  };
}
