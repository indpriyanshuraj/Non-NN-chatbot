// aira · src/ui/overlays.ts
// (auto-split from the single-file build; edit freely)

import { $, el, esc } from '../lib/utils.js';
import { input } from './render.js';

/* ---------- toasts / modals / menus ---------- */
export function toast(msg, type) {
  const t = el('div', 'toast' + (type ? ' ' + type : ''));
  t.textContent = msg;
  $('#toasts').appendChild(t);
  requestAnimationFrame(() => t.classList.add('show'));
  setTimeout(() => { t.classList.remove('show'); setTimeout(() => t.remove(), 300); }, 2800);
}

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
/* Keep Tab inside an overlay so keyboard users cannot wander behind it. */
export function trapFocus(container) {
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== 'Tab') return;
    const items = [...container.querySelectorAll(FOCUSABLE)].filter((x: any) => {
      try { return getComputedStyle(x).display !== 'none'; } catch (err) { return true; }
    }) as HTMLElement[];
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  container.addEventListener('keydown', onKey);
  return () => container.removeEventListener('keydown', onKey);
}

export function openModal(html) {
  const back = el('div', 'modal-back'), box = el('div', 'modal');
  box.innerHTML = html;
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  back.appendChild(box);
  back.addEventListener('click', e => { if (e.target === back) back.remove(); });
  document.body.appendChild(back);
  const restore = document.activeElement as HTMLElement | null;
  const untrap = trapFocus(box);
  const first = box.querySelector(FOCUSABLE) as HTMLElement | null;
  if (first) { try { first.focus(); } catch (e) { } }
  const close = () => {
    untrap();
    back.remove();
    if (restore && restore.focus) { try { restore.focus(); } catch (e) { } }
  };
  return { box, close };
}
export const closeMenus = () => {
  $('#menu').style.display = 'none';
  menuAnchor = null;
  const sc = document.querySelector('#messages');
  if (sc) sc.removeEventListener('scroll', onMenuScroll);
};

let menuAnchor = null;
/* The click that OPENS a menu also reaches the document listener that closes it,
   so a menu opened from a button used to close on the same tap (the profile,
   workspace and project chips in the sidebar all did nothing). Remembering when
   the menu opened fixes every trigger in one place. */
let menuOpenedAt = 0;
export const menuJustOpened = () => Date.now() - menuOpenedAt < 120;
function onMenuScroll() {
  if (!menuAnchor) return;
  const r = menuAnchor.getBoundingClientRect();
  const box = (document.querySelector('#messages') || { getBoundingClientRect: () => ({ top: 0, bottom: 0 }) }).getBoundingClientRect();
  if (r.bottom <= box.top || r.top >= box.bottom) closeMenus();   // anchor scrolled out of view → dismiss
}

/* menuPopup(x, y, items, anchor?) — when an anchor element is given, the menu
   dismisses itself as soon as that element scrolls out of the message viewport. */
export function menuPopup(x, y, items, anchor) {
  closeMenus();
  const m = $('#menu');
  m.innerHTML = '';
  for (const it of items) {
    if (it.sep) { m.appendChild(el('div', 'menu-sep')); continue; }
    const b = el('button', it.danger ? 'danger' : '');
    b.innerHTML = (it.icon || '') + '<span>' + esc(it.label) + '</span>';
    b.onclick = e => { e.stopPropagation(); closeMenus(); it.fn && it.fn(); };
    m.appendChild(b);
  }
  m.style.display = 'block';
  menuOpenedAt = Date.now();
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(Math.max(8, x), innerWidth - r.width - 8) + 'px';
  m.style.top = Math.min(Math.max(8, y), innerHeight - r.height - 8) + 'px';
  if (anchor) {
    menuAnchor = anchor;
    const sc = document.querySelector('#messages');
    if (sc) sc.addEventListener('scroll', onMenuScroll, { passive: true });
  }
}

export function confirmM(title, body, okLabel?) {
  return new Promise(res => {
    const { box, close } = openModal('<h3>' + esc(title) + '</h3><p class="dim">' + esc(body) + '</p>' +
      '<div class="mrow"><button class="btn ghost" data-x>Cancel</button><button class="btn danger" data-ok>' + esc(okLabel || 'Delete') + '</button></div>');
    box.querySelector('[data-x]').onclick = () => { close(); res(false); };
    box.querySelector('[data-ok]').onclick = () => { close(); res(true); };
  });
}
export function promptM(title, value, placeholder?) {
  return new Promise(res => {
    const { box, close } = openModal('<h3>' + esc(title) + '</h3>' +
      '<input type="text" data-in value="' + esc(value || '') + '" placeholder="' + esc(placeholder || '') + '" autocomplete="off">' +
      '<div class="mrow"><button class="btn ghost" data-x>Cancel</button><button class="btn primary" data-ok>Save</button></div>');
    const inp = box.querySelector('[data-in]');
    inp.focus(); inp.select();
    const done = v => { close(); res(v); };
    box.querySelector('[data-x]').onclick = () => done(null);
    box.querySelector('[data-ok]').onclick = () => done(inp.value.trim() || null);
    inp.addEventListener('keydown', e => {
      if (e.key === 'Enter') done(inp.value.trim() || null);
    });
  });
}

