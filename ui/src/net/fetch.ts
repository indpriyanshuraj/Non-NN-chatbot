// aira · src/net/fetch.ts
// The ONLY place in the app that calls fetch(). Everything else — tools, health
// probes, remote catalogs — goes through here, so consent, offline detection,
// caching, budgets, cooldowns and timeouts are enforced once and cannot be
// bypassed by a new tool.

import { state } from '../state.js';
import { providerOf } from './providers.js';
import { canCall, cooldown, recordCall } from './ratelimit.js';
import { cacheGet, cachePut } from './cache.js';

export type NetMeta = {
  provider: string; url: string; status: number; ms: number; cached: boolean;
  from?: string; error?: string; code?: string; retryInMs?: number;
};
export type NetResult = { ok: boolean; data?: any; text?: string; meta: NetMeta };

export const netEnabled = () => !!(state && state.settings && (state.settings as any).netConsent);
export const isOnline = () => (typeof navigator === 'undefined' ? true : navigator.onLine !== false);
export const setConsent = (on: boolean) => { (state.settings as any).netConsent = !!on; };

const fail = (provider: string, url: string, code: string, msg: string, extra: Partial<NetMeta> = {}): NetResult =>
  ({ ok: false, meta: { provider, url, status: 0, ms: 0, cached: false, error: msg, code, ...extra } });

export async function netGet(url: string, opts: {
  provider: string; timeoutMs?: number; ttlMs?: number; force?: boolean; parse?: 'json' | 'text';
}): Promise<NetResult> {
  const p = providerOf(opts.provider);
  const t0 = Date.now();
  const timeoutMs = opts.timeoutMs || 6000;
  const ttl = opts.ttlMs != null ? opts.ttlMs : (p ? p.ttlMs : 0);

  if (!netEnabled()) return fail(opts.provider, url, 'no-consent', 'Network access is off');
  if (!isOnline()) return fail(opts.provider, url, 'offline', 'This device is offline');

  if (!opts.force) {
    const hit = await cacheGet(url, ttl);
    if (hit.hit) return { ok: true, data: hit.value, meta: { provider: opts.provider, url, status: 200, ms: Date.now() - t0, cached: true, from: hit.from } };
  }

  const budget = canCall(opts.provider);
  if (!budget.ok) return fail(opts.provider, url, 'rate-limited', 'Rate limited (' + budget.reason + ')', { retryInMs: budget.retryInMs });

  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      signal: ctl.signal,
      credentials: 'omit',                 // never send cookies
      referrerPolicy: 'no-referrer',
      headers: { accept: opts.parse === 'text' ? 'text/plain,*/*' : 'application/json,*/*' },
    });
    clearTimeout(timer);
    const ms = Date.now() - t0;
    recordCall(opts.provider);

    if (res.status === 429) {
      const jitter = Math.floor(Math.random() * 5000);
      cooldown(opts.provider, 60000 + jitter);
      return fail(opts.provider, url, 'rate-limited', 'Provider asked us to slow down', { status: 429, ms, retryInMs: 60000 + jitter });
    }
    if (!res.ok) return fail(opts.provider, url, 'http-' + res.status, 'HTTP ' + res.status, { status: res.status, ms });

    const value = opts.parse === 'text' ? await res.text() : await res.json();
    await cachePut(url, value, ttl);
    return { ok: true, data: value, meta: { provider: opts.provider, url, status: res.status, ms, cached: false } };
  } catch (e: any) {
    clearTimeout(timer);
    const ms = Date.now() - t0;
    const aborted = e && (e.name === 'AbortError');
    return fail(opts.provider, url, aborted ? 'timeout' : 'network',
      aborted ? 'Timed out after ' + timeoutMs + 'ms' : ('Network error: ' + ((e && e.message) || e)), { ms });
  }
}

/* A one-shot reachability probe. Cheap, cached by the provider TTL. */
export async function netProbe(url: string, provider: string) {
  const r = await netGet(url, { provider, timeoutMs: 4000 });
  return { ok: r.ok, code: r.meta.code, ms: r.meta.ms, cached: r.meta.cached };
}
