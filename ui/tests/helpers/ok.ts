// aira · tests/helpers/ok.ts
// The assertion collector.
//
// The suites were written to run EVERY check and report all failures, rather than
// aborting on the first one — which is more useful when a change breaks several
// things at once. `ok()` keeps that behaviour and still integrates with Vitest:
// it records, and `assertClean()` makes a single real assertion at the end whose
// message lists everything that failed.

import { expect } from 'vitest';

const failures: string[] = [];
let checks = 0;

export function ok(cond: any, name: string, extra?: any) {
  checks++;
  if (cond) return;
  failures.push(name + (extra === undefined ? '' : ' -> ' + String(extra).slice(0, 240)));
}

/** Reset between tests in the same file. */
export function resetOk() { failures.length = 0; checks = 0; }

export function assertClean(label: string) {
  const f = failures.splice(0, failures.length);
  const n = checks;
  checks = 0;
  // Log the count even on success: it is how we prove parity with the suites this
  // replaced, and it makes a suite that silently stopped asserting visible.
  if (f.length === 0) console.log(`  ${label}: ${n} checks passed`);
  expect(f, `${label}: ${f.length} of ${n} checks failed\n  ` + f.join('\n  ')).toEqual([]);
}

export const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));
