// aira · src/state.ts
// (auto-split from the single-file build; edit freely)

import { BOT_DEFAULTS } from './engine/analyze.js';
import { Store } from './lib/storage.js';
import { uid } from './lib/utils.js';

/* ---------- state ---------- */
export let state = null;
export let pending = [];          // composer attachments not yet sent
export let editState = null;       // {msgId}
export let generating = false;    // async generation guard (branch safety)
export let stick = true;          // keep scrolled to bottom
export let liveUrls = [];         // object URLs to revoke on re-render

export const newWorkspace = (name) => ({
  id: uid(), name: name || 'Workspace', instructions: '', memory: [], knowledge: [],
  groupId: null, projects: [], createdAt: Date.now(),
});
export const newProject = (name) => ({
  id: uid(), name: name || 'Project', instructions: '', memory: [], knowledge: [], createdAt: Date.now(),
});

export const defaultState = () => {
  const ws = newWorkspace('Workspace');
  return {
    workspaces: [ws], activeWorkspaceId: ws.id, activeProjectId: null,
    workspaceGroups: [], memory: [],
    chats: [], groups: [], activeChatId: null, knowledge: ws.knowledge,
    settings: { maxFileMB: 5, keepDrafts: false, toolsUnlockLevel: 2, apiBase: '', plugins: {}, preset: null, theme: 'system', themePlugins: { active: null }, bot: Object.assign({}, BOT_DEFAULTS) },
    replyCount: 0,
  };
};
export function setState(s) { state = s; }

/* Tolerant load: fill in whatever is missing, ignore whatever is extra.
   This is the whole "no migration" story — a state saved by an older build
   (or a newer one) loads fine; absent fields simply take their default and
   unknown fields are left untouched. Message arrays are never rewritten. */
export function loadState(saved) {
  const st = (saved && Array.isArray(saved.chats)) ? saved : defaultState();

  // scopes
  st.workspaces = Array.isArray(st.workspaces) && st.workspaces.length ? st.workspaces : [newWorkspace('Workspace')];
  for (const w of st.workspaces) {
    w.memory = w.memory || [];
    w.knowledge = w.knowledge || [];
    w.projects = Array.isArray(w.projects) ? w.projects : [];
    w.instructions = w.instructions || '';
    w.groupId = w.groupId || null;
    for (const p of w.projects) { p.memory = p.memory || []; p.knowledge = p.knowledge || []; p.instructions = p.instructions || ''; }
  }
  if (!st.workspaces.find(w => w.id === st.activeWorkspaceId)) st.activeWorkspaceId = st.workspaces[0].id;
  st.workspaceGroups = Array.isArray(st.workspaceGroups) ? st.workspaceGroups : [];
  st.memory = Array.isArray(st.memory) ? st.memory : [];

  // legacy: a pre-workspaces document kept its uploaded files at the top level
  if (Array.isArray(st.knowledge) && st.knowledge.length) {
    const w = st.workspaces.find(x => x.id === st.activeWorkspaceId);
    if (w && !w.knowledge.length) w.knowledge = st.knowledge;
  }

  st.chats = st.chats || [];
  st.groups = st.groups || [];
  st.settings = Object.assign({ maxFileMB: 5, keepDrafts: false, toolsUnlockLevel: 2, apiBase: '', plugins: {}, preset: null }, st.settings || {});
  st.settings.plugins = st.settings.plugins || {};
  st.settings.bot = Object.assign({}, BOT_DEFAULTS, st.settings.bot || {});
  if (typeof st.settings.keepDrafts !== 'boolean') st.settings.keepDrafts = false;

  // chats belong to a scope; legacy chats land in the active workspace
  for (const c of st.chats) { if (!c.workspaceId) c.workspaceId = st.activeWorkspaceId; c.projectId = c.projectId || null; }
  if (!st.chats.find(c => c.id === st.activeChatId)) st.activeChatId = st.chats[0] ? st.chats[0].id : null;

  // `state.knowledge` is a LIVE REFERENCE to the active scope's array, so every
  // existing read/write path keeps working untouched. It is dropped on write.
  st.knowledge = activeKnowledgeOf(st);
  return st;
}

/* ---------- scope helpers (pure, take a state object) ---------- */
export function workspaceOf(st, id) { return (st.workspaces || []).find(w => w.id === (id || st.activeWorkspaceId)) || null; }
export function projectOf(st, id) {
  const w = workspaceOf(st);
  if (!w) return null;
  return (w.projects || []).find(p => p.id === (id || st.activeProjectId)) || null;
}
export function activeKnowledgeOf(st) {
  const p = projectOf(st);
  if (p) return p.knowledge;
  const w = workspaceOf(st);
  return w ? w.knowledge : [];
}
/* Re-point the live alias after switching scope. */
export function syncScope(st = state) { if (st) st.knowledge = activeKnowledgeOf(st); return st; }

// shared mutable flags — import the getter, set via these (ESM bindings are read-only outside this module)
export function setPending(v) { pending = v; }
export function setEditState(v) { editState = v; }
export function setStick(v) { stick = v; }
export function setLiveUrls(v) { liveUrls = v; }
export function setGenerating(v) { generating = v; }

// Debounced persistence. Exposes .cancel() so a reset can guarantee that no
// queued write lands afterwards (a pending save would otherwise resurrect data).
// The storage key follows the ACTIVE PROFILE, so each profile is its own document.
let saveTimer: any = null;
let saveKey = 'state';
// Every mutation goes through save(); bumping an epoch here lets derived views
// (conversation paths) be memoised without risking staleness.
let epoch = 0;
export const saveEpoch = () => epoch;
export function setSaveKey(k) { saveKey = k; }
export const getSaveKey = () => saveKey;

let saveTransform = null;
/* A profile with a password lock stores ciphertext: the transform encrypts the
   document on the way out. */
export function setSaveTransform(fn) { saveTransform = fn; }

/* Returns the promise, so `await save.now()` genuinely means "the write is on disk".
   It used to discard it, which silently made every caller that awaited it wrong — the
   document was not there yet when they went looking. */
const writeNow = () => {
  if (!state) return Promise.resolve();
  const doc = Object.assign({}, state);
  delete doc.knowledge;                 // the live alias is rebuilt on load
  // Capture BOTH the key and the transform up front: the transform is async, and
  // reading `saveKey` after it resolved would let a write meant for one profile
  // land under another profile's key (e.g. after a switch or a lock).
  const key = saveKey;
  const transform = saveTransform;
  return Promise.resolve(transform ? transform(doc) : doc)
    .then(v => { if (v == null) return; return Store.set('kv', key, v); })   // null = this write must not happen
    .catch(() => { });
};
export const save = Object.assign(
  () => { epoch++; clearTimeout(saveTimer); saveTimer = setTimeout(writeNow, 250); },
  { cancel: () => { clearTimeout(saveTimer); saveTimer = null; }, now: () => { clearTimeout(saveTimer); saveTimer = null; return writeNow(); } },
);
export const cancelSave = () => save.cancel();

export const activeChat = () => state.chats.find(c => c.id === state.activeChatId) || null;

export function titleFrom(text) {
  let t = String(text || '')
    .replace(/^[#>\s*`~-]+/, '')
    .replace(/<[^>]+>/g, '')
    .split('\n')[0].replace(/[*_`]/g, '').trim();
  if (t.length > 42) t = t.slice(0, 42).trim() + '…';
  return t || 'New chat';
}
