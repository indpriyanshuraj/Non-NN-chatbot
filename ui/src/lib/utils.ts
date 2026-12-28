// aira · src/lib/utils.ts
// (auto-split from the single-file build; edit freely)

import { send } from '../ui/composer.js';

/* ---------- tiny helpers ---------- */
export const $ = s => document.querySelector(s);
export const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
export const ENT = { '&': '\u0026amp;', '<': '\u0026lt;', '>': '\u0026gt;', '"': '\u0026quot;', "'": '\u0026#39;' };
export const esc = s => String(s).replace(/[&<>"']/g, c => ENT[c]);
export const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 9);
export const pick = a => a[Math.floor(Math.random() * a.length)];
export const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
export const fmtBytes = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(2) + ' MB';
export const fmtTime = ts => new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
export const fmtDT = ts => new Date(ts).toLocaleString([], { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
export const fmtAgo = ts => { const s = (Date.now() - ts) / 1000;
  return s < 45 ? 'now' : s < 3600 ? Math.floor(s / 60) + 'm ago' : s < 86400 ? Math.floor(s / 3600) + 'h ago' : Math.floor(s / 86400) + 'd ago'; };

/* ---------- icons ---------- */
export const I = d => '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + d + '</svg>';
export const ICON = {
  menu:   I('<path d="M4 7h16M4 12h16M4 17h16"/>'),
  close:  I('<path d="M6 6l12 12M18 6L6 18"/>'),
  plus:   I('<path d="M12 5v14M5 12h14"/>'),
  send:   I('<path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>'),
  attach: I('<path d="M21.4 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>'),
  user:   I('<path d="M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2"/><circle cx="12" cy="7" r="4"/>'),
  bot:    I('<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M12 8V4M9 4h6"/><path d="M9 14h.01M15 14h.01M9.5 17.5h5"/>'),
  tool:   I('<path d="M14.7 6.3a4 4 0 00-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 005.4-5.4l-2.7 2.7-3-3 2.7-2.7z"/>'),
  dots:   I('<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>'),
  info:   I('<circle cx="12" cy="12" r="9"/><path d="M12 8h.01M12 11v5"/>'),
  gear:   I('<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/>'),
  search: I('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
  branch: I('<circle cx="6" cy="5" r="2.3"/><circle cx="6" cy="19" r="2.3"/><circle cx="18" cy="12" r="2.3"/><path d="M6 7.3v9.4M8.3 5h4.2a3 3 0 013 3v1.4"/>'),
  copy:   I('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 012-2h10"/>'),
  pencil: I('<path d="M17 3l4 4L8 20l-5 1 1-5L17 3z"/>'),
  trash:  I('<path d="M3 6h18M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/>'),
  dl:     I('<path d="M12 3v12m0 0l-4-4m4 4l4-4M4 21h16"/>'),
  down:   I('<path d="M12 5v14m0 0l-6-6m6 6l6-6"/>'),
  folder: I('<path d="M3 7a2 2 0 012-2h4l2 3h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/>'),
  file:   I('<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/>'),
  refresh:I('<path d="M21 12a9 9 0 11-2.64-6.36M21 3v6h-6"/>'),
  quote:I('<path d="M10 11H6a1 1 0 01-1-1V7a4 4 0 014-4h1v3H9a1 1 0 00-1 1v1h2v3zm8 0h-4a1 1 0 01-1-1V7a4 4 0 014-4h1v3h-1a1 1 0 00-1 1v1h2v3z"/>'),
  sliders:I('<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2.2"/><circle cx="15" cy="12" r="2.2"/><circle cx="7" cy="18" r="2.2"/>'),
  extract:I('<path d="M3 7a2 2 0 012-2h4l2 3h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/><path d="M12 10.5v5m0 0l-2.3-2.3M12 15.5l2.3-2.3"/>'),
  zip:    I('<path d="M4 4h16v16H4z"/><path d="M8 4v3.5M11.5 4v2.5M8 10v1.5M11.5 10v1.5M8 14.5v1.5"/>'),
  edit:   I('<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>'),
  check:  I('<path d="M20 6L9 17l-5-5"/>'),
  mic:    I('<rect x="9" y="2" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v4M8 22h8"/>'),
  speaker:I('<path d="M11 5L6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 010 7M18.5 5.5a9 9 0 010 13"/>'),
};

