// aira · src/plugins/registry.ts
// Plugin / capability registry.
//
// Optional libraries (markdown, sanitizer, syntax highlighting, the math engine,
// the POS tagger, speech) are declared here once, with their source, the global
// they define, what they provide, and what happens without them. Nothing is
// loaded until it is needed; each plugin can be switched off in Settings, and
// the app degrades to its built-in fallback instead of breaking.
//
// Everything that used to be a scattered `typeof X !== 'undefined'` check now
// asks this module instead.
//
// APP PLUGINS (this file): libraries the app itself uses to render and reason —
// markdown, sanitizer, highlighter, math engine, POS tagger, speech. They load
// automatically when enabled and are toggled in Settings → App plugins.
//
// PLUGINS (./tools): capability packs installed from a catalog, MCP-style —
// they contribute *tools* to the registry, each function individually
// allow/deny-able, and they live in Settings → Plugins.

import { state } from '../state.js';
import { asset } from '../lib/base.js';
import { loadIntegrity, sriFor } from './integrity.js';
import { isDeleted } from '../app/lifecycle.js';

export type PluginKind = 'markdown' | 'sanitize' | 'highlight' | 'math' | 'pos' | 'speech';
/* Which family a library belongs to, and therefore whether the user ever sees it:
     core      — part of the app; always on, not listed, not switchable
     component — user-visible and installable (see the Components section)
     engine    — an engine/tool dependency (the local models, maths). Always loaded,
                 never user-facing: it is not customisation, it is machinery. */
export type LibraryFamily = 'core' | 'component' | 'engine';
export type PluginFamily = 'app';
export type PluginStatus = 'off' | 'idle' | 'loading' | 'ready' | 'failed';

export type PluginDef = {
  name: string;
  family?: PluginFamily;      // 'app' — the other family is the tool marketplace
  title: string;
  kind: PluginKind;
  global: string | null;      // window global the library defines (null = native API)
  js?: string;
  css?: string;
  provides: string[];         // capability keys satisfied when ready
  fallback: string;           // what the app does without it
  defaultOn: boolean;
  needsNetwork?: boolean;     // true → enabling it reaches the network
  bundled?: boolean;          // true → shipped by our own build as one file, SRI-checked
  family?: LibraryFamily;     // core | component | engine (see above)
};

/* Plugins are bundled by OUR build into /plugins/<name>.js — one file each, so the
   "backend" stays divisible and every payload carries its own integrity hash. The
   browser enforces that hash natively via the <script integrity> attribute. */
const P = (name: string) => asset('/plugins/' + name + '.js');

export const PLUGINS: PluginDef[] = [
  {
    name: 'markdown', title: 'Markdown renderer', kind: 'markdown', global: 'marked',
    js: P('markdown'),
    provides: ['md.marked'], fallback: 'built-in markdown subset', defaultOn: true, needsNetwork: false, bundled: true, family: 'core',
  },
  {
    name: 'sanitize', title: 'HTML sanitizer', kind: 'sanitize', global: 'DOMPurify',
    js: P('sanitize'),
    provides: ['md.sanitize'], fallback: 'built-in allow-list sanitizer', defaultOn: true, needsNetwork: false, bundled: true, family: 'core',
  },
  {
    name: 'highlight', title: 'Syntax highlighting', kind: 'highlight', global: 'hljs',
    js: P('highlight'),
    css: asset('/plugins/highlight.css'),
    provides: ['code.highlight'], fallback: 'plain code blocks', defaultOn: true, needsNetwork: false, bundled: true, family: 'component',
  },
  {
    name: 'math', title: 'Math engine (mathjs)', kind: 'math', global: 'math',
    js: P('math'),
    provides: ['math.eval', 'math.units'], fallback: 'built-in evaluator + unit table', defaultOn: true, needsNetwork: false, bundled: true, family: 'engine',
  },
  {
    name: 'pos', title: 'POS tagger (compromise)', kind: 'pos', global: 'nlp',
    js: P('pos'),
    provides: ['pos.compromise'], fallback: 'built-in lexicon tagger', defaultOn: true, needsNetwork: false, bundled: true, family: 'engine',
  },
  {
    name: 'speech', title: 'Speech (microphone + read aloud)', kind: 'speech', global: null,
    provides: ['speech.stt', 'speech.tts'], fallback: 'voice controls hidden', defaultOn: true, needsNetwork: false, family: 'core',
  },
];

const status: Record<string, PluginStatus> = {};
const pending: Record<string, Promise<boolean>> = {};
const listeners = new Set<(name: string, s: PluginStatus) => void>();

for (const p of PLUGINS) status[p.name] = 'idle';

export const pluginDef = (name: string) => PLUGINS.find(p => p.name === name) || null;

function setStatus(name: string, s: PluginStatus) {
  status[name] = s;
  for (const fn of listeners) { try { fn(name, s); } catch (e) { } }
}
export function onPluginStatus(fn: (name: string, s: PluginStatus) => void) { listeners.add(fn); return () => listeners.delete(fn); }
export const pluginState = (name: string): PluginStatus => status[name] || 'off';

