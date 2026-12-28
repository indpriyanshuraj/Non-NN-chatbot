// aira · scripts/build-standalone.mjs
// The single-file build: dist/ folded into one .html.
//
// Deliberately UNMINIFIED — it is the "here is the whole app in one readable file"
// artifact, and the test suites extract the boot function from it by name.
//
// It reads the ALREADY-BUILT dist/, so it inherits the config-driven title, the
// base path and the partials, and it inlines through the shared PostHTML AST
// helpers rather than string surgery.
import { rolldown } from 'rolldown';
import { readFile, writeFile, readdir } from 'node:fs/promises';
import { inlineDocument } from '../plugins/html-ast.mjs';

const dist = 'dist';
/* This build does not run Vite's plugin pipeline, so Vite's virtual modules have to
   be stubbed. Without this the import survived as a bare identifier and threw
   "virtual_pwa_register is not defined" at boot — which broke the single file. */
const stubVirtual = {
  name: 'stub-virtual-modules',
  resolveId(id) {
    if (id === 'virtual:pwa-register') return '\0virtual-pwa-register';
    return null;
  },
  load(id) {
    if (id === '\0virtual-pwa-register') {
      // a service worker cannot register from a single file anyway
      return 'export function registerSW() { return async () => {}; }';
    }
    return null;
  },
};

/* CSS imports (KaTeX, app styles) are bundled by Vite for the normal build; the
   single-file build inlines the built CSS separately, so stub them out here. */
const stubCss = {
  name: 'stub-css',
  resolveId(id) { return id.endsWith('.css') ? '\0css:' + id.replace(/\.css$/i, '.js') : null; },
  load(id) { return id.startsWith('\0css:') ? 'export default {};' : null; },
};

const b = await rolldown({
  input: 'src/main.ts', cwd: process.cwd(), platform: 'browser', logLevel: 'silent',
  plugins: [stubVirtual, stubCss],
});
const { output } = await b.generate({ format: 'iife', minify: false, codeSplitting: false });
await b.close();
const js = output.find(o => o.type === 'chunk').code;

const assets = await readdir(`${dist}/assets`);
// the stylesheet is whatever the build named it (Vite names it after the entry),
// so match on the extension rather than the stem.
const cssFile = assets.find(f => /\.css$/.test(f));
const css = cssFile ? await readFile(`${dist}/assets/${cssFile}`, 'utf8') : '';

const html = await readFile(`${dist}/index.html`, 'utf8');
const standalone = await inlineDocument(html, { css, js, dropPwaTags: true });
await writeFile(`${dist}/aira-standalone.html`, standalone);
console.log(`[aira] single-file build → dist/aira-standalone.html (${(standalone.length / 1024).toFixed(0)} KB)`);
