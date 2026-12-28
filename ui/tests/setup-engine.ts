// aira · tests/setup-engine.ts
// The engine is DOM-free by design, but a few modules touch browser globals at
// import time (state, storage). Providing minimal stubs here is why the engine
// suites no longer need a pre-built harness bundle — they import src/ directly.
import { webcrypto } from 'node:crypto';

const g: any = globalThis;

if (!g.crypto) { try { Object.defineProperty(g, 'crypto', { value: webcrypto, configurable: true }); } catch (e) { } }

g.document = g.document || { querySelector: () => ({ addEventListener() { }, classList: { toggle() { } } }) };
g.indexedDB = g.indexedDB || { open: () => { throw new Error('no indexedDB in the engine suite'); } };
g.requestAnimationFrame = g.requestAnimationFrame || ((f: any) => setTimeout(f, 0));
g.matchMedia = g.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
g.localStorage = g.localStorage || (() => {
  const m: Record<string, string> = {};
  return { getItem: (k: string) => (k in m ? m[k] : null), setItem: (k: string, v: any) => { m[k] = String(v); }, removeItem: (k: string) => { delete m[k]; } };
})();
g.navigator = g.navigator || { userAgent: 'node' };
