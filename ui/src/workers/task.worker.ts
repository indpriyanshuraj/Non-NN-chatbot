// aira · src/workers/task.worker.ts
// The worker side. Everything here must be PURE and self-contained: a worker has
// no DOM, no app state, and nothing it computes can reach back into the UI except
// through the value it returns.

import * as Comlink from 'comlink';
import { WordMath } from '../engine/wordmath.js';
import { evalMath } from '../tools/mathlib.js';

const api = {
  /** Word problems are the heaviest pure computation in the engine. */
  solveWordProblem(text: string) { return WordMath.trySolve(String(text || '')); },

  /** Arithmetic evaluation, for long expressions that would block a frame. */
  evaluate(expr: string) { return evalMath(String(expr || '')); },

  ping() { return 'pong'; },

  /**
   * Burn CPU for `ms`. This exists so the pool's timeout path can be exercised
   * against a REAL wedged worker rather than a mock that pretends to hang.
   */
  busy(ms: number) { const until = Date.now() + ms; while (Date.now() < until) { /* spin */ } return ms; },
};

Comlink.expose(api);
