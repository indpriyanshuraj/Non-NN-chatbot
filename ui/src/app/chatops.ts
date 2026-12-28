import { bus } from './bus.js';
// aira · src/app/chatops.ts
// Chat mutations, expressed as plain operations with no DOM dependency.
//
// These are the implementations behind the `chat.*` API methods. The UI calls
// them through the API (LocalBackend by default), so the same code path serves
// a browser session and a real backend.

import { save, setStick, state, titleFrom } from '../state.js';
import { Store } from '../lib/storage.js';
import { uid } from '../lib/utils.js';
import {
  appendMessageToActiveBranch, buildModelContext, editUserMessage,
  inlineBranchFrom, msgOf, regenerateBotMessage, removeUserMessage, canEditMessage,
} from '../graph.js';
import { handleCommand } from '../ui/atpopup.js';
import { botRespond, extractChatFacts, ingestAttachments } from '../ui/echo.js';

const chatById = (id: string) => state.chats.find((c: any) => c.id === id) || null;

/* ---------- send ---------- */
export async function sendMessage(p: { chatId: string; text: string; attachments?: any[] }) {
  const chat = chatById(p.chatId);
  if (!chat) throw Object.assign(new Error('no such chat: ' + p.chatId), { code: 'not_found' });
  const text = String(p.text || '');
  const atts = p.attachments || [];
  for (const a of atts) { if (a.blob) { try { await Store.set('files', a.id, a.blob); } catch (e) { } } }

  const msg: any = {
    id: uid(), role: 'user', content: text, ts: Date.now(),
    attachments: atts.map(a => ({ id: a.id, name: a.name, type: a.type, size: a.size })),
  };
  appendMessageToActiveBranch(chat, msg);
  chat.updatedAt = Date.now();
  if (chat.title === 'New chat' && text.trim()) chat.title = titleFrom(text);
  const newDocs = await ingestAttachments(atts);
  setStick(true);
  save();

  if (text.trim().startsWith('/')) handleCommand(chat, msg);
  else { extractChatFacts(chat, text); botRespond(chat, { text, parentMsgId: msg.id, attachments: msg.attachments, newDocs }); }

  return { chatId: chat.id, messageId: msg.id, title: chat.title };
}

/* ---------- inline branch from a message ---------- */
export function branchFromMessage(p: { chatId: string; messageId: string }) {
  const chat = chatById(p.chatId); const m = chat && msgOf(chat, p.messageId);
  if (!chat || !m) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  inlineBranchFrom(chat, m);
  return { chatId: chat.id, role: m.role };
}

/* ---------- regenerate a bot answer (new sibling) ---------- */
export function regenerateMessage(p: { chatId: string; messageId: string }) {
  const chat = chatById(p.chatId); const m = chat && msgOf(chat, p.messageId);
  if (!chat || !m) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  if (m.role !== 'bot') throw Object.assign(new Error('only bot answers can be regenerated'), { code: 'bad_request' });
  regenerateBotMessage(chat, m);
  return { chatId: chat.id };
}

/* ---------- edit one of my messages (creates an edited sibling) ---------- */
export function editMessage(p: { chatId: string; messageId: string; text: string }) {
  const chat = chatById(p.chatId); const m = chat && msgOf(chat, p.messageId);
  if (!chat || !m) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  if (!canEditMessage(m)) throw Object.assign(new Error('only your own messages can be edited'), { code: 'bad_request' });
  const text = String(p.text || '').replace(/\s+$/, '');
  if (!text.trim() && !(m.attachments || []).length) throw Object.assign(new Error('message would be empty'), { code: 'bad_request' });

  const nm = editUserMessage(chat, m, text);
  if (!nm) throw Object.assign(new Error('edit failed'), { code: 'internal' });
  chat.updatedAt = Date.now();
  setStick(true);
  save();
  const ctx = buildModelContext(chat, { throughMessageId: nm.id });
  botRespond(chat, { text: nm.content, parentMsgId: nm.id, attachments: nm.attachments, contextMessages: ctx.messages });
  return { chatId: chat.id, messageId: nm.id };
}

/* ---------- delete one of my messages (and its subtree) ---------- */
export function deleteMessage(p: { chatId: string; messageId: string }) {
  const chat = chatById(p.chatId); const m = chat && msgOf(chat, p.messageId);
  if (!chat || !m) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  if (m.role !== 'user') throw Object.assign(new Error('bot messages cannot be deleted — use Regenerate or Branch instead'), { code: 'bad_request' });
  const r = removeUserMessage(chat, m);
  save();
  return { chatId: chat.id, removed: r.removed };
}

/* ---------- fork a whole new sidebar chat at a message ---------- */
export function branchChat(p: { chatId: string; messageId: string }) {
  const chat = chatById(p.chatId); const m = chat && msgOf(chat, p.messageId);
  if (!chat || !m) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  const idx = chat.messages.findIndex(x => x.id === p.messageId);
  if (idx < 0) throw Object.assign(new Error('message not found'), { code: 'not_found' });
  const copy = chat.messages.slice(0, idx + 1).map(m2 => ({
    ...m2, id: uid(), ts: m2.ts, edited: m2.edited, editedAt: m2.editedAt,
    attachments: (m2.attachments || []).map(a => ({ ...a })),
  }));
  const nc: any = {
    id: uid(), title: chat.title + ' ⑂', groupId: chat.groupId, parentId: chat.id,
    createdAt: Date.now(), updatedAt: Date.now(), messages: copy,
  };
  state.chats.push(nc);
  state.activeChatId = nc.id;
  save();
  return { chatId: nc.id, from: chat.id };
}

bus.send = (chatId: string, text: string) => sendMessage({ chatId, text });
