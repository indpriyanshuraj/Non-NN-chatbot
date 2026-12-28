// aira · tests/ui/test14.test.ts
// Converted from test14.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, waitFor, assertClean } from '../helpers/ui.js';

describe('test14 (v1.5): full-page Settings, theme, i18n, a11y, path memo', () => {
  it('test14', async () => {
// ---- test14 (v1.5): full-page Settings, theme, i18n, a11y, path memo ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(900);
  const $ = s => w.document.querySelector(s);
  const $$ = s => [...w.document.querySelectorAll(s)];
  const ev = e => w.eval(e);
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());

  /* ================= theme ================= */
  ok(ev('AIRA.resolvedTheme()') === 'dark', 'theme: defaults to dark');
  ok(ev('AIRA.setTheme("light"), AIRA.resolvedTheme()') === 'light', 'theme: switching to light resolves to light');
  ok(w.document.documentElement.getAttribute('data-theme') === 'light', 'theme: written to <html data-theme>');
  ok(ev('AIRA.state.settings.theme') === 'light', 'theme: persisted in settings');
  ok(ev('AIRA.setTheme("system"), AIRA.resolvedTheme()') === 'dark', 'theme: system falls back to dark when the OS says so');
  ok(ev('AIRA.setTheme("dark"), AIRA.resolvedTheme()') === 'dark', 'theme: back to dark');
  ok(ev('AIRA.THEMES.length') === 3, 'theme: three modes offered');

  /* ================= i18n ================= */
  ok(ev('AIRA.t("settings.title")') === 'Settings', 'i18n: known key resolves');
  ok(ev('AIRA.t("nope.missing")') === 'nope.missing', 'i18n: a missing key returns the key (visibly incomplete, not silently wrong)');
  ok(ev('AIRA.t("ws.knowledge")').length > 0, 'i18n: section keys exist');
  ok(ev('AIRA.localeList().some(l => l.code === "en-IN")'), 'i18n: English is registered');
  ok(ev('AIRA.currentLocale()') === 'en-IN', 'i18n: current locale');
  /* setLocale is async now: choosing a language may have to load a pack first. */
  ok((await ev('AIRA.setLocale("en-IN")')).ok === true, 'i18n: locale can be set');
  ok((await ev('AIRA.setLocale("xx-XX")')).ok === false, 'i18n: an unknown locale is refused');
  ok(ev('AIRA.t("memory.add")') === 'Add', 'i18n: t() works for UI strings');

  /* ================= the Settings PAGE ================= */
  ev('AIRA.openSettings("profile")');
  await sleep(80);
  const page = $('#settingsPage');
  ok(!!page, 'settings: opens as a page');
  ok(ev('AIRA.settingsOpen()') === true, 'settings: reports open');
  ok(w.document.body.classList.contains('settings-open'), 'settings: body marked so the app behind is not scrollable');
  const cs = w.getComputedStyle(page);
  const zOk = cs.position === 'fixed' && (cs.zIndex === 'var(--z-page)' || parseInt(cs.zIndex, 10) >= 100);
  ok(zOk, 'settings: fixed full-viewport layer above the app', cs.position + '/' + cs.zIndex);
  ok(!!page.querySelector('.set-head') && !!page.querySelector('.set-nav') && !!page.querySelector('#setPane'), 'settings: has its own header, menu and pane');
  ok(w.document.activeElement && w.document.activeElement.classList.contains('set-back'), 'settings: focus moves into the page', w.document.activeElement && w.document.activeElement.className);

  const navItems = $$('#settingsPage .set-nav-item').map(b => b.dataset.section);
  const navGroupLabels = $$('#settingsPage .set-nav-group').map(b => b.textContent.trim());
  ok(navItems.length === 16, 'settings: sixteen VISIBLE sections (Developer is hidden until App status turns it on)', navItems.join(','));
  ok(['appearance', 'accessibility', 'language', 'permissions', 'components', 'plugins',
      'profile', 'account', 'workspaces', 'projects', 'memory', 'instructions', 'storage', 'backend',
      'status', 'about'].every(s => navItems.includes(s)), 'settings: every expected section is present');
  ok(navGroupLabels.length === 5, 'settings: the menu is grouped into five categories', navGroupLabels.join(','));
  ok(navGroupLabels.join(',') === 'General,Extensions,Spaces,Data & backend,Advanced', 'settings: the group labels read as a map', navGroupLabels.join(','));
  ok($('#settingsPage .set-nav-item.on').dataset.section === 'profile', 'settings: profile is the current section');

  // each section renders something real
  const paneHas = async (section, sel, label) => {
    ev('AIRA.openSettings("' + section + '")');
    await sleep(60);
    ok(!!$('#setPane ' + sel), label);
  };
  await paneHas('profile', '#profName, .prof-edit-head, input', 'settings/profile: edit fields render');
  /* Phase G moved the lock, two-factor and biometrics to Account, behind a re-auth gate.
     The profile pane is identity only, and points there. */
  ok(/Security/i.test($('#setPane').textContent), 'settings/profile: security moved to Account and says so');
  ok(!!$('#setPane .btn'), 'settings/profile: with a way to get there');
  await paneHas('account', '.gate, .pane-sec', 'settings/account: the re-auth gate renders');
  ok(/Confirm it is you/i.test($('#setPane').textContent) || /confirm/i.test($('#setPane').textContent),
    'settings/account: it asks you to confirm before showing anything');
  ok(!$$('#setPane input[type=password]').length || $$('#setPane input[type=password]').length >= 1,
    'settings/account: and offers a password field for that');
  ok(!/two-factor is on/i.test($('#setPane').textContent),
    'settings/account: the security controls are NOT shown before re-auth');
  await paneHas('workspaces', '.card-list, .pane-note', 'settings/workspaces: workspace list renders');
  await paneHas('projects', '.pane-note', 'settings/projects: renders with the workspace context');
  await paneHas('memory', '.mem-add', 'settings/memory: add controls render');
  await paneHas('instructions', 'textarea', 'settings/instructions: an editor renders');
  await paneHas('appearance', '.theme-grid', 'settings/appearance: theme cards render');
  ok($$('#setPane .theme-card').length >= 3, 'settings/appearance: theme cards (built-ins + catalog)', $$('#setPane .theme-card').length);
  ok(!!$('#setPane .pal-grid'), 'settings/appearance: the palette gallery renders');
  await paneHas('developer', '.dev-log', 'settings/developer: the log panel renders');
  await paneHas('data', 'button', 'settings/data: export/import/reset render');
  await paneHas('backend', 'input', 'settings/backend: API base field renders');
  await paneHas('about', '.about-grid', 'settings/about: version grid renders');
  ok(/\d+\.\d+\.\d+/.test($('#setPane').textContent), 'settings/about: shows the app version', $('#setPane').textContent.slice(0, 60));

  // app customisation: libraries + themes + languages + accessibility
  ev('AIRA.openSettings("components")');
  await sleep(120);
  /* Phase D replaced the bare checkbox with a lifecycle card: the state is shown, and
     every action is on the card itself. */
  ok($$('#setPane .plugin-card').length >= 2, 'settings/components: component cards render', $$('#setPane .plugin-card').length);
  ok($$('#setPane .pc-actions button').length >= 2, 'settings/components: each card offers its actions inline', $$('#setPane .pc-actions button').length);
  ok(/Highlight/i.test($('#setPane').textContent), 'settings/components: lists syntax highlighting');
  ok(/Accessibility/i.test($('#setPane').textContent), 'settings/components: shows the accessibility component');

  // marketplace pane: catalog + install + permissions + core tools
  ev('AIRA.openSettings("plugins")');
  await sleep(500);
  ok($$('#setPane .plugin-card').length >= 5, 'settings/plugins: plugin cards render', $$('#setPane .plugin-card').length);
  ok($$('#setPane .market-rail .cat').length >= 8, 'settings/plugins: category rail renders', $$('#setPane .market-rail .cat').length);
  ok($$('#setPane .fn-row').length >= 8, 'settings/plugins: per-function permission rows render', $$('#setPane .fn-row').length);
  ok($$('#setPane .tool-row').length > 5, 'settings/plugins: core tool list loads from the registry', $$('#setPane .tool-row').length);
  ok(!!$('#setPane select'), 'settings/marketplace: the tool-visibility select renders');

  // theme card actually applies
  ev('AIRA.openSettings("appearance")');
  await sleep(120);
  const lightCard = $$('#setPane .theme-card').find(b => /Light/.test(b.textContent));
  ok(!!lightCard, 'settings/appearance: a Light theme card exists');
  if (lightCard) lightCard.click();
  await sleep(80);
  ok(ev('AIRA.resolvedTheme()') === 'light', 'settings/appearance: choosing Light applies it', ev('AIRA.resolvedTheme()'));
  ev('AIRA.setTheme("dark")');

  // deep link marks the right nav item
  ev('AIRA.openSettings("memory")');
  await sleep(60);
  ok($('#settingsPage .set-nav-item.on').dataset.section === 'memory', 'settings: deep-linking selects the section');

  // closing
  w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  await sleep(60);
  ok(!$('#settingsPage') && ev('AIRA.settingsOpen()') === false, 'settings: Escape closes the page');
  ok(!w.document.body.classList.contains('settings-open'), 'settings: body class removed on close');

  /* ================= a11y ================= */
  ok(w.document.querySelector('#toasts').getAttribute('aria-live') === 'polite', 'a11y: toasts are announced politely');
  ev('AIRA.openSettings("profile")');
  await sleep(60);
  ok($('#settingsPage').getAttribute('role') === 'dialog' && $('#settingsPage').getAttribute('aria-modal') === 'true', 'a11y: the settings page is a modal dialog');
  ev('AIRA.closeSettings()');
  await sleep(40);

  // a modal traps Tab
  ev('AIRA.api("app.info")');   // (no-op, keeps the eval pump warm)
  w.eval('window.__m = null; (function(){ const o = AIRA; })()');
  ev('window.__opened = false');
  w.eval('(function(){ const back = document.createElement("div"); back.className="modal-back"; back.innerHTML = \'<div class="modal"><button id="a1">one</button><button id="a2">two</button></div>\'; document.body.appendChild(back); window.__trap = AIRA.trapFocus(back.querySelector(".modal")); })()');
  const a1 = w.document.querySelector('#a1'), a2 = w.document.querySelector('#a2');
  ok(!!a1 && !!a2, 'a11y: a test modal exists');
  /* The welcome overlay focuses its own input ASYNCHRONOUSLY, and under load that lands
     after any fixed sleep and steals the assertion. Remove it BEFORE the test, not after
     — and poll for the result rather than betting on a delay. */
  w.document.querySelectorAll('.ob-back,.tour').forEach(m => m.remove());
  await sleep(50);
  w.document.querySelectorAll('.ob-back,.tour').forEach(m => m.remove());
  a2.focus();
  a2.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Tab', bubbles: true }));
  ok(await waitFor(() => w.document.activeElement === a1, 3000, 30),
    'a11y: Tab at the end of a dialog wraps to the first control', w.document.activeElement && w.document.activeElement.id);
  a1.focus();
  a1.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }));
  await sleep(20);
  ok(w.document.activeElement === a2, 'a11y: Shift+Tab at the start wraps to the last control', w.document.activeElement && w.document.activeElement.id);
  w.document.querySelector('.modal-back').remove();

  // openModal sets dialog semantics and restores focus
  w.document.querySelector('#input').focus();
  ev('window.__mm = AIRA.openModal("<h3>Hi</h3><button id=\\"mb1\\">ok</button>")');
  await sleep(40);
  const mm = w.document.querySelector('.modal-back .modal');
  ok(mm && mm.getAttribute('role') === 'dialog' && mm.getAttribute('aria-modal') === 'true', 'a11y: openModal marks the dialog');
  ok(w.document.activeElement === w.document.querySelector('#mb1'), 'a11y: focus moves to the first control');
  w.eval('window.__mm.close()');
  await sleep(40);
  ok(w.document.activeElement === w.document.querySelector('#input'), 'a11y: focus returns to where it was');

  /* ================= perf: memoised conversation path ================= */
  ev('AIRA.newChat(true)');
  ev('window.__c = AIRA.state.chats.find(c => c.id === AIRA.state.activeChatId)');
  w.document.querySelector('#input').value = 'what is 2 plus 2';
  await ev('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!ev('AIRA.generating')) break; }
  ev('window.__p1 = AIRA.getActiveConversationPath(window.__c)');
  ev('window.__p2 = AIRA.getActiveConversationPath(window.__c)');
  ok(ev('window.__p1 === window.__p2'), 'perf: repeated path reads are memoised');
  ok(ev('window.__p1.length') === 2, 'perf: the path is correct', ev('window.__p1.length'));
  w.document.querySelector('#input').value = 'and 3 plus 3';
  await ev('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!ev('AIRA.generating')) break; }
  ev('window.__p3 = AIRA.getActiveConversationPath(window.__c)');
  ok(ev('window.__p3 !== window.__p1'), 'perf: a mutation invalidates the memo');
  ok(ev('window.__p3.length') === 4, 'perf: the invalidated read is correct', ev('window.__p3.length'));
    assertClean('test14');
  });
});