/* ---------- enable / disable (persisted in settings.plugins) ---------- */
export function isEnabled(name: string): boolean {
  /* A DELETED plugin is not enabled, whatever the toggle says — its payload is gone and
     loading it would 404. The catalog id for a library is `lib-<name>`. */
  if (isDeleted('lib-' + name)) return false;
  const map = (state && state.settings && (state.settings as any).plugins) || {};
  const def = pluginDef(name);
  if (!def) return false;
  return typeof map[name] === 'boolean' ? map[name] : def.defaultOn;
}
export function setEnabled(name: string, on: boolean) {
  const s: any = state.settings;
  s.plugins = Object.assign({}, s.plugins || {});
  s.plugins[name] = !!on;
  if (on) ensurePlugin(name);
  else setStatus(name, 'off');
}

/* ---------- the global a plugin provides (only when ready + enabled) ---------- */
export function pluginGlobal(name: string): any {
  if (!isEnabled(name) || status[name] !== 'ready') return undefined;
  const def = pluginDef(name);
  if (!def || !def.global) return undefined;
  return (globalThis as any)[def.global];
}
export const pluginReady = (name: string) => isEnabled(name) && status[name] === 'ready';

/* ---------- loader ---------- */
const LOAD_TIMEOUT_MS = 10000;
/* The browser verifies `integrity` itself: a payload whose hash does not match is
   never executed, and the script fires onerror. We just supply the attribute. */
function injectScript(src: string, integrity: string) {
  return new Promise<boolean>(resolve => {
    let done = false;
    const finish = (okv: boolean) => { if (done) return; done = true; clearTimeout(t); resolve(okv); };
    // a hung fetch must not leave a plugin stuck on "loading" forever
    const t = setTimeout(() => finish(false), LOAD_TIMEOUT_MS);
    const s = document.createElement('script');
    s.src = src; s.async = true; s.dataset.talvaarPlugin = '1';
    if (integrity) {
      s.integrity = integrity;
      if (!src.startsWith(location.origin)) s.crossOrigin = 'anonymous';
    }
    s.onload = () => finish(true);
    s.onerror = () => finish(false);
    document.head.appendChild(s);
  });
}
function injectCss(href: string, integrity: string) {
  if (document.querySelector('link[data-talvaar-plugin][href="' + href + '"]')) return;
  const l = document.createElement('link');
  l.rel = 'stylesheet'; l.href = href; l.dataset.talvaarPlugin = '1';
  if (integrity) { l.integrity = integrity; if (!href.startsWith(location.origin)) l.crossOrigin = 'anonymous'; }
  document.head.appendChild(l);
}

export function ensurePlugin(name: string): Promise<boolean> {
  const def = pluginDef(name);
  if (!def) return Promise.resolve(false);
  if (!isEnabled(name)) { setStatus(name, 'off'); return Promise.resolve(false); }

  // native plugin (speech) — ready when the browser exposes the API
  if (!def.js) {
    const g: any = globalThis as any;
    const okNative = name === 'speech'
      ? !!(g.SpeechRecognition || g.webkitSpeechRecognition || g.speechSynthesis)
      : true;
    setStatus(name, okNative ? 'ready' : 'failed');
    return Promise.resolve(okNative);
  }

  if (def.global && (globalThis as any)[def.global]) { setStatus(name, 'ready'); return Promise.resolve(true); }
  if (pending[name]) return pending[name];

  setStatus(name, 'loading');
  pending[name] = loadIntegrity().then(() => {
    if (def.css) injectCss(def.css, sriFor(def.css));
    return injectScript(def.js as string, sriFor(def.js as string));
  })
    .then(ok => {
      const good = ok && !!(!def.global || (globalThis as any)[def.global]);
      setStatus(name, good ? 'ready' : 'failed');
      delete pending[name];
      return good;
    })
    .catch(() => { setStatus(name, 'failed'); delete pending[name]; return false; });
  return pending[name];
}

export const ensurePlugins = (names: string[]) => Promise.all(names.map(ensurePlugin));

/* Load every enabled plugin. Called at boot; not awaited, so first paint never
   waits on the network — the app renders with fallbacks and upgrades when the
   plugins land. */
export function loadDefaults(): Promise<boolean[]> {
  return ensurePlugins(PLUGINS.filter(p => isEnabled(p.name)).map(p => p.name));
}

/* ---------- introspection (settings + API) ---------- */
export function pluginInfo() {
  return PLUGINS.map(p => ({
    name: p.name, title: p.title, kind: p.kind,
    family: p.family || 'core',
    enabled: isEnabled(p.name), status: pluginState(p.name),
    provides: p.provides, fallback: p.fallback, needsNetwork: !!p.needsNetwork,
    bundled: !!(p as any).bundled, src: p.js || null,
  }));
}
export function pluginCapabilities(): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const p of PLUGINS) for (const c of p.provides) out[c] = pluginReady(p.name);
  return out;
}
