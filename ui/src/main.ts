import { bus } from './app/bus.js';
import { $ } from './lib/utils.js';
// aira · src/main.ts
// (auto-split from the single-file build; edit freely)

import './devtools.js';
import { newChat } from './chat.js';
import { activeChat, defaultState, editState, loadState, save, setState, setStick, state } from './state.js';
import { closeSidebar, downloadFile, openSidebar } from './app/files.js';
import { closeSettings, openSettings, settingsOpen } from './ui/settings.js';
import { BOT_DEFAULTS, setDocs } from './engine/analyze.js';
import { BotEngine } from './engine/engine.js';
import { Store } from './lib/storage.js';
import { getActive, getScroll, setActive } from './lib/drafts.js';
import { I, ICON, debounce, el, esc, uid } from './lib/utils.js';
import { atInputCheck, atKeydown, closeAtPop, execTool, extractAttachment } from './ui/atpopup.js';
import { addFiles, autosize, loadDraftFor, restorePending, saveDraftNow, send, updateSend } from './ui/composer.js';
import { openDetails } from './ui/details.js';
import { cancelEdit } from './ui/editing.js';
import { openOthers } from './ui/others.js';
import { openSetupWizard, applyPreset } from './app/presets.js';
import { asset } from './lib/base.js';
import { maybeRequestPersistentStorage } from './app/permissions.js';
import { initPwa, setOnboardingDone } from './app/pwa.js';
import { applyA11y } from './app/a11y.js';
import { firstVisitOffers, renderAppMessages } from './app/messages.js';
import { applyA11yComponent } from './ui/a11y-component.js';
import { onboarded as onboardingComplete } from './ui/onboarding.js';
import { maybeGreet, onboarded, startWelcome } from './ui/onboarding.js';
import { registerCommands, handleShortcut } from './app/shortcuts.js';
import { applyOrientation, watchOrientation } from './app/orientation.js';
import { closePalette, openPalette, paletteOpen } from './ui/palette.js';
import { initHints } from './ui/hints.js';
import { initVoice, refreshVoiceUI } from './ui/voice.js';
import { closeMenus, menuJustOpened, toast } from './ui/overlays.js';
import { loadDefaults, onPluginStatus } from './plugins/registry.js';
import { activeProfile, applyProfileDoc, loadProfileDoc, loadRegistry, needsUnlock } from './app/profiles.js';
import { initTheme, applyTextSize } from './app/theme.js';
import { t, initI18n, loadActivePack, applyStaticI18n } from './app/i18n.js';
import { initSessionWatch, mountLockScreen, openProfileMenu, openProjectMenu, openWorkspaceMenu, renderAccountBar } from './ui/account.js';
import { clearKnowledge } from './app/scope.js';
import { applyHighlight } from './ui/echo.js';
import { initScroll, input, lightbox, msgsEl, renderChatList, renderMessages, scrollToBottom, setPendingScroll } from './ui/render.js';

