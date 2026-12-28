// aira · tests/helpers/ui.ts
// Shared scaffolding for the DOM suites: paths, WebCrypto, and the boot helper.
//
// The suites keep their own JSDOM construction (it varies slightly and is part of
// what they are testing), so this only supplies the pieces that were previously
// `require`d or redefined in every file.

import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { webcrypto } from 'node:crypto';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
export const webcryptoRef = webcrypto;
export const readStandalone = () => fs.readFileSync(path.join(ROOT, 'dist/aira-standalone.html'), 'utf8');
import { ok, assertClean, sleep, resetOk } from './ok.js';
export { ok, assertClean, sleep, resetOk };

/**
 * Wait for a condition instead of sleeping a fixed time.
 *
 * A fixed sleep is a bet that the work finishes in that window. Some of it here is
 * PBKDF2 (150k iterations) and AES, which is CPU-bound — and when the engine project
 * runs beside the ui project the box is shared, so the bet loses sometimes. That showed
 * up as a DIFFERENT suite failing on different runs: whichever one happened to lose the
 * race. Polling removes the bet entirely.
 */
export async function waitFor(cond: () => boolean, ms = 10000, step = 50): Promise<boolean> {
  const t0 = Date.now();
  for (;;) {
    try { if (cond()) return true; } catch (e) { /* not ready yet */ }
    if (Date.now() - t0 >= ms) return false;
    await sleep(step);
  }
}
