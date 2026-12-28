// aira · src/ui/details.ts
// (auto-split from the single-file build; edit freely)

import { deleteChat, openChat } from '../chat.js';
import { getActiveConversationPath, inlineBranchPoints } from '../graph.js';
import { activeChat, save, state } from '../state.js';
import { ICON, el, esc, fmtAgo, fmtBytes, fmtDT } from '../lib/utils.js';
import { openModal, promptM } from './overlays.js';
import { renderChatList, renderTitle } from './render.js';

/* ---------- details ---------- */
export function openDetails(target?) {
  const chat = target || activeChat();
  if (!chat) return;
  const msgs = chat.messages;
  const u = msgs.filter(m => m.role === 'user').length;
  const b = msgs.filter(m => m.role === 'bot').length;
  const t = msgs.filter(m => m.role === 'tool').length;
  const atts = msgs.reduce((a, m) => a + (m.attachments || []).length, 0);
  const edits = msgs.filter(m => m.edited).length;
  const parent = chat.parentId ? state.chats.find(c => c.id === chat.parentId) : null;
  const branches = state.chats.filter(c => c.parentId === chat.id);
  const group = state.groups.find(g => g.id === chat.groupId);
  const bytes = new Blob([JSON.stringify(chat)]).size;
  const { box, close } = openModal(
    '<h3>Chat details</h3>' +
    '<dl class="details">' +
    '<dt>Title</dt><dd>' + esc(chat.title) + '</dd>' +
    '<dt>Created</dt><dd>' + fmtDT(chat.createdAt) + '</dd>' +
    '<dt>Last activity</dt><dd>' + fmtDT(chat.updatedAt) + ' (' + fmtAgo(chat.updatedAt) + ')</dd>' +
    '<dt>Messages</dt><dd>' + getActiveConversationPath(chat).length + ' on current path · ' + msgs.length + ' total (all branches) — ' + u + ' yours, ' + b + ' bot, ' + t + ' tool' +
      (edits ? ', ' + edits + ' edited' : '') + '</dd>' +
    '<dt>Attachments</dt><dd>' + atts + ' file(s)</dd>' +
    '<dt>Group</dt><dd>' + esc(group ? group.name : 'None') + '</dd>' +
    '<dt>Branched from</dt><dd>' + (parent ? esc(parent.title) : '—') + '</dd>' +
    '<dt>Branches</dt><dd>inline branch points: ' + inlineBranchPoints(chat) + ' · chat branches: ' + (branches.length ? branches.length + ' chat(s)' : 'none') + '</dd>' +
    '<dt>Storage</dt><dd>' + fmtBytes(bytes) + ' (chat data, files excluded)</dd>' +
    '<dt>Engine</dt><dd>Aira rule engine — zero-training, regex + naive-Bayes routing, no neural model</dd>' +
    '</dl>');
  const bar = el('div', 'mrow');
  const rn = el('button', 'btn', ICON.pencil + '<span>Rename</span>');
  rn.onclick = async () => { close(); const v = await promptM('Rename chat', chat.title); if (v) { chat.title = v; save(); renderChatList(); renderTitle(); } };
  const dl = el('button', 'btn danger', ICON.trash + '<span>Delete</span>');
  dl.onclick = () => { close(); deleteChat(chat); };
  bar.append(rn, dl);
  box.appendChild(bar);
  if (parent) {
    const li = el('div', 'link-item', ICON.branch + '<span>Open parent: ' + esc(parent.title) + '</span>');
    li.onclick = () => { close(); openChat(parent.id); };
    box.appendChild(li);
  }
  for (const br of branches) {
    const li = el('div', 'link-item', ICON.branch + '<span>Open branch: ' + esc(br.title) + '</span>');
    li.onclick = () => { close(); openChat(br.id); };
    box.appendChild(li);
  }
}