/* ---------- events ---------- */
export function wireEvents() {
  $('#btnMenu').innerHTML = ICON.menu;
  $('#btnCloseSb').innerHTML = ICON.close;
  $('#btnAttach').innerHTML = ICON.attach;
  $('#btnSend').innerHTML = ICON.send;
  $('#btnDetails').innerHTML = ICON.info;
  $('#btnParams').innerHTML = ICON.sliders;
  $('#btnCloseParams').innerHTML = ICON.close;
  $('#btnParams').onclick = e => { e.stopPropagation(); $('#params').classList.contains('open') ? closeParams() : openParams(); };
  $('#btnCloseParams').onclick = closeParams;
  $('#btnClearKB').onclick = () => {
    clearKnowledge();
    BotEngine.setDocs([]);
    save(); updateKBStat();
    toast('Knowledge base cleared', 'ok');
  };
  document.addEventListener('click', e => {
    const p = $('#params');
    if (p.classList.contains('open') && !e.target.closest('#params') && !e.target.closest('#btnParams')) closeParams();
  });
  $('#ncIcon').innerHTML = ICON.plus;
  $('#setIcon').innerHTML = ICON.gear;
  $('#helpIcon').innerHTML = ICON.info;
  $('#btnPalette').innerHTML = ICON.search;
  $('#editIcon').innerHTML = ICON.pencil;
  $('#jumpBtn').innerHTML = ICON.down;
  $('#searchWrap').insertAdjacentHTML('afterbegin', ICON.search);

  $('#btnMenu').onclick = openSidebar;
  $('#btnCloseSb').onclick = closeSidebar;
  $('#overlay').onclick = closeSidebar;
  $('#btnNewChat').onclick = () => newChat(true);
  $('#btnSettings').onclick = () => openSettings();
  $('#btnOthers').onclick = openOthers;
  $('#profBtn').onclick = openProfileMenu;
  const wsBtn = $('#wsBtn');
  if (wsBtn) wsBtn.onclick = openWorkspaceMenu;
  const projBtn = $('#projBtn');
  if (projBtn) projBtn.onclick = openProjectMenu;
  $('#btnPalette').onclick = openPalette;
  $('#btnDetails').onclick = () => openDetails();      // (was `= openDetails` — the click event was being read as the target chat)
  $('#chatTitleWrap').onclick = () => openDetails();
  $('#jumpBtn').onclick = () => scrollToBottom(true);

  $('#btnAttach').onclick = () => $('#fileInput').click();
  $('#fileInput').addEventListener('change', e => { addFiles([...e.target.files]); e.target.value = ''; });
  $('#btnSend').onclick = send;
  $('#btnCancelEdit').onclick = cancelEdit;

  // clicking the composer chrome (the hint row, empty padding, etc.) always lands
  // the caret back in the message field
  $('#composer').addEventListener('click', e => {
    if (e.target.closest('button, textarea, a, input, .pchip, .at-pop')) return;
    const i = input();
    i.focus();
    const n = i.value.length;
    try { i.setSelectionRange(n, n); } catch (er) { }
  });

  const saveDraftSoon = debounce(saveDraftNow, 250);
  const i = input();
  i.addEventListener('input', () => { autosize(); updateSend(); atInputCheck(); saveDraftSoon(); });
  i.addEventListener('keydown', e => {
    if (atKeydown(e)) return;
    if (e.key === 'Enter' && !e.shiftKey && !matchMedia('(pointer: coarse)').matches) {
      e.preventDefault(); send();
    }
  });
  i.addEventListener('blur', () => { saveDraftNow(); setTimeout(() => closeAtPop(), 160); });
  i.addEventListener('paste', e => {
    const fs = [...(e.clipboardData && e.clipboardData.files || [])];
    if (fs.length) { e.preventDefault(); addFiles(fs); }
  });

  /* Debounced: filtering is cheap now, but re-sorting and rebuilding the list on
     every keystroke is not, and nobody reads the result mid-word. */
  $('#searchChats').addEventListener('input', debounce(renderChatList, 120));

  document.addEventListener('click', e => {
    if (e.target.closest('#menu')) return;          // a click inside the menu is the menu's business
    if (menuJustOpened()) return;                   // …and neither is the click that opened it
    closeMenus();
  });
  document.addEventListener('keydown', e => {
    /* Every shortcut goes through the registry, so a rebinding actually takes effect and
       a clash is a decision rather than an accident. */
    if (handleShortcut(e)) return;
    if (e.key !== 'Escape') return;
    if (settingsOpen()) return closeSettings();
    if (paletteOpen()) return closePalette();
    if ($('#menu').style.display === 'block') return closeMenus();
    if (editState) return cancelEdit();
    const mb = document.querySelector('.modal-back');
    if (mb) return mb.remove();
    if ($('#lightbox').hidden === false) { $('#lightbox').hidden = true; $('#lightbox').innerHTML = ''; return; }
    closeSidebar();
  });

  // message area delegation
  $('#msgList').addEventListener('click', async e => {
    const img = e.target.closest('.att-img');
    if (img) { lightbox(img.src, img.alt); return; }
    const dl = e.target.closest('[data-file]');
    if (dl) { downloadFile(dl.dataset.file, dl.dataset.fname); return; }
    const ex = e.target.closest('[data-extract]');
    if (ex) {
      const chat = activeChat();
      const msgElx = ex.closest('.msg');
      const msg = chat && chat.messages.find(m => m.id === (msgElx && msgElx.dataset.id));
      const att = msg && (msg.attachments || []).find(a => a.id === ex.dataset.extract);
      if (att) extractAttachment(chat, att, msg);
      return;
    }
    const rr = e.target.closest('[data-rerun]');
    if (rr) {
      const chat = activeChat();
      const msgElx = rr.closest('.msg');
      const msg = chat && chat.messages.find(m => m.id === (msgElx && msgElx.dataset.id));
      if (!msg) return;
      const raw = rr.dataset.rerun;
      const sp = raw.search(/\s/);
      const cmd = (sp < 0 ? raw : raw.slice(0, sp)).toLowerCase();
      const rest = sp < 0 ? '' : raw.slice(sp + 1).trim();
      try {
        msg.tool = await execTool(cmd, rest, msg);
        save(); renderMessages();
      } catch (err) { toast('Refresh failed: ' + (err.message || err), 'err'); }
      return;
    }
  });

  // the Settings page tells us when something visible changed
  document.addEventListener('aira:refresh', () => { renderAccountBar(); renderChatList(); renderMessages(); });

  // drag & drop files anywhere onto the chat
  const msgs = msgsEl();
  msgs.addEventListener('dragover', e => { e.preventDefault(); });
  msgs.addEventListener('drop', e => {
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files.length) addFiles([...e.dataTransfer.files]);
  });
}

