// aira · src/api/handlers/tools.ts
// tools.* — the registry view and the one entry point that actually runs a tool.
// Kept separate from local.ts so the dispatcher stays a dispatcher.

import { state } from '../../state.js';
import { runOffThread } from '../../workers/index.js';
import { WordMath } from '../../engine/wordmath.js';
import { execTool } from '../../ui/atpopup.js';
import { runWebTool } from '../../tools/web.js';
import { isFunctionAllowed, toolPermission } from '../../plugins/tools/manager.js';
import { chunkText } from '../../rag/chunk.js';
import { rank } from '../../rag/rank.js';
import { ERR } from '../contract.js';
import { detectCapabilities, getTool, listTools } from '../tools.js';
import { isOnline } from '../../net/fetch.js';
import { netEnabled } from '../../net/fetch.js';
import { CATALOG } from '../../plugins/tools/catalog.js';

/* A reason the user can read, rather than a capability name. The manifest DECLARES
   requiresOnline; we do not infer it from the fact that a fetch happened to fail. */
const pluginNeedsOnline = (id?: string) => { const m = id && CATALOG.find(e => e.id === id); return !!(m && m.requiresOnline); };
function explainMissing(t: any, perm: any): string[] {
  const missing: string[] = t.missing.slice();
  if (!perm.core && !perm.installed) missing.push('plugin:' + perm.plugin);
  else if (!perm.allowed) missing.push('permission');
  const needsNet = pluginNeedsOnline(perm.plugin) || (t.capabilities || []).includes('net.web');
  if (needsNet) {
    /* replace the raw capability with a plain reason */
    const i = missing.indexOf('net.web');
    if (i >= 0) missing.splice(i, 1);
    if (!isOnline()) missing.push('offline');
    else if (!netEnabled()) missing.push('web-off');
    else if (i >= 0) missing.push('net.web');
  }
  return missing;
}

/* ---------- which tools can be invoked directly through tools.call ---------- */
type ToolResult = { name: string; input?: string; output: string; actions?: any[]; rerun?: string };

const TOOL_IMPL: Record<string, (args: any, ctx: any) => Promise<ToolResult> | ToolResult> = {};

// command tools reuse the same executor the composer uses
for (const t of ['help', 'math', 'calc', 'sha1', 'sha256', 'sha384', 'sha512', 'hash', 'totp', 'aes', 'zip', 'unzip']) {
  TOOL_IMPL[t] = async (args, ctx) => {
    const order: Record<string, string[]> = {
      math: ['expr'], calc: ['expr'], hash: ['algo', 'text'],
      totp: ['secret', 'digits', 'period'], aes: ['mode', 'key', 'text'],
      zip: ['name'], sha1: ['text'], sha256: ['text'], sha384: ['text'], sha512: ['text'],
    };
    const def = getTool(t);
    const cmd = (def && def.command) || '/' + t;
    const keys = order[t] || (def ? def.params.map(p => p.name) : []);
    const rest = keys.map(k => (args && args[k] != null ? String(args[k]) : '')).filter(Boolean).join(' ');
    const out = await execTool(cmd, rest, { attachments: (ctx && ctx.attachments) || [], id: 'api' });
    if (!out) throw Object.assign(new Error('tool produced no result'), { code: ERR.INTERNAL });
    return out as ToolResult;
  };
}

// web + coding tools live in tools/web.ts; the manifest names dispatch here
for (const t of ['lookup_encyclopedia', 'lookup_dictionary', 'search_instant_answer', 'get_weather_forecast',
  'calc_solar_times', 'lookup_geopolitics', 'convert_currency', 'search_research', 'search_books',
  'lookup_python_package', 'text_diff', 'text_patch']) {
  TOOL_IMPL[t] = async (args) => {
    const r = await runWebTool(t, args || {});
    if (!r) throw Object.assign(new Error('tool produced no result'), { code: ERR.INTERNAL });
    return r as any;
  };
}

TOOL_IMPL['web-lookup'] = async (args) => {
  const { ensureConsent } = await import('../../ui/consent.js');
  if (!(await ensureConsent())) throw Object.assign(new Error('web lookups are switched off'), { code: ERR.UNAVAILABLE });
  const { tryWebLookup } = await import('../../tools/web.js');
  const r = await tryWebLookup(String((args && (args.query || args.q)) || ''));
  if (!r) throw new Error('nothing to look up');
  return r as any;
};

