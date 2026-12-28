// aira · tests/ui/test11.test.ts
// Converted from test11.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test11 (v1.2): API contract + tool registry + palette + remote backend', () => {
  it('test11', async () => {
// ---- test11 (v1.2): API contract + tool registry + palette + remote backend ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(700);
  // first run shows the setup wizard — dismiss it before asserting on the app
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());
  const $ = s => w.document.querySelector(s);
  const call = (m, p) => w.eval('AIRA.api(' + JSON.stringify(m) + ',' + JSON.stringify(p || null) + ')');

  // ---- envelope ----
  const info = await call('app.info');
  ok(info.ok === true && info.apiVersion === '1', 'envelope: ok + apiVersion', JSON.stringify(info).slice(0, 90));
  ok(info.result.backend === 'local', 'app.info: local backend', info.result && info.result.backend);
  ok(typeof info.result.tools === 'number' && info.result.tools > 10, 'app.info: reports the tool count', info.result.tools);

  const bad = await call('does.not.exist');
  ok(bad.ok === false && bad.error.code === 'unsupported_method', 'envelope: unknown method → error envelope', JSON.stringify(bad).slice(0, 120));
  ok(Array.isArray(bad.error.data.supported) && bad.error.data.supported.includes('tools.list'), 'envelope: error lists supported methods');

  // ---- tools.list: pagination, filtering, availability ----
  const p1 = await call('tools.list', { pageSize: 5, page: 1 });
  ok(p1.ok && p1.result.items.length === 5, 'tools.list: page size honoured', p1.result && p1.result.items.length);
  ok(p1.result.total > 5 && p1.result.hasMore === true, 'tools.list: reports total + hasMore', p1.result && p1.result.total);
  const p2 = await call('tools.list', { pageSize: 5, page: 2 });
  ok(p2.result.items[0].name !== p1.result.items[0].name, 'tools.list: page 2 is a different slice');
  ok(p1.result.items.every(t => typeof t.available === 'boolean' && typeof t.callable === 'boolean'), 'tools.list: items carry availability + callability');
  ok(Array.isArray(p1.result.categories) && p1.result.categories.includes('crypto'), 'tools.list: categories listed');

  const q = await call('tools.list', { q: 'sha' });
  const searchable = t => (t.name + ' ' + t.title + ' ' + t.description + ' ' + (t.command || '') + ' ' + t.tags.join(' ')).toLowerCase();
  ok(q.result.items.length >= 4 && q.result.items.some(t => t.name === 'sha256') && q.result.items.every(t => searchable(t).includes('sha')),
    'tools.list: q filter searches names, descriptions and tags', q.result.items.map(t => t.name).join(','));
  const cat = await call('tools.list', { category: 'math' });
  ok(cat.result.items.every(t => t.category === 'math') && cat.result.items.length >= 2, 'tools.list: category filter');

  // ---- tools.get ----
  const t1 = await call('tools.get', { name: 'math' });
  ok(t1.ok && t1.result.name === 'math' && t1.result.command === '/math', 'tools.get: returns the tool');
  const t2 = await call('tools.get', { name: 'nope' });
  ok(t2.ok === false && t2.error.code === 'not_found', 'tools.get: unknown → not_found');

  // ---- tools.call ----
  const m = await call('tools.call', { name: 'math', args: { expr: '2^10 + 1' } });
  ok(m.ok && /1025/.test(m.result.result.output), 'tools.call: math', m.ok ? m.result.result.output.slice(0, 60) : JSON.stringify(m.error));
  const wp = await call('tools.call', { name: 'word-problem', args: { text: 'I have 7 books and buy 4 more' } });
  ok(wp.ok && /11/.test(wp.result.result.output), 'tools.call: word problem', wp.ok ? wp.result.result.output.slice(0, 60) : JSON.stringify(wp.error));
  const nc = await call('tools.call', { name: 'grammar', args: { text: 'hi' } });
  ok(nc.ok === false && nc.error.code === 'unavailable', 'tools.call: natural-language-only tool is refused cleanly', JSON.stringify(nc).slice(0, 140));
  const mBad = await call('tools.call', { name: 'math', args: { expr: '' } });
  ok(mBad.ok === false, 'tools.call: bad args surface as an error envelope', JSON.stringify(mBad).slice(0, 120));

  // ---- capabilities / settings / chats / files / memory ----
  const caps = await call('app.capabilities');
  ok(caps.ok && typeof caps.result['crypto.subtle'] === 'boolean' && typeof caps.result['engine.math'] === 'boolean', 'app.capabilities: probe shape');
  ok(caps.result['engine.math'] === true, 'app.capabilities: engine.math always available');

  const sg = await call('settings.get');
  ok(sg.ok && typeof sg.result.maxFileMB === 'number', 'settings.get: shape');
  const ss = await call('settings.set', { patch: { maxFileMB: 9 } });
  ok(ss.ok && ss.result.maxFileMB === 9, 'settings.set: round-trips');
  ok(w.eval('AIRA.state.settings.maxFileMB') === 9, 'settings.set: mutates app state');
  await call('settings.set', { patch: { maxFileMB: 5 } });

  const cl = await call('chats.list');
  ok(cl.ok && cl.result.chats.length === 1 && cl.result.activeId === cl.result.chats[0].id, 'chats.list: current chat');
  const cg = await call('chats.get', { id: cl.result.activeId });
  ok(cg.ok && typeof cg.result.total === 'number', 'chats.get: shape');
  const cgBad = await call('chats.get', { id: 'nope' });
  ok(cgBad.ok === false && cgBad.error.code === 'not_found', 'chats.get: unknown → not_found');

  w.eval('AIRA.state.knowledge.push({ id:"k1", name:"metals.txt", type:"text", size:40, text:"Gold is dense.", addedAt: Date.now() }); AIRA.save();');
  const fl = await call('files.list');
  ok(fl.ok && fl.result.files.some(f => f.name === 'metals.txt'), 'files.list: uploaded files');

  const ml = await call('memory.list');
  ok(ml.ok && Array.isArray(ml.result.facts) && Array.isArray(ml.result.elements), 'memory.list: shape');

  // ---- registry consistency: / popup ↔ registry ↔ Help ----
  const reg = await call('tools.list', { pageSize: 100 });
  const regCmds = reg.result.items.filter(t => t.command).map(t => t.command).sort();
  const popCmds = w.eval('AIRA.COMMANDS.map(c => c.cmd)').sort();
  ok(JSON.stringify(regCmds) === JSON.stringify(popCmds), 'registry: / popup list === registry commands', regCmds.join(',') + ' vs ' + popCmds.join(','));

  const before = w.document.querySelectorAll('.modal-back').length;
  await w.eval('AIRA.openHelp()');
  await sleep(120);
  const modals = w.document.querySelectorAll('.modal-back');
  ok(modals.length === before + 1, 'help: modal opened');
  const lis = w.document.querySelectorAll('#helpTools li').length;
  ok(lis === reg.result.total, 'help: catalogue lists every registry tool', lis + ' vs ' + reg.result.total);
  ok(/\/math/.test(w.document.querySelector('#helpTools').textContent), 'help: catalogue shows the slash command');
  [...modals].forEach(m => m.remove());

  // ---- palette ----
  await w.eval('AIRA.openPalette()');
  await sleep(200);
  ok(!!$('.pal'), 'palette: opens');
  let labels = [...w.document.querySelectorAll('.pal-item .pal-label')].map(x => x.textContent);
  ok(labels.includes('New chat') && labels.includes('Help'), 'palette: app actions listed', labels.slice(0, 6).join('|'));
  ok(labels.some(l => l === '/math'), 'palette: tools listed from the registry', labels.filter(l => l.startsWith('/')).join(','));
  ok(labels.includes('@metals.txt'), 'palette: uploaded files listed');
  const palInput = $('.pal-input');
  palInput.value = 'new';
  palInput.dispatchEvent(new w.Event('input', { bubbles: true }));
  await sleep(30);
  labels = [...w.document.querySelectorAll('.pal-item .pal-label')].map(x => x.textContent);
  ok(labels.length && labels.every(l => /new/i.test(l)), 'palette: filters as you type', labels.join('|'));
  palInput.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  await sleep(30);
  ok(!$('.pal') && w.eval('AIRA.paletteOpen()') === false, 'palette: Esc closes');
  // Ctrl+K reopens
  w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }));
  await sleep(200);
  ok(!!$('.pal'), 'palette: Ctrl+K opens it');
  w.eval('AIRA.closePalette()');

  // ---- remote backend swap (mock server implementing the same contract) ----
  let seen = [];
  w.fetch = async (url, opts) => {
    const method = String(url).split('/').pop();
    seen.push({ url: String(url), method, body: JSON.parse(opts.body || '{}') });
    if (method === 'app.info') return { ok: true, status: 200, json: async () => ({ ok: true, apiVersion: '1', result: { backend: 'remote', name: 'mock-server' } }) };
    return { ok: true, status: 200, json: async () => ({ ok: true, apiVersion: '1', result: { echoed: method } }) };
  };
  w.eval('AIRA.setApiBase("https://mock.test/api/v1")');
  ok(w.eval('AIRA.resolveBackend().mode') === 'remote', 'remote: apiBase switches the backend mode');
  const rinfo = await call('app.info');
  ok(rinfo.ok && rinfo.result.backend === 'remote' && rinfo.result.name === 'mock-server', 'remote: UI is answered by the mock server', JSON.stringify(rinfo).slice(0, 120));
  ok(seen.length >= 1 && seen[0].method === 'app.info', 'remote: request went over fetch to the right method path', JSON.stringify(seen.map(s => s.method)));
  ok(seen[0].body.apiVersion === '1' && seen[0].body.params !== undefined, 'remote: request carries apiVersion + params', JSON.stringify(seen[0].body).slice(0, 100));

  w.fetch = async () => { throw new Error('down'); };
  const down = await call('app.info');
  ok(down.ok === false && down.error.code === 'network', 'remote: unreachable backend → network error envelope', JSON.stringify(down).slice(0, 120));

  w.eval('AIRA.setApiBase("")');
  const back = await call('app.info');
  ok(back.ok && back.result.backend === 'local', 'remote: clearing apiBase returns to the local backend');
    assertClean('test11');
  });
});