/* ---------- bot params drawer ---------- */
export const PARAM_DEFS = [
  ['patternW', 'Pattern strength', 0.5, 1.5, 0.05],
  ['retrievalW', 'Retrieval weight', 0, 1.5, 0.05],
  ['verbosity', 'Verbosity', 1, 3, 1],
  ['creativity', 'Creativity', 1, 3, 1],
  ['emoji', 'Emoji level', 0, 2, 1],
  ['hedge', 'Confidence floor', 0.2, 0.6, 0.05],
];
export const PARAM_TOGGLES = [
  ['steps', 'Show math steps'],
  ['deepPos', 'Deep POS tagging'],
  ['echo', 'Echo mode (raw stub v1)'],
];
export const PRESETS = {
  precise: { patternW: 1.4, retrievalW: 1.2, verbosity: 1, creativity: 1, emoji: 0, hedge: 0.55, steps: true, deepPos: true, echo: false },
  balanced: { patternW: 1, retrievalW: 1, verbosity: 2, creativity: 2, emoji: 1, hedge: 0.4, steps: true, deepPos: false, echo: false },
  chatty: { patternW: 0.8, retrievalW: 0.8, verbosity: 3, creativity: 3, emoji: 2, hedge: 0.25, steps: false, deepPos: false, echo: false },
};
export function fmtParam(k, v) { return k === 'hedge' ? Math.round(v * 100) + '%' : String(v); }
export function initParamsUI() {
  // Model capabilities: server-first AI with model/profile selection.
  const caps = state.settings.caps = Object.assign(
    { thinking: true, citations: true, trace: true, autoRetry: true, maxRetries: 2 },
    state.settings.caps || {},
  );
  if (!state.settings.model) state.settings.model = 'auto';
  const sw = $('#paramSliders');
  sw.innerHTML = '';
  const urlRow = el('label', 'p-lab', 'Non-NN server URL (blank = same origin) <span></span>');
  const urlInput = document.createElement('input');
  urlInput.type = 'url';
  urlInput.placeholder = 'http://127.0.0.1:8080';
  urlInput.value = state.settings.serverBase || '';
  urlInput.style.width = '100%';
  urlInput.addEventListener('change', () => {
    state.settings.serverBase = urlInput.value.trim().replace(/\/+$/, '');
    save();
    void hydrateModelSelector();
    toast(state.settings.serverBase ? 'Server: ' + state.settings.serverBase : 'Server: same origin (auto)', 'ok');
  });
  const modelLab = el('label', 'p-lab', 'Reasoning profile / model <span></span>');
  const modelSettingsSel = document.createElement('select');
  modelSettingsSel.id = 'modelSelectSettings';
  modelSettingsSel.style.width = '100%';
  const fallbackModels = [
    ['auto', 'Auto (Full Classical)'],
    ['creative-lm', 'Creative Storyteller (LM-Ranked)'],
    ['maths-tutor', 'Maths Tutor (Step-by-Step)'],
    ['strict-verified', 'Strict Verified (High Precision)'],
    ['fast-classical', 'Fast Classical (Minimal)'],
    ['offline-only', 'Offline Local Only'],
  ];
  const syncModelOptions = (models: { id: string; name: string; short?: string; description?: string }[]) => {
    const composerSel = document.getElementById('modelSelect') as HTMLSelectElement | null;
    for (const sel of [modelSettingsSel, composerSel]) {
      if (!sel) continue;
      sel.innerHTML = '';
      for (const m of models) {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = sel === composerSel ? (m.short || m.name) : m.name;
        if (m.description) opt.title = m.description;
        sel.appendChild(opt);
      }
      sel.value = state.settings.model || 'auto';
    }
  };
  syncModelOptions(fallbackModels.map(([id, name]) => ({ id, name, short: name.split(' ')[0] })));
  const onModelChange = (val: string) => {
    state.settings.model = val || 'auto';
    save();
    const composerSel = document.getElementById('modelSelect') as HTMLSelectElement | null;
    if (composerSel && composerSel.value !== state.settings.model) composerSel.value = state.settings.model;
    if (modelSettingsSel.value !== state.settings.model) modelSettingsSel.value = state.settings.model;
    toast('Model: ' + state.settings.model, 'ok');
  };
  modelSettingsSel.addEventListener('change', () => onModelChange(modelSettingsSel.value));
  const composerSel = document.getElementById('modelSelect') as HTMLSelectElement | null;
  if (composerSel && !composerSel.dataset.bound) {
    composerSel.dataset.bound = '1';
    composerSel.addEventListener('change', () => onModelChange(composerSel.value));
  }
  const hydrateModelSelector = async () => {
    const explicit = String(state.settings.serverBase || '').trim().replace(/\/+$/, '');
    const sameOrigin = (typeof window !== 'undefined' && /^https?:$/i.test(window.location.protocol) && !/github\.io$/i.test(window.location.hostname))
      ? window.location.origin
      : '';
    const base = explicit || sameOrigin;
    if (!base) return;
    try {
      const r = await fetch(base + '/api/models', { signal: AbortSignal.timeout(2500) });
      if (!r.ok) return;
      const d = await r.json();
      if (d && Array.isArray(d.models) && d.models.length) syncModelOptions(d.models);
    } catch { /* keep built-in profile list */ }
  };
  void hydrateModelSelector();
  sw.append(urlRow, urlInput, modelLab, modelSettingsSel);

  const tw = $('#paramToggles');
  tw.innerHTML = '';
  const rows: [string, string][] = [
    ['thinking', 'Show thinking statements'],
    ['citations', 'Show sources'],
    ['trace', 'Show trace graph button'],
    ['autoRetry', 'Retry automatically when the server is down'],
  ];
  for (const [key, label] of rows) {
    const row = el('label', 'p-tog');
    const inp = document.createElement('input');
    inp.type = 'checkbox';
    inp.checked = !!caps[key];
    inp.addEventListener('change', () => { caps[key] = inp.checked; save(); });
    row.append(inp, el('span', null, label));
    tw.appendChild(row);
  }
  const retryRow = el('label', 'p-lab', 'Max retries <span data-val="r"></span>');
  const retry = document.createElement('input');
  retry.type = 'range'; retry.min = '0'; retry.max = '5'; retry.step = '1'; retry.value = String(caps.maxRetries);
  retryRow.querySelector('[data-val]')!.textContent = String(caps.maxRetries);
  retry.addEventListener('input', () => {
    caps.maxRetries = parseInt(retry.value, 10);
    retryRow.querySelector('[data-val]')!.textContent = String(caps.maxRetries);
    save();
  });
  tw.append(retryRow, retry);
  updateKBStat();
}
export function updateKBStat() {
  const n = (state.knowledge || []).length;
  const e = $('#kbStat');
  if (e) e.textContent = n ? n + ' file(s) indexed in the knowledge base' : 'No files indexed yet — upload .txt / .md / .csv / .json and I learn from them.';
}
export const updateLearnStat = () => {
  const e = $('#learnStat');
  if (e) { try { const c = BotEngine.learnedCount(); e.textContent = '🎓 ' + c.facts + ' taught fact(s) + ' + c.elements + ' taught element(s) saved in localStorage'; } catch (er) { } }
};
export const openParams = () => { $('#params').classList.add('open'); initParamsUI(); updateLearnStat(); };
export const closeParams = () => $('#params').classList.remove('open');

