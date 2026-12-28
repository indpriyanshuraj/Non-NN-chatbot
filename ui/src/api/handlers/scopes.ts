// aira · src/api/handlers/scopes.ts
// profiles.* / workspaces.* / projects.* — the organisation layer.

import { state } from '../../state.js';
import { ERR } from '../contract.js';
import {
  activeProfile, createProfile, deleteProfile, profileInfo, isLockedNow, lock as lockProfile,
  switchProfile, unlock, updateProfile,
} from '../../app/profiles.js';
import {
  activeProject, activeWorkspace, chatsInScope, createProject, createWorkspace, deleteProject, deleteWorkspace,
  projectsOf, renameProject, renameWorkspace, setProjectInstructions, setWorkspaceInstructions, switchProject,
  switchWorkspace, workspaceGroups, workspaceList, createWorkspaceGroup, renameWorkspaceGroup,
  deleteWorkspaceGroup, setWorkspaceGroup, setGroupShareMemory, sharedMemoryFor, scopeLabel,
} from '../../app/workspaces.js';

export const scopeHandlers: Record<string, (p: any) => any> = {
  /* ---------- profiles ---------- */
  'profiles.list': () => ({ profiles: profileInfo(), activeId: (activeProfile() || {}).id || null, locked: isLockedNow(), label: scopeLabel() }),
  'profiles.create': async (p) => {
    const prof = await createProfile(p.name || 'Profile');
    return { id: prof.id, name: prof.name };
  },
  'profiles.update': async (p) => {
    const prof = await updateProfile(p.id || (activeProfile() || {}).id, p.patch || {});
    if (!prof) throw Object.assign(new Error('no such profile'), { code: ERR.NOT_FOUND });
    return { id: prof.id, name: prof.name };
  },
  'profiles.delete': async (p) => {
    const okDel = await deleteProfile(p.id);
    if (!okDel) throw Object.assign(new Error('a profile must always remain'), { code: ERR.BAD_REQUEST });
    return { deleted: p.id };
  },
  'profiles.switch': async (p) => {
    const r = await switchProfile(p.id);
    if (!r.ok) throw Object.assign(new Error(r.error || 'switch failed'), { code: ERR.BAD_REQUEST });
    return { activeId: p.id, reload: true };
  },
  'profiles.unlock': async (p) => {
    const prof = activeProfile();
    const r = await unlock(prof, p.password || '', p.totp || '');
    if (!r.ok) throw Object.assign(new Error(r.error || 'unlock failed'), { code: ERR.UNAUTHORIZED });
    return { unlocked: true, profileId: prof.id, hasDoc: !!(r as any).doc };
  },
  'profiles.lock': () => { lockProfile(); return { locked: true, reload: true }; },

  /* ---------- workspaces ---------- */
  'workspaces.list': () => ({
    activeId: state.activeWorkspaceId,
    workspaces: workspaceList().map(w => ({
      id: w.id, name: w.name, groupId: w.groupId || null, instructions: w.instructions || '',
      projects: (w.projects || []).length, knowledge: (w.knowledge || []).length, memory: (w.memory || []).length,
      chats: chatsInScope(w.id, null).length, active: w.id === state.activeWorkspaceId,
      sharedMemory: sharedMemoryFor(w).length,
    })),
    groups: workspaceGroups().map(g => ({ id: g.id, name: g.name, shareMemory: !!g.shareMemory })),
  }),
  'workspaces.create': (p) => { const w = createWorkspace(p.name, p.groupId || null); return { id: w.id, name: w.name }; },
  'workspaces.rename': (p) => { if (!renameWorkspace(p.id, p.name)) throw Object.assign(new Error('no such workspace'), { code: ERR.NOT_FOUND }); return { id: p.id, name: p.name }; },
  'workspaces.delete': (p) => { const r = deleteWorkspace(p.id); if (!r) throw Object.assign(new Error('a workspace must always remain'), { code: ERR.BAD_REQUEST }); return r; },
  'workspaces.switch': (p) => { if (!switchWorkspace(p.id)) throw Object.assign(new Error('no such workspace'), { code: ERR.NOT_FOUND }); return { activeId: p.id }; },
  'workspaces.update': (p) => {
    if (typeof p.instructions === 'string') setWorkspaceInstructions(p.id, p.instructions);
    if (p.groupId !== undefined) setWorkspaceGroup(p.id, p.groupId || null);
    if (p.groupShareMemory !== undefined && p.groupId) setGroupShareMemory(p.groupId, p.groupShareMemory);
    return { id: p.id };
  },

  /* ---------- projects ---------- */
  'projects.list': () => ({
    activeId: state.activeProjectId,
    projects: projectsOf().map(pr => ({
      id: pr.id, name: pr.name, instructions: pr.instructions || '',
      knowledge: (pr.knowledge || []).length, memory: (pr.memory || []).length,
      chats: chatsInScope(null, pr.id).length, active: pr.id === state.activeProjectId,
    })),
  }),
  'projects.create': (p) => { const pr = createProject(p.name); if (!pr) throw Object.assign(new Error('no active workspace'), { code: ERR.BAD_REQUEST }); return { id: pr.id, name: pr.name }; },
  'projects.rename': (p) => { if (!renameProject(p.id, p.name)) throw Object.assign(new Error('no such project'), { code: ERR.NOT_FOUND }); return { id: p.id, name: p.name }; },
  'projects.delete': (p) => { if (!deleteProject(p.id)) throw Object.assign(new Error('no such project'), { code: ERR.NOT_FOUND }); return { deleted: p.id }; },
  'projects.switch': (p) => { if (!switchProject(p.id || null)) throw Object.assign(new Error('no such project'), { code: ERR.NOT_FOUND }); return { activeId: state.activeProjectId }; },
  'projects.update': (p) => { if (typeof p.instructions === 'string') setProjectInstructions(p.id, p.instructions); return { id: p.id }; },

};
