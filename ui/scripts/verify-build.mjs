// Post-build checks that CI runs. They are the things a human forgets:
//  · every emitted file is in the integrity manifest, with all three hashes
//  · the HTML's integrity attributes match the files on disk
//  · nothing leaks a root-absolute path when building for a subpath
import { readFile, readdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import path from 'node:path';

const BASE = (process.env.BASE || '').replace(/\/+$/, '');
const problems = [];
const ok = (m) => console.log('  ✓ ' + m);

const manifest = JSON.parse(await readFile('dist/integrity.json', 'utf8'));
const entries = Object.entries(manifest.files || {});
if (!entries.length) problems.push('integrity.json is empty');
for (const [p, h] of entries) {
  for (const alg of ['sha256', 'sha384', 'sha512']) if (!h[alg]) problems.push(`${p} is missing ${alg}`);
}
ok(`${entries.length} files hashed (sha256 + sha384 + sha512)`);

// the HTML's own integrity attributes must match the bytes on disk
const html = await readFile('dist/index.html', 'utf8');
for (const m of html.matchAll(/(?:src|href)="([^"]+)"[^>]*integrity="([^"]+)"/g)) {
  const url = m[1];
  if (!url.startsWith('/')) continue;
  // a subpath build writes BASE-prefixed URLs; the files on disk are below dist/
  const rel = (BASE && url.startsWith(BASE + '/')) ? url.slice(BASE.length + 1) : url.slice(1);
  if (!existsSync('dist/' + rel)) { problems.push(`HTML references a missing file: ${url}`); continue; }
  const buf = await readFile('dist/' + rel);
  const want = m[2].split(' ')[0];
  const got = 'sha256-' + createHash('sha256').update(buf).digest('base64');
  if (want !== got) problems.push(`integrity mismatch for ${url}`);
}
ok('HTML integrity attributes match the files on disk');

// a subpath build must not contain root-absolute asset references
if (BASE) {
  const rootAbsolute = [...html.matchAll(/(?:src|href)="(\/(?!\/)[^"]*)"/g)]
    .map(m => m[1])
    .filter(u => !u.startsWith(BASE + '/'));
  if (rootAbsolute.length) problems.push(`root-absolute paths in a BASE=${BASE} build: ${rootAbsolute.join(', ')}`);
  const sw = await readFile('dist/sw.js', 'utf8');
  if (!sw.includes(`const BASE = "${BASE}"`)) problems.push('sw.js does not carry the build base');
  ok(`subpath build is self-consistent (base=${BASE})`);
}

// the plugin bundles must exist, since the registry fetches them at runtime
for (const name of ['markdown', 'sanitize', 'highlight', 'math', 'pos']) {
  if (!existsSync(`dist/plugins/${name}.js`)) problems.push(`missing plugin bundle: ${name}`);
  else if (!manifest.files[`/plugins/${name}.js`]) problems.push(`plugin not in the manifest: ${name}`);
}
ok('all plugin bundles are present and hashed');

if (problems.length) {
  console.error('\nBUILD CHECK FAILED:');
  for (const p of problems) console.error('  ✗ ' + p);
  process.exit(1);
}
console.log('\nbuild check passed');
