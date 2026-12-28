// aira · src/ui/panes/permissions.ts
// What the app is allowed to ask for, what it currently has, and — the part that
// matters — when each thing gets asked for. Nothing here requests anything on
// render: the toggles ask, and the table is read-only.

import { save, state } from '../../state.js';
import { el, esc } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { PERMISSIONS, permissionReport, requestPermission } from '../../app/permissions.js';
import { canNotify, disableNotifications, enableNotifications, notifyDiagnostics, notifySettings, setNotifySettings } from '../../app/notify.js';
import { toast } from '../overlays.js';
import { head, note, checkboxRow, btn } from './common.js';

const STATE_LABEL: Record<string, string> = {
  granted: 'granted', denied: 'refused', prompt: 'not asked yet', unsupported: 'not available here',
};

export function permissionsPane(): HTMLElement {
  const wrap = el('div', 'pane');
  wrap.appendChild(head('permissions', false));

  /* ---------------- notifications ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('permissions.notify')));
  const cfg = notifySettings();
  const supported = typeof Notification !== 'undefined';

  wrap.appendChild(checkboxRow(t('permissions.notifyOn'), cfg.enabled, async (v) => {
    if (v) {
      // The ONLY place the permission is requested — because the user just asked.
      const r = await enableNotifications();
      if (r === 'granted') toast(t('permissions.notifyGranted'), 'ok');
      else if (r === 'unsupported') toast(t('permissions.notifyUnsupported'), 'err');
      else toast(t('permissions.notifyDenied'), 'err');
    } else {
      disableNotifications(); toast(t('permissions.notifyOff'), 'ok');
    }
    render();
  }, supported ? t('permissions.notifyHint') : t('permissions.notifyUnsupported')));

  for (const k of ['task', 'error', 'update'] as const) {
    wrap.appendChild(checkboxRow(t('permissions.kind.' + k), cfg[k], (v) => {
      setNotifySettings({ [k]: v } as any); render();
    }));
  }
  wrap.appendChild(note(esc(t('permissions.notifyNote'))));

  /* ---------------- the permission registry ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('permissions.registry')));
  const list = el('div', 'perm-list');
  list.appendChild(note(t('permissions.registryNote')));
  wrap.appendChild(list);

  permissionReport().then(rows => {
    list.innerHTML = '';
    list.appendChild(note(t('permissions.registryNote')));
    for (const p of rows) {
      const r = el('div', 'perm-row');
      r.innerHTML =
        '<div class="perm-main"><div class="perm-name">' + esc(p.label) +
        '<span class="perm-state ' + esc(p.state) + '">' + esc(STATE_LABEL[p.state] || p.state) + '</span></div>' +
        '<div class="perm-why">' + esc(p.why) + '</div>' +
        '<div class="perm-when">' + esc(t('permissions.asked')) + ': ' + esc(p.when) + ' · <code>' + esc(p.api) + '</code></div></div>';
      if (p.supported && p.state !== 'granted' && p.id !== 'notifications') {
        const b = btn(t('permissions.askNow'), 'btn ghost');
        b.setAttribute('data-hint', t('permissions.askNowHint'));
        b.onclick = async () => { const s2 = await requestPermission(p.id); toast(p.label + ': ' + (STATE_LABEL[s2] || s2), s2 === 'granted' ? 'ok' : 'err'); render(); };
        r.appendChild(b);
      }
      list.appendChild(r);
    }
  });

  function render() {
    const host = wrap.parentElement;
    if (host) { host.innerHTML = ''; host.appendChild(permissionsPane()); }
  }
  return wrap;
}
