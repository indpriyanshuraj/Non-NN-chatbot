import { $ } from './lib/utils.js';
// aira · src/graph.ts
// (auto-split from the single-file build; edit freely)

import { branchFrom, cleanupFiles } from './chat.js';
import { activeChat, generating, save, saveEpoch } from './state.js';
import { ICON, el, esc, uid } from './lib/utils.js';
import { closeAtPop } from './ui/atpopup.js';
import { autosize, send, updateSend } from './ui/composer.js';
import { botRespond } from './ui/echo.js';
import { startEdit } from './ui/editing.js';
import { openModal, toast } from './ui/overlays.js';
import { copyText, input, renderChatList, renderMessages } from './ui/render.js';
import { api } from './api/client.js';

/* ============================================================
   CONVERSATION GRAPH — inline message branches
   Model: every message may carry parentId (message it follows);
   every message may carry activeChildId (which child is on the
   active path). chat.activeLeafId = current endpoint the composer
   continues from. Siblings = same parentId. Legacy linear chats
   (no parentId fields) are migrated on load. The message array
   keeps ALL branches; only path resolution decides what renders.
   ============================================================ */
export function msgOf(chat, id) { return (chat && chat.messages.find(m => m.id === id)) || null; }
export function childrenOf(chat, parentId) {
  const p = parentId || null;
  return (chat.messages || []).filter(m => (m.parentId === undefined ? null : (m.parentId || null)) === p)
    .sort((a, b) => a.ts - b.ts || (a.id < b.id ? -1 : 1));
}
export function siblingGroup(chat, m) { return childrenOf(chat, m.parentId === undefined ? null : (m.parentId || null)); }
export function pickActiveChild(chat, m) {
  const kids = childrenOf(chat, m.id);
  if (!kids.length) return null;
  return kids.find(k => k.id === m.activeChildId) || kids[kids.length - 1];
}
let pathMemo: { epoch: number; chat: any; path: any[] } | null = null;
export function getActiveConversationPath(chat) {
  if (!chat || !chat.messages.length) return [];
  // memoised: the epoch advances on every mutation, so this can never go stale
  const e = saveEpoch();
  if (pathMemo && pathMemo.epoch === e && pathMemo.chat === chat) return pathMemo.path;
  const path = computeActivePath(chat);
  pathMemo = { epoch: e, chat, path };
  return path;
}
function computeActivePath(chat) {
  const hasGraph = chat.messages.some(m => m.parentId !== undefined) || chat.activeLeafId;
  if (!hasGraph) return chat.messages.slice();            // legacy linear chat
  const roots = childrenOf(chat, null);
  if (!roots.length) return chat.messages.slice();
  const path = [];
  let cur = roots.find(r => r.id === chat.activeRootId) || roots[roots.length - 1];
  let guard = 0;
  while (cur && guard++ < 10000) { path.push(cur); cur = pickActiveChild(chat, cur); }
  return path;
}
export function getConversationPathThrough(chat, messageId) {   // root -> target (inclusive)
  const m = msgOf(chat, messageId); if (!m) return [];
  const path = []; let cur = m, g = 0;
  while (cur && g++ < 10000) { path.push(cur); cur = cur.parentId ? msgOf(chat, cur.parentId) : null; }
  return path.reverse();
}
export function getConversationPathBefore(chat, messageId) {     // root -> target's parent (exclusive)
  const p = getConversationPathThrough(chat, messageId);
  return p.length ? p.slice(0, -1) : [];
}
export function buildModelContext(chat, opts) {
  opts = opts || {};
  let path = getActiveConversationPath(chat);
  if (opts.beforeMessageId) path = getConversationPathBefore(chat, opts.beforeMessageId);
  else if (opts.throughMessageId) path = getConversationPathThrough(chat, opts.throughMessageId);
  return { messages: path.map(m => ({ id: m.id, role: m.role, content: String(m.content || '').slice(0, 500) })), path };
}
export function setActiveInlineFrom(chat, messageId) {         // make this message's path active
  const m = msgOf(chat, messageId); if (!m) return false;
  if (m.parentId) { const p = msgOf(chat, m.parentId); if (p) p.activeChildId = m.id; }
  else chat.activeRootId = m.id;
  let cur = m, g = 0; const seen = new Set();
  while (g++ < 10000 && cur && !seen.has(cur.id)) { seen.add(cur.id); const nx = pickActiveChild(chat, cur); if (!nx) break; cur = nx; }
  if (cur) chat.activeLeafId = cur.id;
  chat.updatedAt = Date.now();
  save();
  return true;
}
export function appendMessageToActiveBranch(chat, msg) {        // appends as child of activeLeaf
  ensureGraph(chat);
  msg.parentId = (chat.activeLeafId && msgOf(chat, chat.activeLeafId)) ? chat.activeLeafId : null;
  chat.messages.push(msg);
  if (msg.parentId) { const p = msgOf(chat, msg.parentId); if (p) p.activeChildId = msg.id; }
  else chat.activeRootId = msg.id;
  chat.activeLeafId = msg.id;
  return msg;
}
export function attachSibling(chat, siblingParentId, msg) {     // inline branch sibling (regenerate/edit)
  ensureGraph(chat);
  msg.parentId = siblingParentId || null;
  chat.messages.push(msg);
  if (msg.parentId) { const p = msgOf(chat, msg.parentId); if (p) p.activeChildId = msg.id; }
  else chat.activeRootId = msg.id;
  chat.activeLeafId = msg.id;
  return msg;
}
export function inlineBranchPoints(chat) {                      // distinct points with >1 child
  const counts = new Map();
  for (const m of (chat.messages || [])) {
    const k = m.parentId === undefined ? null : (m.parentId || null);
    counts.set(k, (counts.get(k) || 0) + 1);
  }
  let n = 0;
  for (const c of counts.values()) if (c > 1) n++;
  return n;
}
/* Write-time tolerance for legacy linear chats.
   We deliberately do NOT migrate stored data on load (no schema-version bumps,
   no rewriting of old records — readers tolerate missing fields instead). A chat
   saved before inline branches existed simply has messages with no `parentId`;
   the first time we WRITE to such a chat we give it coherent graph fields so it
   can grow branches. Untouched chats are never rewritten. */