TOOL_IMPL['word-problem'] = async (args) => {
  const text = String(args.text || '');

  /* Word-problem solving is the heaviest pure computation in the engine, so it runs
     off the main thread when it can. If the pool is off, unsupported, or the task
     overran, the same code runs inline — the result is identical, only the thread
     differs. `degraded` is reported in the trace rather than hidden. */
  let r: any = null;
  let degraded: string | null = null;
  const useWorkers = !state.settings || (state.settings as any).workers !== false;
  if (useWorkers) {
    const off = await runOffThread('solveWordProblem', text);
    if (off.ok) r = off.value;
    else degraded = off.reason + (off.message ? ' · ' + off.message : '');
  }
  if (r == null) r = (WordMath as any).trySolve(text);      // the always-available path

  if (!r) return { name: 'word-problem', input: text, output: 'Could not read a calculation from that.' };
  if (r.outcome === 'clarification_required') return { name: 'word-problem', input: text, output: '**One clarification needed:** ' + r.clarify };
  return {
    name: 'word-problem', input: text,
    output: (r.md || '') + (r.repr ? '\n\n`' + JSON.stringify(r.repr) + '`' : ''),
    ...(degraded ? { trace: 'solved inline (worker degraded: ' + degraded + ')' } : { trace: 'solved off the main thread' }),
  };
};

export const isCallable = (name: string) => Object.prototype.hasOwnProperty.call(TOOL_IMPL, name);


export const toolHandlers: Record<string, (p: any) => any> = {
  'tools.list': (p) => {
    const lvl = state.settings && state.settings.toolsUnlockLevel;
    const page = listTools({ maxUnlockLevel: lvl == null ? 2 : lvl, ...(p || {}), capabilities: detectCapabilities() });
    return {
      ...page,
      items: page.items.map(t => {
        const perm = toolPermission(t.name);
        const missing = explainMissing(t, perm);
        return { ...t, missing, available: missing.length === 0, callable: isCallable(t.name), permission: perm };
      }),
    };
  },

  'tools.get': (p) => {
    const t = getTool(p && p.name);
    if (!t) throw Object.assign(new Error('no such tool: ' + (p && p.name)), { code: ERR.NOT_FOUND });
    const caps = detectCapabilities();
    const perm = toolPermission(t.name);
    const missing = explainMissing({ ...t, missing: t.capabilities.filter(c => caps[c] === false) }, perm);
    return { ...t, available: missing.length === 0, missing, callable: isCallable(t.name), permission: perm };
  },

  'tools.call': async (p) => {
    const name = p && p.name;
    const impl = name && TOOL_IMPL[name];
    if (!impl) {
      const t = name && getTool(name);
      if (!t) throw Object.assign(new Error('no such tool: ' + name), { code: ERR.NOT_FOUND });
      throw Object.assign(new Error('"' + t.title + '" is driven from natural language, not called directly'), { code: ERR.UNAVAILABLE, data: { tool: name, hint: t.example || t.description } });
    }
    if (!isFunctionAllowed(name)) {
      throw Object.assign(new Error('this tool is switched off in Settings → Plugins'), { code: ERR.UNAVAILABLE, data: { tool: name, reason: 'permission' } });
    }
    const result: any = await impl(p.args || {}, p.ctx || {});

    // ---- retrieval envelope -------------------------------------------------
    // `snippet` (default) returns the top-k passages; `full` also returns the
    // bounded raw payload. Both are always present so a remote backend can
    // decide for itself — the UI just renders `output`.
    const ret = Object.assign({ mode: 'snippet', topK: 3, maxChars: 20000, chunk: 'plain', synthesize: true }, (p && p.retrieval) || {});
    const whole = String((result && (result.raw || result.output)) || '');
    const query = String((p && p.args && (p.args.query || p.args.q || p.args.text || p.args.word || p.args.city || p.args.country || p.args.package)) || '');
    const passages = whole
      ? rank(query, chunkText(whole, ret.chunk === 'structural' ? 'plain' : 'plain'), Math.max(1, Math.min(10, ret.topK)))
        .map(c => ({ text: c.text, score: Math.round(c.score * 1000) / 1000, heading: c.heading || null }))
      : [];
    const raw = ret.mode === 'full' ? whole.slice(0, ret.maxChars) : null;
    return {
      tool: name,
      result: Object.assign({}, result, {
        passages, raw,
        retrieval: { mode: ret.mode, topK: ret.topK, maxChars: ret.maxChars, synthesize: ret.synthesize, truncated: ret.mode === 'full' && whole.length > ret.maxChars },
      }),
    };
  },

};
