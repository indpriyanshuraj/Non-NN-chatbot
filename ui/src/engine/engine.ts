// aira · src/engine/engine.ts
// (auto-split from the single-file build; edit freely)

import { BOT_DEFAULTS, ELEMENTS, EL_BY_NAME, EL_BY_NUM, EL_BY_SYM, EXAMPLES, FACTS, Learned, SEED_ELEMENTS, addElementToTables, analyze, boostNote, fallbackAnswer, incapacityReply, learnElement, loadLearned, posTag, routeIntent, saveLearned, searchIndex, setDocs, splitCompound, splitIf, tagWords } from './analyze.js';
import { runCompound, runConditional, verifyAnswer } from './skills.js';
import { pluginReady } from '../plugins/registry.js';
import { isOnline } from '../net/fetch.js';

/* ============================================================
   ORCHESTRATOR — tokens -> probabilities -> skill -> stream-able md
   ============================================================ */
export const BotEngine = {
  setDocs, searchIndex, tagWords, analyze, posTag,
  facts: FACTS, elements: ELEMENTS, learned: Learned,
  defaults: BOT_DEFAULTS, verifyAnswer,
  learnElement,
    clearLearned() {
    Learned.facts = []; Learned.elements = []; saveLearned();
    ELEMENTS.length = 0; ELEMENTS.push.apply(ELEMENTS, SEED_ELEMENTS);
    for (const k of Object.keys(EL_BY_SYM)) delete EL_BY_SYM[k];
    for (const k of Object.keys(EL_BY_NAME)) delete EL_BY_NAME[k];
    for (const k of Object.keys(EL_BY_NUM)) delete EL_BY_NUM[k];
    ELEMENTS.forEach(addElementToTables);
    return Learned.facts.length;
  },
  learnElement,
  learnedCount() { return { facts: Learned.facts.length, elements: Learned.elements.length }; },
  examplesCount() { return EXAMPLES.length; },

  async answer(text, ctx, depth) {
    ctx = ctx || {};
    depth = depth || 0;
    const P = Object.assign({}, BOT_DEFAULTS, ctx.params || {});
    const a = analyze(text);
    a.attachments = ctx.attachments || [];
    const route = routeIntent(a, ctx, P);
    // compound / conditional (top-level only)
    if (!depth && a.raw.split(/\s+/).length >= 4) {
      const ifParts = splitIf(a.raw);
      if (ifParts) return withRoute(await runConditional(ifParts[0], ifParts[1], ctx, P, a), route);
      const parts = splitCompound(a.raw);
      if (parts && parts.every(p => p.split(/\s+/).length >= 2) && !/^(?:what|who|why|how|when|where)\b/i.test(a.raw)) {
        return withRoute(await runCompound(parts, ctx, P, a), route);
      }
    }
    const best = route.ranked[0];
    let res = null;
    if (best && best.skill && (best.score >= 0.38 || best.regex >= 0.55)) {
      try {
        res = await best.skill.run(a, ctx, P);
      } catch (e) { res = null; }
    }
    if (!res && best && best.score >= 0.4) {
      for (const cand of route.ranked.slice(1, 4)) {
        if (!cand.skill || (cand.score < 0.38 && cand.regex < 0.55)) continue;
        try { res = await cand.skill.run(a, ctx, P); if (res) break; } catch (e) { }
      }
    }
    /* Offline: do NOT reach for the network at all. Attempting it would only fail slowly
       and end in a generic answer, which reads as the assistant being broken rather than
       the device being offline. */
    const offline = !isOnline();
    if (!res && !offline) {
      // Web fallback — the ONLY network path in the engine, and it stays silent
      // unless the user has already consented (the explicit /web command is what
      // raises the consent prompt).
      try {
        const { tryWebLookup } = await import('../tools/web.js');
        const w = await tryWebLookup(a.raw);
        if (w) {
          res = {
            md: w.output, conf: 0.62, intent: 'web',
            sources: w.sources || [],
            trace: {
              provider: w.meta && w.meta.provider, url: w.meta && w.meta.url,
              status: w.meta && w.meta.status, ms: w.meta && w.meta.ms,
              cached: !!(w.meta && w.meta.cached), code: w.meta && w.meta.code,
            },
          };
        }
      } catch (e) { }
    }
    if (!res) {
      if (!a.keywords.length || (best && best.score < 0.12)) res = incapacityReply(a, ctx, P);
      else res = fallbackAnswer(a, ctx, P);
      /* Say WHY this is coming from local knowledge rather than leaving the person to
         guess whether the assistant simply had nothing. */
      if (offline && res && typeof res.md === 'string') {
        res.md = res.md + '\n\n<small class="offline-note">Offline — answering from local knowledge. Anything that needs the web is listed but disabled in Settings → Plugins.</small>';
      }
    }
    return withRoute(res, route);
  },
};

export function withRoute(res, route) {
  if (!route) return res;
  res.route = {
    probs: route.ranked.slice(0, 4).map(r => ({ i: r.intent, p: r.p, s: Math.round(r.score * 100) / 100 })),
    matched: route.matched ? { q: route.matched.t, sim: Math.round(route.matched.sim * 100), intent: route.matched.i } : null,
    tokens: route.tokens.slice(0, 8),
    shape: route.shape,
    engine: (pluginReady('pos') ? 'compromise' : 'builtin'),
    args: res.args || null,
    boostNote: route.boostNote || null,
    outcome: res.clarify ? 'clarification_required' : (res.intent === 'not-capable' ? 'unsupported' : (res.conf != null && res.conf < 0.18 ? 'insufficient-context' : 'answered')),
  };
  return res;
}
loadLearned();

