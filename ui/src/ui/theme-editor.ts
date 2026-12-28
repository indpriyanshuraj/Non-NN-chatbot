// aira · src/ui/theme-editor.ts
// The theme editor: pick colours, watch them apply live, and be told — before you
// save — which pair a reader would struggle with.
//
// The preview is the REAL interface, not a swatch board: the palette is painted onto
// the document as you edit, so what you judge is the thing you will actually use. If
// you cancel, the previous palette comes straight back.

import { el, esc } from '../lib/utils.js';
import { t } from '../app/i18n.js';
import { applyTheme, previewPalette } from '../app/theme.js';
import { verdict, type Problem } from '../app/contrast.js';
import { newThemeDraft, saveCustomTheme, themeArtefact, THEME_FIELDS, type CustomTheme, type ThemeVars } from '../app/themes.js';
import { openModal, toast } from './overlays.js';

const groups = (): string[] => [...new Set(THEME_FIELDS.map(f => f.group))];

export function openThemeEditor(existing: CustomTheme | null, onDone: () => void) {
  const draft: CustomTheme = existing
    ? { id: existing.id, name: existing.name, mode: existing.mode, vars: Object.assign({}, existing.vars), created: existing.created }
    : newThemeDraft('dark');

  const m = openModal('<div id="te"></div>');
  m.box.classList.add('modal-wide');
  const host = m.box.querySelector('#te') as HTMLElement;

  const paint = () => previewPalette(draft.vars, draft.mode);
  const restore = () => { previewPalette(null); applyTheme(); };

  const draw = () => {
    host.innerHTML = '';
    host.appendChild(el('h3', '', (existing ? t('theme.edit') : t('theme.create'))));

    /* name + mode */
    const top = el('div', 'te-top', null);
    const nameWrap = el('label', 'te-field', null);
    nameWrap.innerHTML = '<span>' + esc(t('theme.name')) + '</span>';
    const name = document.createElement('input');
    name.type = 'text'; name.value = draft.name; name.maxLength = 60; name.placeholder = t('theme.nameHint');
    name.oninput = () => { draft.name = name.value; refresh(); };
    nameWrap.appendChild(name);
    top.appendChild(nameWrap);

    const modeWrap = el('div', 'te-field', null);
    modeWrap.innerHTML = '<span>' + esc(t('theme.base')) + '</span>';
    const modeRow = el('div', 'mrow', null);
    for (const md of ['dark', 'light'] as const) {
      const b = el('button', 'btn' + (draft.mode === md ? ' primary' : ''), md === 'dark' ? t('theme.dark') : t('theme.light'));
      b.type = 'button';
      b.onclick = () => { draft.mode = md; Object.assign(draft.vars, md === 'light' ? lightBase() : darkBase()); paint(); draw(); };
      modeRow.appendChild(b);
    }
    modeWrap.appendChild(modeRow);
    top.appendChild(modeWrap);
    host.appendChild(top);

    /* the colours */
    for (const g of groups()) {
      host.appendChild(el('div', 'te-group', g));
      const grid = el('div', 'te-grid', null);
      for (const f of THEME_FIELDS.filter(x => x.group === g)) {
        const row = el('label', 'te-color', null);
        const sw = document.createElement('input');
        sw.type = 'color'; sw.value = draft.vars[f.key] || '#000000';
        const hex = document.createElement('input');
        hex.type = 'text'; hex.value = draft.vars[f.key] || ''; hex.maxLength = 7; hex.className = 'te-hex';
        sw.oninput = () => { draft.vars[f.key] = sw.value; hex.value = sw.value; paint(); refresh(); };
        hex.oninput = () => {
          if (/^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/.test(hex.value)) { draft.vars[f.key] = hex.value.toLowerCase(); sw.value = hex.value; paint(); refresh(); }
        };
        const lab = el('span', 'te-lab', f.label);
        row.append(sw, hex, lab);
        grid.appendChild(row);
      }
      host.appendChild(grid);
    }

    /* the verdict */
    const v = el('div', 'te-verdict', null);
    v.id = 'teVerdict';
    host.appendChild(v);

    /* actions */
    const acts = el('div', 'mrow te-actions', null);
    const save = el('button', 'btn primary', existing ? t('theme.save') : t('theme.createBtn'));
    save.type = 'button'; save.id = 'teSave';
    save.onclick = () => {
      const r = saveCustomTheme(draft);
      if (!r.ok) { toast(r.error || t('theme.blocked'), 'err'); return; }
      restore(); m.close();
      toast(t('theme.saved'), 'ok');
      if (r.warnings && r.warnings.length) toast(t('theme.savedWithWarn'), 'warn');
      onDone();
    };
    const exp = el('button', 'btn', t('theme.exportThis'));
    exp.type = 'button';
    exp.onclick = () => saveFile('aira-theme.json', themeArtefact(draft));
    const cancel = el('button', 'btn ghost', t('theme.cancel'));
    cancel.type = 'button';
    cancel.onclick = () => { restore(); m.close(); };
    acts.append(save, exp, cancel);
    host.appendChild(acts);

    refresh();
  };

  /* Only the verdict changes as you type — repainting the whole form on every
     keystroke would take the caret with it. */
  const refresh = () => {
    const v = verdict(draft.vars);
    const box = host.querySelector('#teVerdict') as HTMLElement;
    const btn = host.querySelector('#teSave') as HTMLButtonElement;
    if (!box) return;
    box.className = 'te-verdict ' + v.level;
    box.innerHTML = v.level === 'pass' ? '<span class="tv-ok">✓</span> ' + esc(t('theme.pass'))
      : v.level === 'warn' ? '<span class="tv-warn">!</span> ' + esc(t('theme.warn')) + '<ul>' + v.warnings.map(w => line(w)).join('') + '</ul>'
      : '<span class="tv-bad">✕</span> ' + esc(t('theme.fail')) + '<ul>' + v.blocking.map(b => line(b)).join('') + '</ul>';
    if (btn) { btn.disabled = !v.ok; btn.title = v.ok ? '' : t('theme.blocked'); }
  };

  const line = (p: Problem) => '<li>' + esc(p.pair) + ' — ' + p.ratio + ':1, ' + esc(t('theme.needs')) + ' ' + p.need + ':1</li>';

  paint();
  draw();
  return m;
}

/* The two bases live in themes.ts; imported lazily here to keep this file about the UI. */
import { BASE_DARK, BASE_LIGHT } from '../app/themes.js';
const darkBase = () => BASE_DARK;
const lightBase = () => BASE_LIGHT;

/* a theme is one small text file — save it without a round trip through the app */
function saveFile(name: string, text: string) {
  try {
    const blob = new Blob([text], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) { toast(String((e as any) && (e as any).message || e), 'err'); }
}
