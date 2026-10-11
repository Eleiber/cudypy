import { useEffect, useState } from 'react';
import { Check, Moon, Sun, Monitor } from 'lucide-react';
import { Modal } from './ui';

export const themes = [
  {
    value: 'dark',
    label: 'Graphite',
    description: 'Neutral charcoal · soft violet',
    colors: ['#111113', '#1b1b1e', '#aa97ff'],
  },
  {
    value: 'midnight',
    label: 'Midnight',
    description: 'Cool slate · clear blue',
    colors: ['#101419', '#1b2128', '#90b8ff'],
  },
  {
    value: 'ember',
    label: 'Ember',
    description: 'Warm stone · muted amber',
    colors: ['#191614', '#24201d', '#edb983'],
  },
  {
    value: 'light',
    label: 'Light',
    description: 'Soft paper · ink blue',
    colors: ['#eeeff2', '#fafafd', '#5262ba'],
  },
  {
    value: 'system',
    label: 'System',
    description: 'Follow your device appearance',
    colors: ['#111113', '#fafafd', '#aa97ff'],
  },
];
function saved() {
  try {
    const value = localStorage.getItem('cudy-theme');
    return themes.some((t) => t.value === value) ? value! : 'dark';
  } catch {
    return 'dark';
  }
}
export function useTheme() {
  const [theme, setTheme] = useState(saved);
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const active = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme;
      document.documentElement.dataset.theme = active;
      document
        .querySelector('meta[name="theme-color"]')
        ?.setAttribute('content', themes.find((t) => t.value === active)!.colors[0]);
    };
    apply();
    try {
      localStorage.setItem('cudy-theme', theme);
    } catch {
      /* Browsing with storage disabled still supports session themes. */
    }
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [theme]);
  return { theme, setTheme };
}
export function Appearance({
  open,
  onClose,
  theme,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  theme: string;
  onChange: (theme: string) => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Appearance"
      description="Choose a palette. Your preference stays in this browser."
    >
      <div className="theme-grid">
        {themes.map((t) => (
          <button
            key={t.value}
            className={`theme-choice ${t.value === theme ? 'selected' : ''}`}
            aria-pressed={t.value === theme}
            onClick={() => onChange(t.value)}
          >
            <span className="theme-preview" style={{ background: t.colors[0] }}>
              <span style={{ background: t.colors[1] }} />
              <i style={{ background: t.colors[2] }} />
            </span>
            <strong>
              {t.value === 'system' ? (
                <Monitor size={16} />
              ) : t.value === 'light' ? (
                <Sun size={16} />
              ) : (
                <Moon size={16} />
              )}
              {t.label}
              {t.value === theme && <Check size={16} />}
            </strong>
            <small>{t.description}</small>
          </button>
        ))}
      </div>
    </Modal>
  );
}
