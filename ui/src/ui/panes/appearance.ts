// aira · src/ui/panes/appearance.ts
// General → Appearance. A GALLERY, not a shop.
//
// A THEME is colours only — that is what makes it a small importable artefact and what keeps
// it portable between profiles. So the page shows palettes you can pick, and a palette you
// made can be exported or deleted. There is no Add button and no install step: a palette is a
// colour file, not a plugin you install.
//
// The preferences that sit beside it (motion, links, contrast) are NOT part of a theme and do
// not travel inside one — exporting a palette must not carry someone's reduced-motion setting.
// They live under Accessibility, and the last line of this page says so.

import { save, state } from '../../state.js';
import { el, esc, fmtBytes } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { applyTheme, setTheme, applyTextSize } from '../../app/theme.js';
import { CODE_THEMES, customThemes, removeCustomTheme, parseArtefact, themeArtefact, saveCustomTheme, activeCodeThemeId, setCodeTheme, applyCodeTheme, type CustomTheme } from '../../app/themes.js';
import { openThemeEditor } from '../theme-editor.js';
import { APP_CATALOG } from '../../plugins/catalogs/app.js';
import { activeThemeId, appMarketList, isAppInstalled, setActiveTheme } from '../../plugins/manager.js';
import { renderMessages } from '../render.js';
import { toast } from '../overlays.js';
import { head, note, field, row, btn, checkboxRow } from './common.js';
import { orientationPref, setOrientationPref, effectiveOrientation } from '../../app/orientation.js';
import { COMMANDS, bindingFor, setBinding, prettySpec, specFromEvent, resetBindings, runCommand } from '../../app/shortcuts.js';

