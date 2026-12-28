// aira · vite.config.ts
// Phase 1: the DEV server. The production build still runs through build.mjs until
// Phase 2 flips it, and both read the same index.html — which is why index.html
// points at the real sources (/src/main.ts, /src/styles.css) and each pipeline
// rewrites those references to its own hashed output.

import { defineConfig } from 'vite';
import { readFileSync } from 'node:fs';
import { htmlPlugin } from './plugins/html.js';
import { integrityPlugin } from './plugins/integrity.js';
import { appShellPlugin } from './plugins/app-shell.js';
import { libraryBundlesPlugin } from './plugins/bundles.js';
import { VitePWA } from 'vite-plugin-pwa';

const cfg = JSON.parse(readFileSync(new URL('./config/app.config.json', import.meta.url), 'utf8'));

/* Flags override the config, so CI can rebrand or re-root without editing it. */
const APP_NAME = process.env.APP_NAME || cfg.name;
const APP_SHORT = process.env.APP_SHORT || cfg.shortName;
const ROOT_BASE = (process.env.BASE ?? cfg.base ?? '').replace(/\/+$/, '');   // '' | '/repo'

/* Each optional library is its own entry, so it stays a separate file the runtime
   loader can fetch and integrity-check independently of the app bundle. */
const PLUGIN_ENTRIES: Record<string, string> = {
  markdown: 'src/plugins/entries/markdown.ts',
  sanitize: 'src/plugins/entries/sanitize.ts',
  highlight: 'src/plugins/entries/highlight.ts',
  math: 'src/plugins/entries/math.ts',
  pos: 'src/plugins/entries/pos.ts',
};

export default defineConfig({
  // Vite wants a trailing slash; the runtime wants none. One value, two shapes.
  base: ROOT_BASE ? ROOT_BASE + '/' : '/',

  define: {
    __TV_BASE__: JSON.stringify(ROOT_BASE),
    __APP_NAME__: JSON.stringify(APP_NAME),
    __APP_SHORT__: JSON.stringify(APP_SHORT),
  },

  plugins: [
    // 1. the optional libraries, as separate IIFE files (must run first, so the
    //    worker's precache list and the integrity pass both see them)
    libraryBundlesPlugin({
      entries: PLUGIN_ENTRIES,
      copy: [{ from: 'node_modules/highlight.js/styles/github-dark.min.css', to: 'plugins/highlight.css' }],
    }),
    // 2. compose the document from partials, then fill in the identity placeholders
    htmlPlugin({
      base: ROOT_BASE,
      app: {
        name: APP_NAME, shortName: APP_SHORT,
        title: APP_NAME + ' — a chatbot that runs entirely in your browser',
        description: cfg.description, locale: cfg.locale,
      },
    }),
    // 3. the manifest, the worker and a build report — from the emitted file list
    appShellPlugin({ base: ROOT_BASE, appName: APP_NAME, version: cfg.version }),
    // 4. the PWA: Workbox builds the worker from src/sw.ts (injectManifest) and
    //    generates the web manifest from the same config. registerType 'prompt'
    //    means an update WAITS for the user instead of taking over mid-sentence.
    VitePWA({
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.ts',
      registerType: 'prompt',
      injectRegister: false,               // src/app/pwa.ts registers it explicitly
      manifestFilename: 'manifest.webmanifest',
      manifest: {
        name: APP_NAME, short_name: APP_SHORT, description: cfg.description,
        lang: cfg.lang, dir: 'ltr',
        start_url: (ROOT_BASE || '') + '/', scope: (ROOT_BASE || '') + '/',
        display: cfg.display, orientation: cfg.orientation,
        background_color: cfg.backgroundColor, theme_color: cfg.themeColor,
        // generated from public/icons/logo.svg — see pwa-assets.config.ts
        /* Phase I: a clearly-marked PLACEHOLDER, so the richer install UI can be
           exercised before real screenshots exist. Replace these files, not this entry. */
        screenshots: [
          { src: `${ROOT_BASE}/screenshots/placeholder-wide.png`, sizes: '1280x720', type: 'image/png', form_factor: 'wide', label: 'PLACEHOLDER — not a real screenshot' },
          { src: `${ROOT_BASE}/screenshots/placeholder-narrow.png`, sizes: '720x1280', type: 'image/png', label: 'PLACEHOLDER — not a real screenshot' },
        ],
        icons: [
          { src: `${ROOT_BASE}/icons/pwa-192x192.png`, sizes: '192x192', type: 'image/png' },
          { src: `${ROOT_BASE}/icons/pwa-512x512.png`, sizes: '512x512', type: 'image/png' },
          { src: `${ROOT_BASE}/icons/maskable-icon-512x512.png`, sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      injectManifest: { globPatterns: ['**/*.{js,css,html,json,svg,png,webmanifest}'] },
      devOptions: { enabled: false },
    }),
    // 5. hash everything and annotate the HTML (runs last, so it sees it all)
    integrityPlugin({ base: ROOT_BASE }),
  ],

  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2020',
    minify: 'oxc',                 // Vite 8's rolldown default, stated explicitly
    cssMinify: 'lightningcss',
    rolldownOptions: {
      input: { index: 'index.html' },
      output: {
        // plugin entries keep STABLE filenames (the loader asks for /plugins/<name>.js);
        // everything else is content-hashed.
        entryFileNames: (chunk: any) =>
          chunk.name === 'index' ? 'assets/app.[hash].js' : 'assets/[name].[hash].js',
        chunkFileNames: 'assets/[name].[hash].js',
        assetFileNames: 'assets/[name].[hash][extname]',
      },
    },
  },

  server: { port: 5173, open: false },
});
