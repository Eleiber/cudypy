import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { TrafficProvider } from './traffic';
import './style.css';
import './themes.css';
import './ux.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <TrafficProvider>
      <App />
    </TrafficProvider>
  </StrictMode>,
);
