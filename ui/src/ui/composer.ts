// aira · src/ui/composer.ts
// (auto-split from the single-file build; edit freely)

import { notifyError, notifyTaskDone } from '../app/notify.js';
import { newChat } from '../chat.js';
import { activeChat, editState, generating, pending, setPending, setStick, state } from '../state.js';
import { Store } from '../lib/storage.js';
import { $, ICON, el, esc, fmtBytes, uid } from '../lib/utils.js';
import { getDraft, setDraft, clearDraft, getPendingMeta, setPendingMeta } from '../lib/drafts.js';
import { api } from '../api/client.js';
import { keepFocusInComposer } from './a11y-component.js';
import { commitEdit } from './editing.js';
import { toast } from './overlays.js';
import { input, renderChatList, renderMessages } from './render.js';

/* ---------- composer ---------- */
export function autosize() {
  const i = input();
  i.style.height = 'auto';
  i.style.height = Math.min(i.scrollHeight, 170) + 'px';
}
export function updateSend() {
  const has = input().value.trim().length > 0 || pending.length > 0 || !!editState;
  $('#btnSend').disabled = !has;
}
export function renderPending() {
  const p = $('#pending');
  p.innerHTML = '';
  for (const a of pending) {
    const chip = el('div', 'pchip');
    chip.innerHTML = '<span class="pn">' + esc(a.name) + '</span><span class="ps">' + fmtBytes(a.size) + '</span>';
    const x = el('button', 'px', ICON.close);
    x.setAttribute('aria-label', 'Remove ' + a.name);
    x.onclick = () => { setPending(pending.filter(v => v.id !== a.id)); renderPending(); updateSend(); };
    chip.appendChild(x);
    p.appendChild(chip);
  }
  setPendingMeta(pending);
}

export function addFiles(files) {
  const limitMB = state.settings.maxFileMB || 5;
  let added = 0;
  for (const f of files) {
    if (f.size > limitMB * 1024 * 1024) {
      toast('"' + f.name + '" (' + fmtBytes(f.size) + ') exceeds the ' + limitMB + ' MB limit — raise it in Settings', 'err');
      continue;
    }
    if (f.size === 0 && f.type === '') continue;
    const id = uid();
    // persist the blob immediately so a refresh can rehydrate the pending chip
    try { Store.set('files', id, f); } catch (e) { }
    pending.push({ id, name: f.name || 'file', type: f.type || 'application/octet-stream', size: f.size, blob: f });
    added++;
  }
  if (added) { renderPending(); updateSend(); }
}

export function clearComposer() {
  setPending([]);
  input().value = '';
  autosize(); renderPending(); updateSend();
  if (state.activeChatId) clearDraft(state.activeChatId);
}

/* ---------- draft <-> composer sync (per chat) ---------- */
export function saveDraftNow() {
  if (!state || !state.activeChatId) return;
  if (editState) return;                       // never clobber a draft while editing a message
  setDraft(state.activeChatId, input().value);
}
export function loadDraftFor(chatId) {
  const i = input();
  i.value = chatId ? getDraft(chatId) : '';
  autosize(); updateSend();
}
export function switchDraft(fromId, toId) {
  if (fromId) setDraft(fromId, input().value);
  loadDraftFor(toId);
}

/* ---------- rehydrate unsent attachments after a refresh ---------- */
export async function restorePending() {
  const meta = getPendingMeta();
  if (!meta || !meta.length) return;
  const out = [];
  for (const a of meta) {
    let blob = null;
    try { blob = await Store.get('files', a.id); } catch (e) { }
    if (blob) out.push({ ...a, blob });
  }
  if (out.length) { setPending(out); renderPending(); updateSend(); }
}

/* ---------- send (through the API) ---------- */
/* `generating` is only set deep inside the reply path, several awaits after this
   function starts — so it cannot guard the window between the first Enter and the
   reply beginning. This flag is set synchronously, before any await, which is what
   actually closes that window. */
let sending = false;
export const isSending = () => sending;

export async function send() {
  if (editState) { commitEdit(); return; }
  if (generating || sending) { toast('Still responding — one moment', 'err'); return; }
  const text = input().value.replace(/\s+$/, '');
  if (!text.trim() && !pending.length) return;
  const chat = activeChat() || newChat(true);
  const atts = pending.slice();
  sending = true;
  try {
    const r = await api<any>('chat.send', { chatId: chat.id, text, attachments: atts });
    if (!r.ok) {
      toast('Send failed: ' + r.error.message, 'err');
      notifyError('The message could not be answered: ' + r.error.message);
      return;
    }
    clearComposer();
    setStick(true);
    renderChatList(); renderMessages();
    keepFocusInComposer();
    // Only fires when the tab is in the background AND the user switched
    // notifications on — see src/app/notify.ts for the three gates.
    notifyTaskDone('Your answer is ready.');
  } finally { sending = false; }
}
