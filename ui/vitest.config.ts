// aira · vitest.config.ts
// Two projects, because the suites need genuinely different environments:
//   engine — plain Node, importing src/ directly (no harness bundle any more)
//   ui     — jsdom, booting the BUILT single-file artifact
// Splitting them also means a UI failure and an engine failure are reported as
// different things rather than one long log.
//
// NOTE: with `projects`, each project carries its OWN test options — the root
// `test.testTimeout` is not inherited, which is why it is set in both.

import { defineConfig } from 'vitest/config';

/* The UI suites boot a jsdom window and wait on the engine, so 5s is far too
   short: a single boot can take seconds under load. */
const TIMEOUT = 60_000;

export default defineConfig({
  test: {
    /* Each UI suite boots a ~600 KB jsdom document and waits on the engine, so
       running a dozen of them in parallel on a two-core box makes timers drift and
       produces failures that vanish when a suite is run alone. Bounding the workers
       costs a little wall time and removes a whole class of false failure. */
    maxWorkers: 2,
    minWorkers: 1,
    projects: [
      {
        test: {
          name: 'engine',
          environment: 'node',
          include: ['tests/engine/**/*.test.ts'],
          setupFiles: ['tests/setup-engine.ts'],
          testTimeout: TIMEOUT,
          hookTimeout: TIMEOUT,
        },
      },
      {
        test: {
          name: 'ui',
          environment: 'jsdom',
          include: ['tests/ui/**/*.test.ts'],
          testTimeout: TIMEOUT,
          hookTimeout: TIMEOUT,
          /* Sequentially, and with the box to itself. Each UI suite boots a ~600 KB
             jsdom document and some run PBKDF2 (150k iterations) for the lock round
             trip; run several at once on two cores and their timers drift, which
             showed up as a different suite failing on each run — a false failure,
             not a regression. The engine project still runs in parallel. */
          fileParallelism: false,
        },
      },
    ],
  },
});
