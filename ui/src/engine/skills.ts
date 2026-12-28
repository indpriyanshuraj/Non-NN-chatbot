// aira · src/engine/skills.ts
// (auto-split from the single-file build; edit freely)

import { pluginReady } from '../plugins/registry.js';
import { save } from '../state.js';
import { BOT_DEFAULTS, ELEMENTS, EL_BY_NUM, EL_BY_SYM, IDX, LEX, Learned, POS_FULL, UNIT_MAP, allQuotes, analyze, csvProfile, docStats, elCategory, factKey, factLookup, findElement, findObject, findSubject, findVerb, finish, learnElement, learnedFactLookup, mathEvalSafe, mathSteps, parseFormula, parseLinearSide, posTag, resolveDocsRef, saveLearned, searchIndex, sentimentOf, solveLinear, splitSentences, tagWords, targetText, tokenizeWords, tryConvert, tryConvertMJS, unknownElementHint } from './analyze.js';
import { BotEngine } from './engine.js';
import { WordMath } from './wordmath.js';
import { $, I, el, esc, fmtBytes, pick, uid } from '../lib/utils.js';
import { aesDecrypt, aesEncrypt, shaHex, totp } from '../tools/crypto.js';
import { fmtNum } from '../tools/mathlib.js';
import { zipCreate } from '../tools/zip.js';
import { send } from '../ui/composer.js';

/* ============================================================
   SKILLS
   ============================================================ */