export function ensureGraph(chat) {
  if (!chat || !Array.isArray(chat.messages)) return chat;
  const hasGraph = chat.messages.some(m => m.parentId !== undefined) || chat.activeLeafId;
  if (hasGraph) {
    if (!chat.activeLeafId || !msgOf(chat, chat.activeLeafId)) {
      chat.activeLeafId = chat.messages.length ? chat.messages[chat.messages.length - 1].id : null;
    }
    if (!chat.activeRootId && chat.messages.length) chat.activeRootId = childrenOf(chat, null)[0] ? childrenOf(chat, null)[0].id : chat.messages[0].id;
    return chat;
  }
  let prev = null;
  for (const m of chat.messages) { m.parentId = prev; prev = m.id; }
  chat.activeRootId = chat.messages.length ? chat.messages[0].id : null;
  chat.activeLeafId = chat.messages.length ? chat.messages[chat.messages.length - 1].id : null;
  return chat;
}
/* ---------- message permissions (role-aware, enforced at logic layer) ---------- */
export const canEditMessage = m => !!m && m.role === 'user';
export const canRegenerateMessage = m => !!m && m.role === 'bot' && !!m.parentId;
export const canDeleteMessage = m => !!m && m.role === 'user';
export const REF_RE = /@»([A-Za-z0-9]+-[0-9a-f]{6})/g;
export function djb2hex(str) {
  let h = 5381;
  for (let i = 0; i < str.length; i++) h = ((h << 5) + h + str.charCodeAt(i)) >>> 0;
  return h.toString(16).padStart(8, '0').slice(0, 6);
}
export function msgXid(m) { return m.ts.toString(36) + '-' + djb2hex(m.id + '|' + String(m.content || '')); }
export function findMsgByXid(chat, xid) { return (chat.messages || []).find(m => msgXid(m) === xid) || null; }
export function firstWords(m, n?) {
  const t = String(m.content || '')
    .replace(/```[\s\S]*?```/g, ' ').replace(/[@»*_`#>~]/g, ' ')
    .replace(/\s+/g, ' ').trim();
  const label = t.split(' ').slice(0, n || 3).join(' ');
  return (label.length > 40 ? label.slice(0, 40).trimEnd() + '…' : label) || 'message';
}
export function renderRefChips(html) {
  // replace @»xid tokens (already-sanitized plain text contexts) with boxed chips
  return html.replace(/@»([A-Za-z0-9]+-[0-9a-f]{6})/g, (full, xid) => {
    const chat = activeChat();
    const m = chat && findMsgByXid(chat, xid);
    const label = m ? esc(firstWords(m)) : 'unavailable';
    return '<span class="msg-ref" data-xid="' + esc(xid) + '" title="references ' + (m ? esc(firstWords(m, 6)) : 'deleted message') + '">' + label + '</span>';
  });
}
export function referMessage(chat, m) {
  const tok = '@»' + msgXid(m);
  const i = input();
  if (!i.value.includes(tok)) { i.value = (i.value ? i.value.replace(/\s+$/, '') + ' ' : '') + tok + ' '; }
  closeAtPop();
  autosize(); updateSend();
  i.focus();
  toast('Referencing: ' + esc(firstWords(m)) + ' — send to ask about it', 'ok');
}

export function getMessageActions(chat, m) {
  const acts = [{ label: 'Copy text', icon: ICON.copy, fn: () => copyText(m.content) }];
  if (m.role === 'user') {
    acts.push({ label: 'Edit — new branch', icon: ICON.pencil, fn: () => startEdit(m) });
    acts.push({ label: 'Branch from here — continue anew', icon: ICON.branch, fn: () => api('chat.branch', { chatId: chat.id, messageId: m.id }) });
    acts.push({ sep: true });
    acts.push({ label: 'Delete message', icon: ICON.trash, danger: true, fn: () => deleteUserMessage(chat, m) });
  } else if (m.role === 'bot') {
    if (canRegenerateMessage(m)) acts.push({ label: 'Regenerate — new branch', icon: ICON.refresh, fn: () => api('chat.regenerate', { chatId: chat.id, messageId: m.id }) });
    acts.push({ label: 'Branch from here — continue anew', icon: ICON.branch, fn: () => api('chat.branch', { chatId: chat.id, messageId: m.id }) });
    acts.push({ label: 'Branch chat from here — new sidebar chat', icon: ICON.info, fn: () => api('chat.branchChat', { chatId: chat.id, messageId: m.id }) });
  } else if (m.role === 'tool' && m.tool && m.tool.rerun) {
    acts.push({ label: 'Re-run tool', icon: ICON.refresh, fn: () => botRespond(chat, { text: m.tool.rerun, parentMsgId: null, contextMessages: [{ id: m.id, role: 'user', content: m.tool.rerun }] }) });
  }
  return acts;
}
/* ---------- inline branch operations ---------- */
export function inlineBranchFrom(chat, m) {
  if (generating) { toast('Still responding — one moment', 'err'); return; }
  // user message: continue with a DIFFERENT message at this point (parent = before it)
  // bot message: continue with a different follow-up after it (leaf = itself)
  const target = m.role === 'user' ? (m.parentId || null) : m.id;
  chat.activeLeafId = (target && msgOf(chat, target)) ? target : null;
  if (target) { const p = msgOf(chat, target); if (p && p.parentId) { const gp = msgOf(chat, p.parentId); if (gp) gp.activeChildId = p.id; } if (p && !p.parentId) chat.activeRootId = p.id; }
  else if (m.parentId === undefined || m.parentId === null) { chat.activeRootId = null; }
  save(); renderMessages();
  toast(m.role === 'user'
    ? 'Branched at this point — your next message starts a new alternative here (old replies stay preserved)'
    : 'Branched after this answer — your next message continues from here (old path preserved)', 'ok');
}
export async function regenerateBotMessage(chat, m) {
  if (generating) { toast('Still responding — one moment', 'err'); return; }
  if (!canRegenerateMessage(m)) { toast('Only bot responses with a question above can be regenerated', 'err'); return; }
  const parent = msgOf(chat, m.parentId);
  if (!parent) { toast('Cannot regenerate this response', 'err'); return; }
  const ctx = buildModelContext(chat, { beforeMessageId: m.id });  // context WITHOUT the answer being regenerated
  botRespond(chat, { text: parent.content, regenOf: m.id, parentMsgId: parent.id, attachments: parent.attachments || [], contextMessages: ctx.messages });
}
export function editUserMessage(chat, m, newContent, newAtts?) {
  if (!canEditMessage(m)) { toast('Only your own messages can be edited', 'err'); return null; }
  ensureGraph(chat);
  const nm = {
    id: uid(), role: 'user', content: newContent, ts: Date.now(),
    edited: true, editedAt: Date.now(),
    parentId: m.parentId === undefined ? null : (m.parentId || null),
    attachments: (newAtts || m.attachments || []).map(a => ({ ...a })),
  };
  chat.messages.push(nm);
  if (nm.parentId) { const p = msgOf(chat, nm.parentId); if (p) p.activeChildId = nm.id; }
  else chat.activeRootId = nm.id;
  chat.activeLeafId = nm.id;
  chat.updatedAt = Date.now();
  return nm;
}
export function collectSubtreeIds(chat, rootId) {
  const byParent = new Map();
  for (const m of chat.messages) {
    const k = m.parentId === undefined ? null : (m.parentId || null);
    if (!byParent.has(k)) byParent.set(k, []);
    byParent.get(k).push(m.id);
  }
  const out = []; const queue = [rootId];
  while (queue.length) {
    const id = queue.shift();
    if (out.includes(id)) continue;
    out.push(id);
    for (const c of (byParent.get(id) || [])) queue.push(c);
  }
  return out;
}
/* Pure removal (no confirmation, no UI) — this is what the chat.delete API runs. */
export function removeUserMessage(chat, m) {
  const removed = collectSubtreeIds(chat, m.id);
  const extra = removed.length - 1;
  const rm = new Set(removed);
  chat.messages = chat.messages.filter(x => !rm.has(x.id));
  for (const x of chat.messages) if (x.activeChildId && rm.has(x.activeChildId)) delete x.activeChildId;
  if (chat.activeLeafId && rm.has(chat.activeLeafId)) chat.activeLeafId = m.parentId || null;
  if (chat.activeRootId && rm.has(chat.activeRootId)) {
    const roots = childrenOf(chat, null);
    chat.activeRootId = roots.length ? roots[roots.length - 1].id : null;
  }
  chat.updatedAt = Date.now();
  return { removed: removed.length, extra };
}

/* UI-side delete: confirm when a subtree is involved, then run it through the API. */
export async function deleteUserMessage(chat, m) {
  if (!canDeleteMessage(m)) { toast('Bot messages cannot be deleted — use Regenerate or Branch instead', 'err'); return; }
  const removed = collectSubtreeIds(chat, m.id);
  const extra = removed.length - 1;
  const doDelete = async () => {
    const r = await api('chat.delete', { chatId: chat.id, messageId: m.id });
    if (!r.ok) { toast('Delete failed: ' + r.error.message, 'err'); return; }
    toast('Message' + (extra ? ' + ' + extra + ' repl' + (extra === 1 ? 'y' : 'ies') : '') + ' deleted — other branches untouched', 'ok');
  };
  if (extra > 0) {
    const { box, close } = openModal('<h3>Delete message?</h3><p>This message has <b>' + extra + '</b> repl' + (extra === 1 ? 'y' : 'ies') + ' on its branches. Deleting removes that whole subtree (<b>' + removed.length + ' messages</b>). Other branches are untouched, and this cannot be undone.</p>');
    const bar = el('div', 'mrow');
    const yes = el('button', 'btn danger', '<span>Delete ' + removed.length + ' messages</span>');
    yes.onclick = () => { close(); doDelete(); };
    const no = el('button', 'btn', '<span>Cancel</span>');
    no.onclick = close;
    bar.append(yes, no); box.appendChild(bar);
  } else doDelete();
}

