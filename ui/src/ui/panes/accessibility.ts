// aira · src/ui/panes/accessibility.ts
// General → Accessibility. The CORE preferences: plain CSS and a few attributes on
// <html>, applied the way the theme is. They work whether or not anything is
// installed — the accessibility component (Components) adds the deeper options on top.
//
// The report at the bottom is the point of the pane: it says what is being applied AND
// WHERE IT CAME FROM. "Motion: reduced (system)" answers the question someone actually
// has when the app does not look the way they expect.

import { el, esc } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { a11yPrefs, setA11yPrefs, a11yReport } from '../../app/a11y.js';
import { isAppInstalled } from '../../plugins/manager.js';
import { head, note, field } from './common.js';

const select = (options: [string, string][], value: string, onChange: (v: string) => void) => {
  const s = document.createElement('select');
  s.innerHTML = options.map(([v, label]) => '<option value="' + v + '"' + (v === value ? ' selected' : '') + '>' + esc(label) + '</option>').join('');
  s.onchange = () => onChange(s.value);
  return s;
};

export function accessibilityPane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('a11y', false));
  const p = a11yPrefs();

  wrap.appendChild(el('div', 'pane-sec', t('a11y.motion')));
  wrap.appendChild(field(t('a11y.motionLabel'), select([
    ['auto', t('a11y.motionAuto')],
    ['off', t('a11y.motionOff')],
    ['reduced', t('a11y.motionReduced')],
    ['more', t('a11y.motionMore')],
  ], p.motion, (v) => { setA11yPrefs({ motion: v as any }); rerender(); })));
  wrap.appendChild(note(t('a11y.motionNote')));

  wrap.appendChild(el('div', 'pane-sec', t('a11y.contrast')));
  wrap.appendChild(field(t('a11y.contrastLabel'), select([
    ['auto', t('a11y.contrastAuto')],
    ['more', t('a11y.contrastMore')],
  ], p.contrast, (v) => { setA11yPrefs({ contrast: v as any }); rerender(); })));
  wrap.appendChild(note(t('a11y.contrastNote')));

  wrap.appendChild(el('div', 'pane-sec', t('a11y.links')));
  wrap.appendChild(field(t('a11y.linksLabel'), select([
    ['accent', t('a11y.linksAccent')],
    ['underline', t('a11y.linksUnderline')],
  ], p.links, (v) => { setA11yPrefs({ links: v as any }); rerender(); })));
  wrap.appendChild(field(t('a11y.emphasisLabel'), select([
    ['none', t('a11y.emphasisNone')],
    ['bold', t('a11y.emphasisBold')],
    ['highlight', t('a11y.emphasisHighlight')],
  ], p.emphasis, (v) => { setA11yPrefs({ emphasis: v as any }); rerender(); })));
  wrap.appendChild(note(t('a11y.emphasisNote')));

  wrap.appendChild(el('div', 'pane-sec', t('a11y.vision')));
  wrap.appendChild(field(t('a11y.visionLabel'), select([
    ['none', t('a11y.visionNone')],
    ['deuteranopia', t('a11y.visionDeuter')],
    ['protanopia', t('a11y.visionProtan')],
    ['tritanopia', t('a11y.visionTritan')],
    ['achromatopsia', t('a11y.visionAchrom')],
  ], p.vision, (v) => { setA11yPrefs({ vision: v as any }); rerender(); })));
  wrap.appendChild(note(t('a11y.visionNote')));

  /* ---------------- what is actually being applied ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('a11y.report')));
  const table = el('div', 'a11y-report', null);
  for (const r of a11yReport()) {
    const row = el('div', 'ar-row', null);
    row.innerHTML = '<span class="ar-set">' + esc(r.setting) + '</span>' +
      '<span class="ar-val">' + esc(r.value) + '</span>' +
      '<span class="ar-src ar-' + r.source + '">' + esc(t('a11y.src' + (r.source === 'os' ? 'Os' : r.source === 'you' ? 'You' : 'Off'))) + '</span>';
    table.appendChild(row);
  }
  wrap.appendChild(table);

  wrap.appendChild(el('div', 'pane-sec', t('a11y.component')));
  wrap.appendChild(note(esc(isAppInstalled('a11y-pack') ? t('a11y.componentOn') : t('a11y.componentOff'))));
  wrap.appendChild(note(t('a11y.systemNote')));

  function rerender() {
    const host = wrap.parentElement;
    if (host) { host.innerHTML = ''; host.appendChild(accessibilityPane()); }
  }
  return wrap;
}
