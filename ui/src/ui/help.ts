// aira · src/ui/help.ts
// The Help panel — replaces the old welcome wall. Reachable from the sidebar
// and the command palette. The tool catalogue is generated from the registry
// via tools.list, so it can never drift from what the engine actually does.

import { api } from '../api/client.js';
import { mdRender } from '../lib/markdown.js';
import { esc } from '../lib/utils.js';
import { openModal } from './overlays.js';
import { startTour } from './tour.js';

const INTRO = [
  '**Getting started**',
  '',
  '- Type a message and press **Enter** (Shift+Enter for a newline).',
  '- Type **@** in the composer to reference an uploaded file; type **/** to pick a local tool; press **Ctrl/⌘ + K** for the command palette.',
  '- Every answer streams in with a **confidence bar** and an expandable **routing** panel — the routing number is how strongly the pattern router matched, *not* a guarantee the answer is right.',
  '- **⋮** on a message opens actions: copy, refer, edit, branch, regenerate, delete.',
  '- Editing or regenerating never overwrites — it adds an **inline branch**. Use **‹ n/m ›** to move between alternatives.',
  '- Hover (or long-press on touch) any button for a hint about what it does.',
].join('\n');

const TAIL = [
  '**Branches** — regenerating an answer or editing one of your messages creates a new *inline branch* inside the same chat; the original and its whole future path are preserved. *"Branch from here"* continues differently from any point; *"Branch chat from here"* forks a separate sidebar chat.',
  '',
  '**Memory** — `learn: X is Y` and `learn element: …` are saved (in your browser) and verified by you; `remember: …` keeps a note for the conversation. Ask *"what files do you have"* to list uploads.',
].join('\n');

export async function openHelp() {
  const { box } = openModal(
    '<h3>Help &amp; how to use</h3>' +
    '<div class="help-body content">' +
    mdRender(INTRO) +
    '<div id="helpTools"><p class="dim">Loading tools…</p></div>' +
    mdRender(TAIL) +
    '</div>' +
    '<p class="dim" style="margin-top:12px">Everything runs and stays in your browser. Uploaded files are indexed locally and can be cleared from the ⚙ panel.</p>'
  );

  const bar = document.createElement('div');
  bar.className = 'mrow';
  bar.innerHTML = '<button class="btn primary" data-tour>Show me around</button>';
  (bar.querySelector('[data-tour]') as HTMLElement).onclick = () => { const m = box.closest('.modal-back'); if (m) m.remove(); startTour(); };
  box.appendChild(bar);

  const r = await api<any>('tools.list', { pageSize: 100 });
  const host = box.querySelector('#helpTools');
  if (!host) return box;
  if (!r.ok) { host.innerHTML = '<p class="dim">Tool catalogue unavailable.</p>'; return box; }

  const byCat: Record<string, any[]> = {};
  for (const t of r.result.items) (byCat[t.category] || (byCat[t.category] = [])).push(t);
  host.innerHTML = '<h3>Tool catalogue</h3>' + Object.keys(byCat).map(cat =>
    '<p><b>' + esc(cat) + '</b></p><ul>' + byCat[cat].map(t =>
      '<li>' + (t.command ? '<code>' + esc(t.command) + '</code> ' : '') + esc(t.title) + ' — ' + esc(t.description) +
      (t.available ? '' : ' <i>(unavailable here: needs ' + esc(t.missing.join(', ')) + ')</i>') + '</li>'
    ).join('') + '</ul>'
  ).join('');
  return box;
}
