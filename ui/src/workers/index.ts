// aira · src/workers/index.ts
// The app's single pool, and the one function the rest of the app calls.
//
// `runOffThread()` NEVER rejects and never throws: if workers are unavailable, if
// spawning fails, or if a task overruns, the caller gets `{ ok: false, degraded:
// true }` and falls back to doing the work inline. That is what makes it safe to
// put in a user-facing path.

import * as Comlink from 'comlink';
import { createPool, recommendedPoolSize, type PoolOutcome } from './pool.js';
import { log } from '../app/log.js';

export type { PoolOutcome };

let pool: ReturnType<typeof createPool> | null = null;

const workersSupported = () => {
  try { return typeof Worker !== 'undefined' && typeof URL !== 'undefined'; } catch (e) { return false; }
};

export function getPool() {
  if (pool) return pool;
  pool = createPool({
    size: recommendedPoolSize(),
    taskTimeoutMs: 8000,
    spawn: () => {
      // Vite understands this exact shape and bundles the worker for us.
      const w = new Worker(new URL('./task.worker.ts', import.meta.url), { type: 'module' });
      const api: any = Comlink.wrap(w);
      return { call: (name: string, args: any) => api[name](args), terminate: () => w.terminate() };
    },
  });
  return pool;
}

/** Run a named operation off the main thread, degrading instead of failing. */
export async function runOffThread<T = any>(name: string, args?: any): Promise<PoolOutcome<T>> {
  if (!workersSupported()) return { ok: false, degraded: true, reason: 'unsupported', message: 'workers unavailable' };
  try {
    const r = await getPool().run(name, args) as PoolOutcome<T>;
    if (!r.ok) log('worker', 'warn', name + ' degraded · ' + r.reason + (r.message ? ' · ' + r.message : ''));
    return r;
  } catch (e: any) {
    return { ok: false, degraded: true, reason: 'unsupported', message: String((e && e.message) || e) };
  }
}

export const workerStats = () => (pool ? pool.stats() : null);
export const workersAvailable = workersSupported;
export function stopWorkers() { if (pool) { pool.terminateAll(); pool = null; } }
