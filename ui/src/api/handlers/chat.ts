// aira · src/api/handlers/chat.ts
// chats.* / chat.* / files.list — reading and mutating conversations.

import { activeChat, state } from '../../state.js';
import { getActiveConversationPath } from '../../graph.js';
import { ERR } from '../contract.js';
import { branchChat, branchFromMessage, deleteMessage, editMessage, regenerateMessage, sendMessage } from '../../app/chatops.js';

export const chatHandlers: Record<string, (p: any) => any> = {
  'chats.list': () => ({
    activeId: state.activeChatId,
    chats: state.chats.slice().sort((a: any, b: any) => b.updatedAt - a.updatedAt).map((c: any) => ({
      id: c.id, title: c.title, groupId: c.groupId || null, parentId: c.parentId || null,
      updatedAt: c.updatedAt, createdAt: c.createdAt,
      messages: c.messages.length, onPath: getActiveConversationPath(c).length,
      active: c.id === state.activeChatId,
      workspaceId: c.workspaceId || null, projectId: c.projectId || null,
    })),
  }),

  'chats.get': (p) => {
    const c = state.chats.find((x: any) => x.id === (p && p.id)) || null;
    if (!c) throw Object.assign(new Error('no such chat'), { code: ERR.NOT_FOUND });
    const msgs = c.messages || [];
    return {
      id: c.id, title: c.title, groupId: c.groupId || null,
      createdAt: c.createdAt, updatedAt: c.updatedAt,
      total: msgs.length, onPath: getActiveConversationPath(c).length,
      user: msgs.filter((m: any) => m.role === 'user').length,
      bot: msgs.filter((m: any) => m.role === 'bot').length,
      tool: msgs.filter((m: any) => m.role === 'tool').length,
      attachments: msgs.reduce((a: number, m: any) => a + (m.attachments || []).length, 0),
    };
  },

  'chat.send': (p) => sendMessage(p),
  'chat.branch': (p) => branchFromMessage(p),
  'chat.branchChat': (p) => branchChat(p),
  'chat.regenerate': (p) => regenerateMessage(p),
  'chat.edit': (p) => editMessage(p),
  'chat.delete': (p) => deleteMessage(p),

  'files.list': () => ({
    files: (state.knowledge || []).map((d: any) => ({ id: d.id, name: d.name, type: d.type, size: d.size, addedAt: d.addedAt })),
  }),
};
