// aira · src/net/cache.ts
// Two-tier response cache: memory for the session, IndexedDB for the reload.
// A per-provider TTL decides reuse; errors are never cached.

import { Store } from '../lib/storage.js';

const mem = new Map<string, { exp: number; v: any }>();
// The full URL is the key. Hashing it (even a 24-bit hash) risks collisions,
// and a collision here would serve the WRONG cached response — not worth it.
const keyFor = (url: string) => 'net/' + url;

export async function cacheGet(url: string, ttlMs: number) {
  const now = Date.now();
  const m = mem.get(url);
  if (m && m.exp > now) return { hit: true, value: m.v, from: 'memory' };
  if (m && m.exp <= now) mem.delete(url);
  if (ttlMs <= 0) return { hit: false };
  try {
    const rec: any = await Store.get('kv', keyFor(url));
    if (rec && rec.exp > now) { mem.set(url, { exp: rec.exp, v: rec.v }); return { hit: true, value: rec.v, from: 'idb' }; }
    if (rec) await Store.del('kv', keyFor(url));
  } catch (e) { }
  return { hit: false };
}
export async function cachePut(url: string, value: any, ttlMs: number) {
  if (ttlMs <= 0) return;
  const exp = Date.now() + ttlMs;
  mem.set(url, { exp, v: value });
  try { await Store.set('kv', keyFor(url), { exp, v: value }); } catch (e) { }
}
export async function cacheClear() {
  mem.clear();
  try { for (const k of await Store.keysMatching('kv', 'net/')) await Store.del('kv', k); } catch (e) { }
}
export const cacheSize = () => mem.size;
