// aira · src/app/notify.ts
// Notifications, gated three ways.
//
//   1. The user switched them on        (settings.notify.enabled, default OFF)
//   2. The browser granted permission   (asked for only at step 1)
//   3. The tab is in the background     (never notify someone about the thing they
//                                        are already looking at)
//
// Rule 3 is the one that makes notifications feel considerate rather than noisy,
// and it is why `notify()` takes no "force" argument.

import { save, state } from '../state.js';
import { permissionState, requestPermission } from './permissions.js';
import { log } from './log.js';

export type NotifyKind = 'task' | 'error' | 'update';

export type NotifySettings = { enabled: boolean; task: boolean; error: boolean; update: boolean };

const DEFAULTS: NotifySettings = { enabled: false, task: true, error: true, update: true };

export const notifySettings = (): NotifySettings => {
  const s: any = (state && state.settings && (state.settings as any).notify) || {};
  return { ...DEFAULTS, ...s };
};

export function setNotifySettings(patch: Partial<NotifySettings>) {
  const s: any = state.settings;
  s.notify = { ...notifySettings(), ...patch };
  save();
  return notifySettings();
}

export const notificationsSupported = () => typeof (globalThis as any).Notification !== 'undefined';
export const canNotify = () => notifySettings().enabled && notificationsSupported();

/**
 * Switch notifications on. This is the ONLY place the permission is requested —
 * it happens because the user just asked for notifications, not at boot.
 * Returns the resulting state so the UI can tell the truth if it was refused.
 */
export async function enableNotifications(): Promise<'granted' | 'denied' | 'unsupported'> {
  if (!notificationsSupported()) { setNotifySettings({ enabled: false }); return 'unsupported'; }
  const r = await requestPermission('notifications');
  setNotifySettings({ enabled: r === 'granted' });
  return r === 'granted' ? 'granted' : r === 'unsupported' ? 'unsupported' : 'denied';
}

export function disableNotifications() { setNotifySettings({ enabled: false }); }

const hidden = () => {
  try { return typeof document !== 'undefined' && document.visibilityState === 'hidden'; } catch (e) { return false; }
};

/**
 * Show a notification, if all three gates pass. Silently does nothing otherwise —
 * a notification layer that throws into a task path is worse than no notifications.
 */
export async function notify(kind: NotifyKind, title: string, body: string, tag?: string): Promise<boolean> {
  const cfg = notifySettings();
  if (!cfg.enabled || !cfg[kind]) return false;
  if (!hidden()) return false;                       // gate 3: they are watching
  const state_ = await permissionState('notifications');
  if (state_ !== 'granted') return false;            // gate 2: the browser said no
  try {
    const n = new (globalThis as any).Notification(title, { body, tag: tag || kind, silent: false });
    n.onclick = () => { try { (globalThis as any).focus(); n.close(); } catch (e) { } };
    return true;
  } catch (e) {
    log('notify', 'warn', 'notification failed · ' + ((e && (e as any).message) || e));
    return false;
  }
}

export const notifyTaskDone = (label: string) => notify('task', 'Aira', label, 'task');
export const notifyError = (label: string) => notify('error', 'Aira — something went wrong', label, 'error');
export const notifyUpdate = () => notify('update', 'Aira', 'A new version is ready — reload to use it.', 'update');

/** For the dev panel: what the gates currently allow. */
export async function notifyDiagnostics() {
  return {
    supported: notificationsSupported(),
    settings: notifySettings(),
    permission: await permissionState('notifications'),
    hidden: hidden(),
  };
}
