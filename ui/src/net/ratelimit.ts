// aira · src/net/ratelimit.ts
// Per-provider token buckets plus a cooldown that survives a reload. Public
// endpoints are treated as rate-limited whether or not they advertise a limit.

import { providerOf } from './providers.js';

type Bucket = { minute: number[]; hour: number[]; cooldownUntil: number };
const buckets = new Map<string, Bucket>();
const LS = 'aira:ratelimit';

const fresh = (): Bucket => ({ minute: [], hour: [], cooldownUntil: 0 });
function bucket(id: string): Bucket {
  let b = buckets.get(id);
  if (!b) {
    b = fresh();
    try {
      const saved = JSON.parse(localStorage.getItem(LS) || '{}')[id];
      if (saved && saved.cooldownUntil) b.cooldownUntil = saved.cooldownUntil;
    } catch (e) { }
    buckets.set(id, b);
  }
  return b;
}
function persist() {
  try {
    const out: any = {};
    for (const [id, b] of buckets) out[id] = { cooldownUntil: b.cooldownUntil };
    localStorage.setItem(LS, JSON.stringify(out));
  } catch (e) { }
}
function prune(b: Bucket) {
  const now = Date.now();
  b.minute = b.minute.filter(t => now - t < 60000);
  b.hour = b.hour.filter(t => now - t < 3600000);
}

export function canCall(id: string): { ok: boolean; reason?: string; retryInMs?: number } {
  const p = providerOf(id);
  if (!p) return { ok: true };
  const b = bucket(id);
  const now = Date.now();
  if (now < b.cooldownUntil) return { ok: false, reason: 'cooldown', retryInMs: b.cooldownUntil - now };
  prune(b);
  if (b.minute.length >= p.perMinute) return { ok: false, reason: 'rate-minute', retryInMs: 60000 - (now - b.minute[0]) };
  if (b.hour.length >= p.perHour) return { ok: false, reason: 'rate-hour', retryInMs: 3600000 - (now - b.hour[0]) };
  return { ok: true };
}
export function recordCall(id: string) {
  const b = bucket(id);
  const now = Date.now();
  b.minute.push(now); b.hour.push(now); prune(b);
}
export function cooldown(id: string, ms: number) {
  const b = bucket(id);
  b.cooldownUntil = Math.max(b.cooldownUntil, Date.now() + ms);
  persist();
}
export function providerState(id: string) {
  const p = providerOf(id); const b = bucket(id); prune(b);
  const now = Date.now();
  return {
    id, name: p ? p.name : id,
    cooldownMs: Math.max(0, b.cooldownUntil - now),
    usedMinute: b.minute.length, limitMinute: p ? p.perMinute : 0,
    usedHour: b.hour.length, limitHour: p ? p.perHour : 0,
  };
}
export const providerStates = () => [...buckets.keys()].map(providerState);
export function resetLimits() { buckets.clear(); persist(); }
