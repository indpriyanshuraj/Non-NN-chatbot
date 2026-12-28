// aira · src/app/memory.ts
// Scoped memory: profile-shared, per-workspace, per-project, and the per-chat
// facts the engine extracts. Entries carry their provenance so the manager can
// always say where a memory came from.

import { activeChat, state } from '../state.js';
import { uid } from '../lib/utils.js';
import { activeProject, activeWorkspace, sharedMemoryFor } from './workspaces.js';

export type MemScope = 'profile' | 'workspace' | 'project';

const arrFor = (scope: MemScope) => {
  if (scope === 'profile') return state.memory;
  if (scope === 'workspace') { const w = activeWorkspace(); return w ? w.memory : null; }
  if (scope === 'project') { const p = activeProject(); return p ? p.memory : null; }
  return null;
};

export function listMemory() {
  const out: any[] = [];
  const push = (m: any, scope: string, scopeLabel: string, readonly = false) =>
    out.push({ id: m.id, text: m.text, ts: m.ts, scope, scopeLabel, readonly });

  for (const m of (state.memory || [])) push(m, 'profile', 'Shared · this profile');
  const w = activeWorkspace();
  if (w) for (const m of (w.memory || [])) push(m, 'workspace', 'Workspace · ' + w.name);
  const p = activeProject();
  if (p) for (const m of (p.memory || [])) push(m, 'project', 'Project · ' + p.name);
  for (const m of sharedMemoryFor(w)) push({ id: m.id, text: m.text, ts: m.ts }, 'shared', 'Shared via group · ' + m.from, true);
  const c = activeChat();
  if (c && Array.isArray(c.facts)) for (const f of c.facts) push({ id: 'fact:' + f.k, text: f.k + ' → ' + f.v, ts: f.ts }, 'chat', 'This chat', true);

  return out.sort((a, b) => (b.ts || 0) - (a.ts || 0));
}

export function addMemory(scope: MemScope, text: string) {
  const arr = arrFor(scope);
  const t = String(text || '').trim();
  if (!arr || !t) return null;
  const m = { id: uid(), text: t, ts: Date.now() };
  arr.push(m);
  return m;
}
export function updateMemory(scope: MemScope, id: string, text: string) {
  const arr = arrFor(scope);
  const m = arr && arr.find((x: any) => x.id === id);
  if (!m) return false;
  m.text = String(text || '').trim() || m.text;
  m.ts = Date.now();
  return true;
}
export function removeMemory(scope: MemScope, id: string) {
  const arr = arrFor(scope);
  if (!arr) return false;
  const i = arr.findIndex((x: any) => x.id === id);
  if (i < 0) return false;
  arr.splice(i, 1);
  return true;
}
export function clearMemoryScope(scope: MemScope) {
  const arr = arrFor(scope);
  if (!arr) return false;
  arr.splice(0, arr.length);
  return true;
}
export const memoryCounts = () => ({
  profile: (state.memory || []).length,
  workspace: ((activeWorkspace() || {}).memory || []).length,
  project: ((activeProject() || {}).memory || []).length,
  chat: (activeChat() && (activeChat() as any).facts || []).length,
});
