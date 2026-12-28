// aira · scripts/verify-browser.cjs
// The two proofs jsdom cannot give us, run in real Chromium against dist/:
//   1. Subresource Integrity actually REFUSES a tampered plugin, and the app
//      degrades to its built-in fallback instead of breaking.
//   2. The app boots, loads every plugin and answers a message with no page errors.
// Optionally serves the build under a subpath (PREFIX=/repo) to prove the base
// path end to end.
const http = require('http'), fs = require('fs'), path = require('path');
// Chromium lives in different places locally and in CI; allow an override.
const puppeteer = require(process.env.PUPPETEER_MODULE || '/usr/lib/node_modules/puppeteer-core');

const ROOT = path.join(__dirname, '..', 'dist');
const PREFIX = process.env.PREFIX || '';
const PORT = Number(process.env.PORT || 4321);
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.png': 'image/png', '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json', '.map': 'application/json' };

let pass = 0, fail = 0;
const ok = (c, n, x) => { if (c) { pass++; console.log('PASS ' + n); } else { fail++; console.log('FAIL ' + n + ' -> ' + String(x || '').slice(0, 200)); } };

const server = http.createServer((req, res) => {
  let p = decodeURIComponent(req.url.split('?')[0]);
  if (PREFIX) { if (!p.startsWith(PREFIX)) { res.writeHead(404); return res.end('outside base'); } p = p.slice(PREFIX.length) || '/'; }
  if (p === '/') p = '/index.html';
  const file = path.join(ROOT, p);
  fs.readFile(file, (e, buf) => {
    if (e) { res.writeHead(404); return res.end('nf'); }
    // TAMPER: serve one plugin with bytes that do not match its recorded hash
    if (p === '/plugins/pos.js') buf = Buffer.concat([buf, Buffer.from('\n/* tampered */\n')]);
    res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream' });
    res.end(buf);
  });
});
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  await new Promise(r => server.listen(PORT, r));
  const browser = await puppeteer.launch({ executablePath: process.env.PUPPETEER_EXECUTABLE_PATH || '/usr/local/bin/chromium-headless-shell', args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const page = await browser.newPage();
  const errors = [], bad = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message.slice(0, 120)));
  page.on('console', m => { if (m.type() === 'error' && !/integrity/i.test(m.text())) errors.push('console: ' + m.text().slice(0, 120)); });
  page.on('response', r => { if (r.status() >= 400) bad.push(r.status() + ' ' + r.url().replace('http://localhost:' + PORT, '')); });

  await page.goto(`http://localhost:${PORT}${PREFIX}/`, { waitUntil: 'networkidle2' });
  await sleep(4500);

  ok(await page.evaluate(() => typeof AIRA === 'object'), 'app boots from the built output');
  ok(await page.evaluate(() => document.title.startsWith('Aira')), 'the title comes from the config', await page.evaluate(() => document.title));
  ok(await page.evaluate(() => AIRA.APP.APP_NAME === 'Aira Assistant'), 'the runtime reads the same config');

  const states = await page.evaluate(() => AIRA.PLUGINS.map(p => p.name + '=' + AIRA.pluginState(p.name)).join(' '));
  ok(/markdown=ready/.test(states) && /math=ready/.test(states), 'plugins load from /plugins/*.js', states);
  ok(await page.evaluate(() => AIRA.pluginState('pos')) === 'failed', 'SRI REFUSED the tampered plugin');
  ok(await page.evaluate(() => typeof nlp === 'undefined'), 'the tampered plugin never executed');
  ok(await page.evaluate(() => typeof marked === 'function'), 'the other plugins are unaffected (graceful degradation)');

  await page.evaluate(() => { document.querySelector('#input').value = 'what is 15% of 240'; });
  await page.evaluate(() => AIRA.send());
  await sleep(2200);
  ok(await page.evaluate(() => document.querySelectorAll('#msgList .msg').length > 0), 'the app answers a message');

  /* ---- the worker pool: heavy work really leaves the main thread ---- */
  const workerRun = await page.evaluate(async () => {
    const before = AIRA.workers.workerStats();
    const r = await AIRA.api('tools.call', { name: 'word-problem', args: { text: 'I have 7 books and buy 4 more. How many are there now?' } });
    return {
      ok: r.ok,
      output: r.ok ? String(r.result.result.output) : r.error.message,
      trace: r.ok ? r.result.result.trace : null,
      before, after: AIRA.workers.workerStats(),
    };
  });
  ok(workerRun.ok === true, 'worker: the word-problem tool answers', workerRun.output.slice(0, 60));
  ok(/11/.test(workerRun.output), 'worker: it produces the right answer off-thread', workerRun.output.slice(0, 80));
  ok(/off the main thread/.test(workerRun.trace || ''), 'worker: the trace records that it ran off-thread', workerRun.trace);
  ok((workerRun.after && workerRun.after.spawned >= 1), 'worker: a worker was actually spawned', JSON.stringify(workerRun.after));
  ok((workerRun.after && workerRun.after.degraded === 0), 'worker: it did not have to degrade', JSON.stringify(workerRun.after));

  ok(bad.length === 0, 'no 404s', bad.slice(0, 4).join(' | '));
  ok(errors.length === 0, 'no page errors', errors.slice(0, 3).join(' | '));

  console.log(`\n${pass} passed, ${fail} failed`);
  await browser.close();
  server.close();
  process.exit(fail ? 1 : 0);
})().catch(e => { console.error('HARNESS ERROR', e); process.exit(1); });
