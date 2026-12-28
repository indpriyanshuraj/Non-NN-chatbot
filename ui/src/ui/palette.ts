// aira · src/ui/palette.ts
// Command palette (Ctrl/⌘ + K) — one keyboard entry point for everything:
// jump to a chat, run a tool, reference a file, or open a panel.
//
// Its contents come from the same API the rest of the app uses (chats.list,
// tools.list), so a real backend would populate the palette too.

import { api } from '../api/client.js';
import { newChat, openChat } from '../chat.js';
import { $, ICON, el, esc } from '../lib/utils.js';
import { autosize, updateSend } from './composer.js';
import { openHelp } from './help.js';
import { startTour } from './tour.js';
import { openSettings } from './settings.js';
import { input } from './render.js';

type Item = { label: string; hint?: string; kind: string; run: () => void };

let back: HTMLElement | null = null;
let items: Item[] = [];
let sel = 0;

function fillComposer(text: string) {
  const i = input();
  i.value = (i.value ? i.value.replace(/\s+$/, '') + ' ' : '') + text;
  autosize(); updateSend(); i.focus();
}

function appActions(): Item[] {
  return [
    { kind: 'app', label: 'New chat', hint: 'start a fresh conversation', run: () => newChat(true) },
    { kind: 'app', label: 'Help', hint: 'how to use Aira', run: () => openHelp() },
    { kind: 'app', label: 'Show me around', hint: 'guided tour of the interface', run: () => startTour() },
    { kind: 'app', label: 'Settings', hint: 'uploads, drafts, export / import, reset', run: () => openSettings() },
    { kind: 'app', label: 'Model capabilities', hint: 'server answers, thinking, citations, trace', run: () => ($('#btnParams') as HTMLElement).click() },
    { kind: 'app', label: 'Toggle sidebar', hint: 'show or hide the chat list', run: () => $('#sidebar').classList.toggle('open') },
  ];
}

function render() {
  const list = back && back.querySelector('.pal-list');
  if (!list) return;
  list.innerHTML = '';
  if (!items.length) { list.appendChild(el('div', 'pal-empty', 'No matches')); return; }
  items.forEach((it, i) => {
    const row = el('div', 'pal-item' + (i === sel ? ' sel' : ''));
    row.innerHTML = '<span class="pal-kind">' + esc(it.kind) + '</span><span class="pal-label">' + esc(it.label) + '</span>' +
      (it.hint ? '<span class="pal-hint">' + esc(it.hint) + '</span>' : '');
    row.onmousedown = e => { e.preventDefault(); choose(i); };
    list.appendChild(row);
  });
  const s = list.querySelector('.pal-item.sel');
  if (s && typeof (s as any).scrollIntoView === 'function') (s as any).scrollIntoView({ block: 'nearest' });
}

function choose(i: number) {
  const it = items[i];
  if (!it) return;
  closePalette();
  it.run();
}

export function closePalette() {
  if (back) { back.remove(); back = null; }
  items = []; sel = 0;
}

export function paletteOpen() { return !!back; }

export async function openPalette() {
  if (back) return closePalette();

  back = el('div', 'pal-back');
  const panel = el('div', 'pal');
  panel.innerHTML =
    '<div class="pal-head">' + ICON.search + '<input class="pal-input" type="text" placeholder="Search chats, tools, actions…" autocomplete="off"></div>' +
    '<div class="pal-list"></div>' +
    '<div class="pal-foot"><span>↑↓ move · Enter run · Esc close</span><span class="pal-src">local backend</span></div>';
  back.appendChild(panel);
  back.addEventListener('mousedown', e => { if (e.target === back) closePalette(); });
  document.body.appendChild(back);

  const inp = panel.querySelector('.pal-input') as HTMLInputElement;
  inp.focus();

  // seed with the static actions so the palette is usable instantly
  let pool: Item[] = appActions();
  const filterAndRender = () => {
    const q = inp.value.trim().toLowerCase();
    items = !q ? pool : pool.filter(it => (it.label + ' ' + (it.hint || '') + ' ' + it.kind).toLowerCase().includes(q));
    sel = 0;
    render();
  };
  filterAndRender();

  inp.addEventListener('input', filterAndRender);
  inp.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); closePalette(); return; }
    if (e.key === 'ArrowDown') { e.preventDefault(); sel = (sel + 1) % Math.max(1, items.length); render(); return; }
    if (e.key === 'ArrowUp') { e.preventDefault(); sel = (sel - 1 + items.length) % Math.max(1, items.length); render(); return; }
    if (e.key === 'Enter') { e.preventDefault(); choose(sel); return; }
  });

  // then enrich from the API
  const [chats, tools, files] = await Promise.all([
    api<any>('chats.list'), api<any>('tools.list', { pageSize: 100 }), api<any>('files.list'),
  ]);
  if (!back) return;                       // palette was closed while loading
  const extra: Item[] = [];
  if (chats.ok) for (const c of chats.result.chats.slice(0, 12)) {
    extra.push({ kind: 'chat', label: c.title, hint: c.messages + ' msg' + (c.active ? ' · current' : ''), run: () => openChat(c.id) });
  }
  if (tools.ok) for (const t of tools.result.items) {
    if (!t.command) continue;
    extra.push({ kind: 'tool', label: t.command, hint: t.title + (t.available ? '' : ' · unavailable'), run: () => fillComposer(t.command + ' ') });
  }
  if (files.ok) for (const f of files.result.files.slice(0, 8)) {
    extra.push({ kind: 'file', label: '@' + f.name, hint: 'reference this file', run: () => fillComposer('@' + f.name + ' ') });
  }
  pool = appActions().concat(extra);
  filterAndRender();
}
