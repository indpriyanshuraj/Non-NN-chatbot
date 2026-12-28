// aira · src/plugins/loader.ts
// ONE tiered loader for every plugin family.
//
//   1. memory      — the session's Map (always available)
//   2. CacheStorage — via the service worker; the normal path
//   3. IndexedDB   — when `caches` is missing or throws (private browsing,
//                    hardened WebViews, file://)
//   4. network     — fetch, SRI-check, then store in the best tier available
//
// A plugin payload fetched once is therefore available offline afterwards, and
// the app degrades tier by tier instead of failing. Nothing here uses eval: a
// fetched module is mounted from a Blob URL (as a Worker for sandboxed work).

import { Store } from '../lib/storage.js';
import { log } from '../app/log.js';

export type LoadTier = 'memory' | 'cache' | 'idb' | 'network';
export type LoadResult = { ok: boolean; text?: string; tier?: LoadTier; error?: string; status?: number };

const CACHE_NAME = 'talvaar-plugins-v1';
const mem = new Map<string, string>();
const idbKey = (url: string) => 'plugin/' + url;

const hasCaches = () => { try { return typeof caches !== 'undefined' && !!caches.open; } catch (e) { return false; } };
const hasIDB = () => typeof indexedDB !== 'undefined';

async function fromCache(url: string): Promise<string | null> {
  if (!hasCaches()) return null;
  try {
    const c = await caches.open(CACHE_NAME);
    const hit = await c.match(url);
    if (!hit) return null;
    return await hit.text();
  } catch (e) { return null; }          // SecurityError in private mode, etc.
}
async function toCache(url: string, text: string) {
  if (!hasCaches()) return false;
  try {
    const c = await caches.open(CACHE_NAME);
    await c.put(url, new Response(text, { headers: { 'content-type': 'text/javascript' } }));
    return true;
  } catch (e) { return false; }
}
async function fromIdb(url: string): Promise<string | null> {
  if (!hasIDB()) return null;
  try { const rec: any = await Store.get('kv', idbKey(url)); return rec && typeof rec.text === 'string' ? rec.text : null; }
  catch (e) { return null; }
}
async function toIdb(url: string, text: string) {
  if (!hasIDB()) return false;
  try { await Store.set('kv', idbKey(url), { text, at: Date.now() }); return true; } catch (e) { return false; }
}

export const cachedAsset = (url: string) => mem.get(url) || null;

export async function loadAssetText(url: string, opts: { sri?: string; force?: boolean } = {}): Promise<LoadResult> {
  if (!url) return { ok: false, error: 'no url' };
  if (!opts.force) {
    const m = mem.get(url);
    if (m != null) return { ok: true, text: m, tier: 'memory' };
    const c = await fromCache(url);
    if (c != null) { mem.set(url, c); return { ok: true, text: c, tier: 'cache' }; }
    const d = await fromIdb(url);
    if (d != null) { mem.set(url, d); return { ok: true, text: d, tier: 'idb' }; }
  }
  try {
    const res = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' });
    if (!res.ok) return { ok: false, error: 'http-' + res.status, status: res.status };
    const text = await res.text();
    if (opts.sri) {
      const ok = await verifySri(text, opts.sri);
      if (!ok) { log('plugin', 'error', 'integrity check failed for ' + url); return { ok: false, error: 'integrity' }; }
    }
    mem.set(url, text);
    const stored = (await toCache(url, text)) || (await toIdb(url, text));
    return { ok: true, text, tier: 'network', status: res.status };
  } catch (e: any) {
    return { ok: false, error: 'network: ' + ((e && e.message) || e) };
  }
}

/* Subresource integrity, so a remote plugin can be pinned to an exact payload. */
export async function verifySri(text: string, sri: string) {
  try {
    const [alg, b64] = String(sri).split('-');
    const name = alg === 'sha384' ? 'SHA-384' : alg === 'sha512' ? 'SHA-512' : 'SHA-256';
    const digest = new Uint8Array(await crypto.subtle.digest(name, new TextEncoder().encode(text)));
    let s = ''; for (const b of digest) s += String.fromCharCode(b);
    return btoa(s) === b64;
  } catch (e) { return false; }
}

/* Mount fetched module source. Blob-URL, never eval. */
export async function mountModule(text: string, name = 'plugin') {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/javascript' }));
  try {
    const mod = await import(/* @vite-ignore */ url);
    return { ok: true, mod, url };
  } catch (e: any) {
    URL.revokeObjectURL(url);
    log('plugin', 'error', 'module mount failed for ' + name);
    return { ok: false, error: (e && e.message) || String(e) };
  }
}

export async function clearAssetCache() {
  mem.clear();
  try { if (hasCaches()) await caches.delete(CACHE_NAME); } catch (e) { }
  try { for (const k of await Store.keysMatching('kv', 'plugin/')) await Store.del('kv', k); } catch (e) { }
}
export const assetTierReport = () => ({ memory: mem.size, caches: hasCaches(), idb: hasIDB() });
