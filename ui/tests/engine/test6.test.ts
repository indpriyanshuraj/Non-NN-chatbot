// aira · tests/engine/test6.test.ts
// Converted from test6.cjs. It imports src/ directly now — the harness bundle and
// the hand-rolled global stubs are gone (see tests/setup-engine.ts).

import { describe, it } from 'vitest';
import { BotEngine } from '../../src/engine/engine.js';
import { ok, assertClean } from '../helpers/ok.js';

describe('test6 (v3 regression)', () => {
  it('test6', async () => {
// ---- test6 (v3 regression) ----
global.indexedDB = { open: () => { throw 0 } };
global.requestAnimationFrame = f => setTimeout(f, 0);
global.matchMedia = () => ({ matches: false });
global.localStorage = (() => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; })();



const has = (r, s) => String(r.md || r).includes(s);

  const P = { params: {} };
  ok(BotEngine.examplesCount() >= 100, 'example dataset >=100', BotEngine.examplesCount());
  let r = await BotEngine.answer('what is 15% of 80', P);
  ok(r.route && Array.isArray(r.route.probs) && r.route.probs.length >= 2 && r.route.probs[0].p > 0.3, 'route probs attached');
  ok(r.intent === 'percent' && has(r, '12'), 'percent still works', r.md);
  r = await BotEngine.answer('learn: prime number is only divisible by 1 and itself', P);
  ok(r.intent === 'learn' && /did I get that right|right\?/i.test(r.md), 'learn asks for verification', r.md);
  ok(r.verify && r.verify.term === 'prime number', 'verify payload set');
  ok(BotEngine.learnedCount().facts >= 1, 'learnedCount tracks facts');
  r = await BotEngine.answer('what is a prime number', P);
  ok(/divisible only by 1 and itself|only divisible by 1 and itself/.test(r.md.replace(/\*/g, '')), 'define uses learned fact', r.md);
  r = BotEngine.verifyAnswer('prime number', true);
  ok(/locked in|verified/i.test(r.md), 'verify yes locks in', r.md);
  r = await BotEngine.answer('what is a prime number', P);
  ok(/from your teaching/i.test(r.md), 'verified fact cites source', r.md);
  r = BotEngine.verifyAnswer('prime number', false);
  ok(/dropped|unlearn|teach me again/i.test(r.md), 'verify no unlearns', r.md);
  r = await BotEngine.answer('learn element: xenon Xe 54 131.29', P);
  ok(/xenon/i.test(r.md) && r.verify, 'learn element stored', r.md);
  r = await BotEngine.answer('atomic number of xenon', P);
  ok(r.intent === 'chemistry' && has(r, '54'), 'taught element queryable', r.md);
  r = await BotEngine.answer('atomic number of livermorium', P);
  ok(/haven.t learned|teach/i.test(r.md), 'unknown element offers teaching', r.md);
  r = await BotEngine.answer('encrypt secret plans', P);
  ok(r.clarify && r.clarify.tool === 'aes' && /key/i.test(r.md), 'aes asks for key once', r.md);
  r = await BotEngine.answer('encrypt secret plans', { params: {}, noClarify: new Set(['aes']) });
  ok(!r.clarify && /default/i.test(r.md) && /encrypted/i.test(r.md), 'rejected clarify -> default key', r.md);
  r = await BotEngine.answer('compute 2 + 3 then multiply by 4', P);
  ok(r.intent === 'multi-step' && /5/.test(r.md) && /20/.test(r.md), 'compound then-steps', r.md);
  r = await BotEngine.answer('if 7 > 3 then compute 6 * 7', P);
  ok(r.intent === 'conditional' && /YES/i.test(r.md) && /42/.test(r.md), 'if-then true branch', r.md);
  BotEngine.setDocs([{ id: 'd1', name: 'metals.txt', type: 'text', text: 'Sodium is a soft metal that reacts with water. Copper conducts electricity well.' }]);
  r = await BotEngine.answer('is copper mentioned anywhere', { params: {}, docs: [{ id: 'd1', name: 'metals.txt', type: 'text', text: 'Sodium is a soft metal that reacts with water. Copper conducts electricity well.' }] });
  ok(r.intent === 'yesno' && /yes/i.test(r.md.slice(0, 140)) && /metals.txt/.test(r.md), 'yesno cites file evidence', r.md);
  r = await BotEngine.answer('what is my name', { params: {}, facts: [{ k: 'name', v: 'Priyanshu' }], history: [] });
  ok(r.intent === 'memory' && /priyanshu/i.test(r.md), 'memory recalls name', r.md);
  r = await BotEngine.answer('replace all cat with dog in "the cat sat with another cat"', P);
  ok(r.intent === 'findreplace' && /2 occurrence/.test(r.md) && /dog/.test(r.md), 'findreplace', r.md);
  r = await BotEngine.answer('uppercase "make this loud"', P);
  ok(r.intent === 'textops' && /MAKE THIS LOUD/.test(r.md), 'uppercase transform', r.md);
  r = await BotEngine.answer('make this a txt file', { params: {}, storeFile: async b => 'f1', history: [{ role: 'bot', content: 'important computed result: 42' }] });
  ok(r.intent === 'filegen' && r.actions && r.actions[0].fileId === 'f1', 'filegen action', r.md);
  const r1 = await BotEngine.answer('what about it then, hmm?', P);
  ok(!/i don.?t know/i.test(r1.md), 'never says I dont know', r1.md);
  r = await BotEngine.answer('molar mass of H2SO4', P);
  ok(/98/.test(r.md), 'molar mass', r.md);
  r = await BotEngine.answer('find the pronouns in "she loves him"', P);
  ok(/she/.test(r.md) && /him/.test(r.md), 'grammar', r.md);
  BotEngine.clearLearned();
    assertClean('test6');
  });
});
