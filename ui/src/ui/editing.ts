import { $ } from '../lib/utils.js';
// aira · src/ui/editing.ts
// (auto-split from the single-file build; edit freely)

import { canEditMessage, msgOf } from '../graph.js';
import { activeChat, editState, generating, setEditState, setStick } from '../state.js';
import { api } from '../api/client.js';
import { autosize, updateSend } from './composer.js';
import { toast } from './overlays.js';
import { input, renderChatList, renderMessages } from './render.js';

/* ---------- editing ---------- */
export function startEdit(m) {
  if (!canEditMessage(m)) { toast('Only your own messages can be edited', 'err'); return; }
  if (generating) { toast('Still responding — one moment', 'err'); return; }
  setEditState({ msgId: m.id });
  $('#editBanner').hidden = false;
  input().value = m.content;
  autosize(); updateSend();
  input().focus();
}
export function cancelEdit() {
  setEditState(null);
  $('#editBanner').hidden = true;
  input().value = ''; autosize(); updateSend();
}
export function commitEdit() {
  const chat = activeChat();
  if (!chat || !editState) return cancelEdit();
  const m = msgOf(chat, editState.msgId);
  if (!m) return cancelEdit();
  const text = input().value.replace(/\s+$/, '');
  if (!text.trim() && !(m.attachments || []).length) { toast('Message would be empty', 'err'); return; }

  setEditState(null);
  $('#editBanner').hidden = true;
  input().value = ''; autosize(); updateSend();

  if (text.trim() === m.content) { toast('No changes — original kept', 'ok'); renderMessages(); return; }

  // editing creates an inline branch: the edited message becomes a sibling of the
  // original; the original and all its replies stay preserved on their path
  setStick(true);
  api<any>('chat.edit', { chatId: chat.id, messageId: m.id, text }).then(r => {
    if (!r.ok) { toast('Edit failed: ' + r.error.message, 'err'); return; }
    renderChatList(); renderMessages();
    toast('Edited — new branch; original path preserved', 'ok');
  });
}
