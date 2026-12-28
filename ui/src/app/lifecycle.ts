// aira · src/app/lifecycle.ts
// The lifecycle every installable thing shares: components, app components, themes,
// locales and plugins.
//
// The model is deliberately small, because the distinctions are what matter:
//
//   disabled  — the payload is still here, we just stop using it. Fully reversible.
//   deleted   — the cached payload is GONE, and the space is reclaimed. This is the
//               only irreversible action in the app, so it says what it freed.
//
// Everything else (install, enable, auto-update) is a flag on top of those two.

import { save, state } from '../state.js';

export type LifeMeta = { autoUpdate?: boolean; deleted?: boolean; deletedAt?: number };

const store = (): Record<string, LifeMeta> => {
  const s: any = state && state.settings;
  if (!s) return {};
  if (!s.lifecycle || typeof s.lifecycle !== 'object') s.lifecycle = {};
  return s.lifecycle;
};

export const lifeMeta = (id: string): LifeMeta => ({ autoUpdate: false, deleted: false, ...(store()[id] || {}) });
export const isDeleted = (id: string): boolean => !!lifeMeta(id).deleted;

export function setLifeMeta(id: string, patch: Partial<LifeMeta>) {
  const s = store();
  s[id] = { ...lifeMeta(id), ...patch };
  save();
  return lifeMeta(id);
}

export const autoUpdateOf = (id: string) => !!lifeMeta(id).autoUpdate;
export const setAutoUpdate = (id: string, on: boolean) => setLifeMeta(id, { autoUpdate: !!on });

/* ---------------- updating ----------------
   "Update" has to be honest. A bundled item cannot update on its own — it is compiled
   into this build — so there is no button to press, and saying so is better than a
   button that does nothing. */
export type UpdateInfo = { can: boolean; note: string };

export function updateInfo(item: { source?: string; bundled?: boolean }): UpdateInfo {
  /* these are i18n KEYS, and they must match the ones the panes look up — a mismatch
     renders the key itself, which still contains the word "bundled" and so slips past a
     loose test. */
  if (item.source === 'remote') return { can: true, note: 'life.update.remote' };
  return { can: false, note: 'life.update.bundled' };
}

/* ---------------- deleting the payload ---------------- */

const estimate = async (): Promise<number> => {
  try { const e = await (navigator as any)?.storage?.estimate?.(); return (e && e.usage) || 0; } catch (e) { return 0; }
};

/** Remove a URL from every Cache Storage bucket. Returns how many entries went. */
export async function evictPayload(url: string): Promise<number> {
  if (!url || typeof caches === 'undefined') return 0;
  let removed = 0;
  try {
    for (const name of await caches.keys()) {
      const c = await caches.open(name);
      for (const req of await c.keys()) {
        if (req.url === url || req.url.endsWith(url) || req.url.includes(url)) {
          if (await c.delete(req)) removed++;
        }
      }
    }
  } catch (e) { /* a cache we cannot open is not a reason to fail the delete */ }
  return removed;
}

export type DeleteResult = { ok: boolean; removed: number; freed: number; note: string };

/**
 * Delete an item: evict its cached payload and mark it gone.
 * `url` is the payload to reclaim. Items with no payload of their own (app components,
 * which are part of the build) free nothing, and the result says so rather than
 * pretending otherwise.
 */
export async function deleteItem(id: string, url?: string | null): Promise<DeleteResult> {
  const before = await estimate();
  const removed = await evictPayload(url || '');
  setLifeMeta(id, { deleted: true, deletedAt: Date.now() });
  const after = await estimate();
  const freed = Math.max(0, before - after);
  return {
    ok: true, removed, freed,
    note: removed ? 'deleted.evicted' : (url ? 'deleted.cached' : 'deleted.noPayload'),
  };
}

/** Put a deleted item back. It must be fetched again — which needs a connection. */
export function restoreItem(id: string) {
  const s = store();
  const m = lifeMeta(id);
  s[id] = { autoUpdate: m.autoUpdate, deleted: false };
  save();
}

/* ---------------- reading the state ---------------- */

export type LifeState = 'on' | 'off' | 'deleted';

/**
 * One place that answers "what is this thing right now", so every surface agrees.
 * `installed` and `enabled` come from the existing stores; deletion is checked first
 * because a deleted item is not installed whatever those say.
 */
export function lifeStateOf(id: string, installed: boolean, enabled: boolean): LifeState {
  if (isDeleted(id)) return 'deleted';
  if (!installed) return 'off';
  return enabled ? 'on' : 'off';
}
