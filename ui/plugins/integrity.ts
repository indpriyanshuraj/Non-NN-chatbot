// aira · plugins/integrity.ts
// Subresource Integrity, generated rather than maintained.
//
// Runs in `closeBundle` — the LAST hook, after vite-plugin-pwa has written the
// service worker. That timing is the point, twice over:
//   · hashing `chunk.code` in `generateBundle` is subtly wrong, because Vite may
//     still adjust what lands on disk, so the hash in the HTML would not match the
//     bytes the browser receives — a silent SRI failure;
//   · running before the worker is written meant sw.js was missing from the
//     manifest entirely.
// Reading the written files means the hash is correct BY CONSTRUCTION.
//
//   1. hash every written file with sha256 + sha384 + sha512
//   2. annotate the HTML tags that reference them — on the PostHTML AST
//   3. write integrity.json, which the runtime plugin loader reads

import { createHash } from 'node:crypto';
import { readFile, writeFile, readdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { injectIntegrity } from './html-ast.mjs';

const b64 = (buf: Buffer, alg: string) => createHash(alg).update(buf).digest('base64');
export const sriOf = (h: any) => [`sha256-${h.sha256}`, `sha384-${h.sha384}`, `sha512-${h.sha512}`].join(' ');

async function walk(dir: string, base = ''): Promise<string[]> {
  const out: string[] = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const rel = base ? base + '/' + entry.name : entry.name;
    if (entry.isDirectory()) out.push(...await walk(path.join(dir, entry.name), rel));
    else out.push(rel);
  }
  return out;
}

export function integrityPlugin(opts: { base?: string; outDir?: string } = {}) {
  const base = (opts.base || '').replace(/\/+$/, '');
  const strip = (url: string) => (base && url.startsWith(base + '/') ? url.slice(base.length) : url);
  const outDir = opts.outDir || 'dist';

  return {
    name: 'aira-integrity',
    enforce: 'post' as const,
    async closeBundle() {
      const files: Record<string, any> = {};
      const all = await walk(outDir);

      for (const rel of all) {
        if (rel === 'integrity.json') continue;          // cannot hash itself
        if (/\.map$/.test(rel)) continue;                // source maps are not referenced
        const buf = await readFile(path.join(outDir, rel));
        files['/' + rel] = {
          bytes: buf.length,
          sha256: b64(buf, 'sha256'), sha384: b64(buf, 'sha384'), sha512: b64(buf, 'sha512'),
        };
      }

      const htmlPath = path.join(outDir, 'index.html');
      const html = await readFile(htmlPath, 'utf8');
      const annotated = await injectIntegrity(html, (url) => {
        const key = strip(url);
        return files[key] ? sriOf(files[key]) : null;
      });
      if (annotated !== html) await writeFile(htmlPath, annotated);

      await writeFile(path.join(outDir, 'integrity.json'), JSON.stringify({ base, files }, null, 2));
      console.log(`[aira] integrity → ${Object.keys(files).length} files hashed (sha256+sha384+sha512)`);
    },
  };
}
