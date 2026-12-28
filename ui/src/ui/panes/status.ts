// aira · src/ui/panes/status.ts
// App status — the messages that are about the APP rather than your data: whether an
// update is waiting, whether it can be installed, and what the JavaScript-disabled
// notice does. Each card has a "show more" for the detail (screenshots, what's new),
// which is where the richer install UI lives.

import { el, esc } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { save, state } from '../../state.js';
import { APP_NAME, APP_VERSION } from '../../config.js';
import { applyUpdate, dismissUpdate, promptInstall, pwaStatus, pwaSupported } from '../../app/pwa.js';
import { toast } from '../overlays.js';
import { head, note, row, btn, checkboxRow } from './common.js';

export function statusPane(): HTMLElement {
  const wrap = el('div', 'pane');
  wrap.appendChild(head('status', false));
  const st = pwaStatus();

  const card = (title: string, body: string, actions: HTMLElement[], more?: HTMLElement) => {
    const c = el('div', 'plugin-card');
    c.innerHTML = '<div class="pc-head"><div class="pc-main"><div class="pc-name">' + esc(title) + '</div>' +
      '<div class="pc-desc">' + esc(body) + '</div></div></div>';
    const acts = el('div', 'pc-actions');
    actions.forEach(a => acts.appendChild(a));
    (c.querySelector('.pc-head') as HTMLElement).appendChild(acts);
    if (more) {
      const bar = el('div', 'mrow');
      const b = btn(t('status.showMore'), 'btn ghost');
      b.onclick = () => { more.hidden = !more.hidden; b.textContent = more.hidden ? t('status.showMore') : t('status.showLess'); };
      bar.appendChild(b);
      c.appendChild(bar);
      more.hidden = true;
      c.appendChild(more);
    }
    wrap.appendChild(c);
  };

  /* ---------------- the running version ---------------- */
  card(APP_NAME + ' ' + APP_VERSION, t('status.running'), []);

  /* ---------------- an update ---------------- */
  if (st.needRefresh) {
    const go = btn(t('status.reload'), 'btn primary');
    go.onclick = () => applyUpdate();
    const later = btn(t('status.later'), 'btn ghost');
    later.onclick = () => { dismissUpdate(); rerender(); };
    const more = el('div', 'pane-note');
    more.innerHTML = esc(t('status.updateMore'));
    card(t('status.updateReady'), t('status.updateBody'), [go, later], more);
  } else {
    card(t('status.upToDate'), t('status.upToDateBody'), []);
  }

  /* ---------------- install ---------------- */
  if (st.installAvailable) {
    const b = btn(t('status.install'), 'btn primary');
    b.onclick = async () => { const ok = await promptInstall(); toast(ok ? t('status.installed') : t('status.installDismissed'), ok ? 'ok' : 'err'); rerender(); };
    const more = el('div', 'pane-note');
    more.innerHTML = esc(t('status.installMore'));
    card(t('status.installTitle'), t('status.installBody'), [b], more);
  } else if (!pwaSupported()) {
    card(t('status.installTitle'), t('status.installUnsupported'), []);
  } else {
    card(t('status.installTitle'), t('status.installUnavailable'), []);
  }

  /* ---------------- the no-JS notice ---------------- */
  card(t('status.noJsTitle'), t('status.noJsBody'), []);

  /* ---------------- developer tools — OFF by default, and hidden until switched on here.
     The Developer section is a plain log, not a shop; listing it for everyone reads as
     unfinished. Turning it on rebuilds the settings nav so it appears immediately. */
  wrap.appendChild(el('div', 'pane-sec', t('status.devtools')));
  const devRow = checkboxRow(t('status.devtoolsLabel'), !!(state.settings as any).developerEnabled, (v: boolean) => {
    (state.settings as any).developerEnabled = v;
    save();
    import('../settings.js').then(m => m.refreshSettingsNav()).catch(() => { });
    toast(v ? t('status.devtoolsOn') : t('status.devtoolsOff'), 'ok');
  });
  wrap.appendChild(devRow);
  wrap.appendChild(note(t('status.devtoolsNote')));

  wrap.appendChild(note(t('status.note')));

  function rerender() {
    const host = wrap.parentElement;
    if (host) { host.innerHTML = ''; host.appendChild(statusPane()); }
  }
  return wrap;
}
