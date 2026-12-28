// aira · plugins/bundles.ts
// The optional libraries, bundled as separate IIFE files.
//
// Two things force this to be its own pass rather than part of Vite's entry list:
//
//   1. FORMAT. The app must stay an ES module (the HTML loads it as one), but a
//      plugin is injected at runtime as a classic `<script src>`, so it must be
//      IIFE. One Vite build has one output format — so the plugins get their own.
//   2. DIVISIBILITY. These are the pieces a plugin can be swapped or dropped from
//      without rebuilding the app. Keeping them a separate pass keeps that true.
//
// Emitting them into the bundle (rather than writing files afterwards) means the
// integrity pass and the worker's precache list both see them automatically.

import { rolldown } from 'rolldown';
import { readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';

export type BundlesOptions = {
  entries: Record<string, string>;                    // name → entry module
  copy?: { from: string; to: string }[];              // static assets shipped with a plugin
};

export function libraryBundlesPlugin(opts: BundlesOptions) {
  return {
    name: 'aira-library-bundles',
    async generateBundle() {
      for (const [name, entry] of Object.entries(opts.entries)) {
        const b = await rolldown({ input: entry, cwd: process.cwd(), platform: 'browser', logLevel: 'silent' });
        const { output } = await b.generate({ format: 'iife', minify: true, codeSplitting: false });
        await b.close();
        const chunk = output.find((o: any) => o.type === 'chunk');
        this.emitFile({ type: 'asset', fileName: `plugins/${name}.js`, source: chunk.code });
      }
      for (const a of opts.copy || []) {
        if (!existsSync(a.from)) continue;
        this.emitFile({ type: 'asset', fileName: a.to, source: await readFile(a.from) });
      }
    },
  };
}