/** Download a palette as its colour file. */
function downloadArtefact(name: string, text: string) {
  try {
    const blob = new Blob([text], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name.replace(/[^\w.-]+/g, '-').toLowerCase() + '.aira-theme.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  } catch (e) { toast(t('theme.exportFailed'), 'err'); }
}

export function appearancePane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('appearance', false));

  const mode = (state.settings as any).theme || 'system';
  const activeIsPlugin = !!appMarketList({ kind: 'theme' }).items.find(e => e.id === activeThemeId() && e.theme);

  /* ================= live preview =================
     A quick look at what the palette does to a message bubble before you leave the page. */
  wrap.appendChild(el('div', 'pane-sec', 'Preview'));
  const preview = el('div', 'theme-preview', null);
  preview.innerHTML =
    '<div class="tp-row"><span class="tp-avatar"></span><span class="tp-bubble user">Your question</span></div>' +
    '<div class="tp-row"><span class="tp-avatar bot"></span><span class="tp-bubble bot">An <b>answer</b> with <code>code</code> and a <a href="#">link</a>.</span></div>';
  wrap.appendChild(preview);

  /* ================= text size ================= */
  wrap.appendChild(el('div', 'pane-sec', 'Text size'));
  const sizeRow = el('div', 'seg-row', null);
  const currentSize = (state.settings as any).textSize || 'normal';
  for (const [id, label] of [['compact', 'Compact'], ['normal', 'Normal'], ['large', 'Large']] as [string, string][]) {
    const b = el('button', 'seg-btn' + (currentSize === id ? ' on' : ''), esc(label));
    b.type = 'button';
    b.setAttribute('aria-pressed', currentSize === id ? 'true' : 'false');
    b.onclick = () => { (state.settings as any).textSize = id; save(); applyTextSize(); rerender(); };
    sizeRow.appendChild(b);
  }
  wrap.appendChild(sizeRow);

  /* ================= the first row: three tall swatches =================
     Match this device, Dark, Light. The selected one is RINGED. They stay one row on a
     phone — they do not wrap. */
  wrap.appendChild(el('div', 'pane-sec', t('appearance.theme')));
  const modes = el('div', 'theme-grid', null);

  const modeCard = (id: 'system' | 'dark' | 'light', label: string, hint: string) => {
    const on = !activeIsPlugin && mode === id;
    const b = el('button', 'theme-card' + (on ? ' on' : ''), null);
    b.setAttribute('role', 'radio');
    b.setAttribute('aria-checked', on ? 'true' : 'false');
    b.innerHTML = '<span class="tc-prev ' + (id === 'system' ? 'auto' : id) + '"></span><span class="tc-name">' + esc(label) + '</span>' +
      (on ? '<span class="tc-use">' + esc(t('theme.inUse')) + '</span>' : '');
    b.setAttribute('data-hint', hint);
    b.onclick = () => { setTheme(id); renderMessages(); rerender(); };
    return b;
  };
  modes.append(
    modeCard('system', t('appearance.builtinSystem'), t('appearance.systemHint')),
    modeCard('dark', t('appearance.builtinDark'), 'Use the Dark palette'),
    modeCard('light', t('appearance.builtinLight'), 'Use the Light palette'),
  );
  wrap.appendChild(modes);

  /* ================= the palettes: smaller swatches, name beneath =================
     Plugin palettes and the ones you made, in one grid. Two across on a phone, more on a
     large screen. The active one says IN USE. Export and Delete appear only on a palette
     you made, as small words on the swatch. */
  wrap.appendChild(el('div', 'pane-sec', t('appearance.palettes')));
  const pal = el('div', 'pal-grid', null);
  const pluginPalettes = appMarketList({ kind: 'theme' }).items
    .filter(e => e.id !== 'theme-dark' && e.id !== 'theme-light' && !e.placeholder);

  const palCard = (opts: { id: string; name: string; light: boolean; active: boolean; custom?: CustomTheme }) => {
    const b = el('div', 'pal-card' + (opts.active ? ' on' : ''), null);
    const pick = el('button', 'pal-pick', null);
    pick.setAttribute('aria-pressed', opts.active ? 'true' : 'false');
    pick.setAttribute('data-hint', 'Use the ' + opts.name + ' palette');
    const bg = opts.custom ? (opts.custom.vars['--bg'] || '#000') : '';
    const accent = opts.custom ? (opts.custom.vars['--accent'] || '#888') : '';
    pick.innerHTML = '<span class="gp-prev ' + (opts.light ? 'light' : 'dark') + '"' +
      (opts.custom ? ' style="background:' + esc(bg) + ';box-shadow:inset 0 0 0 3px ' + esc(accent) + '"' : '') + '></span>' +
      '<span class="gp-name">' + esc(opts.name) + '</span>' +
      (opts.active ? '<span class="tc-use">' + esc(t('theme.inUse')) + '</span>' : '');
    pick.onclick = () => { setActiveTheme(opts.id); applyTheme(); renderMessages(); rerender(); };
    b.appendChild(pick);
    /* Export and Delete are SMALL WORDS on the swatch, and only on one you made. */
    if (opts.custom) {
      const words = el('div', 'gp-words', null);
      const ex = el('button', 'gp-word', t('theme.export'));
      ex.type = 'button';
      ex.onclick = () => downloadArtefact(opts.custom!.name, themeArtefact(opts.custom!));
      const del = el('button', 'gp-word danger', t('theme.delete'));
      del.type = 'button';
      del.onclick = () => {
        removeCustomTheme(opts.custom!.id);
        if (opts.active) setTheme('system');
        applyTheme(); rerender();
      };
      words.append(ex, del);
      b.appendChild(words);
    }
    return b;
  };

  for (const e of pluginPalettes) pal.appendChild(palCard({ id: e.id, name: e.name, light: (e.theme && e.theme.mode) === 'light', active: activeThemeId() === e.id }));
  for (const ct of customThemes()) pal.appendChild(palCard({ id: ct.id, name: ct.name, light: ct.mode === 'light', active: activeThemeId() === ct.id, custom: ct }));
  if (!pluginPalettes.length && !customThemes().length) pal.appendChild(note(t('appearance.none')));
  wrap.appendChild(pal);

  /* Create and Import are TEXT buttons under the gallery. */
  const actions = el('div', 'gallery-actions', null);
  const create = el('button', 'gp-word', t('theme.create'));
  create.type = 'button';
  create.onclick = () => openThemeEditor(null, rerender);
  actions.appendChild(create);
  const imp = el('button', 'gp-word', t('theme.import'));
  imp.type = 'button';
  const file = document.createElement('input');
  file.type = 'file'; file.accept = '.json,application/json'; file.hidden = true;
  file.onchange = async () => {
    const f = file.files && file.files[0]; if (!f) return;
    const text = await f.text();
    const r = parseArtefact(text);
    if (!r.ok) { toast(r.error || t('theme.badFile'), 'err'); file.value = ''; return; }
    const saved = saveCustomTheme({ id: '', name: r.theme!.name, mode: r.theme!.mode, vars: r.theme!.vars, created: 0 });
    file.value = '';
    if (!saved.ok) { toast(saved.error || t('theme.blocked'), 'err'); return; }
    rerender();
  };
  imp.onclick = () => file.click();
  actions.appendChild(imp);
  wrap.appendChild(actions);
  wrap.appendChild(file);

  /* ================= code colours — a second, independent choice ================= */
  if (isAppInstalled('lib-highlight')) {
    wrap.appendChild(el('div', 'pane-sec', t('theme.code')));
    const cr = el('div', 'mrow', null);
    const sel = document.createElement('select');
    sel.className = 'set-select';
    for (const c of CODE_THEMES) {
      const o = document.createElement('option');
      o.value = c.id; o.textContent = c.name; o.selected = activeCodeThemeId() === c.id;
      sel.appendChild(o);
    }
    sel.onchange = () => { setCodeTheme(sel.value); renderMessages(); rerender(); };
    cr.appendChild(sel);
    wrap.appendChild(cr);
    /* it does NOT change the app palette */
    wrap.appendChild(note(esc(t('theme.codeNote'))));
  }

  /* ================= screen: orientation =================
     ONE home for orientation. It is here, not on Accessibility. `auto` follows the device AND
     the sensor; locking landscape on a phone is allowed and the page does not warn against it. */
  wrap.appendChild(el('div', 'pane-sec', t('appearance.screen')));
  const oSel = document.createElement('select');
  oSel.className = 'set-select';
  oSel.innerHTML = [['auto', t('orientation.auto')], ['portrait', t('orientation.portrait')], ['landscape', t('orientation.landscape')]]
    .map(([v, lab]) => '<option value="' + v + '"' + (orientationPref() === v ? ' selected' : '') + '>' + esc(lab) + '</option>').join('');
  oSel.onchange = () => { setOrientationPref(oSel.value as any); rerender(); };
  wrap.appendChild(field(t('appearance.orientation'), oSel));
  wrap.appendChild(note(esc(t('appearance.orientationNote', { now: effectiveOrientation() }))));

  /* ================= keyboard shortcuts =================
     Every command has a binding AND a Run button. The button is not decoration: on a phone
     there is no keyboard, so a command with no clickable path does not exist. */
  wrap.appendChild(el('div', 'pane-sec', t('appearance.shortcuts')));
  const scList = el('div', 'sc-list', null);
  for (const c of COMMANDS) {
    const line = el('div', 'sc-row', null);
    line.innerHTML = '<span class="sc-name">' + esc(c.label) + '</span>';
    const keyBtn = el('button', 'sc-key', null);
    keyBtn.type = 'button';
    keyBtn.textContent = prettySpec(bindingFor(c.id)) || t('sc.unbound');
    keyBtn.title = t('sc.rebind');
    keyBtn.onclick = () => {
      keyBtn.textContent = t('sc.pressKeys');
      keyBtn.classList.add('waiting');
      const onKey = (e: KeyboardEvent) => {
        e.preventDefault(); e.stopPropagation();
        window.removeEventListener('keydown', onKey, true);
        keyBtn.classList.remove('waiting');
        const spec = specFromEvent(e);
        if (!spec) { keyBtn.textContent = prettySpec(bindingFor(c.id)); return; }
        const r = setBinding(c.id, spec);
        if (!r.ok && r.conflict) {
          toast(t('sc.conflict', { label: r.conflict.label }), 'err');
          keyBtn.textContent = prettySpec(bindingFor(c.id));
          return;
        }
        keyBtn.textContent = prettySpec(spec);
      };
      window.addEventListener('keydown', onKey, true);
    };
    const runBtn = btn(t('sc.run'), 'btn ghost');
    runBtn.onclick = () => runCommand(c.id);
    line.append(keyBtn, runBtn);
    scList.appendChild(line);
  }
  wrap.appendChild(scList);
  const scReset = btn(t('sc.reset'), 'btn ghost');
  scReset.onclick = () => { resetBindings(); rerender(); };
  wrap.appendChild(scReset);

  /* The last line: motion and contrast are NOT here. One pointer, not a second control. */
  wrap.appendChild(note(esc(t('appearance.a11yPointer'))));

  function rerender() {
    applyCodeTheme();
    const parent = wrap.parentElement;
    if (parent) { parent.innerHTML = ''; parent.appendChild(appearancePane()); }
  }
  return wrap;
}
