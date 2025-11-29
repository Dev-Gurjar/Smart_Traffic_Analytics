import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
// import './index.css';

console.log('[main.tsx] booting app');

const el = document.getElementById('root');
if (!el) {
  console.error('[main.tsx] #root element not found!');
} else {
  const root = createRoot(el);
  root.render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  );
  console.log('[main.tsx] App rendered');
}
