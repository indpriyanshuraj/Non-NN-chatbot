// aira · src/app/settings.ts
// (auto-split from the single-file build; edit freely)

import { APP_NAME } from '../config.js';
import { newChat } from '../chat.js';
import { cancelSave, defaultState, loadState, save, setState, state } from '../state.js';
import { Store } from '../lib/storage.js';
import { clearSession } from '../lib/drafts.js';
import { toast } from '../ui/overlays.js';
import { renderChatList, renderMessages } from '../ui/render.js';

/* ---------- data operations (the Settings page owns the UI) ---------- */

export const blobToB64 = b => new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(b); });

export async function doExport() {
  try {
    const files = {};
    for (const id of await Store.keys('files')) {
      const b = await Store.get('files', id);
      if (b) files[id] = { type: b.type || 'application/octet-stream', data: await blobToB64(b) };
    }
    const payload = { app: 'aira-backup', version: 1, exportedAt: new Date().toISOString(), state, files };
    const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'aira-backup-' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    toast('Backup exported', 'ok');
  } catch (e) { toast('Export failed: ' + (e.message || e), 'err'); }
}

/* Decode the whole payload BEFORE clearing anything. Clearing first means one bad
   entry part-way through leaves the user with neither their old data nor the new —
   the worst possible outcome for an import, and the one thing an import must never do.
   Split out from the file-picking so the contract can be tested directly. */
export async function applyBackup(payload: any) {
  if (!payload || payload.app !== 'aira-backup' || !payload.state) throw new Error('not an ' + APP_NAME + ' backup');
  const staged: [string, Blob][] = [];
  for (const [id, rec] of Object.entries(payload.files || {})) {
    /* A bad data URL can fail either way — a rejected fetch or a non-ok response.
       Both must mean the same thing: nothing has been touched. */
    let res: any;
    try { res = await fetch((rec as any).data); } catch (e) { res = null; }
    if (!res || !res.ok) throw new Error('a stored file could not be decoded — nothing was changed');
    staged.push([id, await res.blob()]);
  }
  await Store.clear('kv'); await Store.clear('files');
  for (const [id, blob] of staged) await Store.set('files', id, blob);
  setState(loadState(payload.state));       // tolerant load — no migration pass
  save.now();                               // write back under THIS profile's key
  renderChatList(); renderMessages();
  return state.chats.length;
}

export function doImport() {
  const inp = document.createElement('input');
  inp.type = 'file'; inp.accept = 'application/json,.json';
  inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    try {
      const n = await applyBackup(JSON.parse(await f.text()));
      toast('Backup imported — ' + n + ' chat(s)', 'ok');
    } catch (e) { toast('Import failed: ' + (e.message || e), 'err'); }
  };
  inp.click();
}

/* True wipe: delete every stored record (including the profile registry) and
   start from an empty in-memory state. Deliberately writes NOTHING back — the
   app stays empty until you actually do something. */
export async function resetAll() {
  cancelSave();                              // drop any queued write so it can't re-save after the wipe
  await Store.clear('kv'); await Store.clear('files');
  clearSession();                            // drafts, scroll positions, pending attachments
  setState(loadState(defaultState()));       // fresh + empty — not persisted
  newChat(true, false);                      // in-memory chat so the composer is usable
  renderChatList(); renderMessages();
  toast('All data wiped', 'ok');
}
