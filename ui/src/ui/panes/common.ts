// aira · src/ui/panes/common.ts
// The small building blocks every Settings pane shares. Panes live in their own
// files so changing one never means reading the others.

import { el, esc } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';

export const head = (key: string, blurb = true) => {
  const h = el('div', 'pane-head');
  h.innerHTML = '<h3>' + esc(t(key + '.title')) + '</h3>' + (blurb ? '<p>' + esc(t(key + '.blurb')) + '</p>' : '');
  return h;
};
export const note = (html: string) => el('p', 'pane-note', html);
export const field = (label: string, control: HTMLElement) => {
  const w = el('label', 'set-field');
  w.innerHTML = '<span class="sf-lab">' + esc(label) + '</span>';
  w.appendChild(control);
  return w;
};
export const textInput = (value = '', type = 'text', ph = '') => {
  const i = document.createElement('input');
  i.type = type; i.value = value || ''; i.placeholder = ph;
  return i;
};
export const textArea = (value = '', rows = 5) => {
  const a = document.createElement('textarea');
  a.rows = rows; a.value = value || '';
  return a;
};
export const row = (...kids: (HTMLElement | null)[]) => {
  const r = el('div', 'mrow pane-row');
  kids.filter(Boolean).forEach(k => r.appendChild(k as HTMLElement));
  return r;
};
export const btn = (label: string, cls = 'btn', icon = '') => el('button', cls, (icon || '') + '<span>' + esc(label) + '</span>');
export const checkboxRow = (label: string, checked: boolean, onChange: (v: boolean) => void, hint = '') => {
  const lab = el('label', 'p-tog');
  const cb = document.createElement('input');
  cb.type = 'checkbox'; cb.checked = !!checked;
  cb.onchange = () => onChange(cb.checked);
  lab.append(cb, el('span', null, esc(label) + (hint ? ' <span style="opacity:.6;font-size:11.5px">' + esc(hint) + '</span>' : '')));
  return lab;
};
export const card = (inner: string, on = false) => el('div', 'plugin-card' + (on ? ' on' : ''), inner);
export const avatarHTML = (p: any, cls = 'av') => {
  if (p && p.photo) return '<span class="' + cls + '"><img src="' + esc(p.photo) + '" alt=""></span>';
  const initial = String((p && p.name) || '?').trim().charAt(0).toUpperCase() || '?';
  return '<span class="' + cls + ' av-letter">' + esc(initial) + '</span>';
};
