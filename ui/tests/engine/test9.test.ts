// aira · tests/engine/test9.test.ts
// Converted from test9.cjs. It imports src/ directly now — the harness bundle and
// the hand-rolled global stubs are gone (see tests/setup-engine.ts).

import { describe, it } from 'vitest';
import { BotEngine } from '../../src/engine/engine.js';
import { ok, assertClean } from '../helpers/ok.js';

describe('test9: word-problems + pipeline outcomes', () => {
  it('test9', async () => {
// ---- test9: word-problems + pipeline outcomes ----
global.indexedDB = { open: () => { throw 0 } };
global.requestAnimationFrame = f => setTimeout(f, 0);
global.matchMedia = () => ({ matches: false });
global.localStorage = (() => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; })();




  const P = { params: {} };
  const cases = [
    ['I have 7 books and buy 4 more. How many are there now?', '11', 'addition'],
    ['There were seven books initially. Four additional books were added.', '11', 'addition'],
    ['Start with seven books and add another four.', '11', 'addition'],
    ['What do I get if I combine 7 and 4?', '11', 'addition'],
    ['A box contains 7 books and another box contains 4. Find the total.', '11', 'addition'],
    ['Take 4 from 7', '3', 'subtraction'],
    ['7 fewer than 12', '5', 'comparison'],
    ['12 is how much greater than 7?', '5', 'comparison'],
    ['I had 12 apples and gave away 5', '7', 'subtraction'],
    ['20 shared equally between 4', '5', 'division'],
    ['15% of 80', '12', null],
  ];
  for (const [q, expect, op] of cases) {
    const r = await BotEngine.answer(q, P);
    ok(String(r.md).includes(expect), 'word: ' + q + ' => ' + expect, r.md.slice(0, 120));
    if (op) ok(r.intent === 'word-problem' && r.route.args && r.route.args.op === op, '  op=' + op + ' (semantic repr)', JSON.stringify(r.route.args || r.route.probs[0]));
  }
  const r2 = await BotEngine.answer('Add 5', P);
  ok(/Add 5 to what/i.test(r2.md), 'ambiguous: Add 5 -> one focused clarification', r2.md.slice(0, 100));
  const r3 = await BotEngine.answer('what is 2 + 3', P);
  ok(r3.intent === 'math' && /5/.test(r3.md), 'plain math still routed to math skill', r3.intent);
  ok(/cross-validated/.test(r3.md), 'math result carries validation note', r3.md.slice(-160));
  const r4 = await BotEngine.answer('what did i just ask', { params: {}, history: [{ id: 'h1', role: 'user', content: 'Tell me about gravity waves' }, { id: 'h2', role: 'bot', content: 'ok' }, { id: 'h3', role: 'user', content: 'what did i just ask' }] });
  ok(/gravity waves/i.test(r4.md), 'history recall: what did I just ask', r4.md.slice(0, 100));
  const r5 = await BotEngine.answer('hello', P);
  ok(r5.route.outcome === 'answered', 'outcome label: answered', r5.route.outcome);
  const r6 = await BotEngine.answer('Add 5', P);
  ok(r6.route.outcome, 'outcome label present', r6.route.outcome);
    assertClean('test9');
  });
});
