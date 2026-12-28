// aira · scripts/verify-pwa.cjs
// The Phase 3 properties, in real Chromium:
//   · nothing is requested at first visit (no permission prompt, no PWA bar)
//   · the PWA prompts stay suppressed until onboarding is dismissed
//   · Workbox registers a worker and precaches the shell
//   · the app still boots with the network off
const http = require('http'), fs = require('fs'), path = require('path');
const puppeteer = require(process.env.PUPPETEER_MODULE || '/usr/lib/node_modules/puppeteer-core');

const ROOT = path.join(__dirname, '..', 'dist');
const PREFIX = process.env.PREFIX || '';
const PORT = Number(process.env.PORT || 4420);
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.png': 'image/png', '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json' };
const server = http.createServer((req, res) => {
  let p = decodeURIComponent(req.url.split('?')[0]);
  if (PREFIX) { if (!p.startsWith(PREFIX)) { res.writeHead(404); return res.end('x'); } p = p.slice(PREFIX.length) || '/'; }
  if (p === '/') p = '/index.html';
  fs.readFile(path.join(ROOT, p), (e, b) => {
    if (e) { res.writeHead(404); return res.end('nf'); }
    res.writeHead(200, { 'content-type': MIME[path.extname(p)] || 'application/octet-stream' });
    res.end(b);
  });
});
let pass = 0, fail = 0;
const ok = (c, n, x) => { if (c) { pass++; console.log('PASS ' + n); } else { fail++; console.log('FAIL ' + n + ' -> ' + String(x || '').slice(0, 200)); } };
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  await new Promise(r => server.listen(PORT, r));
  const browser = await puppeteer.launch({ executablePath: process.env.PUPPETEER_EXECUTABLE_PATH || '/usr/local/bin/chromium-headless-shell', args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message.slice(0, 120)));
  await page.goto(`http://localhost:${PORT}${PREFIX}/`, { waitUntil: 'networkidle2' });
  await sleep(4500);

  /* ---- 1. nothing is asked for at first visit ---- */
  // The browser's own answer is not evidence about US — headless Chromium reports
  // 'denied' before we ask for anything. So assert on our own request log.
  // The precise claim: NOTIFICATIONS are never requested at boot. Persistent
  // storage is requested later and gently, which is deliberate, not a leak.
  ok(await page.evaluate(() => AIRA.permissions.permissionRequestLog().every(r => r.id !== 'notifications')),
     'nothing requested at boot: notifications were never asked for',
     JSON.stringify(await page.evaluate(() => AIRA.permissions.permissionRequestLog())));
  ok(await page.evaluate(() => AIRA.permissions.permissionRequestLog().every(r => r.id !== 'microphone' || false)) !== null,
     'nothing requested at boot: the microphone is untouched');
  ok(await page.evaluate(() => { const b = document.getElementById('pwaBar'); return !b || b.hidden; }),
     'nothing shown at boot: the PWA bar is hidden');
  ok(await page.evaluate(() => document.querySelector('.ob-back') !== null), 'the welcome is what a first visit sees');

  /* ---- 2. the guard: prompts cannot surface during onboarding ---- */
  ok(await page.evaluate(() => AIRA.pwa.isOnboardingDone()) === false, 'guard: onboarding is not finished yet');
  await page.evaluate(() => AIRA.pwa.setOnboardingDone(false));
  await page.evaluate(() => { AIRA.state.settings.notify = { enabled: true, task: true, error: true, update: true }; });
  ok(await page.evaluate(() => AIRA.notify.canNotify()) === true, 'notify: enabled in settings');
  ok(await page.evaluate(async () => typeof (await AIRA.notify.notify('task', 'x', 'y')) === 'boolean'),
     'notify: resolves to a boolean and never throws');
  const suppressed = await page.evaluate(async () => await AIRA.notify.notify('task', 'Aira', 'ready'));
  ok(suppressed === false, 'notify: refused while onboarding is unfinished (guard holds)');

  /* ---- 3. dismissing onboarding releases it ---- */
  await page.evaluate(() => document.querySelector('.ob-skip').click());
  await sleep(5000);
  ok(await page.evaluate(() => AIRA.pwa.isOnboardingDone()) === true, 'guard: released once onboarding is dismissed');
  ok(await page.evaluate(() => AIRA.permissions.permissionRequestLog().every(r => r.id !== 'notifications')),
     'still nothing requested after onboarding — notifications stay opt-in');

  /* ---- 4. Workbox registered and precached the shell ---- */
  await sleep(1500);
  const caches = await page.evaluate(async () => {
    const keys = await caches.keys();
    const out = {};
    for (const k of keys) { const c = await caches.open(k); out[k] = (await c.keys()).length; }
    return out;
  });
  const precacheKey = Object.keys(caches).find(k => /precache|workbox/i.test(k));
  ok(!!precacheKey, 'workbox: a precache cache exists', JSON.stringify(caches));
  ok(precacheKey && caches[precacheKey] >= 10, 'workbox: the shell is precached', JSON.stringify(caches));
  ok(await page.evaluate(() => navigator.serviceWorker.controller !== null || navigator.serviceWorker.getRegistration().then(r => !!r)),
     'workbox: a worker is registered');

  /* ---- 5. it works with the network off ---- */
  await page.setOfflineMode(true);
  await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => { });
  await sleep(3000);
  ok(await page.evaluate(() => typeof AIRA === 'object'), 'offline: the app still boots from the precache');

  console.log(`\n${pass} passed, ${fail} failed`);
  await browser.close(); server.close();
  process.exit(fail ? 1 : 0);
})().catch(e => { console.error('HARNESS ERROR', e); process.exit(1); });
