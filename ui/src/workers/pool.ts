// aira · src/workers/pool.ts
// A bounded pool of reused workers.
//
// Three rules, in order of importance:
//
//  1. NEVER reuse a worker that overran. A hung task usually means the worker is
//     wedged, so it is terminated and replaced rather than handed the next job.
//  2. The pool is BOUNDED (default: min(hardwareConcurrency, 4)). Oversubscribing
//     a phone with eight workers makes everything slower, not faster.
//  3. A failure degrades the CALL, never the app: the caller gets
//     `{ ok: false, degraded: true, reason }` and continues with its fallback.
//
// `spawn` is injected, which is the whole reason this is testable: jsdom has no
// Worker, so the tests drive the pool with a fake spawn and exercise the real
// queueing, timeout and replacement logic.

export type SpawnedWorker = { call: (name: string, args: any) => Promise<any>; terminate: () => void };
export type Spawn = () => SpawnedWorker;

export type PoolOutcome<T = any> =
  | { ok: true; value: T; worker: number; ms: number }
  | { ok: false; degraded: true; reason: 'timeout' | 'error' | 'unsupported'; message?: string };

export type PoolOptions = {
  spawn: Spawn;
  size?: number;
  taskTimeoutMs?: number;
  now?: () => number;
};

type Job = { name: string; args: any; resolve: (o: PoolOutcome) => void; queuedAt: number };
type Slot = { id: number; api: SpawnedWorker; busy: boolean; cancel?: () => void };

export function createPool(opts: PoolOptions) {
  const now = opts.now || (() => Date.now());
  const size = Math.max(1, opts.size || 2);
  const taskTimeoutMs = opts.taskTimeoutMs || 8000;

  const slots: Slot[] = [];
  const queue: Job[] = [];
  const stats = { spawned: 0, terminated: 0, completed: 0, degraded: 0, peakBusy: 0, peakQueued: 0 };
  let nextId = 1;

  const idle = () => slots.find(s => !s.busy);

  function addSlot(): Slot | null {
    try {
      const api = opts.spawn();
      const s: Slot = { id: nextId++, api, busy: false };
      slots.push(s);
      stats.spawned++;
      return s;
    } catch (e) {
      return null;                       // no Worker support, or spawning failed
    }
  }

  function drop(s: Slot, why: 'timeout' | 'error') {
    try { s.api.terminate(); } catch (e) { }
    const i = slots.indexOf(s);
    if (i >= 0) slots.splice(i, 1);
    stats.terminated++;
    stats.degraded++;
    return why;
  }

  function dispatch() {
    while (queue.length) {
      let s = idle();
      if (!s) {
        if (slots.length < size) { s = addSlot(); if (!s) break; }
        else break;
      }
      run(s, queue.shift()!);
    }
    stats.peakQueued = Math.max(stats.peakQueued, queue.length);
    stats.peakBusy = Math.max(stats.peakBusy, slots.filter(x => x.busy).length);
  }

  function run(s: Slot, job: Job) {
    s.busy = true;
    const started = now();
    let settled = false;

    /* Terminating a worker mid-call means its promise never settles, so an
       in-flight job must be able to be settled from outside. Without this,
       terminateAll() left running tasks pending forever. */
    s.cancel = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      job.resolve({ ok: false, degraded: true, reason: 'unsupported', message: 'pool terminated mid-task' });
    };

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      drop(s, 'timeout');
      job.resolve({ ok: false, degraded: true, reason: 'timeout', message: job.name + ' exceeded ' + taskTimeoutMs + 'ms' });
      dispatch();
    }, taskTimeoutMs);

    Promise.resolve()
      .then(() => s.api.call(job.name, job.args))
      .then((value) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        s.busy = false;
        s.cancel = undefined;
        stats.completed++;
        job.resolve({ ok: true, value, worker: s.id, ms: now() - started });
      })
      .catch((e) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        drop(s, 'error');
        job.resolve({ ok: false, degraded: true, reason: 'error', message: String((e && e.message) || e) });
      })
      .then(() => dispatch());
  }

  return {
    /** Queue a named operation. Resolves — never rejects — so callers degrade. */
    run(name: string, args?: any): Promise<PoolOutcome> {
      if (!slots.length && !addSlot()) {
        return Promise.resolve({ ok: false, degraded: true, reason: 'unsupported' as const, message: 'no worker could be started' });
      }
      return new Promise<PoolOutcome>(resolve => {
        queue.push({ name, args, resolve, queuedAt: now() });
        dispatch();
      });
    },
    stats: () => ({
      size, workers: slots.length, busy: slots.filter(s => s.busy).length, queued: queue.length, ...stats,
    }),
    terminateAll() {
      for (const s of slots) {
        // settle anything still running BEFORE the worker goes away, or its promise
        // would never resolve
        try { if (s.cancel) s.cancel(); } catch (e) { }
        try { s.api.terminate(); } catch (e) { }
      }
      slots.length = 0;
      for (const j of queue.splice(0)) j.resolve({ ok: false, degraded: true, reason: 'unsupported', message: 'pool terminated' });
    },
  };
}

export type Pool = ReturnType<typeof createPool>;

/** How many workers to use: enough to help, few enough not to thrash a phone. */
export function recommendedPoolSize(max = 4) {
  try {
    const n = (globalThis as any).navigator && (globalThis as any).navigator.hardwareConcurrency;
    return Math.max(1, Math.min(max, Number(n) || 2));
  } catch (e) { return 2; }
}