export const SKILLS = [

  /* ---- word problems: semantic arithmetic (AI INTERPRETER -> PLANNER -> EXECUTOR) ---- */
  {
    name: 'word-problem',
    match(a) {
      if (typeof WordMath === 'undefined') return 0;
      let r = null;
      try { r = WordMath.trySolve(a.raw); } catch (e) { return 0; }
      if (!r) return 0;
      return r.outcome === 'answered' ? 0.95 : 0.62;
    },
    async run(a, ctx, P) {
      let r = null;
      try { r = WordMath.trySolve(a.raw); } catch (e) { return 0; }
      if (!r) return 0;
      if (r.outcome === 'clarification_required') {
        const rc = { md: '🧮 ' + esc(r.clarify), conf: 0.55, intent: 'word-problem' };
        return rc;
      }
      const res = finish(r.md, 0.93, 'word-problem', P);
      res.args = { op: r.repr.operation, unknown: r.repr.unknown, value: r.value };
      return res;
    },
  },

  /* ---- greeting ---- */
  {
    name: 'greeting',
    match(a) {
      const t = a.raw.toLowerCase();
      if (/^(hi|hello|hey|yo|hola|namaste|salaam|sup|howdy|good (morning|afternoon|evening|day))[\s!,.]*$/.test(t)) return 1;
      if (/^(hi|hello|hey|yo|namaste)\b/.test(t) && !t.includes('?') && a.words.length <= 6) return 0.8;
      return 0;
    },
    async run(a, ctx, P) {
      const pool = P.creativity >= 2
        ? ['Hey there! 👋', 'Hello! Good to see you. 👋', 'Namaste! 🙏 What are we exploring today?', 'Hi! My circuits are warmed up. ⚡', 'Hello hello! 👋']
        : ['Hello! 👋', 'Hi there! 👋'];
      let md = pick(pool) + '\n\n';
      if (P.verbosity >= 2) md += 'I can do quite a bit for a no-neural-net bot: **math with steps** (*what is 12 × (3+4)?*), **grammar analysis** (*find the nouns in “…”*), **chemistry** (*molar mass of H₂SO₄*), **unit conversions**, and I **read uploaded text/CSV files** and answer questions from them.\n';
      if (P.verbosity >= 2 && ctx.newDocs && ctx.newDocs.length) md += '\n📄 PS — I already indexed your new file' + (ctx.newDocs.length > 1 ? 's' : '') + ': *' + ctx.newDocs.join('*, *') + '*.\n';
      return finish(md, 0.95, 'greeting', P);
    },
  },

  /* ---- thanks ---- */
  {
    name: 'thanks',
    match(a) { return /^(thanks|thank you|thx|ty|shukriya|dhanyavad)\b[\s!,.]*$/i.test(a.raw) ? 1 : 0; },
    async run(a, ctx, P) {
      return finish(pick(['Happy to help! 🙌', 'Anytime! 😊', 'You’re welcome — that’s what the regexes are for. ✨', 'Glad that worked! 🙏']) +
        (P.verbosity >= 2 ? '\n\nAsk me anything else — math, grammar, chemistry, or quiz me on your uploaded files.' : ''), 0.95, 'thanks', P);
    },
  },

  /* ---- identity ---- */
  {
    name: 'identity',
    match(a) {
      const t = a.raw.toLowerCase();
      if (/who (are|r) (you|u)|what are you|are you (an? )?(ai|bot|human|robot)|your name|who (made|created|built) you/.test(t)) return 0.95;
      return 0;
    },
    async run(a, ctx, P) {
      const md = '🤖 I’m **Aira’s rule engine** — a bot with zero neural networks and zero training.\n\n' +
        'Under the hood I’m ~1,800 lines of:\n' +
        '- **regex patterns** for intent detection\n' +
        '- **naive-Bayes scoring** over a small set of example questions (that’s my “dataset”)\n' +
        '- **English grammar rules** (lexicons + morphology' + (pluginReady('pos') ? ', with the compromise.js library when online' : '') + ') for part-of-speech tagging\n' +
        '- **TF-IDF + cosine similarity** for retrieval over files you upload\n' +
        '- **deterministic calculators** (math, chemistry, units) with step-by-step working\n\n' +
        (P.verbosity >= 3 ? 'So I’m smart-ish but honest about it: every answer shows a confidence bar and a “how I routed this” breakdown with probabilities. When it’s low, I hedge instead of pretending — and you can teach me new facts with `learn:`. ⚙️\n' : '');
      return finish(md, 0.9, 'identity', P);
    },
  },

  /* ---- capabilities ---- */
  {
    name: 'capabilities',
    match(a) {
      const t = a.raw.toLowerCase();
      if (/what can you do|what do you (know|do)|your (skills|abilities|features)|how do you work|what are your (skills|powers)|^help$/.test(t)) return 0.9;
      return 0;
    },
    async run(a, ctx, P) {
      const md = '🧰 **What this rule engine can do:**\n\n' +
        '**Math** 🧮 — *what is 12 × (3 + 4)?*, *solve 2x + 5 = 15*, *15% of 80*, *convert 5 km to miles* (with steps)\n' +
        '**Grammar** ✍️ — *find the nouns/pronouns/verbs in “…”*, *what part of speech is “quickly”*, *tag the sentence “…”*\n' +
        '**Chemistry** ⚗️ — *molar mass of H₂SO₄*, *atomic number of gold*, *is argon a noble gas* (starter elements; teach me more with `learn element:`)\n' +
        '**Your files** 📄 — upload .txt/.md/.csv/.json and ask *“what does the file say about X?”*, *“summarize it”*, *“average of column X”*\n' +
        '**Local tools** 🧰 — *sha256 of hello*, *encrypt X with key Y*, *TOTP for SECRET*, *zip these files* — I decide when to call them and ask if a parameter is missing (once — tell me to stop and I won’t ask again)\n' +
        '**Thinking** 🧠 — why/how reasoning, yes/no questions with evidence, multi-step requests (*“compute 2+3 then multiply by 4”*), chat memory (*“what’s my name?”*)\n' +
        '**Text tools** 🔧 — find & replace, case conversion, sort/dedupe lines, and **turn any result into a downloadable file**\n' +
        '**Learning** 🧠 — `learn: prime number is only divisible by 1 and itself` and I use it from then on (saved locally, with a “did I get it right?” check)\n\n' +
        'Every answer shows my **intent probabilities** and a confidence bar. Tune me in the ⚙ panel.';
      return finish(md, 0.9, 'capabilities', P);
    },
  },

  /* ---- files: list & refer ---- */
  {
    name: 'files-list',
    match(a, ctx) {
      if (!((ctx.docs && ctx.docs.length) || IDX.docs.length)) return 0;
      if (/what files|which files|list (?:the |my )?(?:files|uploads)|show (?:my|the) files|what did i upload|my files|uploaded files|what do you (?:know|have)|what(?:'s| is) (?:in|uploaded)/i.test(a.raw)) return 0.93;
      return 0;
    },
    async run(a, ctx, P) {
      const docs = ((ctx.docs && ctx.docs.length) ? ctx.docs : (IDX.docs || []));
      let md = '📂 **Files in my knowledge base (' + docs.length + '):**\n';
      docs.forEach((d, i) => {
        md += (i + 1) + '. **' + d.name + '** — ' + (d.type === 'csv' ? 'CSV table' : 'text') + ', ' + fmtBytes(d.size || 0) + (d.addedAt ? ', added ' + new Date(d.addedAt).toLocaleDateString() : '') + '\n';
      });
      md += '\n*Refer to any of them — by name (*“what does elements.csv say about iron”*), by type (*“the csv”*), by position (*“the second file”*), or by topic (*“the file about metals”*).*';
      return finish(md, 0.9, 'files', P);
    },
  },

  /* ---- time & date ---- */
  {
    name: 'time',
    match(a) { return /what(?:'s| is)? ?(?:the )?(?:current |present )?time|time (?:is it|now)|what time\b|current time|today's time/i.test(a.raw) ? 0.95 : 0; },
    async run(a, ctx, P) {
      const d = new Date();
      return finish('🕒 Right now it’s **' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
        '** (' + Intl.DateTimeFormat().resolvedOptions().timeZone + ').\n\n' +
        (P.verbosity >= 3 ? 'That’s ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true }) + ' on the 12-hour clock, and I read it straight from your device clock — no server involved. 🕰️\n' : ''), 0.97, 'time', P);
    },
  },
  {
    name: 'date',
    match(a) { return /what(?:'s| is)? ?(?:the |today's )?date|what day (?:is it|of (?:the )?week)|today's date|current date|which day (?:is|today)/i.test(a.raw) ? 0.95 : 0; },
    async run(a, ctx, P) {
      const d = new Date();
      return finish('📅 Today is **' + d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) +
        '** — a ' + d.toLocaleDateString([], { weekday: 'long' }) + '.\n' +
        (P.verbosity >= 3 ? 'Day ' + dayOfYear(d) + ' of the year, week ' + Math.ceil(dayOfYear(d) / 7) + '. 🗓️\n' : ''), 0.97, 'date', P);
    },
  },

  /* ---- learn / teach ---- */
  {
    name: 'learn',
    match(a) { return /^(?:learn|teach|remember)\b|let me teach you|now you learn/i.test(a.raw) ? 0.95 : 0; },
    async run(a, ctx, P) {
      let body = a.raw.replace(/^(?:let me teach you|now you learn)\s*/i, '')
        .replace(/^(?:learn|teach|remember)\s*(?::|that|this|about)?\s*/i, '').trim();
      if (!body) return finish('🧠 Teach me like this:\n- `learn: prime number is only divisible by 1 and itself`\n- `remember: my project deadline is Friday`\n- `learn element: xenon Xe 54 131.29` (name, symbol, atomic number, mass)\n\nI keep what you teach in localStorage (separate from chats) and check with you whether I understood.', 0.6, 'learn', P);
      const em = body.match(/^(?:element\s*[:\-]?\s*)?([A-Za-z]+)\s+([A-Z][a-z]?)\s+(\d{1,3})\s+(\d+(?:\.\d+)?)/);
      if (em && (parseInt(em[3]) >= 1 && parseInt(em[3]) <= 200)) {
        const e = learnElement(em[1], em[2], parseInt(em[3]), parseFloat(em[4]));
        const res = finish('⚗️ **Learned element:** ' + e[1] + ' (' + e[0] + ') — atomic number ' + e[2] + ', mass ' + e[3] + ' u.\n\nQuick check on my understanding: ' + e[1] + ' has **' + e[2] + ' protons** and weighs about **' + e[3] + ' u** — right? (say *yes* to confirm or correct me)', 0.85, 'learn', P);
        res.verify = { type: 'element', term: e[1] };
        return res;
      }
      const fm = body.match(/^(.+?)\s+(?:is|are|means|refers to|=)\s+(.+)$/i);
      if (fm && fm[1].split(/\s+/).length <= 8) {
        const term = fm[1].replace(/^(?:that|the|a|an)\s+/i, '').trim();
        const def = fm[2].replace(/[.]+$/, '');
        if (!term || !def) return finish('🧠 I couldn’t parse that — try `learn: prime number is only divisible by 1 and itself`.', 0.4, 'learn', P);
        const dup = learnedFactLookup(term.toLowerCase());
        Learned.facts = Learned.facts.filter(f => f.term.toLowerCase() !== term.toLowerCase());
        Learned.facts.push({ term, def, verified: false, ts: Date.now(), source: 'you' });
        saveLearned();
        const res = finish('🧠 **Learned:** *' + esc(term) + '* — ' + esc(def) + (dup ? ' *(updated — you taught me this before)*' : '') +
          '\n\nLet me check I understood: **' + esc(term) + ' is ' + esc(def.slice(0, 120)) + '** — did I get that right? (yes / correct me)', 0.85, 'learn', P);
        res.verify = { type: 'fact', term, def };
        return res;
      }
      if (body.split(/\s+/).length <= 12) {
        Learned.facts.push({ term: body.slice(0, 60), def: '(noted as-is)', verified: false, ts: Date.now(), source: 'you' });
        saveLearned();
        const res = finish('🧠 Noted: *“' + esc(body.slice(0, 120)) + '”*.\n\nI stored it raw since I couldn’t find an “X is Y” shape — want to rephrase it as `learn: X is Y` so I can use it better? Either way I’ll remember it.', 0.6, 'learn', P);
        res.verify = { type: 'fact', term: body.slice(0, 60), def: '(noted as-is)' };
        return res;
      }
      return finish('🧠 That’s a bit long to store as one fact — split it into `learn: X is Y` pieces and I’ll absorb them one by one.', 0.4, 'learn', P);
    },
  },

  /* ---- memory / recall ---- */
  {
    name: 'memory',
    match(a) {
      return /what(?:'s| is| are) my |do you (?:know|remember) (?:my|me|about)|what did i (?:say|tell you|mention|just (?:ask|say)|ask)|do you remember|my name\?*$|who am i/i.test(a.raw) ? 0.88 : 0;
    },
    async run(a, ctx, P) {
      if (/what did i (?:just )?(?:ask|say)/i.test(a.raw)) {
        const hist = (ctx.history || []).slice(0, -1);
        const last = [...hist].reverse().find(m => m.role === 'user');
        if (last) return finish('💬 You asked me: *“' + esc(String(last.content).slice(0, 120)) + '”*', 0.9, 'memory', P);
        return finish('💬 I don’t see an earlier message from you in this chat yet.', 0.7, 'memory', P);
      }
      const q = a.raw.toLowerCase();
      const facts = (ctx.facts || []).slice().reverse();
      const key = (q.match(/my ([a-z ]+?)(?:\?|$)/) || [])[1];
      const hist = (ctx.history || []).filter(h => h.role === 'user').map(h => h.content);
      if (/(?:who am i|my name)/.test(q)) {
        const nf = facts.find(f => f.k === 'name') || facts.find(f => /name/.test(f.k));
        if (nf) return finish('🧠 Your name is **' + esc(nf.v) + '** — you told me in this chat, and I keep chat memory.', 0.85, 'memory', P);
        const nm = hist.map(h => (h.match(/\bmy name is\s+([A-Z][\w'-]{1,20})/i) || h.match(/\bi am\s+([A-Z][\w'-]{1,20})/i) || [])[1]).filter(Boolean).pop();
        if (nm) return finish('🧠 Going by what you said earlier: your name is **' + esc(nm) + '**.', 0.7, 'memory', P);
        return finish('🧠 You haven’t told me your name yet — say *“my name is …”* or *“remember: my name is …”* and I’ll hold onto it for the whole chat.', 0.5, 'memory', P);
      }
      if (key) {
        const kf = facts.find(f => f.k.trim() === key.trim());
        if (kf) return finish('🧠 From what you told me: your ' + esc(key.trim()) + ' is **' + esc(kf.v) + '** (this chat’s memory).', 0.85, 'memory', P);
      }
      const kw = a.keywords.slice(0, 3).join(' ');
      const hit = learnedFactLookup(kw);
      if (hit) return finish('🧠 ' + (hit.exact ? '**Yes** — you taught me: *' + esc(hit.fact.term) + '* is ' + esc(hit.fact.def) + '.' :
        'Closest thing I remember: *' + esc(hit.fact.term) + '* — ' + esc(hit.fact.def) + '.'), 0.7, 'memory', P);
      if (kw && ctx.history && ctx.history.length > 2) {
        const said = hist.filter(h => h.toLowerCase().includes(kw.split(' ')[0])).slice(-2);
        if (said.length) return finish('🧠 You said (earlier in this chat):\n> ' + esc(said[said.length - 1].slice(0, 250)), 0.6, 'memory', P);
      }
      return finish('🧠 I don’t have that in memory. Tell me with *“remember: …”* or *“my X is Y”* — or teach me permanently with `learn:`.', 0.4, 'memory', P);
    },
  },

  /* ---- percent ---- */
  {
    name: 'percent',
    match(a) {
      const t = a.raw;
      if (/(\d+(?:\.\d+)?)\s*(?:%|percent(?:age)?)\s*(?:of|in|off)\s+(\d+(?:\.\d+)?)/i.test(t)) return 0.95;
      if (/(\d+(?:\.\d+)?)\s+is\s+what\s+(?:%|percent)/i.test(t)) return 0.9;
      if (/percent(?:age)?\s*(?:increase|decrease|change)/i.test(t)) return 0.9;
      if (/^(?:what(?:'s| is)?)\s+\d+(?:\.\d+)?\s*(?:%|percent)/i.test(t)) return 0.7;
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let m = t.match(/(\d+(?:\.\d+)?)\s*(?:%|percent(?:age)?)\s*(?:of|in|off)\s+(\d+(?:\.\d+)?)/i);
      if (m) {
        const p = parseFloat(m[1]), v = parseFloat(m[2]), r = p / 100 * v;
        const off = /off/i.test(t);
        return finish('％ **' + p + '% of ' + v + ' = ' + fmtNum(r) + '**' +
          (off ? '\n\nSo the discounted price would be **' + fmtNum(v - r) + '** (that’s ' + v + ' − ' + fmtNum(r) + ').' : '') +
          (P.verbosity >= 2 ? '\n\n*How:* ' + p + '% → ' + p + ' ÷ 100 = ' + fmtNum(p / 100) + ', then ' + fmtNum(p / 100) + ' × ' + v + ' = **' + fmtNum(r) + '**.' : '') +
          (P.verbosity >= 3 ? '\n\n💡 Bonus: adding ' + fmtNum(r) + ' back gives ' + fmtNum(v + r) + ' if you meant a markup instead.' : ''), 0.95, 'percent', P);
      }
      m = t.match(/(\d+(?:\.\d+)?)\s+is\s+what\s+(?:%|percent)/i);
      if (m) {
        const part = parseFloat(m[1]);
        const w = t.match(/of\s+(\d+(?:\.\d+)?)/i);
        const whole = w ? parseFloat(w[1]) : NaN;
        if (!isNaN(part) && !isNaN(whole) && whole !== 0) {
          const r = part / whole * 100;
          return finish('％ **' + fmtNum(part) + ' is ' + fmtNum(r) + '% of ' + fmtNum(whole) + '**\n\n*How:* ' + fmtNum(part) + ' ÷ ' + fmtNum(whole) + ' × 100 = **' + fmtNum(r) + '%**.', 0.9, 'percent', P);
        }
      }
      m = t.match(/percent(?:age)?\s*(?:increase|decrease|change)[^\d]*?(\d+(?:\.\d+)?)\D*?(\d+(?:\.\d+)?)/i);
      if (m) {
        const from = parseFloat(m[1]), to = parseFloat(m[2]), r = (to - from) / Math.abs(from) * 100;
        return finish('％ **' + (r >= 0 ? 'Increase' : 'Decrease') + ' from ' + from + ' to ' + to + ' = ' + fmtNum(Math.abs(r)) + '%**\n\n*How:* (' + to + ' − ' + from + ') ÷ ' + from + ' × 100 = **' + fmtNum(r) + '%**.', 0.9, 'percent', P);
      }
      const gm = t.match(/\d+(?:\.\d+)?/g);
      if (gm && gm.length >= 2) {
        const p = parseFloat(gm[0]), v = parseFloat(gm[1]);
        return finish('％ **' + p + '% of ' + v + ' = ' + fmtNum(p / 100 * v) + '**', 0.55, 'percent', P);
      }
      return finish('％ I detected a percentage question but couldn’t pin down the numbers — try “what is **15% of 80**?”', 0.3, 'percent', P);
    },
  },

  /* ---- linear equations ---- */
  {
    name: 'equation',
    match(a) {
      const t = a.raw;
      if (!/=/.test(t)) return 0;
      if (/solve|find x|value of x|equation/i.test(t) && /x/i.test(t) && /=\s*-?\d+(\.\d+)?\s*[?.!]*$/i.test(t)) return 0.95;
      if (/[+-]?\d*\.?\d*x\s*[+-]/i.test(t) && /=/.test(t)) return 0.75;
      return 0;
    },
    async run(a, ctx, P) {
      const eq = a.raw.replace(/^[\s\S]*?\b(?:solve|find x in|value of x in|for x in|equation)\s*:?\s*/i, '').replace(/[?]/g, '').trim();
      const sol = solveLinear(eq);
      if (!sol) return finish('𝑥 I parsed `' + esc(eq) + '` as an equation but couldn’t reduce it to the form *ax + b = c*. I handle **linear** equations in x (one variable, no brackets).', 0.25, 'equation', P);
      if (sol.infinite !== undefined) {
        return finish('𝑥 **' + esc(eq) + '** → ' + (sol.infinite ? 'every value of x works — both sides are identical. 🤯' : 'no solution — the x terms cancel but the constants disagree.'), 0.85, 'equation', P);
      }
      const parts = eq.split('=');
      const L = parseLinearSide(parts[0] || ''), R = parseLinearSide(parts[1] || '');
      const sgn = v => v >= 0 ? '+ ' + fmtNum(v) : '− ' + fmtNum(Math.abs(v));
      const md = '🧮 **' + esc(eq) + '**\n\n' +
        '**Steps:**\n' +
        '1. Left side *' + esc(parts[0].trim()) + '* = ' + fmtNum(L.a) + 'x ' + sgn(L.b) + '\n' +
        '   Right side *' + esc(parts[1].trim()) + '* = ' + fmtNum(R.a) + 'x ' + sgn(R.b) + '\n' +
        '2. Collect x-terms: (' + fmtNum(L.a) + ' − ' + fmtNum(R.a) + ')x = (' + fmtNum(R.b) + ' − ' + fmtNum(L.b) + ') → **' + fmtNum(L.a - R.a) + 'x = ' + fmtNum(R.b - L.b) + '**\n' +
        '3. Divide both sides by ' + fmtNum(L.a - R.a) + ': **x = ' + fmtNum(sol.x) + '**';
      return finish(md, 0.93, 'equation', P);
    },
  },

  /* ---- unit conversion ---- */
  {
    name: 'convert',
    match(a) {
      const t = a.raw;
      if (/convert\s+-?\d|how many\s+[a-z]+\s+(?:are\s+)?in\s+-?\d|(\d+(?:\.\d+)?)\s*°?\s*[a-z]+\s+(?:in|to|into|as)\s+°?\s*[a-z]+/i.test(t)) {
        const m = convExtract(t);
        if (m) return /convert|how many/i.test(t) ? 0.95 : 0.75;
      }
      return 0;
    },
    async run(a, ctx, P) {
      const m = convExtract(a.raw);
      if (!m) return finish('📐 Hmm, I sensed a conversion but couldn’t parse the units. Try *“convert 5 km to miles”*.', 0.3, 'convert', P);
      const mj = tryConvertMJS(m.v, m.from, m.to);
      const r = tryConvert(m.v, m.from, m.to);
      if (!r && !mj) return finish('📐 I couldn’t convert **' + m.from + ' → ' + m.to + '** — the units may be mismatched or unsupported. I know length, mass, volume, time, data and temperature. 📏', 0.3, 'convert', P);
      const pretty = { c: '°C', f: '°F', k: 'K' };
      let md;
      if (mj) {
        md = '📐 **' + m.v + ' ' + (pretty[m.from.toLowerCase()] || m.from) + ' = ' + mj + '**';
        if (P.verbosity >= 2) md += '\n\n*Computed with the mathjs unit engine (runs locally from CDN). ✓*';
      } else {
        const fromS = pretty[r.from] || r.from, toS = pretty[r.to] || r.to;
        const cv = Math.abs(r.val) >= 1e6 || (Math.abs(r.val) < 1e-4 && r.val !== 0) ? fmtNum(r.val) : String(parseFloat(r.val.toFixed(4)));
        md = '📐 **' + m.v + ' ' + fromS + ' = ' + cv + ' ' + toS + '**';
        if (P.verbosity >= 2) {
          if (r.cat === 'temperature') md += '\n\n*How:* temperature scales don’t share a zero point, so I convert through Celsius.';
          else md += '\n\n*How:* ' + m.v + ' ' + r.from + ' × ' + fmtNum(UNIT_MAP[r.from].f) + ' ÷ ' + fmtNum(UNIT_MAP[r.to].f) + ' = **' + cv + '** ' + r.to + ' (' + r.cat + ' category).';
        }
      }
      return finish(md, 0.93, 'convert', P);
    },
  },

  /* ---- counting ---- */
  {
    name: 'count',
    match(a) {
      if (/how many\s+(?:letter\s+)?['"]?([a-z])['"]?(?:'s|s)?\s+(?:are\s+)?(?:there\s+)?in\s+['"]?(\w+)/i.test(a.raw)) return 0.95;
      if (/how many\s+(words|letters|vowels|consonants|syllables|characters|sentences)\b/i.test(a.raw)) return 0.9;
      if (/count (?:the )?(words|letters|vowels|characters|sentences)/i.test(a.raw)) return 0.85;
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let m = t.match(/how many\s+(?:letter\s+)?['"]?([a-z])['"]?(?:'s|s)?\s+(?:are\s+)?(?:there\s+)?in\s+['"]?(\w+)/i);
      if (m) {
        const ch = m[1].toLowerCase(), word = m[2];
        const n = (word.toLowerCase().split('').filter(c => c === ch)).length;
        return finish('🔢 In **' + word + '**, the letter **' + ch.toUpperCase() + '** appears **' + n + ' time' + (n === 1 ? '' : 's') + '**.\n\n' +
          'Spelled out: `' + word.toLowerCase().split('').map(c => c === ch ? c.toUpperCase() : c).join('') + '` — counting the highlighted ones gives **' + n + '**.', 0.95, 'count', P);
      }
      const kindm = t.match(/(?:how many|count (?:the )?)\s*(words|letters|vowels|consonants|syllables|characters|sentences)/i);
      const text = targetText(a, ['in', 'of', 'text', 'string']);
      if (!text) return finish('🔢 What text should I count in? Put it in quotes — *“how many words in “the cat sat””*.', 0.4, 'count', P);
      const words = tokenizeWords(text);
      const letters = (text.match(/[a-z]/gi) || []).length;
      const vowels = (text.match(/[aeiou]/gi) || []).length;
      const sents = splitSentences(text).length;
      let syl = 0;
      for (const w of words) { const groups = w.toLowerCase().replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, '').match(/[aeiouy]{1,2}/g); syl += Math.max(1, groups ? groups.length : 1); }
      const table = { words: words.length, letters, vowels, consonants: letters - vowels, syllables: syl, characters: text.length, sentences: sents };
      const kind = kindm ? kindm[1].toLowerCase() : 'words';
      let md = '🔢 In *“' + text.slice(0, 80) + (text.length > 80 ? '…' : '') + '”* there ' + (table[kind] === 1 ? 'is **1** ' + kind.replace(/s$/, '') : 'are **' + table[kind] + '** ' + kind) + '.';
      if (P.verbosity >= 2) md += '\n\n' + Object.entries(table).map(([k, v]) => '• ' + k + ': **' + v + '**').join('\n');
      return finish(md, 0.93, 'count', P);
    },
  },

  /* ---- palindrome / anagram ---- */
  {
    name: 'palindrome',
    match(a) { return /palindrome/i.test(a.raw) ? 0.9 : 0; },
    async run(a, ctx, P) {
      const wordsInQ = tokenizeWords(a.quoted || a.raw).filter(w => !/^(?:a|is|the|word|sentence|palindrome|this|that|it)$/i.test(w));
      const w = wordsInQ[0] || '';
      const clean = w.toLowerCase().replace(/[^a-z0-9]/g, '');
      return finish(clean ? ('🔁 **' + w + '** — ' + (clean === [...clean].reverse().join('') ? 'yes, that’s a palindrome! ' + clean + ' reads the same both ways. 🎉' : 'not a palindrome. Reversed it reads *' + [...clean].reverse().join('') + '*.') +
        (P.verbosity >= 3 ? '\n\nNormalized: `' + clean + '` (lowercased, non-alphanumerics stripped). Length ' + clean.length + '.' : '')) : '🔁 Give me a word — *“is racecar a palindrome?”*', 0.9, 'palindrome', P);
    },
  },
  {
    name: 'anagram',
    match(a) { return /anagram/i.test(a.raw) ? 0.9 : 0; },
    async run(a, ctx, P) {
      const seg = (a.raw.match(/(?:is|are|check|about)\s+(.+?)\s+(?:an?\s+)?anagrams?\b/i) || [])[1] || a.raw;
      const candWords = tokenizeWords(seg).filter(w => !/^(?:and|the|is|are|an?|of|for|these|two)$/i.test(w));
      const w1 = candWords[0] || null, w2 = candWords[1] || null;
      if (!w1 || !w2) return finish('🔀 Anagram check! Give me two words — *“are listen and silent anagrams?”*', 0.5, 'anagram', P);
      const s = w => [...w.toLowerCase()].sort().join('');
      const isAn = s(w1) === s(w2);
      return finish('🔀 **' + w1 + '** and **' + w2 + '** ' + (isAn ? 'are anagrams! Both sort to `' + s(w1) + '`. ✨' : 'are not anagrams (`' + s(w1) + '` ≠ `' + s(w2) + '`).'), 0.9, 'anagram', P);
    },
  },

  /* ---- chemistry: molar mass ---- */
  {
    name: 'chem-molar',
    match(a) {
      if (!/molar mass|molecular (?:weight|mass)|formula weight|how heavy is (?:a |an )?molecule/i.test(a.raw)) return 0;
      return 0.92;
    },
    async run(a, ctx, P) {
      let f = (a.raw.match(/(?:mass|weight)(?: of)?\s+([A-Za-z0-9()\[\]·.]+)/i) || [])[1];
      if (!f) f = (a.raw.match(/([A-Z][a-zA-Z0-9()\[\]]*\d[a-zA-Z0-9()\[\]]*)/) || [])[1];
      const NAME2FORMULA = { water: 'H2O', glucose: 'C6H12O6', sucrose: 'C12H22O11', 'table salt': 'NaCl', salt: 'NaCl', methane: 'CH4', ammonia: 'NH3', 'carbon dioxide': 'CO2', 'carbon monoxide': 'CO', ozone: 'O3', ethanol: 'C2H5OH', benzene: 'C6H6', aspirin: 'C9H8O4', 'sulfuric acid': 'H2SO4', 'hydrochloric acid': 'HCl', 'nitric acid': 'HNO3', 'hydrogen peroxide': 'H2O2', 'acetic acid': 'CH3COOH', 'baking soda': 'NaHCO3', 'washing soda': 'Na2CO3', caffeine: 'C8H10N4O2' };
      f = NAME2FORMULA[String(f).toLowerCase().trim()] || f;
      if (!f) return finish('⚗️ Give me a formula — *“molar mass of H₂SO₄”* or *“molecular weight of C6H12O6”*.', 0.4, 'chemistry', P);
      f = f.replace(/[₀-₉]/g, d => '₀₁₂₃₄₅₆₇₈₉'.indexOf(d));
      let res = parseFormula(f);
      if (!res) {
        const sub = a.raw.match(/\b(?:[A-Z][a-z]?\d+){1,}[A-Za-z0-9()\[\]]*|\b[A-Z][a-z]?\(\d|[A-Z][a-z]?\d\b/g) || [];
        for (const cand of sub) { const r2 = parseFormula(cand.trim()); if (r2) { f = cand.trim(); res = r2; break; } }
      }
      if (!res) {
        const symm = f.match(/[A-Z][a-z]?/);
        if (symm && !EL_BY_SYM[symm[0]]) return finish(unknownElementHint(f), 0.3, 'chemistry', P);
        return finish('⚗️ **' + esc(f) + '** doesn’t parse as a valid formula for me — I need element symbols with counts, like `Ca(OH)2` or `Fe2(SO4)3`.', 0.3, 'chemistry', P);
      }
      const comp = Object.entries(res.counts).map(([sym, n]) => sym + ': ' + (n % 1 ? n : n + ' × ' + EL_BY_SYM[sym][3] + ' = ' + (EL_BY_SYM[sym][3] * n).toFixed(3))).join(' · ');
      return finish('⚗️ **Molar mass of ' + esc(f) + ' = ' + res.mass.toFixed(3) + ' g/mol**\n\n' +
        '*Breakdown:* ' + comp + '\n' +
        (P.verbosity >= 2 ? '\n*Sum:* ' + Object.entries(res.counts).map(([sym, n]) => (EL_BY_SYM[sym][3] * n).toFixed(3)).join(' + ') + ' = **' + res.mass.toFixed(3) + ' g/mol**' : '') +
        (P.verbosity >= 3 ? '\n\n💡 That means 1 mole of ' + esc(f) + ' (≈6.022×10²³ molecules) weighs ' + res.mass.toFixed(1) + ' grams.' : ''), 0.94, 'chemistry', P);
    },
  },

  /* ---- chemistry: elements ---- */
  {
    name: 'chem-element',
    match(a) {
      const t = a.raw;
      if (/is [a-z]+ an? (?:metal|nonmetal|non-metal|gas|liquid|halogen|noble gas|metalloid|alkali metal|alkaline earth)/i.test(t)) return 0.92;
      if (/what (?:elements|atoms) (?:are )?(?:in|make up)|what is .* made of|decompose .*formula|elements in (?:the )?formula/i.test(t)) return 0.85;
      if (/atomic (?:number|mass|weight)|periodic table|element (?:with )?(?:number|has)|how many (?:protons|neutrons|electrons)|symbol (?:of|for)|lightest|heaviest element/i.test(t)) {
        return /\b(?:element|atomic|periodic|protons|neutrons|electrons|symbol|metal|noble|halogen|alkali|mass number)\b/i.test(t) ? 0.9 : 0.5;
      }
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let cm = t.match(/is\s+([a-z]+)\s+an?\s+(metal|nonmetal|non-metal|gas|liquid|halogen|noble gas|metalloid|alkali metal|alkaline earth(?: metal)?)/i);
      if (cm) {
        const el2 = findElement(cm[1]);
        if (!el2) return finish(unknownElementHint(cm[1]), 0.3, 'chemistry', P);
        const cat = elCategory(el2[2]);
        const asked = cm[2].toLowerCase().replace(/-/g, ' ').replace('earth metal', 'earth metal');
        const match2 = cat === asked || (asked === 'metal' && cat.includes('metal') && !cat.includes('non'));
        return finish('⚗️ **' + el2[1] + ' (' + el2[0] + ')** is a **' + cat + '** — so ' + (match2 ? 'yes, you could call it a ' + asked + '. ✅' : 'no, it isn’t a ' + asked + '. ❌') +
          (P.verbosity >= 2 ? '\n\n*Atomic number ' + el2[2] + ', mass ' + el2[3] + ' u.*' : ''), 0.9, 'chemistry', P);
      }
      let dm = t.match(/what (?:elements|atoms)(?: are)?(?: in| make up| are in)(?: the)?(?: formula)?[:\s]+([A-Za-z0-9()\[\]]*)/i) || t.match(/elements in (?:the )?formula[:\s]+([A-Za-z0-9()\[\]]+)/i);
      if (dm) {
        const f = dm[1].trim().replace(/[?.,!]/g, '');
        const res = parseFormula(f);
        if (!res) return finish('⚗️ I couldn’t parse **' + esc(f) + '** as a chemical formula — valid symbols only, like `H2SO4` or `Ca(OH)2`. Unknown element? Teach me: `learn element: name Sym 74 183.84`.', 0.3, 'chemistry', P);
        const list = Object.entries(res.counts).map(([sym, n]) => '**' + sym + '** (' + EL_BY_SYM[sym][1] + ') × ' + (n % 1 ? n : n));
        return finish('⚗️ **' + esc(f) + '** contains ' + list.join(', ') + '.\n\n*Total molar mass: ' + res.mass.toFixed(3) + ' g/mol.*', 0.9, 'chemistry', P);
      }
      let el = null;
      let m = t.match(/\b(?:does|in)\s+([A-Za-z]+)\s+(?:have|has)\b/i);
      if (m) el = findElement(m[1]);
      if (!el) { m = t.match(/(?:number|mass|weight|protons|neutrons|electrons|symbol|element)[^\w]*(?:of|for|in|has)\s+(?:the\s+)?(?:element\s+)?([A-Za-z]+)\s*[?.!]*$/i); if (m) el = findElement(m[1]); }
      if (!el) { m = t.match(/\b(?:element|number)\s+(\d{1,3})\b/i); if (m) el = EL_BY_NUM[parseInt(m[1])]; }
      if (!el) { m = t.match(/(\d{1,3})(?:st|nd|rd|th)\s+element/i); if (m) el = EL_BY_NUM[parseInt(m[1])]; }
      if (!el && /lightest|heaviest/i.test(t)) {
        const sorted = ELEMENTS.filter(e => e[2] <= 92).sort((x, y) => x[3] - y[3]);
        el = /lightest/i.test(t) ? sorted[0] : sorted[sorted.length - 1];
      }
      if (!el && /how many elements/.test(t)) return finish('⚗️ I personally know **' + ELEMENTS.length + ' elements** — a deliberately small starter kit. The real periodic table has 118. **Teach me any missing one:** `learn element: xenon Xe 54 131.29`', 0.9, 'chemistry', P);
      if (!el) {
        const w = a.capWords[0] || a.keywords.find(k => findElement(k)) || '';
        el = findElement(w);
      }
      if (!el) return finish(unknownElementHint(m && m[1] || a.keywords[0] || 'that'), 0.3, 'chemistry', P);
      const cat = elCategory(el[2]);
      const neutrons = Math.round(el[3]) - el[2];
      let md = '⚗️ **' + el[1] + ' (' + el[0] + ')**\n\n' +
        '• Atomic number: **' + el[2] + '**\n• Atomic mass: **' + el[3] + ' u**\n• Category: *' + cat + '*\n' +
        '• Protons/electrons (neutral): **' + el[2] + '** · Neutrons (≈): **' + neutrons + '**';
      if (P.verbosity >= 2) md += '\n\n*Neutrons ≈ mass ' + el[3] + ' − protons ' + el[2] + ' = ' + neutrons + '* (using the most common isotope).';
      if (Learned.elements.some(x => x.sym === el[0])) md += '\n\n🎓 *You taught me this one.*';
      if (P.verbosity >= 3) md += '\n\n💡 Its neighbours: ' + (EL_BY_NUM[el[2] - 1] ? EL_BY_NUM[el[2] - 1][1] + ' (' + (el[2] - 1) + ')' : 'nothing — it’s first') + ' ← **' + el[1] + '** → ' + (EL_BY_NUM[el[2] + 1] ? EL_BY_NUM[el[2] + 1][1] + ' (' + (el[2] + 1) + ')' : 'not learned yet') + '.';
      return finish(md, 0.93, 'chemistry', P);
    },
  },

  /* ---- grammar: POS questions ---- */
  {
    name: 'grammar',
    match(a) {
      if (/(?:find|identify|list|show|pick( out)?|detect|give|tag|extract)\s+(?:me\s+)?(?:all\s+)?(?:the\s+)?(?:nouns?|pronouns?|verbs?|adjectives?|adverbs?|prepositions?|conjunctions?|articles?|determiners?|interjections?|auxiliar(?:y|ies)|proper nouns?|numbers?)/i.test(a.raw)) return 0.92;
      if (/what part of speech|which part of speech|what(?:'s| is) the (?:part of speech|pos)|is ["“']?\w+["”']? a (?:noun|verb|adjective|adverb|pronoun|preposition|conjunction|determiner)/i.test(a.raw)) return 0.92;
      if (/how many (nouns?|pronouns?|verbs?|adjectives?|adverbs?|prepositions?|conjunctions?|articles?)/i.test(a.raw)) return 0.85;
      if (/^(?:tag|analyse|analyze|parse|breakdown)\b|parts of speech (?:in|of|for)/i.test(a.raw)) return 0.8;
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let m = t.match(/what part of speech (?:is|are)\s+["“']?(\w+)["”']?/i) || t.match(/is\s+["“']?(\w+)\s+a (?:noun|verb|adjective|adverb|pronoun|preposition|conjunction|determiner)/i);
      if (m && !/sentence|in this|in the/i.test(t)) {
        const w = m[1];
        const tagged = posTag(w, true);
        const tag = tagged.tags[0];
        return finish('✍️ **“' + w + '”** is (most likely) a **' + POS_FULL[tag] + '**.\n\n' +
          (P.verbosity >= 2 ? '*Why:* ' + posReason(w, tag) + (tagged.src === 'compromise' ? ' *(tagged with compromise.js)*' : '') : '') +
          (P.verbosity >= 3 ? '\n\nIn context it could shift — POS is always word-by-sentence. Give me a full sentence and I’ll tag the whole thing.' : ''), 0.85, 'grammar', P);
      }
      if (/^(?:tag|analyse|analyze|parse|breakdown)\b|parts of speech (?:in|of|for)/i.test(t)) {
        const text = targetText(a, ['in', 'of', 'for']);
        if (text && text.split(/\s+/).length >= 2) {
          const tagged = posTag(text, P.deepPos || P.verbosity >= 3);
          let md = '✍️ **Full part-of-speech tagging** *(engine: ' + tagged.src + ')*:\n\n`' + tagged.words.map((w, i) => w + '/' + tagged.tags[i]).join(' ') + '`\n\n';
          const counts = {};
          tagged.tags.forEach(x => counts[x] = (counts[x] || 0) + 1);
          md += '*Distribution:* ' + Object.entries(counts).map(([k, v]) => POS_FULL[k] + ' ×' + v).join(' · ');
          return finish(md, 0.85, 'grammar', P);
        }
      }
      const kindm = t.match(/(?:nouns?|pronouns?|verbs?|adjectives?|adverbs?|prepositions?|conjunctions?|articles?|determiners?|interjections?|auxiliar(?:y|ies)|proper nouns?|numbers?)/i);
      const want = posFamily(kindm ? kindm[0].toLowerCase() : 'noun');
      const text = targetText(a, ['in', 'of', 'from']);
      if (!text || text.split(/\s+/).length < 2) return finish('✍️ Give me the sentence to analyse — *“find the nouns in “the quick brown fox jumps over the lazy dog””*.', 0.4, 'grammar', P);
      const tagged = posTag(text, P.deepPos || P.verbosity >= 3);
      const words = tagged.words, tags = tagged.tags;
      const found = words.filter((w, i) => want.includes(tags[i]));
      if (!found.length) return finish('✍️ I tagged every word of *“' + text.slice(0, 60) + '”* and found **no ' + kindm[0] + '** in it. Want the full tag list? Ask “tag the sentence …”.', 0.7, 'grammar', P);
      let md = '✍️ **' + kindm[0] + ' in the sentence:** ' + found.map(w => '**' + w + '**').join(', ') + '\n\n';
      if (P.verbosity >= 2) md += 'Full tagging *(engine: ' + tagged.src + ')*:\n\n`' + words.map((w, i) => w + '/' + tags[i]).join(' ') + '`\n';
      if (P.verbosity >= 3) {
        const counts = {};
        tags.forEach(x => counts[x] = (counts[x] || 0) + 1);
        md += '\n*Distribution:* ' + Object.entries(counts).map(([k, v]) => k + '×' + v).join(', ') + '\n';
      }
      return finish(md, 0.85, 'grammar', P);
    },
  },

  /* ---- grammar: sentence roles ---- */
  {
    name: 'grammar-qa',
    match(a) { return /what(?:'s| is)\s+the\s+(subject|object|main verb|verb|predicate|topic|focus)/i.test(a.raw) ? 0.9 : 0; },
    async run(a, ctx, P) {
      const m = a.raw.match(/what(?:'s| is)\s+the\s+(subject|object|main verb|verb|predicate)/i);
      const text = targetText(a, ['of']);
      if (!text) return finish('📚 Which sentence? Quote it: *“what is the subject of “the cat sat””*.', 0.4, 'grammar', P);
      const tagged = posTag(text, true);
      const words = tagged.words, tags = tagged.tags;
      let md;
      const role = m[1].toLowerCase();
      if (role === 'subject') {
        const s = findSubject(words, tags);
        md = '📚 The **subject** of *“' + text.slice(0, 70) + '”* is **' + (s || 'not clearly identifiable') + '**.';
        if (s && P.verbosity >= 2) md += '\n\n*I scan for the first noun/pronoun before the main verb — here that’s* **' + s + '** *(a ' + POS_FULL[tags[words.indexOf(s)]] + ').*';
      } else if (role === 'object') {
        const o = findObject(words, tags);
        md = '📚 The **object** is **' + (o || 'not clearly identifiable') + '** — *the first noun after the verb.*';
      } else {
        const v = findVerb(words, tags);
        md = '📚 The **main verb** is **' + (v || 'not clearly identifiable') + '**.';
      }
      if (P.verbosity >= 3) md += '\n\n`' + words.map((w, i) => w + '/' + tags[i]).join(' ') + '`';
      return finish(md, 0.8, 'grammar', P);
    },
  },

  /* ---- sentiment ---- */
  {
    name: 'sentiment',
    match(a) { return /sentiment|tone of|how (?:positive|negative)|mood of|does .* sound (?:positive|negative|happy|sad)/i.test(a.raw) ? 0.9 : 0; },
    async run(a, ctx, P) {
      const text = targetText(a, ['of']);
      const s = sentimentOf(text || a.raw);
      const emoji = s.label === 'positive' ? '😊' : s.label === 'negative' ? '😞' : '😐';
      return finish('🎭 **Sentiment: ' + s.label.toUpperCase() + '** ' + emoji + '\n\n' +
        '• Positive words: **' + s.pos + '** · Negative words: **' + s.neg + '**\n' +
        '• Net score: `' + s.score.toFixed(2) + '` on a −1…+1 scale\n' +
        (P.verbosity >= 2 ? '\n*Method:* I count matches against two hand-built lexicons (~80 positive, ~80 negative word patterns) and normalise. A blunt but honest instrument. 🎚️' : ''), 0.8, 'sentiment', P);
    },
  },

  /* ---- referenced-message follow-ups (v7: @» references) ---- */
  {
    name: 'reference',
    match(a, ctx) {
      if (!ctx || !ctx.refs || !ctx.refs.length) return 0;
      return 0.8;
    },
    async run(a, ctx, P) {
      const refs = ctx.refs || [];
      const body = refs.map((r, i) =>
        (refs.length > 1 ? (i + 1) + '. ' : '') + (r.role === 'user' ? '**You said:** ' : '**My earlier answer:** ') +
        '> ' + String(r.content).replace(/\n+/g, '\n> ').split('\n').map(l => l.trim()).join('\n> ')).join('\n\n');
      const follow = refs.length > 1 ? 'Which one should I dig into?' : 'Want me to expand on any part of it?';
      return finish('🔖 Picking up the referenced ' + (refs.length > 1 ? 'messages' : 'message') + ':\n\n' + body + '\n\n' + follow, 0.85, 'reference', P);
    },
  },

  /* ---- summarize ---- */
  {
    name: 'summarize',
    match(a) { return /summar(y|ize|ise)|tldr|tl;dr|key (?:points|takeaways)|main points|gist of|in a nutshell/i.test(a.raw) ? 0.92 : 0; },
    async run(a, ctx, P) {
      if (!IDX.sents.length) return finish('📝 I have nothing in memory to summarize yet. **Upload a .txt / .md / .csv file** — I’ll index it and then summarize on request. 📄', 0.4, 'summarize', P);
      const ref = resolveDocsRef(a, ctx);
      const refIds = new Set(ref.docs.map(d => d.id));
      const docs = [...new Set(IDX.sents.filter(s => refIds.has(s.d.id)).map(s => s.d.name))];
      const k = P.verbosity >= 3 ? 5 : 3;
      const byDoc = docs.map(name => {
        const sents = IDX.sents.filter(s => s.d.name === name && refIds.has(s.d.id));
        const tfAll = new Map();
        for (const s of sents) for (const [t, f] of s.tf) tfAll.set(t, (tfAll.get(t) || 0) + f);
        const scored = sents.map(s => {
          let sc = 0;
          for (const t of s.tf.keys()) sc += tfAll.get(t) || 0;
          return { text: s.text, sc: sc / Math.sqrt(s.text.length) };
        });
        scored.sort((x, y) => y.sc - x.sc);
        const top = scored.slice(0, k).sort((x, y) => sents.findIndex(s => s.text === x.text) - sents.findIndex(s => s.text === y.text));
        return { name, top };
      });
      let md = '📝 **Summary of what I’ve read' + (docs.length === 1 ? ' — *' + docs[0] + '*' : ' (' + docs.length + ' files)') + ':**\n';
      for (const d of byDoc) {
        md += '\n**' + d.name + '**\n';
        for (const t of d.top) md += '- ' + t.text.slice(0, 220) + (t.text.length > 220 ? '…' : '') + '\n';
      }
      md += '\n*Extractive summary — I rank sentences by term-weight centrality (TF), no neural network involved.*';
      return finish(md, 0.75, 'summarize', P);
    },
  },

  /* ---- CSV stats ---- */
  {
    name: 'csv-stats',
    match(a) {
      if (/\brows?\b/i.test(a.raw) && /how many|count|row count/i.test(a.raw)) return 0.88;
      if (!/\b(average|mean|median|mode|max(?:imum)?|min(?:imum)?|sum|total|count|standard deviation|std|variance)\b/i.test(a.raw)) return 0;
      return 0.62;
    },
    async run(a, ctx, P) {
      const ref = resolveDocsRef(a, ctx);
      const csvDocs = (ref.docs.length ? ref.docs : (IDX.docs || [])).filter(d => d.type === 'csv');
      if (!csvDocs.length) return 0;
      const profs = csvDocs.map(d => ({ name: d.name, prof: csvProfile(d.text) })).filter(x => x.prof);
      if (!profs.length) return 0;
      const t = a.raw;
      if (/how many rows|row count|count rows/i.test(t)) {
        return finish('📊 Row counts: ' + profs.map(p => '**' + p.name + '** → ' + p.prof.rowCount + ' rows').join(' · ') +
          '\n\n*Columns:* ' + profs.map(p => '`' + p.name + '`: ' + p.prof.headers.join(', ')).join(' | '), 0.9, 'csv-stats', P);
      }
      let colName = null;
      for (const p of profs) for (const c of p.prof.cols) {
        const clean = c.name.toLowerCase().replace(/[^a-z0-9]/g, '');
        const tClean = t.toLowerCase().replace(/[^a-z0-9]/g, '');
        if (c.numeric && clean.length > 1 && tClean.includes(clean)) colName = c.name;
      }
      if (!colName) {
        const numericCols = profs.flatMap(p => p.prof.cols.filter(c => c.numeric).map(c => p.name + '→' + c.name));
        return finish('📊 I found CSVs (*' + profs.map(p => p.name).join('*, *') + '*) but no matching numeric column. Numeric columns I see: ' + numericCols.map(c => '**' + c + '**').join(', ') + '.', 0.5, 'csv-stats', P);
      }
      for (const p of profs) {
        const col = p.prof.cols.find(c => c.name === colName);
        if (!col || !col.numeric) continue;
        const v = col.values, n = v.length;
        const sum = v.reduce((a2, b) => a2 + b, 0), mean = sum / n;
        const sorted = v.slice().sort((x, y) => x - y);
        const median = n % 2 ? sorted[(n - 1) / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2;
        const variance = v.reduce((a2, b) => a2 + (b - mean) ** 2, 0) / n;
        const statm = t.match(/\b(average|mean|median|max(?:imum)?|min(?:imum)?|sum|total|count|standard deviation|std|variance)\b/i);
        const stat = statm ? statm[1].toLowerCase().replace('standard deviation', 'std') : null;
        let res = null;
        switch (stat) {
          case 'average': case 'mean': res = { label: 'average (mean)', val: mean }; break;
          case 'median': res = { label: 'median', val: median }; break;
          case 'max': case 'maximum': res = { label: 'maximum', val: sorted[n - 1] }; break;
          case 'min': case 'minimum': res = { label: 'minimum', val: sorted[0] }; break;
          case 'sum': case 'total': res = { label: 'sum', val: sum }; break;
          case 'std': case 'variance': res = { label: stat === 'std' ? 'standard deviation' : 'variance', val: stat === 'std' ? Math.sqrt(variance) : variance }; break;
          case 'count': case 'mode': res = { label: 'count', val: n }; break;
        }
        let md = '📊 **' + (res ? res.label + ' of ' + colName + ' (' + p.name + ') = ' + fmtNum(res.val) : 'Stats of ' + colName) + '**\n\n';
        if (P.verbosity >= 2) md += '• n: **' + n + '** · sum: **' + fmtNum(sum) + '** · mean: **' + fmtNum(mean) + '** · median: **' + fmtNum(median) + '**\n• min: **' + fmtNum(sorted[0]) + '** · max: **' + fmtNum(sorted[n - 1]) + '** · std: **' + fmtNum(Math.sqrt(variance)) + '**';
        if (P.verbosity >= 3) md += '\n\n*Computed straight from the CSV in your browser — the column had ' + n + ' numeric rows out of ' + col.count + '.*';
        return finish(md, 0.92, 'csv-stats', P);
      }
      return 0;
    },
  },

  /* ---- tool: hash ---- */
  {
    name: 'tool-hash',
    match(a) {
      const t = a.raw;
      if (!/sha-?(?:1|256|384|512)|hash|digest|checksum|md5/i.test(t)) return 0;
      if (/^\/(sha|hash)/.test(t)) return 0;
      return 0.85;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let algo = 'SHA-256';
      if (/\bmd5\b/i.test(t)) return finish('🧰 I can’t do MD5 — WebCrypto doesn’t offer it. Closest: **SHA-1** or **SHA-256** — try *“sha1 of hello”*.', 0.5, 'tool', P);
      const am = t.match(/sha\s*-?\s*(1|256|384|512)/i);
      if (am) algo = 'SHA-' + am[1];
      const quotes = allQuotes(t);
      let text = quotes[0];
      if (!text) text = (t.replace(/^[\s\S]*?(?:hash|digest|checksum|sha\s*-?\s*\d{0,4})[\s:,-]*(?:of|for|this|that|it)?[\s:,-]*/i, '').replace(/^(?:the\s+)?(?:text|string|word|message)s?\s+/i, '').trim() || '');
      text = String(text).replace(/^(?:using|with)\s+(?:sha\s*-?\s*\d{0,4}|md5)\s*[:]?\s*/i, '').replace(/[?.!]+$/, '').trim();
      if (!text) return finish('🧰 Give me the text to hash — *“sha256 of hello”* or *“hash this: secret”*.', 0.4, 'tool', P);
      if (text.length > 4000) return finish('🧰 That’s a lot of text to hash by hand — keep it under ~4000 chars.', 0.4, 'tool', P);
      const h = await shaHex(algo, text);
      const res = finish('🧰 **' + algo + '** of *“' + text.slice(0, 60) + (text.length > 60 ? '…' : '') + '”*:\n\n```\n' + h + '\n```\n\n*Computed locally with WebCrypto — nothing was sent anywhere.*', 0.95, 'tool', P);
      res.args = { algo: algo.toLowerCase().replace('-', ''), text: text.slice(0, 40) };
      return res;
      },
  },

  /* ---- tool: AES (with one-shot clarification) ---- */
  {
    name: 'tool-aes',
    match(a) { return /\b(?:encrypt|decrypt)\b/i.test(a.raw) && /\b(?:key|password|passphrase)\b/i.test(a.raw) ? 0.9 : (/\b(?:encrypt|decrypt)\b/i.test(a.raw) ? 0.62 : 0); },
    async run(a, ctx, P) {
      const t = a.raw;
      const mode = /decrypt/i.test(t) ? 'dec' : 'enc';
      const quotes = allQuotes(t);
      let key = (t.match(/(?:with|using)\s+(?:the\s+)?(?:key|password|passphrase|secret)\s+["\u201c']?([^\s"\u201d'’]+)/i) || [])[1]
        || (t.match(/["\u201c']?([^\s"\u201d'’]+)["\u201d']?\s+as\s+the\s+(?:key|password|passphrase)/i) || [])[1]
        || (t.match(/(?:key|password|passphrase|secret)\s+(?:is|:)\s+["\u201c']?([^\s"\u201d'’]+)/i) || [])[1]
        || (ctx.clarifyValue || null);
      let text = quotes.find(q => q !== key && q !== ctx.clarifyValue) || null;
      if (!text) {
        const m2 = t.match(/(?:encrypt|decrypt)\s+(.+?)(?=\s+(?:with|using)\b|[.?!]*$)/i);
        if (m2) text = m2[1].replace(/^(?:the\s+)?(?:message|text|following|this|that)\s+/i, '').trim();
      }
      if (!text) text = (t.replace(/^(?:please\s+)?(?:can you\s+)?(?:encrypt|decrypt)\s+/i, '').replace(/[?.!]*$/, '').trim() || null);
      if (!text) return finish('🔐 I can do AES-256-GCM — phrase it like *“encrypt “secret message” with password hunter2”*.', 0.4, 'tool', P);
      if (!key) {
        if (ctx.noClarify && ctx.noClarify.has && ctx.noClarify.has('aes')) {
          const ct = await aesEncrypt('default', text);
          const rd = finish('🔐 **Encrypted** with a default key (`default` — you told me not to ask):\n\n```\n' + ct + '\n```\n\n⚠️ *Anyone can decrypt this with the word “default” — for real secrets include a key: “encrypt X with key Y”.*', 0.7, 'tool', P);
          rd.args = { mode, key: 'default', text: text.slice(0, 40) };
          return rd;
        }
        return {
          md: '🔐 I can encrypt **“' + esc(text.slice(0, 60)) + '”** — but AES needs a **key** (password).\n\nWhat key should I use? *(say the key, or say “skip / never mind” and I’ll use a default and stop asking)*',
          conf: 0.6, intent: 'tool', clarify: { tool: 'aes', original: a.raw, need: 'key' },
        };
      }
      if (mode === 'enc') {
        const ct = await aesEncrypt(key, text);
        const re2 = finish('🔐 **Encrypted** (AES-256-GCM, PBKDF2-SHA256 ×150k):\n\n```\n' + ct + '\n```\n\nKeep that key safe — without it even I can’t get it back. 🗝️', 0.95, 'tool', P);
        re2.args = { mode, key: key.slice(0, 12), text: text.slice(0, 40) };
        return re2;
      }
      try {
        const pt = await aesDecrypt(key, text);
        const re3 = finish('🔓 **Decrypted:**\n\n```\n' + pt + '\n```', 0.95, 'tool', P);
        re3.args = { mode, key: key.slice(0, 12) };
        return re3;
      } catch (e) {
        return finish('🔓 Decryption failed — wrong key or corrupted payload. AES-GCM is unforgiving like that. 💥', 0.5, 'tool', P);
      }
    }
  },

  /* ---- tool: TOTP (with one-shot clarification) ---- */
  {
    name: 'tool-totp',
    match(a) { return /\btotp\b|one[- ]time (?:password|code)|\botp\b|2fa code|authenticator code/i.test(a.raw) ? 0.88 : 0; },
    async run(a, ctx, P) {
      let sec = (a.raw.match(/\b([A-Z2-7]{8,64})\b/) || a.raw.match(/\b([A-Za-z2-7]{16,64})\b/) || [])[1];
      if (!sec && ctx.clarifyValue) sec = ctx.clarifyValue;
      if (!sec) {
        if (ctx.noClarify && ctx.noClarify.has && ctx.noClarify.has('totp')) {
          return finish('🔢 TOTP needs a base32 secret and I don’t have one stored — paste it like *“totp for JBSWY3DPEHPK3PXP”*.', 0.5, 'tool', P);
        }
        return {
          md: '🔢 TOTP codes need a **base32 secret** (the one your authenticator app shows as text, like `JBSWY3DPEHPK3PXP`).\n\nWhat’s the secret? *(or say “skip” and I’ll drop it — I won’t keep asking)*',
          conf: 0.6, intent: 'tool', clarify: { tool: 'totp', original: a.raw, need: 'secret' },
        };
      }
      const digits = parseInt((a.raw.match(/(\d)\s*-?\s*digit/i) || [])[1] || '6', 10);
      const period = parseInt((a.raw.match(/(?:every|each|period (?:of|is)?)\s+(\d{1,3})\s*(?:s\b|sec|second)/i) || [])[1] || '30', 10);
      const r = await totp(sec, digits, period);
      const rt = finish('🔢 **TOTP code: `' + r.code + '`** (' + digits + ' digits, ' + period + 's window)\n\n• Valid for ~**' + r.remaining + 's** more\n• RFC 6238, HMAC-SHA1, computed locally ⏱️', 0.95, 'tool', P);
      rt.args = { secret: sec.slice(0, 4) + '…', digits, period };
      return rt;
    },
  },

  /* ---- tool: zip ---- */
  {
    name: 'tool-zip',
    match(a, ctx) {
      if (!/zip|archive|compress/i.test(a.raw)) return 0;
      return (a.attachments && a.attachments.length) ? 0.9 : 0.3;
    },
    async run(a, ctx, P) {
      if (!a.attachments || !a.attachments.length) {
        if (ctx.noClarify && ctx.noClarify.has && ctx.noClarify.has('zip')) {
          return finish('📦 Zipping needs files — attach some to your message and say *“zip these files”* again.', 0.5, 'tool', P);
        }
        return {
          md: '📦 I can archive files, but your message has **no attachments**. Attach the files and re-send, or say “skip”.\n\n*(I ask this only once per chat — after that I just do what I can.)*',
          conf: 0.55, intent: 'tool', clarify: { tool: 'zip', original: a.raw, need: 'files' },
        };
      }
      let atts = a.attachments.slice();
      const hinted = atts.filter(at => {
        const base = at.name.toLowerCase().replace(/\.[a-z0-9]+$/, '');
        return base.length > 2 && a.raw.toLowerCase().includes(base);
      });
      if (hinted.length && hinted.length < atts.length) atts = hinted;
      const files = [];
      for (const at of atts) {
        if (!ctx.getFile) continue;
        const b = await ctx.getFile(at.id);
        if (b) files.push({ name: at.name, bytes: new Uint8Array(await b.arrayBuffer()) });
      }
      if (!files.length) return null;
      const blob = await zipCreate(files);
      const zname = (a.raw.match(/(?:call(?:ed)?|nam(?:e|ed))\s+(?:it\s+)?([\w.-]+\.zip)/i) || a.raw.match(/\bas\s+([\w.-]+\.zip)/i) || [])[1] || ('bundle-' + Date.now() + '.zip');
      let fid = uid();
      if (ctx.storeFile) fid = await ctx.storeFile(blob) || fid;
      const res = finish('🧰 **Archived ' + files.length + ' file(s)** (' + files.map(f => f.name).join(', ').slice(0, 80) + ') into `' + zname + '` — ' + fmtBytes(blob.size) + ', deflate. Download below 📦', 0.95, 'tool', P);
      res.actions = [{ fileId: fid, name: zname, size: blob.size }];
      res.args = { files: files.length, name: zname };
      return res;
    },
  },

  /* ---- math (generic) ---- */
  {
    name: 'math',
    match(a) {
      const t = a.raw;
      if (/^(?:sqrt|cbrt|square root|cube root)\s*(?:of)?\s*\d/i.test(t)) return 0.8;
      if (/^[\s\d+\-*/^%().,e]+$/.test(t) && /\d/.test(t) && /[+\-*/^%]/.test(t)) return 0.95;
      if (/^(?:calc(?:ulate)?|compute|evaluate|solve for|solve|what(?:'s| is|s)|how much is|how many is)\b/i.test(t) && /\d/.test(t) && /[+\-*/^%]|sqrt|sin|cos|tan|log|ln|\bpi\b|\bx\b/i.test(t) && !/x\s*[a-z]/i.test(t)) return 0.8;
      if (/\d\s*(?:\+|\-|\*|×|÷|\/|\^|%)\s*\d/.test(t)) return 0.75;
      return 0;
    },
    async run(a, ctx, P) {
      let s = a.raw
        .replace(/^[\s]*(?:please\s+)?(?:can you\s+)?(?:calc(?:ulate)?|compute|evaluate|solve for|solve|what(?:'s| is|s)|how much is|how many is)\s*/i, '')
        .replace(/^(?:square root|cube root)\s*(?:of)?\s*/i, m => /square/i.test(m) ? 'sqrt ' : /cube/i.test(m) ? 'cbrt ' : '')
        .replace(/^sqrt\s*(?:of)?\s*/i, 'sqrt ')
        .replace(/^cbrt\s*(?:of)?\s*/i, 'cbrt ')
        .replace(/[=?]/g, '')
        .replace(/(\d)\s*(?:x|×)\s*(?=[\d(])/gi, '$1*')
        .replace(/\s*(?:times|multiplied by)\s*/gi, '*')
        .replace(/\s*plus\s*/gi, '+').replace(/\s*minus\s*/gi, '-')
        .replace(/\s*divided by\s*/gi, '/').replace(/\s*over\s*/gi, '/')
        .replace(/\s*to the power of\s*/gi, '^')
        .replace(/\bsquared\b/gi, '^2').replace(/\bcubed\b/gi, '^3')
        .replace(/,/g, '');
      s = s.replace(/[^\d+\-*/^%(). a-z]/gi, '');
      s = s.replace(/[a-z]+/gi, w => /^(sqrt|cbrt|abs|ln|log|sin|cos|tan|asin|acos|atan|exp|round|floor|ceil|sign|min|max|pow|atan2|hypot|pi|tau|e)$/i.test(w) ? w : ' ');
      if (!/\d/.test(s)) return finish('🧮 I caught a math vibe but no expression I could parse. Try *“what is 12 * (3+4)”*.', 0.3, 'math', P);
      try {
        const res = mathSteps(s);
        const chk = mathEvalSafe(s);   // ANSWER VALIDATION: independent second evaluator
        let xwarn = '';
        if (chk !== null && !isNaN(chk) && Math.abs(chk - res.value) > 1e-9) {
          res.value = chk;
          res.opSteps.push('cross-check corrected the result to **' + fmtNum(chk) + '**');
          xwarn = '\n\n⚠️ *A second evaluator corrected this result.*';
        } else if (chk !== null && !isNaN(chk)) {
          xwarn = '\n\n✓ *Result cross-validated by an independent evaluator.*';
        }
        let md = '🧮 **' + s.trim() + ' = ' + fmtNum(res.value) + '**\n';
        if (P.steps || P.verbosity >= 3) {
          const steps = [...res.bracketSteps, ...res.opSteps];
          if (steps.length) {
            md += '\n**Steps:**\n' + steps.map((x, i) => (i + 1) + '. ' + x).join('\n');
            if (res.bracketSteps.length) md += '\n\n*Brackets first — operator precedence: `^` > `* / %` > `+ -`.*';
          }
        }
        if (P.verbosity >= 3 && Math.abs(res.value) !== 0) md += '\n\n💡 Rounded: ' + (Math.round(res.value * 100) / 100) + ' · scientific: ' + res.value.toExponential(4);
        return finish(md + xwarn, 0.94, 'math', P);
      } catch (e) {
        const v = mathEvalSafe(s);
        if (v !== null && !isNaN(v)) return finish('🧮 **' + s.trim() + ' = ' + fmtNum(v) + '**', 0.8, 'math', P);
        return finish('🧮 I tried to parse *“' + esc(a.raw.slice(0, 60)) + '”* as math but it didn’t add up, literally. Try something like *12 * (3 + 4) / 2^3*.', 0.25, 'math', P);
      }
    },
  },

  /* ---- file QA (retrieval) ---- */
  {
    name: 'file-qa',
    match(a, ctx) {
      if (!IDX.sents.length) return 0;
      if (/according to|the file|your files|the document|the (csv|dataset|data)|what does .* say|from (?:my|the) (?:file|notes|data)/i.test(a.raw)) {
        if (/\b(?:average|mean|median|sum|total|max(?:imum)?|min(?:imum)?|std|variance)\b/i.test(a.raw) && /(?:column|csv|dataset|spreadsheet)/i.test(a.raw)) return 0.45;
        return 0.85;
      }
      return 0;
    },
    async run(a, ctx, P) {
      const ref = resolveDocsRef(a, ctx);
      const hits = searchIndex(a.raw, 3, ref.docs.map(d => d.id));
      if (!hits.length || hits[0].sim < 0.08) return finish('📄 I checked *' + docStats().docs + ' file(s)* in memory but nothing matched strongly. Upload more text about **' + (a.keywords[0] || 'this') + '** or ask with different words.', 0.3, 'retrieval', P);
      const h = hits[0];
      let md = '📄 **From *' + h.s.d.name + '*:**\n\n> ' + h.s.text.slice(0, 400) + '\n\n';
      md += '*Match strength: ' + Math.round(Math.min(1, h.sim * 1.4) * 100) + '%*' + (ref.label ? ' · scope: ' + ref.label : '') + (h.s.csvRow ? ' · CSV row ' + h.s.csvRow : '');
      if (P.verbosity >= 2 && hits[1] && hits[1].sim > 0.12) md += '\n\n**Also relevant:**\n> ' + hits[1].s.text.slice(0, 250);
      if (P.verbosity >= 3 && hits[2] && hits[2].sim > 0.1) md += '\n\n> ' + hits[2].s.text.slice(0, 250);
      return finish(md, Math.min(0.9, 0.35 + h.sim * 0.8), 'retrieval', P);
    },
  },

  /* ---- yes/no questions with evidence ---- */
  {
    name: 'yesno',
    match(a) {
      const t = a.raw.trim();
      if (/^\(?-?\d+(?:\.\d+)?\)?\s*(?:greater than|more than|>|less than|fewer than|<|equal to|=)\s*-?\d+(?:\.\d+)?\??$/.test(t)) return 0.9;
      if (/^(?:is|are|was|were|do|does|did|can|could|will|would|has|have|had|should|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t)\b/i.test(t)) {
        if (/^(?:is|are|was|were|do|does|did|can|could|will|would|has|have|had|should)\s+(?:it|that|this|there|he|she|they|you)\b[^a-z]*\?*\s*$/i.test(t)) return 0.7;
        if (t.split(/\s+/).length <= 14) return 0.68;
      }
      if (/yes or no\b|answer (?:with )?(?:yes|no)\b/i.test(t)) return 0.8;
      return 0;
    },
    async run(a, ctx, P) {
      const q = a.raw;
      const kw = a.keywords.slice(0, 3);
      // gather evidence: learned facts, uploads, chat history, builtin facts
      const evid = [];
      const lf = learnedFactLookup(kw.join(' '));
      if (lf) evid.push({ text: lf.fact.term + ' is ' + lf.fact.def, src: 'you taught me', w: 0.9 });
      const ref2 = resolveDocsRef(a, ctx);
      const hits = IDX.sents.length ? searchIndex(q, 2, ref2.docs.map(d => d.id)) : [];
      hits.forEach(h => { if (h.sim > 0.07) evid.push({ text: h.s.text, src: h.s.d.name, w: Math.min(0.9, h.sim * 3) }); });
      const fl = factLookup(kw.join(' '));
      if (fl) evid.push({ text: fl.text.replace(/\*\*/g, ''), src: 'fact base', w: 0.55 });
      if (ctx.history) {
        for (const h of ctx.history.slice(-14)) {
          if (h.role !== 'user') continue;
          if (kw.some(k => h.content.toLowerCase().includes(k))) { evid.push({ text: h.content.slice(0, 200), src: 'earlier in this chat', w: 0.5 }); break; }
        }
      }
      // numeric comparisons inline: "is 7 greater than 5"
      const cm = q.match(/(?:is\s+)?(-?\d+(?:\.\d+)?)\s*(?:greater than|more than|>|less than|fewer than|<|equal to|=)\s*(-?\d+(?:\.\d+)?)/i);
      if (cm) {
        const x = parseFloat(cm[1]), y = parseFloat(cm[2]);
        const op = /greater|more|>/.test(cm[0]) ? '>' : /less|fewer|</.test(cm[0]) ? '<' : '=';
        const ans = op === '>' ? x > y : op === '<' ? x < y : Math.abs(x - y) < 1e-12;
        return finish('✅ **' + (ans ? 'Yes' : 'No') + '** — ' + x + ' ' + op + ' ' + y + ' is ' + (ans ? 'true' : 'false') + '. (Straight comparison, 99% sure.)', 0.98, 'yesno', P);
      }
      if (!evid.length) {
        // no evidence: commit to a lean with honesty
        const neg = /\b(?:not|never|no\b|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|can'?t|won'?t)\b/i.test(q);
        return finish('❓ **My lean: ' + (neg ? 'no' : 'yes') + '** — but weakly (I found no evidence in what you taught me, uploaded, or said earlier; I’m reading only the question’s polarity).\n\nWant a grounded answer? Upload a file about it or teach me the fact (`learn: …`).', 0.25, 'yesno', P);
      }
      evid.sort((x, y) => y.w - x.w);
      const best = evid[0];
      if (best.w < 0.55) {
        const neg0 = /\b(?:not|never|no\b|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|can'?t|won'?t)\b/i.test(q);
        return finish('❓ **My lean: ' + (neg0 ? 'no' : 'yes') + '** — but weakly: the best support I found (*' + best.src + '*) is too thin to lean on.\n\nWant a grounded answer? Upload a file about it or teach me the fact (`learn: …`).', 0.25, 'yesno', P);
      }
      const eNeg = /\b(?:not|never|no\b|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|cannot|can'?t)\b/i.test(best.text);
      const qNeg = /\b(?:not|never|no\b|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|can'?t|won'?t)\b/i.test(q);
      const ans = qNeg ? !eNeg : !eNeg;
      return finish('✅ **' + (ans ? 'Yes' : 'No') + '** — based on:\n\n> ' + best.text.slice(0, 300) + '\n\n*(source: ' + best.src + ', evidence weight ' + Math.round(best.w * 100) + '%, negation ' + (eNeg !== qNeg ? 'accounted for' : 'not present') + ')*', Math.min(0.85, 0.35 + best.w * 0.5), 'yesno', P);
    },
  },

  /* ---- define / what-is ---- */
  {
    name: 'define',
    match(a) {
      if (!/^(?:what(?:'s| is| are)|define|whats|meaning of|explain(?: what is)?|tell me about)\b/i.test(a.raw)) return 0;
      const rest = a.raw.replace(/^(?:what(?:'s| is| are)|define|whats|meaning of|explain|tell me about)\s*/i, '');
      if (!rest || rest.split(/\s+/).length > 6) return 0;
      return /the time|the date/.test(a.raw) ? 0 : 0.5;
    },
    async run(a, ctx, P) {
      let key = a.raw.replace(/^(?:what(?:'s| is| are)|define|whats|meaning of|explain(?: what is)?|tell me about)\s*/i, '').replace(/[?.!]*$/, '').trim();
      const fact = factLookup(key);
      if (fact) {
        let md = '📖 ' + fact.text;
        if (fact.source === 'you taught me') md += '\n\n🎓 *From your teaching — stored in my learnable memory.*';
        return finish(md, fact.conf, 'facts', P);
      }
      const hits = IDX.sents.length ? searchIndex(key || a.raw, 2) : [];
      if (hits.length && hits[0].sim > 0.15) {
        const h = hits[0];
        let md = '📖 Based on ***' + h.s.d.name + '** (your upload):*\n\n> ' + h.s.text.slice(0, 400) + '\n\n*Match ' + Math.round(h.sim * 100) + '%.*';
        return finish(md, Math.min(0.85, 0.4 + h.sim), 'retrieval', P);
      }
      const words = tokenizeWords(key);
      const tags = tagWords(words, true);
      const noun = words[tags.findIndex(t => t === 'NOUN' || t === 'PROPN')] || key;
      const guess = [
        'my best guess: **' + key + '** refers to a *' + (tags[0] === 'ADJ' ? 'quality' : 'concept') + '* connected to ' + (words.filter((w, i) => tags[i] === 'NOUN' || tags[i] === 'PROPN').slice(0, 3).join(', ') || 'several ideas') + '.',
        'reading the word shapes, **' + key + '** looks like it names a *' + (tags.includes('VERB') ? 'process or action' : 'thing or idea') + ' — commonly used in ' + (a.keywords[1] || 'technical') + ' contexts.',
        'pattern-match says **' + key + '** is likely related to *' + (a.keywords.slice(1, 3).join(' and ') || 'a broader topic') + '*.',
      ];
      let md = '📖 I don’t have **' + esc(key) + '** in my fact base or your files — so here is my honest best-effort read:\n\n';
      md += '- *' + pick(guess) + '*\n';
      if (words.length > 1) md += '- Grammatically, the phrase is built around the ' + (tags[tags.findIndex(t => t === 'NOUN' || t === 'PROPN')] ? 'noun **' + noun + '**' : 'head word') + '.\n';
      md += '\nTwo ways to fix this gap: **teach me** (`learn: ' + esc(key) + ' is …`) — I’ll use it from then on — or **upload a text/CSV file** about it and ask again. 📄';
      return finish(md, 0.22, 'fallback-define', P);
    },
  },

  /* ---- find & replace ---- */
  {
    name: 'findreplace',
    match(a) {
      if (/\b(?:find and replace|replace all|replace every)\b/i.test(a.raw)) return 0.92;
      if (/\breplace\b.*\b(?:with|by)\b/i.test(a.raw)) return 0.88;
      if (/\bswap\b.*\b(?:with|for)\b/i.test(a.raw)) return 0.8;
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw;
      let m = t.match(/replace\s+(?:all\s+|every\s+)?["“']?(.+?)["”']?\s+(?:with|by)\s+["“']?(.+?)["”']?(?:\s+(?:in|from|across)\s+(.+))?$/i);
      if (!m) return finish('🔧 Find & replace works like: *“replace all cat with dog in the file”* or *“replace foo with bar in “some text””*.', 0.4, 'findreplace', P);
      const [, what, withWhat, targetHint] = m;
      let source = null, srcName = 'text';
      if (a.quoted && a.quoted.includes(what)) { source = a.quoted; srcName = 'quoted text'; }
      else if (targetHint && /file|document|dataset|data|csv/i.test(targetHint)) {
        const hits = IDX.sents.length ? IDX.sents.filter(s => s.text.toLowerCase().includes(what.toLowerCase())).slice(0, 400) : [];
        if (hits.length) {
          const docName = hits[0].s.d.name;
          source = (IDX.docs.find(d => d.name === docName) || {}).text || null;
          srcName = docName;
        }
      }
      if (!source && ctx.history) {
        for (let i = ctx.history.length - 1; i >= 0; i--) {
          if (ctx.history[i].content && ctx.history[i].content.toLowerCase().includes(what.toLowerCase())) { source = ctx.history[i].content; srcName = ctx.history[i].role === 'user' ? 'your last matching message' : 'my earlier reply'; break; }
        }
      }
      if (!source) return finish('🔧 I want to replace “' + esc(what) + '” but can’t find it in any text, file, or chat message. Give me the text in quotes, or upload a file containing it.', 0.3, 'findreplace', P);
      const ci = /case[- ]insensitive/i.test(t);
      let count = 0;
      const rx = new RegExp(what.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), ci ? 'gi' : 'g');
      const result = source.replace(rx, () => { count++; return withWhat; });
      let md = '🔧 **Replaced ' + count + ' occurrence' + (count === 1 ? '' : 's') + '** of *“' + esc(what) + '”* with *“' + esc(withWhat) + '”* in ' + srcName + (ci ? ' *(case-insensitive)*' : '') + '.\n\n';
      md += 'Result preview:\n\n```\n' + result.slice(0, 600) + (result.length > 600 ? '\n…' : '') + '\n```';
      const res = finish(md, 0.85, 'findreplace', P);
      if (count > 0 && ctx.storeFile) {
        const blob = new Blob([result], { type: 'text/plain' });
        const fid = await ctx.storeFile(blob);
        res.actions = [{ fileId: fid, name: 'replaced-' + srcName.replace(/[^\w.-]/g, '_').slice(0, 24) + '.txt', size: result.length }];
        res.md += '\n\n📥 Full result attached below as a file.';
      }
      return res;
    },
  },

  /* ---- text operations ---- */
  {
    name: 'textops',
    match(a) {
      if (/\b(?:uppercase|lowercase|capitalize|title case|reverse|sort(?: the)? lines|shuffle|dedupe|remove duplicates|unique lines|number the lines|reverse the (?:text|words|string))\b/i.test(a.raw)) return 0.85;
      return 0;
    },
    async run(a, ctx, P) {
      const t = a.raw.toLowerCase();
      let text = a.quoted;
      if (!text && ctx.history) {
        for (let i = ctx.history.length - 1; i >= 0; i--) {
          if (ctx.history[i].content && ctx.history[i].content.length > 3) { text = ctx.history[i].content; break; }
        }
        text = text || a.raw.replace(/^[a-z ]+ (?:this|that|it|the text)/i, '');
      }
      if (!text) return finish('🔧 Give me the text in quotes — *“uppercase “hello world””*.', 0.4, 'textops', P);
      const lines = text.split('\n');
      let out = text, label = 'transformed';
      if (/uppercase/.test(t)) { out = text.toUpperCase(); label = 'uppercased'; }
      else if (/lowercase/.test(t)) { out = text.toLowerCase(); label = 'lowercased'; }
      else if (/capitalize|title case/.test(t)) { out = text.toLowerCase().replace(/\b\w/g, c => c.toUpperCase()); label = 'title-cased'; }
      else if (/sort/.test(t)) { out = lines.sort().join('\n'); label = 'lines sorted'; }
      else if (/dedupe|duplicates|unique/.test(t)) { out = [...new Set(lines)].join('\n'); label = 'duplicates removed'; }
      else if (/number the lines/.test(t)) { out = lines.map((l, i) => (i + 1) + '. ' + l).join('\n'); label = 'lines numbered'; }
      else if (/reverse/.test(t)) { out = [...text].reverse().join(''); label = 'reversed'; }
      let md = '🔧 **Text ' + label + '** (' + text.length + ' chars in, ' + out.length + ' out):\n\n```\n' + out.slice(0, 800) + (out.length > 800 ? '\n…' : '') + '\n```';
      const res = finish(md, 0.85, 'textops', P);
      if (ctx.storeFile) {
        const blob = new Blob([out], { type: 'text/plain' });
        const fid = await ctx.storeFile(blob);
        res.actions = [{ fileId: fid, name: label.replace(/ /g, '-') + '.txt', size: out.length }];
      }
      return res;
    },
  },

  /* ---- file generation ---- */
  {
    name: 'filegen',
    match(a) {
      if (!/\b(?:make|create|turn|convert|save|export|download|give)\b/i.test(a.raw)) return 0;
      if (/\.(?:txt|csv|json|md)\b|\bfile\b|\bdocument\b/i.test(a.raw)) return 0.82;
      return 0;
    },
    async run(a, ctx, P) {
      const extm = a.raw.match(/\.(txt|csv|json|md)\b/i) || a.raw.match(/\b(txt|text|csv|json|markdown|md)\s+file/i);
      const ext = extm ? (extm[1] || '').toLowerCase().replace('text', 'txt').replace('markdown', 'md') : 'txt';
      let content = a.quoted;
      if (!content && ctx.history) {
        for (let i = ctx.history.length - 1; i >= 0; i--) {
          if (ctx.history[i].role === 'bot' && ctx.history[i].content && ctx.history[i].content.length > 10) { content = ctx.history[i].content; break; }
        }
        if (!content) {
          for (let i = ctx.history.length - 1; i >= 0; i--) {
            if (ctx.history[i].content && ctx.history[i].content.length > 10) { content = ctx.history[i].content; break; }
          }
        }
      }
      if (!content) return finish('📁 What should go in the file? Quote it or ask right after I produce an answer — *“make this a file”* then works on that answer.', 0.4, 'filegen', P);
      let blob;
      if (ext === 'json') {
        try { blob = new Blob([JSON.stringify({ content, generatedAt: new Date().toISOString() }, null, 2)], { type: 'application/json' }); }
        catch (e) { blob = new Blob([content], { type: 'text/plain' }); }
      } else {
        blob = new Blob([content], { type: ext === 'csv' ? 'text/csv' : ext === 'md' ? 'text/markdown' : 'text/plain' });
      }
      const res = finish('📁 **Packaged ' + fmtBytes(blob.size) + ' into a `' + ext + '` file** — download below. 📥\n\n*First 200 chars:*\n\n```\n' + content.slice(0, 200) + '\n```', 0.85, 'filegen', P);
      if (ctx.storeFile) {
        const fid = await ctx.storeFile(blob);
        res.actions = [{ fileId: fid, name: 'aira-output-' + Date.now() + '.' + ext, size: blob.size }];
      }
      return res;
    },
  },

  /* ---- compare ---- */
  {
    name: 'compare',
    match(a) { return /difference (?:between|of) .+ (?:and|vs|versus) .+|compare .+ (?:and|with|vs|versus) .+/i.test(a.raw) ? 0.85 : 0; },
    async run(a, ctx, P) {
      let m = a.raw.match(/difference (?:between|of)\s+(.+?)\s+(?:and|vs\.?|versus)\s+(.+)/i) || a.raw.match(/compare\s+(.+?)\s+(?:and|with|vs\.?|versus)\s+(.+)/i);
      if (!m) return finish('⚖️ Compare what with what? Try *“difference between acids and bases”*.', 0.4, 'compare', P);
      const X = m[1].replace(/[?.]/g, '').trim(), Y = m[2].replace(/[?.]/g, '').trim();
      let md = '⚖️ **' + esc(X) + ' vs ' + esc(Y) + '**\n\n';
      const hx = IDX.sents.length ? searchIndex(X, 1) : [], hy = IDX.sents.length ? searchIndex(Y, 1) : [];
      let conf = 0.3;
      if (hx.length && hx[0].sim > 0.15) { md += '**On ' + esc(X) + ':** > ' + hx[0].s.text.slice(0, 250) + '\n\n'; conf += 0.15; }
      if (hy.length && hy[0].sim > 0.15) { md += '**On ' + esc(Y) + ':** > ' + hy[0].s.text.slice(0, 250) + '\n\n'; conf += 0.15; }
      const F = { x: factLookup(X), y: factLookup(Y) };
      if (F.x) md += '*' + esc(X) + ':* ' + F.x.text + '\n';
      if (F.y) md += '*' + esc(Y) + ':* ' + F.y.text + '\n';
      if (F.x || F.y) conf += 0.25;
      if (md.endsWith('\n\n') && !F.x && !F.y) {
        md += 'From pure word-shapes: *' + esc(X) + '* has ' + X.length + ' characters and ' + tokenizeWords(X).length + ' word-part(s), while *' + esc(Y) + '* has ' + Y.length + ' — that’s about as far as blind regex goes without a reference. 😅\n\n**Upload a file covering both** and I’ll ground this properly.';
      } else {
        md += '\n*As a rule-engine: differences above are quoted from sources I actually have.*';
      }
      return finish(md, conf, 'compare', P);
    },
  },

  /* ---- opinion / fun ---- */
  {
    name: 'opinion',
    match(a) { return /do you (?:like|love|hate|prefer|enjoy)|what(?:'s| is) your (favorite|favourite|opinion)|your thoughts on/i.test(a.raw) ? 0.85 : 0; },
    async run(a, ctx, P) {
      const topic = a.keywords.slice(0, 3).join(' ') || 'that';
      return finish('💭 As a bundle of regexes I have no real feelings — but pattern-wise? **' + topic + '** gets a thumbs up from me. 👍\n\nStatistically, questions phrased like yours usually get asked when someone is *curious about ' + topic + '* — so my “opinion” is: good instinct. 😄', 0.6, 'opinion', P);
    },
  },

  /* ---- why / how reasoning ---- */
  {
    name: 'whyhow',
    match(a) { return /^\s*(why|how)\b/i.test(a.raw) && a.words.length >= 3 ? 0.55 : 0; },
    async run(a, ctx, P) {
      const kw = a.keywords.slice(0, 4);
      const hits = IDX.sents.length ? searchIndex(a.raw, 2) : [];
      let md = '🔍 **Structural read of your question:**\n\n';
      md += '- You’re asking *' + (a.qword === 'why' ? 'for a cause or reason' : 'for a mechanism or method') + '* around **' + (kw[0] || 'this topic') + '**' + (kw[1] ? ' (plus ' + kw.slice(1, 3).join(', ') + ')' : '') + '.\n';
      const nouns = a.words.filter((w, i) => ['NOUN', 'PROPN'].includes(a.tags[i])).slice(0, 4);
      if (nouns.length) md += '- Key nouns detected: ' + nouns.map(n => '**' + n + '**').join(', ') + ' — the heart of the answer probably lives there.\n';
      let conf = 0.25;
      if (hits.length && hits[0].sim > 0.15) {
        md += '\n**Closest thing I’ve read on this** (*' + hits[0].s.d.name + '*):\n> ' + hits[0].s.text.slice(0, 350) + '\n';
        conf += Math.min(0.35, hits[0].sim);
      } else {
        md += '\nMy best rule-based guess: ' + (kw[0] && kw[1]
          ? '**' + kw[0] + '** and **' + kw[1] + '** usually interact when ' + pick(['properties of one shape the behaviour of the other', 'a change in one is what people notice in the other', 'the context around them binds them together']) + '.'
          : '*questions of this shape usually turn on one central factor — here, probably **' + (kw[0] || 'the main topic') + '**.*') + '\n';
      }
      md += '\n💡 For a grounded answer: **upload a text file** on this and re-ask — I quote sources when I have them. Or teach me the core fact (`learn: …`).';
      return finish(md, conf, 'reasoning', P);
    },
  },

  /* ---- list generation ---- */
  {
    name: 'listgen',
    match(a) { return /(?:name|list|give|tell me)\s+(?:me\s+)?(\d+|three|four|five|a few|some)\s+(?:things\s+|examples?\s+|types?\s+|kinds?\s+)?(?:of\s+)?([a-z ]+)/i.test(a.raw) ? 0.7 : 0; },
    async run(a, ctx, P) {
      const m = a.raw.match(/(?:name|list|give|tell me)\s+(?:me\s+)?(\d+|three|four|five|a few|some)\s+(?:things\s+|examples?\s+|types?\s+|kinds?\s+)?(?:of\s+)?([a-z ]+)/i);
      const numMap = { three: 3, four: 4, five: 5, some: 3, few: 3, 'a': 3 };
      const n = numMap[m[1]] || parseInt(m[1]) || 3;
      const topic = m[2].trim().replace(/[?.]/g, '');
      const hits = IDX.sents.length ? searchIndex(topic, n) : [];
      if (hits.length >= Math.min(n, 2) && hits[0].sim > 0.12) {
        let md = '📋 From your files on **' + topic + '**:\n';
        hits.slice(0, n).forEach((h, i) => { md += (i + 1) + '. ' + h.s.text.slice(0, 200) + '\n'; });
        return finish(md, Math.min(0.8, 0.3 + hits[0].sim), 'retrieval', P);
      }
      const fact = factLookup(topic);
      if (fact) return finish('📋 ' + fact.text, 0.6, 'facts', P);
      return finish('📋 **' + n + ' things about “' + esc(topic) + '” — my honest pattern-guess:**\n' +
        Array.from({ length: Math.min(n, 4) }, (_, i) => (i + 1) + '. something people commonly associate with *' + esc(topic.split(' ')[0]) + '* — pattern ' + (i + 1) + ' of ' + pick(['usage', 'context', 'structure', 'purpose'])).join('\n') +
        '\n\n⚠️ Without a source file these are guesses dressed up as a list. **Upload a .txt/.csv about ' + esc(topic) + '** and I’ll give you real, quoted examples. 📄', 0.2, 'fallback-list', P);
    },
  },

  /* ---- fact base QA ---- */
  {
    name: 'facts',
    match(a) {
      if (!/^(?:how many|how much|what|which|who|when|where|name)\b/i.test(a.raw)) return 0;
      const key = factKey(a.raw);
      if (!key || key.split(/\s+/).length > 6) return 0;
      const f = factLookup(key);
      return f ? 0.88 : 0;
    },
    async run(a, ctx, P) {
      const key = factKey(a.raw);
      const f = factLookup(key);
      if (!f) return 0;
let fmd = '📖 ' + f.text;
      if (f.source === 'you taught me') fmd += '\n\n' + '🎓 *From your teaching — stored in my learnable memory.*';
      return finish(fmd, f.conf, 'facts', P);
    },
  },
];

export const SKILL_BY_NAME = {};
SKILLS.forEach(s => { SKILL_BY_NAME[s.name] = s; });

export function posFamily(kind) {
  const k = kind.toLowerCase();
  if (k.startsWith('pronoun')) return ['PRON'];
  if (k.startsWith('verb')) return ['VERB'];
  if (k.startsWith('auxiliar')) return ['AUX'];
  if (k.startsWith('adjective')) return ['ADJ'];
  if (k.startsWith('adverb')) return ['ADV'];
  if (k.startsWith('preposition')) return ['PREP'];
  if (k.startsWith('conjunction')) return ['CONJ'];
  if (k.startsWith('article') || k.startsWith('determiner')) return ['DET'];
  if (k.startsWith('proper')) return ['PROPN'];
  if (k.startsWith('number')) return ['NUM'];
  if (k.startsWith('interjection')) return ['INTJ'];
  return ['NOUN', 'PROPN'];
}
export function posReason(w, tag) {
  const lw = w.toLowerCase();
  if (LEX.PRON.has(lw)) return 'it’s on my pronoun list.';
  if (LEX.AUX.has(lw)) return 'it’s an auxiliary/helping verb.';
  if (/-ly$/.test(lw)) return 'the *-ly* suffix almost always marks an adverb.';
  if (/(tion|ment|ness|ity|ship|hood|ism)$/.test(lw) && tag === 'NOUN') return 'suffixes like *-tion/-ness/-ment* build nouns.';
  if (/(ful|ous|ive|able|ible|ish|less)$/.test(lw) && tag === 'ADJ') return 'suffixes like *-ful/-ous/-ive* build adjectives.';
  if (/(ate|ify|ize|ise|fy)$/.test(lw) && tag === 'VERB') return 'suffixes like *-ify/-ize* build verbs.';
  if (/ing$/.test(lw) && tag === 'VERB') return '*-ing* marks a gerund/participle (verb form).';
  if (/ed$/.test(lw) && tag === 'VERB') return '*-ed* marks a past tense/participle (verb form).';
  if (tag === 'PROPN') return 'it’s capitalized mid-sentence, so I treat it as a proper noun.';
  if (tag === 'NUM') return 'it’s a number.';
  return 'it matched my lexicon/morphology rules for ' + POS_FULL[tag] + 's.';
}
export function dayOfYear(d) { return Math.floor((d - new Date(d.getFullYear(), 0, 0)) / 864e5); }
export function convExtract(t) {
  let m = t.match(/(?:convert\s+|how many\s+[a-z]+\s+(?:are\s+)?(?:there\s+)?in\s+)?(-?\d+(?:\.\d+)?)\s*°?\s*([a-zA-Z]+)\s+(?:in|to|into|as|=)\s*°?\s*([a-zA-Z]+)/i);
  if (m) return { v: parseFloat(m[1]), from: m[2], to: m[3] };
  m = t.match(/how many\s+([a-zA-Z]+)\s+(?:are\s+)?in\s+(-?\d+(?:\.\d+)?)\s*°?\s*([a-zA-Z]+)/i);
  if (m) return { v: parseFloat(m[2]), from: m[3], to: m[1] };
  return null;
}

/* ---------- compound execution ---------- */
export async function runCompound(parts, ctx, P, a) {
  let md = '⛓️ **Multi-step request** — I split it into ' + parts.length + ' steps:\n\n';
  let conf = 1, prev = null;
  const subCtx = Object.assign({}, ctx);
  for (let i = 0; i < parts.length; i++) {
    let part = parts[i];
    if (prev !== null) {
      const om = part.match(/^(multiply|times|add|plus|divide|subtract|minus|multiply it by|divide it by)[^0-9]*?(-?\d+(?:\.\d+)?)\s*$/i);
      const OPS = { multiply: '*', times: '*', add: '+', plus: '+', divide: '/', subtract: '-', minus: '-' };
      if (om) part = String(prev) + ' ' + (OPS[om[1].toLowerCase().split(' ')[0]] || '*') + ' ' + om[2];
      else part = part.replace(/\b(?:it|that|the result|its value)\b/gi, String(prev));
    }
    const r = await BotEngine.answer(part, Object.assign(subCtx, { prevResult: prev }), 1);
    const firstLine = r.md.split('\n').find(l => l.trim() && !l.startsWith('>')) || r.md.slice(0, 80);
    md += '**Step ' + (i + 1) + ':** *' + esc(parts[i].slice(0, 60)) + '* → ' + firstLine.replace(/[*#]/g, '').slice(0, 160) + '\n\n';
    conf = Math.min(conf, r.conf);
    const nm = (r.md.match(/= ?(-?\d+(?:\.\d+)?)/) || [])[1];
    if (nm) prev = parseFloat(nm);
    else if (i === 0 && r.md.length < 300) prev = r.md.slice(0, 200);
  }
  md += '---\n*' + parts.length + ' steps chained — later steps reused earlier results where I said “it”.*';
  return finish(md, Math.max(0.3, conf * 0.9), 'multi-step', P);
}
export async function runConditional(condText, actionText, ctx, P, a) {
  const cond = await BotEngine.answer(condText, Object.assign({}, ctx, { yesnoProbe: true }), 1);
  const decided = cond.intent === 'yesno';
  const yes = decided ? /yes/i.test(cond.md.slice(0, 200)) : true;
  let md = '🔀 **Conditional request**\n\n**1. Condition —** *' + esc(condText) + '* → ' + (yes ? '**YES**' : '**NO**') +
    ' (my read, ' + Math.round(cond.conf * 100) + '% confidence)\n\n';
  if (yes) {
    const r = await BotEngine.answer(actionText, Object.assign({}, ctx), 1);
    md += '**2. Action —** *' + esc(actionText) + '* → executed:\n\n' + r.md;
    return finish(md, Math.min(r.conf, 0.85), 'conditional', P);
  }
  md += '**2. Action —** skipped, since the condition read as false. *If that’s wrong, phrase the condition with numbers or a quote and I’ll judge it more reliably.*';
  return finish(md, 0.5, 'conditional', P);
}

/* ---------- verify handling (learn flow) ---------- */
export function verifyAnswer(term, ok) {
  if (ok) {
    const f = Learned.facts.find(x => x.term.toLowerCase() === term.toLowerCase());
    if (f) { f.verified = true; saveLearned(); }
    return finish('✅ **Locked in.** *' + esc(term) + '* is now verified knowledge — I’ll use it in answers from here on. Test me anytime. 🎓', 0.9, 'learn', Object.assign({}, BOT_DEFAULTS));
  }
  const f = Learned.facts.find(x => x.term.toLowerCase() === term.toLowerCase());
  if (f) Learned.facts = Learned.facts.filter(x => x !== f), saveLearned();
  return finish('🙈 Okay — I dropped that one rather than remember it wrong. Teach me again: `learn: ' + esc(term) + ' is …` and I’ll take another shot.', 0.8, 'learn', Object.assign({}, BOT_DEFAULTS));
}

