// aira · scripts/check-imports.mjs
// Find imports of names a module does not export.
//
// Why this exists: that mistake produces a MISLEADING failure. rolldown aborts the render
// and the only error surfaced is a downstream ENOENT from the integrity plugin reading
// dist/index.html — which it cannot, because the build never got that far. It cost real
// time three times. This turns it into one line naming the file and the name.
//
// It is a DEVELOPER tool, not a gate: it is deliberately simple and can produce a false
// positive for a name exported through a comma-separated declaration it cannot parse.
// Run it by hand when a build fails with no message.
//
// Usage: node scripts/check-imports.mjs
import { readFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';

function walk(dir, out = []) {
  for (const e of readdirSync(dir)) {
    const p = path.join(dir, e);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (p.endsWith('.ts')) out.push(p);
  }
  return out;
}

const files = walk('src');
const exported = new Map();
for (const f of files) {
  const s = readFileSync(f, 'utf8');
  const names = new Set();
  // `export const x = ...` and friends — the common form
  for (const m of s.matchAll(/export\s+(?:async\s+)?(?:function|const|let|class|type|interface)\s+([A-Za-z0-9_$]+)/g)) names.add(m[1]);
  // `export { a, b as c }`
  for (const m of s.matchAll(/export\s*\{([^}]*)\}/g)) {
    for (const part of m[1].split(',')) { const n = part.trim().split(/\s+as\s+/).pop().trim(); if (n) names.add(n); }
  }
  exported.set(f, names);
}

let bad = 0;
for (const f of files) {
  const s = readFileSync(f, 'utf8');
  for (const m of s.matchAll(/import\s*\{([^}]*)\}\s*from\s*'(\.[^']+)'/g)) {
    const target = path.join(path.dirname(f), m[2]).replace(/\.js$/, '.ts');
    if (!existsSync(target)) continue;
    const have = exported.get(target);
    if (!have) continue;
    for (const part of m[1].split(',')) {
      const raw = part.trim(); if (!raw) continue;
      const name = raw.split(/\s+as\s+/)[0].trim();
      if (name.startsWith('type ')) continue;
      if (!have.has(name)) { console.log('MISSING', name, 'in', target, '<-', f); bad++; }
    }
  }
}
console.log(bad ? bad + ' possible unresolved import(s) — check by hand' : 'all imports resolve');
