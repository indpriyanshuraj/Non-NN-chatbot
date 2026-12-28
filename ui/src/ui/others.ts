// aira · src/ui/others.ts
// The "Others" window — everything that is about the app rather than about your
// work: Help, FAQ, About, the Tutorial, and the privacy note.
//
// It replaces the old Help button, which only opened the help panel. One entry
// point, one window, and each item has exactly one home — the Settings panes link
// back here rather than duplicating any of it.

import { el, esc } from '../lib/utils.js';
import { t } from '../app/i18n.js';
import { APP_NAME, APP_SHORT, APP_VERSION } from '../config.js';
import { openModal } from './overlays.js';
import { openHelp } from './help.js';
import { startTour } from './tour.js';
import { openSettings } from './settings.js';

const FAQ: [string, string][] = [
  ['Where is my data kept?', 'In this browser, on this device. There is no account and no server, so nothing is uploaded. Clearing site data removes it.'],
  ['Does it need the internet?', 'Only for the web tools, and only after you allow it. Everything else — maths, files, memory, the engine — works offline.'],
  ['Why is there a confidence bar?', 'It shows how strongly a pattern matched, not how likely the answer is to be correct. It is a routing signal, not a probability.'],
  ['How do branches work?', 'A branch at the chat level starts a new chat. A branch on a message adds an alternative path inside the same chat, and the original answer and everything after it are kept.'],
  ['Can an answer be deleted?', 'No. Answers are never removed — regenerating adds a new one and keeps the old. You can delete whole chats, and remove a user message, but an answer stays.'],
  ['What happens if a plugin misbehaves?', 'It runs off the main thread with a time limit. If it overruns it is stopped and the app carries on without it, saying so in the trace.'],
];

const PRIVACY: string[] = [
  'Non-NN runs in your browser and talks only to the server URL you set. There is no account and no telemetry.',
  'Nothing you type, upload or teach it leaves this device — unless you use a web tool, and only after you allow it the first time. When you do, the browser contacts a public, keyless API directly; the request carries no identity.',
  'Everything is stored locally: chats, uploaded files, memory and settings. Clearing site data, or Reset in Settings → Storage, removes it.',
  'If you set a password, your data is encrypted at rest with a key derived from it. The password is never stored — there is nothing in storage to compare a guess against, only ciphertext.',
  'Optional two-factor codes are encrypted inside your own data, so they can only be read after the password unlocks it. That means someone who knows your password can read them; two-factor here defends against device access without the password.',
];

export function openOthers() {
  const rows = (items: [string, string, string][]) => items.map(([id, label, blurb]) =>
    '<button type="button" class="others-item" data-go="' + id + '">' +
    '<span class="oi-label">' + esc(label) + '</span>' +
    '<span class="oi-blurb">' + esc(blurb) + '</span></button>').join('');

  const m = openModal(
    '<h3>' + esc(t('others.title')) + '</h3>' +
    '<p class="dim">' + esc(APP_NAME) + ' ' + esc(APP_VERSION) + ' · ' + esc(t('others.blurb')) + '</p>' +
    '<div class="others-list">' + rows([
      ['help', t('others.help'), t('others.helpBlurb')],
      ['faq', t('others.faq'), t('others.faqBlurb')],
      ['tutorial', t('others.tutorial'), t('others.tutorialBlurb')],
      ['privacy', t('others.privacy'), t('others.privacyBlurb')],
    ]) + '</div>'
  );

  m.box.querySelectorAll('[data-go]').forEach(b => {
    (b as HTMLElement).onclick = () => {
      const go = (b as HTMLElement).dataset.go;
      m.close();
      if (go === 'help') return openHelp();
      if (go === 'tutorial') return startTour();          // the tour ONLY tours — no setup
      if (go === 'about') return openSettings('about');
      if (go === 'faq') return showText(t('others.faq'), FAQ.map(([q, a]) => '<dt>' + esc(q) + '</dt><dd>' + esc(a) + '</dd>').join(''));
      if (go === 'privacy') return showText(t('others.privacy'), PRIVACY.map(p => '<p>' + esc(p) + '</p>').join(''));
    };
  });
  return m;
}

/** A plain reading pane, used for FAQ and the privacy note. */
function showText(title: string, html: string) {
  const m = openModal('<h3>' + esc(title) + '</h3><div class="others-read">' + html + '</div>');
  return m;
}