/* ---------- offline outbox + suggestion chips ---------- */
document.addEventListener('aira:suggest', (ev) => {
  const text = String((ev as CustomEvent).detail || '');
  const chat = state.chats.find(c => c.id === state.activeChatId);
  if (!chat || !text || !bus.send) return;
  void bus.send(chat.id, text);
});
setInterval(async () => {
  const base = String(state.settings.serverBase || '').replace(/\/+$/, '');
  if (!base || !bus.send) return;
  const outbox = JSON.parse(localStorage.getItem('aira:outbox') || '[]');
  if (!outbox.length) return;
  try {
    const r = await fetch(base + '/health', { cache: 'no-store' });
    if (!r.ok) return;
  } catch (e) { return; }
  const first = outbox.shift();
  localStorage.setItem('aira:outbox', JSON.stringify(outbox));
  const chat = state.chats.find(c => c.id === first.chatId);
  if (chat) { toast('Server is back — sending queued message…', 'ok'); await bus.send(chat.id, first.text); }
}, 15000);

/* ---------- boot ---------- */
/* Everything after state is in place. Split out so the lock screen can hand
   control here once a profile is unlocked, instead of duplicating init. */
export async function startApp(profile, doc) {
  applyProfileDoc(profile, doc);                     // tolerant load — no migration, nothing rewritten

  // A setup choice made during onboarding is applied HERE, where the profile it
  // belongs to is already the active one. Doing it at pick-time wrote it to the
  // previous profile and the welcome reappeared on the next launch.
  try {
    const pendingPreset = sessionStorage.getItem('aira:preset');
    if (pendingPreset) { sessionStorage.removeItem('aira:preset'); applyPreset(pendingPreset as any); }
  } catch (e) { }

  const firstRun = !doc;

  // prefer the chat that was open in this tab last time
  const remembered = getActive();
  if (remembered && state.chats.find(c => c.id === remembered)) state.activeChatId = remembered;
  if (!state.chats.length) newChat(true, false);     // first run / after a reset: in-memory only, nothing written until you act
  else if (!state.chats.find(c => c.id === state.activeChatId)) state.activeChatId = state.chats[0].id;

  if (Store.mode === 'mem') toast('Persistent storage unavailable — data lives only until this tab closes', 'err');
  initTheme();
  applyTextSize();
  // motion / contrast / link treatment are attributes on <html>; the CSS acts on them
  applyA11y();
  applyA11yComponent();
  initI18n();
  await loadActivePack();
  applyStaticI18n();
  applyOrientation();
  watchOrientation();
  /* The shortcut registry: each command carries a default binding AND a clickable path,
     because a shortcut with no visible route is invisible on a phone. */
  registerCommands([
    { id: 'palette', label: t('sc.palette'), hint: t('sc.paletteHint'), def: 'mod+k', run: () => openPalette() },
    { id: 'newChat', label: t('sc.newChat'), def: 'mod+shift+n', run: () => newChat(true) },
    { id: 'settings', label: t('sc.settings'), def: 'mod+shift+s', run: () => openSettings() },
    { id: 'help', label: t('sc.help'), def: 'shift+/', run: () => openHelp() },
    { id: 'search', label: t('sc.search'), def: 'mod+shift+f', run: () => { const i = document.querySelector('#searchChats') as HTMLInputElement | null; if (i) { i.focus(); i.select(); } } },
    { id: 'sidebar', label: t('sc.sidebar'), def: 'mod+b', run: () => { const sb = document.querySelector('#sidebar'); if (sb) sb.classList.toggle('open'); } },
  ]);
  /* The one place app-level messages live. The first-visit offers are registered here
     and are gone for good once dismissed. */
  renderAppMessages();
  initScroll();
  wireEvents();
  initHints();
  initVoice();
  BotEngine.setDocs(state.knowledge || []);
  initParamsUI();
  renderChatList();
  renderAccountBar();

  // restore composer draft + scroll position for the active chat (refresh tolerance)
  loadDraftFor(state.activeChatId);
  const sc = getScroll(state.activeChatId);
  if (sc != null) { setStick(false); setPendingScroll(sc); }
  renderMessages();
  await restorePending();
  setActive(state.activeChatId);

  // Optional libraries load in the background; the app renders with its
  // built-in fallbacks and upgrades itself the moment a plugin becomes ready.
  onPluginStatus((name, st) => {
    if (st !== 'ready') return;
    if (name === 'markdown' || name === 'sanitize') renderMessages();
    else if (name === 'highlight') applyHighlight();
    else if (name === 'speech') { refreshVoiceUI(); renderMessages(); }
  });
  loadDefaults();

  // Onboarding. A brand-new install gets the SETUP sheet (name → starting setup → in). A NEW
  // PROFILE inside an existing install gets the setup picker. Both are skippable. The tour is
  // NOT auto-started any more: it is offered by a banner (src/app/messages.ts) and started
  // from there or from Help, because opening the app is not a reason to take it over.

  maybeGreet();

  // The PWA guard: update and install prompts stay silent until onboarding is done.
  setOnboardingDone(onboardingComplete());

  // Ask the browser not to evict our data — once, and only after there is data.
  // Deliberately deferred past first paint and past onboarding: it must never be
  // the first thing a visitor is confronted with.
  setTimeout(() => { maybeRequestPersistentStorage((state.chats || []).length > 0).catch(() => { }); }, 8000);
  initSessionWatch();

  // PWA: register the service worker when served over http(s) (file:// skips it)
  if ('serviceWorker' in navigator && location.protocol.startsWith('http')) {
    try { initPwa(); } catch (e) { /* offline install unavailable */ }
  }
}

(async function boot() {
  await Store.open();
  await loadRegistry();
  const profile = activeProfile();
  const doc = profile ? await loadProfileDoc(profile.id) : null;
  // Single-user build: there is no lock screen, the app always starts directly.
  await startApp(profile, doc);
})();
