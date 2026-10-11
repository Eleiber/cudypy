import { useCallback, useEffect, useState } from 'react';
export type View = 'overview' | 'devices' | 'history' | 'events' | 'network' | 'controls';
function current() {
  const [path, query] = location.hash.slice(1).split('?');
  const view = (path || '/overview').slice(1);
  const allowed = ['overview', 'devices', 'history', 'events', 'network', 'controls'];
  return {
    view: (allowed.includes(view) ? view : 'overview') as View,
    selected: new URLSearchParams(query).get('device') || '',
  };
}
export function useNavigation() {
  const [route, setRoute] = useState(current);
  useEffect(() => {
    const update = () => setRoute(current());
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);
  const setView = useCallback((view: View) => {
    location.hash = `/${view}`;
    setRoute({ view, selected: '' });
  }, []);
  const setSelected = useCallback((selected: string) => {
    const route = current();
    const hash = `#/${route.view}${selected ? `?device=${encodeURIComponent(selected)}` : ''}`;
    if (selected && location.hash !== hash) history.pushState(null, '', hash);
    else history.replaceState(null, '', hash);
    setRoute({ view: route.view, selected });
  }, []);
  return { ...route, setView, setSelected };
}
