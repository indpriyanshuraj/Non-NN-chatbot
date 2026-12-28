// aira · src/api/handlers/memory.ts
// memory.* — the scoped memory manager, plus the engine's taught store.

import { activeChat, save, state } from '../../state.js';
import { BotEngine } from '../../engine/engine.js';
import { ERR } from '../contract.js';
import { addMemory, clearMemoryScope, listMemory, memoryCounts, removeMemory, updateMemory } from '../../app/memory.js';
import { scopeLabel } from '../../app/workspaces.js';

export const memoryHandlers: Record<string, (p: any) => any> = {
  'memory.list': () => {
    const L: any = (BotEngine as any).learned || {};
    return {
      items: listMemory(), counts: memoryCounts(), label: scopeLabel(),
      facts: (L.facts || []).map((f: any) => (typeof f === 'string' ? { text: f } : f)),
      elements: (L.elements || []).map((e: any) => (typeof e === 'string' ? { name: e } : e)),
      chat: (activeChat() && (activeChat() as any).facts) || [],
    };
  },
  'memory.add': (p) => { const m = addMemory(p.scope || 'workspace', p.text); if (!m) throw Object.assign(new Error('nothing to remember'), { code: ERR.BAD_REQUEST }); save(); return { id: m.id }; },
  'memory.update': (p) => { if (!updateMemory(p.scope || 'workspace', p.id, p.text)) throw Object.assign(new Error('no such entry'), { code: ERR.NOT_FOUND }); save(); return { id: p.id }; },
  'memory.remove': (p) => { if (!removeMemory(p.scope || 'workspace', p.id)) throw Object.assign(new Error('no such entry'), { code: ERR.NOT_FOUND }); save(); return { id: p.id }; },
  'memory.clear': (p) => { clearMemoryScope(p.scope || 'workspace'); save(); return { scope: p.scope || 'workspace' }; },
};
