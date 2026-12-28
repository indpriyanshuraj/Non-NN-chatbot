// aira · src/app/permissions.ts
// Every capability the app may ask the browser for, and — just as important — WHEN.
//
// The rule this file exists to enforce: nothing is requested at boot. A permission
// prompt on first visit is the fastest way to make someone distrust an app, so each
// one is asked for at the moment it is actually needed, or when the user switches
// the relevant setting on. `when` below is a promise the UI is expected to keep.

export type PermissionId = 'notifications' | 'persistent-storage' | 'microphone' | 'clipboard-write';

export type PermissionDef = {
  id: PermissionId;
  label: string;
  why: string;          // what it is for, in the user's words
  when: string;         // when we ask for it
  api: string;          // which browser API it belongs to (for the dev panel)
};

export const PERMISSIONS: PermissionDef[] = [
  {
    id: 'notifications', label: 'Notifications',
    why: 'Tell you when a long answer finishes or a tool fails, but only while the tab is in the background.',
    when: 'only when you switch notifications on in Settings',
    api: 'Notification',
  },
  {
    id: 'persistent-storage', label: 'Persistent storage',
    why: 'Ask the browser not to evict your chats, uploaded files and memory when the device runs short of space.',
    when: 'once, quietly, after there is something worth keeping',
    api: 'navigator.storage.persist',
  },
  {
    id: 'microphone', label: 'Microphone',
    why: 'Dictate a message instead of typing it.',
    when: 'when you press the dictate button',
    api: 'getUserMedia',
  },
  {
    id: 'clipboard-write', label: 'Clipboard',
    why: 'Copy a message, a code or a recovery key for you.',
    when: 'when you press a copy button',
    api: 'navigator.clipboard',
  },
];

export type PermissionState = 'granted' | 'denied' | 'prompt' | 'unsupported';

/* A counter of actual prompt attempts. `permissionState()` only READS; only
   `requestPermission()` increments this. It exists so "nothing is requested at
   boot" is a testable claim rather than a comment — the browser's own
   Notification.permission can be 'denied' in a headless environment before we
   have asked for anything, so the browser's answer is not evidence about us. */
let requests: { id: PermissionId; at: number }[] = [];
export const permissionRequestCount = () => requests.length;
/** Which permissions we have actually asked for, and when. */
export const permissionRequestLog = () => requests.slice();

const def = (id: PermissionId) => PERMISSIONS.find(p => p.id === id) || null;

/* Which Permissions API name each id maps to, where one exists. */
const QUERY_NAME: Partial<Record<PermissionId, string>> = {
  notifications: 'notifications',
  microphone: 'microphone',
  'clipboard-write': 'clipboard-write',
};

const supported = (id: PermissionId): boolean => {
  const g: any = globalThis;
  switch (id) {
    case 'notifications': return typeof g.Notification !== 'undefined';
    case 'persistent-storage': return !!(g.navigator && g.navigator.storage && g.navigator.storage.persist);
    case 'microphone': return !!(g.navigator && (g.navigator.mediaDevices && g.navigator.mediaDevices.getUserMedia));
    case 'clipboard-write': return !!(g.navigator && g.navigator.clipboard && g.navigator.clipboard.writeText);
    default: return false;
  }
};

/** Read the current state WITHOUT triggering a prompt. */
export async function permissionState(id: PermissionId): Promise<PermissionState> {
  if (!supported(id)) return 'unsupported';
  try {
    if (id === 'persistent-storage') {
      const persisted = await (globalThis as any).navigator.storage.persisted();
      return persisted ? 'granted' : 'prompt';
    }
    if (id === 'notifications') {
      const s = (globalThis as any).Notification.permission;      // 'default' | 'granted' | 'denied'
      return s === 'default' ? 'prompt' : s;
    }
    const name = QUERY_NAME[id];
    const perms = (globalThis as any).navigator && (globalThis as any).navigator.permissions;
    if (name && perms && perms.query) {
      const r = await perms.query({ name });
      return r.state as PermissionState;
    }
    return 'prompt';
  } catch (e) {
    return 'prompt';
  }
}

/**
 * Ask for a permission. Called from the point of use — never from boot.
 * Returns the resulting state so the caller can react honestly (a denied
 * permission must leave the feature off, not silently pretend to work).
 */
export async function requestPermission(id: PermissionId): Promise<PermissionState> {
  requests.push({ id, at: Date.now() });
  if (!supported(id)) return 'unsupported';
  try {
    if (id === 'notifications') {
      const r = await (globalThis as any).Notification.requestPermission();
      return r === 'default' ? 'prompt' : r;
    }
    if (id === 'persistent-storage') {
      const ok = await (globalThis as any).navigator.storage.persist();
      return ok ? 'granted' : 'denied';
    }
    if (id === 'clipboard-write') return permissionState(id);
    // microphone: the real prompt belongs to getUserMedia, so we only report state
    return permissionState(id);
  } catch (e) {
    return 'denied';
  }
}

export const permissionDef = def;

/**
 * Ask for persistent storage — but only once, and only after the user has data
 * worth keeping. Chrome grants it silently when the site is "engaged"; elsewhere
 * it is a no-op. Either way it must never be the first thing a visitor sees.
 */
let persistAsked = false;
export async function maybeRequestPersistentStorage(hasData: boolean): Promise<boolean> {
  if (persistAsked || !hasData) return false;
  const state = await permissionState('persistent-storage');
  if (state === 'granted') return true;
  persistAsked = true;
  const r = await requestPermission('persistent-storage');
  return r === 'granted';
}

/** The whole registry with live state — for the Settings pane and the dev panel. */
export async function permissionReport() {
  const out = [];
  for (const p of PERMISSIONS) out.push({ ...p, supported: supported(p.id), state: await permissionState(p.id) });
  return out;
}
