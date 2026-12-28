import { $ } from '../lib/utils.js';
// aira · src/app/files.ts
// (auto-split from the single-file build; edit freely)

import { Store } from '../lib/storage.js';
import { toast } from '../ui/overlays.js';

/* ---------- download ---------- */
export async function downloadFile(fileId, name) {
  const b = await Store.get('files', fileId);
  if (!b) { toast('File data missing', 'err'); return; }
  const u = URL.createObjectURL(b);
  const a = document.createElement('a');
  a.href = u; a.download = name || 'file';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 5000);
}

/* ---------- sidebar open/close ---------- */
export const openSidebar = () => { $('#sidebar').classList.add('open'); $('#overlay').classList.add('show'); };
export const closeSidebar = () => { $('#sidebar').classList.remove('open'); $('#overlay').classList.remove('show'); };

