// aira · tests/engine/test7.test.ts
// Converted from test7.cjs. It imports src/ directly now — the harness bundle and
// the hand-rolled global stubs are gone (see tests/setup-engine.ts).

import { describe, it } from 'vitest';
import { BotEngine } from '../../src/engine/engine.js';
import { ok, assertClean } from '../helpers/ok.js';

describe('test7 (v5 regression)', () => {
  it('test7', async () => {
// ---- test7 (v5 regression) ----
global.indexedDB = { open: () => { throw 0 } };
global.requestAnimationFrame = f => setTimeout(f, 0);
global.matchMedia = () => ({ matches: false });
global.localStorage = (() => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; })();



const has = (r, s) => String(r.md || r).includes(s);
const DOCS = [
  { id: 'd1', name: 'physics.txt', type: 'text', text: 'Copper conducts electricity very well. The boiling point of copper is 2835 K. Iron melts at 1811 K and is used in bridges.' },
  { id: 'd2', name: 'elements.csv', type: 'csv', text: 'name,melting_point,density\niron,1811,7.87\ncopper,1358,8.96\ngold,1337,19.3' },
];

  const P = { params: {} };
  BotEngine.setDocs(DOCS);
  let r1 = await BotEngine.answer('what does this say about copper', { params: {}, docs: DOCS });
  let r2 = await BotEngine.answer('what does this say about copper', { params: {}, docs: DOCS, newDocs: ['elements.csv'] });
  const p1 = r1.route.probs.find(p => p.i === 'file-qa' || p.i === 'retrieval'), p2 = r2.route.probs.find(p => p.i === 'file-qa' || p.i === 'retrieval');
  ok(r2.route.boostNote && /uploaded/.test(r2.route.boostNote), 'boost note', r2.route.boostNote);
  ok(p2 && p1 && p2.p > p1.p, 'file-qa higher with fresh upload');
  let r3 = await BotEngine.answer('average of melting_point', { params: {}, docs: DOCS });
  let r4 = await BotEngine.answer('average of melting_point', { params: {}, newDocs: ['elements.csv'], docs: DOCS });
  const c3 = r3.route.probs.find(p => p.i === 'csv-stats'), c4 = r4.route.probs.find(p => p.i === 'csv-stats');
  ok(c4 && c3 && c4.s > c3.s && r4.route.probs[0].i === 'csv-stats', 'csv-stats boosted');
  let r = await BotEngine.answer('what does elements.csv say about gold', P);
  ok(/1337|gold/.test(r.md), 'refer by exact name', r.md.slice(0, 120));
  r = await BotEngine.answer('average of density in the csv', P);
  ok(r.intent === 'csv-stats', 'refer by type: the csv', r.md.slice(0, 100));
  r = await BotEngine.answer('summarize the first file', P);
  ok(r.intent === 'summarize' && /physics/.test(r.md), 'refer by ordinal', r.md.slice(0, 100));
  r = await BotEngine.answer('what does the file about bridges say', P);
  ok(/1811|bridges/.test(r.md), 'refer by topic', r.md.slice(0, 120));
  r = await BotEngine.answer('what files do you have', P);
  ok(r.intent === 'files' && /physics.txt/.test(r.md) && /elements.csv/.test(r.md), 'files-list', r.md.slice(0, 120));
  r = await BotEngine.answer('sha512 of "hello world"', P);
  ok(r.route.args && r.route.args.algo === 'sha512' && r.route.args.text === 'hello world', 'hash quoted+algo');
  r = await BotEngine.answer('hash this using sha1: aira', P);
  ok(r.route.args && r.route.args.algo === 'sha1' && r.route.args.text === 'aira', 'hash this using sha1');
  r = await BotEngine.answer('md5 of hello', P);
  ok(/MD5/.test(r.md) && /SHA-1/.test(r.md), 'md5 refused w/ alternative', r.md.slice(0, 100));
  r = await BotEngine.answer('encrypt "secret message" with password hunter2', P);
  ok(!r.clarify && /Encrypted/.test(r.md) && r.route.args && r.route.args.key === 'hunter2' && r.route.args.text === 'secret message', 'aes quoted+password');
  r = await BotEngine.answer('using swordfish as the key encrypt "hi there"', P);
  ok(!r.clarify && r.route.args && r.route.args.key === 'swordfish', 'aes using X as key');
  const enc = await BotEngine.answer('encrypt "round trip test" with key kp123', P);
  const ct = (enc.md.match(/```([\s\S]*?)```/) || [])[1] || '';
  r = await BotEngine.answer('decrypt "' + ct.trim() + '" with key kp123', P);
  ok(/round trip test/.test(r.md), 'aes roundtrip');
  r = await BotEngine.answer('8 digit totp for JBSWY3DPEHPK3PXP', P);
  ok(r.route.args && r.route.args.digits === 8 && /^\d{8}$/.test((r.md.match(/`(\d{8})`/) || [])[1] || ''), 'totp 8 digits');
  const atts = [{ id: 'a1', name: 'notes.txt', type: 'text/plain', size: 10 }, { id: 'a2', name: 'data.csv', type: 'text/csv', size: 12 }];
  r = await BotEngine.answer('zip the notes file and call it backup.zip', {
    params: {}, attachments: atts,
    getFile: async id => { const at = atts.find(x => x.id === id); return { arrayBuffer: async () => new TextEncoder().encode('content of ' + at.name).buffer }; },
    storeFile: async b => 'fzip',
  });
  ok(r.actions && r.actions[0].name === 'backup.zip', 'zip custom name');
  ok(/notes.txt/.test(r.md) && !/data.csv/.test(r.md), 'zip only mentioned file', r.md.slice(0, 200));
  ok(r.route.args && r.route.args.files === 1, 'zip args 1 file');
  r = await BotEngine.answer('what is 15% of 80', P);
  ok(r.intent === 'percent' && has(r, '12'), 'percent');
  r = await BotEngine.answer('solve 2x + 5 = 15', P);
  ok(r.intent === 'equation' && has(r, '5'), 'equation', r.md.slice(0, 80));
  r = await BotEngine.answer('is copper mentioned anywhere', { params: {}, docs: DOCS });
  ok(r.intent === 'yesno' && /yes/i.test(r.md.slice(0, 140)), 'yesno evidence');
    assertClean('test7');
  });
});
