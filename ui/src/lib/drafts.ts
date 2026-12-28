// aira · src/lib/drafts.ts
// Composer drafts + lightweight session UI state.
//
// Default: sessionStorage — per-tab, survives a refresh, dies with the tab,
// and never bleeds between tabs.
// Durable mode (Settings → "Keep drafts in this browser"): localStorage, but
// written under a PER-TAB key so two tabs editing the same chat never clobber
// each other (each tab owns its own draft slot).
//
// Nothing here is required for correctness — a missing/blocked storage simply
// means drafts are not restored.

import { state } from '../state.js';

const TAB_KEY = 'aira:tabid';

export function tabId() {
  try {
    let t = sessionStorage.getItem(TAB_KEY);
    if (!t) { t = Math.random().toString(36).slice(2, 10); sessionStorage.setItem(TAB_KEY, t); }
    return t;
  } catch (e) { return 'notab'; }
}

const durable = () => !!(state && state.settings && state.settings.keepDrafts);
const store = () => (durable() ? localStorage : sessionStorage);
const draftKey = chatId => (durable() ? 'aira:draft:' + chatId + ':' + tabId() : 'aira:draft:' + chatId);

/* ---------- per-chat composer draft ---------- */
export function getDraft(chatId) {
  if (!chatId) return '';
  try { return store().getItem(draftKey(chatId)) || ''; } catch (e) { return ''; }
}
export function setDraft(chatId, text) {
  if (!chatId) return;
  try { const s = store(); text ? s.setItem(draftKey(chatId), text) : s.removeItem(draftKey(chatId)); } catch (e) { }
}
export function clearDraft(chatId) {
  if (!chatId) return;
  try { store().removeItem(draftKey(chatId)); } catch (e) { }
}

/* ---------- per-chat scroll position (session only) ---------- */
export function getScroll(chatId) {
  if (!chatId) return null;
  try { const v = sessionStorage.getItem('aira:scroll:' + chatId); return v == null ? null : parseInt(v, 10); } catch (e) { return null; }
}
export function setScroll(chatId, top) {
  if (!chatId) return;
  try { sessionStorage.setItem('aira:scroll:' + chatId, String(Math.round(top) || 0)); } catch (e) { }
}

/* ---------- active chat (session only) ---------- */
export function getActive() { try { return sessionStorage.getItem('aira:active') || null; } catch (e) { return null; } }
export function setActive(id) { try { sessionStorage.setItem('aira:active', id || ''); } catch (e) { } }

/* ---------- pending (unsent) attachments: metadata only, blobs live in IndexedDB ---------- */
export function getPendingMeta() {
  try { const v = sessionStorage.getItem('aira:pending'); return v ? JSON.parse(v) : []; } catch (e) { return []; }
}
export function setPendingMeta(list) {
  try {
    const meta = (list || []).map(a => ({ id: a.id, name: a.name, type: a.type, size: a.size }));
    meta.length ? sessionStorage.setItem('aira:pending', JSON.stringify(meta)) : sessionStorage.removeItem('aira:pending');
  } catch (e) { }
}

/* ---------- wipe everything session-scoped (used by Settings → Reset) ---------- */
export function clearSession() {
  try { sessionStorage.clear(); } catch (e) { }
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith('aira:')) localStorage.removeItem(k);
  } catch (e) { }
}
