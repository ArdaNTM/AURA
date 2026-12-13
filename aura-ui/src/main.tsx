import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './jarvis-clean.css'

async function mount() {
  // Strictly select the same-shell device view by its fixed gateway route,
  // before importing either normal app mode or any Owner-capable UI code.
  const Screen = window.location.pathname === '/cihaz'
    ? (await import('./DeviceChat.tsx')).default
    : new URLSearchParams(window.location.search).get('auraHud') === '1'
      ? (await import('./HudOverlay.tsx')).default : (await import('./App.tsx')).default;
  createRoot(document.getElementById('root')!).render(<StrictMode><Screen /></StrictMode>);
}

void mount();
