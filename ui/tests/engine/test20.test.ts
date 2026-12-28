// aira · tests/engine/test20.test.ts
// The worker pool. jsdom has no Worker, so `spawn` is injected and the pool's real
// queueing, timeout, termination and replacement logic is driven with a fake —
// which is the point of injecting it.
import { describe, it } from 'vitest';
import { createPool, recommendedPoolSize } from '../../src/workers/pool.js';
import { ok, assertClean, sleep } from '../helpers/ok.js';

const fakeSpawn = (behaviour: (name: string, args: any) => Promise<any>, log: string[] = []) => {
  let n = 0;
  return {
    spawned: () => n,
    spawn: () => {
      const id = ++n;
      log.push('spawn#' + id);
      return {
        call: (name: string, args: any) => { log.push('call#' + id + ':' + name); return behaviour(name, args); },
        terminate: () => { log.push('term#' + id); },
      };
    },
  };
};

describe('worker pool (Phase 5)', () => {
  it('test20', async () => {
    /* ---------- basic run ---------- */
    {
      const log: string[] = [];
      const f = fakeSpawn(async (n, a) => n + ':' + a, log);
      const pool = createPool({ spawn: f.spawn, size: 2 });
      const r = await pool.run('echo', 'hi');
      ok(r.ok === true, 'pool: a task resolves');
      ok(r.ok && r.value === 'echo:hi', 'pool: the value comes back', JSON.stringify(r));
      ok(r.ok && typeof r.ms === 'number', 'pool: the outcome carries its duration');
      ok(f.spawned() === 1, 'pool: one worker is enough for one task', f.spawned());
      pool.terminateAll();
    }

    /* ---------- reuse: sequential tasks do NOT spawn new workers ---------- */
    {
      const f = fakeSpawn(async (n, a) => a * 2);
      const pool = createPool({ spawn: f.spawn, size: 2 });
      for (let i = 0; i < 5; i++) await pool.run('double', i);
      ok(f.spawned() === 1, 'pool: workers are REUSED across sequential tasks', f.spawned());
      ok(pool.stats().completed === 5, 'pool: all five completed', pool.stats().completed);
      pool.terminateAll();
    }

    /* ---------- bounds: never more workers than `size` ---------- */
    {
      const f = fakeSpawn(async (n, a) => { await sleep(20); return a; });
      const pool = createPool({ spawn: f.spawn, size: 2 });
      const all = await Promise.all([0, 1, 2, 3, 4, 5].map(i => pool.run('work', i)));
      ok(all.every(r => r.ok), 'pool: every queued task completes');
      ok(f.spawned() === 2, 'pool: it spawns exactly `size` workers, not one per task', f.spawned());
      ok(pool.stats().peakBusy <= 2, 'pool: concurrency never exceeds the bound', pool.stats().peakBusy);
      ok(pool.stats().peakQueued >= 1, 'pool: excess tasks actually queue', pool.stats().peakQueued);
      pool.terminateAll();
    }

    /* ---------- timeout: terminate, degrade, and REPLACE ---------- */
    {
      const log: string[] = [];
      let hang = true;
      const f = fakeSpawn(async (n) => { if (hang) return new Promise(() => { }); return 'ok'; }, log);
      const pool = createPool({ spawn: f.spawn, size: 1, taskTimeoutMs: 60 });
      const r = await pool.run('hang', null);
      ok(r.ok === false, 'pool: an overrunning task does not resolve as success');
      ok(r.ok === false && r.degraded === true, 'pool: it degrades instead of throwing');
      ok(r.ok === false && r.reason === 'timeout', 'pool: the reason is "timeout"', r.ok === false ? r.reason : '');
      ok(log.some(l => l.startsWith('term#1')), 'pool: the WEDGED worker was terminated');
      ok(pool.stats().terminated === 1 && pool.stats().degraded === 1, 'pool: termination and degradation are counted', JSON.stringify(pool.stats()));
      // the pool must still work afterwards, on a fresh worker
      hang = false;
      const r2 = await pool.run('after', null);
      ok(r2.ok === true && r2.value === 'ok', 'pool: the next task runs on a replacement worker');
      ok(f.spawned() === 2, 'pool: a replacement was spawned', f.spawned());
      pool.terminateAll();
    }

    /* ---------- an erroring task is dropped, not reused ---------- */
    {
      const log: string[] = [];
      let fail = true;
      const f = fakeSpawn(async () => { if (fail) throw new Error('boom'); return 'fine'; }, log);
      const pool = createPool({ spawn: f.spawn, size: 1, taskTimeoutMs: 500 });
      const r = await pool.run('bad', null);
      ok(r.ok === false && r.reason === 'error', 'pool: a throwing task degrades with reason "error"', r.ok === false ? r.reason : '');
      ok(r.ok === false && /boom/.test(r.message || ''), 'pool: the error message is preserved', r.ok === false ? r.message : '');
      ok(log.some(l => l.startsWith('term#1')), 'pool: an errored worker is terminated rather than reused');
      fail = false;
      ok((await pool.run('good', null)).ok === true, 'pool: recovers on a fresh worker');
      pool.terminateAll();
    }

    /* ---------- no worker support at all ---------- */
    {
      const pool = createPool({ spawn: () => { throw new Error('no Worker here'); }, size: 2 });
      const r = await pool.run('anything', null);
      ok(r.ok === false && r.reason === 'unsupported', 'pool: a spawn failure degrades as "unsupported"', r.ok === false ? r.reason : '');
      ok(r.ok === false && r.degraded === true, 'pool: it never rejects — callers always get an outcome');
      pool.terminateAll();
    }

    /* ---------- terminateAll drains the queue instead of hanging ---------- */
    {
      const f = fakeSpawn(async (n, a) => { await sleep(30); return a; });
      const pool = createPool({ spawn: f.spawn, size: 1 });
      const p1 = pool.run('a', 1);
      const p2 = pool.run('b', 2);
      pool.terminateAll();
      const [r1, r2] = await Promise.all([p1, p2]);
      ok(r1.ok === false && r2.ok === false, 'pool: terminateAll settles queued tasks rather than leaving them pending');
      pool.terminateAll();
    }

    /* ---------- sizing ---------- */
    const size = recommendedPoolSize();
    ok(size >= 1 && size <= 4, 'pool: the recommended size is bounded to 1..4', size);

    assertClean('test20');
  });
});
