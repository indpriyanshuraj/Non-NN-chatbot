// aira · src/chat.ts
// (auto-split from the single-file build; edit freely)

import { pending, save, setStick, state, syncScope } from './state.js';
import { BotEngine } from './engine/engine.js';
import { closeSidebar } from './app/files.js';
import { Store } from './lib/storage.js';
import { getScroll, setActive } from './lib/drafts.js';
import { uid } from './lib/utils.js';
import { confirmM, toast } from './ui/overlays.js';
import { setPendingScroll, renderChatList, renderMessages } from './ui/render.js';
import { loadDraftFor, saveDraftNow } from './ui/composer.js';
import { api } from './api/client.js';

/* ---------- chat CRUD ---------- */
// persist=false creates an in-memory-only chat (used on first run / after a
// reset, so nothing is written until the user actually does something).
export function newChat(open = true, persist = true) {
  const c = {
    id: uid(), title: 'New chat', groupId: null, parentId: null,
    workspaceId: state.activeWorkspaceId, projectId: state.activeProjectId || null,
    createdAt: Date.now(), updatedAt: Date.now(), messages: [],
  };
  state.chats.push(c);
  if (open) state.activeChatId = c.id;
  if (persist) save();
  renderChatList();
  if (open) { setActive(c.id); loadDraftFor(c.id); setStick(true); renderMessages(); if (innerWidth < 900) closeSidebar(); }
  return c;
}

export function openChat(id) {
  const target = state.chats.find(c => c.id === id);
  // a chat may live in another workspace (e.g. opened from the palette) — follow it there
  if (target && target.workspaceId && target.workspaceId !== state.activeWorkspaceId) {
    state.activeWorkspaceId = target.workspaceId;
    state.activeProjectId = target.projectId || null;
    syncScope();
    try { BotEngine.setDocs(state.knowledge || []); } catch (e) { }
  }
  const prev = state.activeChatId;
  if (prev && prev !== id) saveDraftNow();
  state.activeChatId = id;
  setActive(id);
  save();
  renderChatList();
  loadDraftFor(id);
  const sc = getScroll(id);
  if (sc != null) { setStick(false); setPendingScroll(sc); } else setStick(true);
  renderMessages();
  closeSidebar();
}

export function deleteChat(c) {
  confirmM('Delete chat?', 'Delete "' + c.title + '" and its ' + c.messages.length + ' message(s). Branches of this chat are kept.').then(ok => {
    if (!ok) return;
    state.chats = state.chats.filter(x => x.id !== c.id);
    if (state.activeChatId === c.id) state.activeChatId = state.chats[0] ? state.chats[0].id : null;
    save(); cleanupFiles(); renderChatList(); renderMessages();
    toast('Chat deleted', 'ok');
  });
}

export async function cleanupFiles() {
  try {
    const keep = new Set();
    for (const c of state.chats)
      for (const m of c.messages)
        for (const a of (m.attachments || [])) keep.add(a.id);
    for (const c of state.chats)
      for (const m of c.messages)
        for (const act of ((m.tool && m.tool.actions) || [])) keep.add(act.fileId);
    for (const a of pending) keep.add(a.id);            // don't drop files still attached in the composer
    for (const id of await Store.keys('files')) if (!keep.has(id)) Store.del('files', id);
  } catch (e) { }
}

export function branchFrom(chat, msgId) {
  const idx = chat.messages.findIndex(x => x.id === msgId);
  if (idx < 0) return;
  api<any>('chat.branchChat', { chatId: chat.id, messageId: msgId }).then(r => {
    if (!r.ok) { toast('Branch failed: ' + r.error.message, 'err'); return; }
    renderChatList(); renderMessages();
    toast('Branched — new chat forks at message #' + (idx + 1), 'ok');
  });
}
