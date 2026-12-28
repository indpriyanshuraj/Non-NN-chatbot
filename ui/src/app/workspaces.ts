// aira · src/app/workspaces.ts
// Workspaces and projects — the scoping layer.
//
// A profile holds many workspaces; a workspace holds many projects. Knowledge
// and memory live at the scope they belong to, and `state.knowledge` is kept as
// a live reference to whichever scope is active, so the rest of the app does not
// need to know scopes exist.

import { activeChat, newProject, newWorkspace, save, state, syncScope, titleFrom, workspaceOf } from '../state.js';
import { BotEngine } from '../engine/engine.js';
import { uid } from '../lib/utils.js';
import { renderChatList, renderMessages, renderTitle } from '../ui/render.js';

/* ---------- accessors ---------- */
export const workspaceList = () => (state && state.workspaces) || [];
export const activeWorkspace = () => (state ? workspaceOf(state) : null);
export const projectsOf = (ws) => ((ws || activeWorkspace() || {}).projects) || [];
export const activeProject = () => {
  const w = activeWorkspace();
  if (!w || !state.activeProjectId) return null;
  return (w.projects || []).find(p => p.id === state.activeProjectId) || null;
};

/* ---------- scope-aware lists ---------- */
export function chatsInScope(wsId = null, projId = undefined) {
  const wid = wsId || state.activeWorkspaceId;
  const pid = projId === undefined ? state.activeProjectId : projId;
  return state.chats.filter(c => (c.workspaceId || state.activeWorkspaceId) === wid && (pid ? c.projectId === pid : true));
}

/* ---------- switching ---------- */
export function refreshScope() {
  syncScope();
  try { BotEngine.setDocs(state.knowledge || []); } catch (e) { }
  renderChatList(); renderMessages(); renderTitle();
}

export function switchWorkspace(id) {
  if (!workspaceList().find(w => w.id === id)) return false;
  state.activeWorkspaceId = id;
  state.activeProjectId = null;
  // land on a chat inside the new workspace, or none
  const inScope = chatsInScope(id, null);
  if (!inScope.find(c => c.id === state.activeChatId)) state.activeChatId = inScope.length ? inScope[0].id : null;
  save(); refreshScope();
  return true;
}
export function switchProject(id) {
  const w = activeWorkspace();
  if (id && !(w.projects || []).find(p => p.id === id)) return false;
  state.activeProjectId = id || null;
  const inScope = chatsInScope(w.id, id || null);
  if (!inScope.find(c => c.id === state.activeChatId)) state.activeChatId = inScope.length ? inScope[0].id : null;
  save(); refreshScope();
  return true;
}

/* ---------- workspace CRUD ---------- */
export function createWorkspace(name, groupId = null) {
  const w = newWorkspace(name || 'New workspace');
  w.groupId = groupId;
  state.workspaces.push(w);
  state.activeWorkspaceId = w.id;
  state.activeProjectId = null;
  save(); refreshScope();
  return w;
}
export function renameWorkspace(id, name) {
  const w = state.workspaces.find(x => x.id === id);
  if (!w) return false;
  w.name = String(name || '').trim() || w.name;
  save(); refreshScope();
  return true;
}
export function deleteWorkspace(id) {
  if (state.workspaces.length <= 1) return false;          // never leave the profile scopeless
  const idx = state.workspaces.findIndex(w => w.id === id);
  if (idx < 0) return false;
  const gone = state.workspaces[idx];
  state.chats = state.chats.filter(c => (c.workspaceId || '') !== id);   // its chats go with it
  state.workspaces.splice(idx, 1);
  if (state.activeWorkspaceId === id) {
    state.activeWorkspaceId = state.workspaces[Math.max(0, idx - 1)].id;
    state.activeProjectId = null;
  }
  save(); refreshScope();
  return { removed: gone.name };
}
export function setWorkspaceInstructions(id, text) {
  const w = state.workspaces.find(x => x.id === id);
  if (!w) return false;
  w.instructions = String(text || '');
  save();
  return true;
}

/* ---------- project CRUD ---------- */
export function createProject(name) {
  const w = activeWorkspace();
  if (!w) return null;
  const p = newProject(name || 'New project');
  w.projects.push(p);
  state.activeProjectId = p.id;
  save(); refreshScope();
  return p;
}
export function renameProject(id, name) {
  const p = projectsOf().find(x => x.id === id);
  if (!p) return false;
  p.name = String(name || '').trim() || p.name;
  save(); refreshScope();
  return true;
}
export function deleteProject(id) {
  const w = activeWorkspace();
  const idx = (w.projects || []).findIndex(p => p.id === id);
  if (idx < 0) return false;
  w.projects.splice(idx, 1);
  state.chats = state.chats.filter(c => c.projectId !== id);
  if (state.activeProjectId === id) state.activeProjectId = null;
  save(); refreshScope();
  return true;
}
export function setProjectInstructions(id, text) {
  const p = projectsOf().find(x => x.id === id);
  if (!p) return false;
  p.instructions = String(text || '');
  save();
  return true;
}

/* ---------- workspace groups (visual, with an opt-in shared memory) ---------- */
export const workspaceGroups = () => (state && state.workspaceGroups) || [];
export function createWorkspaceGroup(name, shareMemory = false) {
  const g = { id: uid(), name: String(name || 'New group'), shareMemory: !!shareMemory, createdAt: Date.now() };
  state.workspaceGroups.push(g);
  save();
  return g;
}
export function renameWorkspaceGroup(id, name) {
  const g = workspaceGroups().find(x => x.id === id);
  if (!g) return false;
  g.name = String(name || '').trim() || g.name;
  save();
  return true;
}
export function deleteWorkspaceGroup(id) {
  for (const w of state.workspaces) if (w.groupId === id) w.groupId = null;
  state.workspaceGroups = state.workspaceGroups.filter(g => g.id !== id);
  save();
  return true;
}
export function setWorkspaceGroup(id, groupId) {
  const w = state.workspaces.find(x => x.id === id);
  if (!w) return false;
  w.groupId = groupId || null;
  save();
  return true;
}
export function setGroupShareMemory(id, share) {
  const g = workspaceGroups().find(x => x.id === id);
  if (!g) return false;
  g.shareMemory = !!share;
  save();
  return true;
}

/* ---------- shared memory across a group ---------- */
/* When a workspace's group opts in, the workspace can read its siblings' memory.
   Nothing is merged on disk — this is a read-time view. */
export function sharedMemoryFor(ws = activeWorkspace()) {
  if (!ws || !ws.groupId) return [];
  const g = workspaceGroups().find(x => x.id === ws.groupId);
  if (!g || !g.shareMemory) return [];
  const out = [];
  for (const w of state.workspaces) {
    if (w.groupId !== ws.groupId || w.id === ws.id) continue;
    for (const m of (w.memory || [])) out.push({ ...m, from: w.name });
  }
  return out;
}

/* ---------- creating a chat in the current scope ---------- */
export function scopeForNewChat() {
  return { workspaceId: state.activeWorkspaceId, projectId: state.activeProjectId || null };
}
export const scopeLabel = () => {
  const w = activeWorkspace();
  const p = activeProject();
  return (w ? w.name : 'Workspace') + (p ? ' / ' + p.name : '');
};
export { activeChat, titleFrom };
