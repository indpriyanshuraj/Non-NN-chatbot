// aira · src/ui/onboarding.ts
// The first-visit experience, in two parts that are deliberately NOT the same thing:
//
//   startWelcome()  — SETUP. A quiet sheet that names the profile and gets out of the way.
//                     It does not teach the app and it is not the tour. No orb, no
//                     typewriter, no step engine: it waits until the app is running, takes a
//                     name and a starting setup, and closes.
//   startTour()     — the optional walk (its own module, src/ui/tour.ts). It can be deleted
//                     without touching the chat, and it is offered by a BANNER, never as a
//                     message the assistant pretends to send.
//
// Two rules that used to be broken here and are now load-bearing:
//   * SKIP NAMES THE PROFILE Guest — and so does an empty name. "You" is not a name.
//   * ESCAPE COMPLETES THE SKIP. It does not merely hide the card. A sheet you can dismiss
//     without finishing is a sheet that comes back on the next launch, which is the bug.

import { APP_SHORT } from '../config.js';
import { save, state } from '../state.js';
import { $, el, esc } from '../lib/utils.js';
import { PRESETS, type PresetId } from '../app/presets.js';
import { createProfile, switchProfile, activeProfile } from '../app/profiles.js';
import { newChat } from '../chat.js';
import { appendMessageToActiveBranch } from '../graph.js';
import { renderChatList, renderMessages, scrollToBottom, msgsEl } from './render.js';
import { toast } from './overlays.js';
import { setOnboardingDone } from '../app/pwa.js';

const reload = () => { try { location.reload(); } catch (e) { } };
/* Device-level: "don't show me setup again", so Skip can never loop. The flag is the DEVICE,
   not the window — a reload, a new tab or a second profile does not bring the sheet back. */
export const onboarded = () => { try { return localStorage.getItem('aira:onboarded') === '1'; } catch (e) { return false; } };
export const markOnboarded = () => {
  try { localStorage.setItem('aira:onboarded', '1'); } catch (e) { }
  // release any PWA prompt that was held back during onboarding
  try { setOnboardingDone(true); } catch (e) { }
};

/* ============================ setup ============================
   One sentence, a name field, a preset row, Start and Skip. Nothing else. */
export function startWelcome() {
  if (document.querySelector('.ob-back')) return;   // never stack a second sheet on the first

  const back = el('div', 'ob-back setup');
  back.setAttribute('role', 'dialog');
  back.setAttribute('aria-modal', 'true');
  back.setAttribute('aria-label', 'Set up ' + APP_SHORT);
  back.innerHTML =
    '<div class="setup-sheet">' +
    '<div class="setup-main">' +
    '<p class="setup-lede">' + esc(APP_SHORT + ' stays in this browser — no account, and answers come from your own Non-NN server.') + '</p>' +
    '<label class="setup-label" for="obName">What should I call you?</label>' +
    '<input class="setup-input" id="obName" placeholder="What should I call you?" ' +
    'autocomplete="off" maxlength="28" aria-describedby="obNameHelp">' +
    '<p class="setup-help" id="obNameHelp">Skip and an empty name both name this profile Guest.</p>' +
    '</div>' +
    '<div class="setup-side">' +
    '<div class="setup-presets" role="radiogroup" aria-label="Starting setup">' +
    PRESETS.map(p =>
      '<button type="button" class="setup-preset' + (p.id === 'balanced' ? ' on' : '') + '"' +
      ' role="radio" aria-checked="' + (p.id === 'balanced') + '" data-p="' + p.id + '">' +
      '<b>' + esc(p.title) + '</b><span>' + esc(p.blurb) + '</span></button>').join('') +
    '</div>' +
    '<div class="setup-actions">' +
    '<button type="button" class="btn primary" id="obStart">Start</button>' +
    '<button type="button" class="btn ghost ob-skip" id="obSkip">Skip</button>' +
    '</div>' +
    '</div>' +
    '</div>';
  document.body.appendChild(back);

  let chosenPreset: PresetId = 'balanced';
  const inp = back.querySelector('#obName') as HTMLInputElement;

  /* The chips are a single choice, not a form. Balanced is the one already selected. */
  back.querySelectorAll('.setup-preset').forEach(b => {
    (b as HTMLElement).onclick = () => {
      chosenPreset = (b as HTMLElement).dataset.p as PresetId;
      back.querySelectorAll('.setup-preset').forEach(x => {
        x.classList.remove('on');
        x.setAttribute('aria-checked', 'false');
      });
      b.classList.add('on');
      b.setAttribute('aria-checked', 'true');
    };
  });

  let busy = false;   // a double click must not create two profiles
  /* Finish: create the profile, name it, remember the choice at DEVICE level, and reload so
     the preset is applied by the NEXT boot — with the new profile already active. Applying it
     here would write it to the previous profile (the welcome then came back). */
  const finish = async (name: string) => {
    if (busy) return;
    busy = true;
    const nm = (name || '').trim() || 'Guest';   // empty is Guest, never "You"
    try {
      const p = await createProfile(nm);
      await switchProfile(p.id);
      markOnboarded();
      try {
        sessionStorage.setItem('aira:preset', chosenPreset);
        sessionStorage.setItem('aira:greet', nm);
      } catch (e) { }
    } catch (e) { }
    back.remove();
    reload();
  };

  (back.querySelector('#obStart') as HTMLElement).onclick = () => finish(inp.value);
  (back.querySelector('#obSkip') as HTMLElement).onclick = () => finish('Guest');
  inp.addEventListener('keydown', e => { if ((e as KeyboardEvent).key === 'Enter') finish(inp.value); });
  /* Escape is SKIP — it completes, it does not hide. */
  back.addEventListener('keydown', e => { if ((e as KeyboardEvent).key === 'Escape') finish('Guest'); });
  /* Keep the field focused; paste is allowed. */
  inp.focus();
}

/* The greeting line a brand-new profile lands in. ONE line, not an essay — the assistant does
   not pretend to have written a chat. The tour is offered by a banner (src/app/messages.ts),
   not by this message. */
export function maybeGreet() {
  let name = '';
  try { name = sessionStorage.getItem('aira:greet') || ''; } catch (e) { }
  if (!name) return false;
  try { sessionStorage.removeItem('aira:greet'); } catch (e) { }
  const chat = newChat(true, false);
  chat.title = 'Hello';
  const line = 'Hi ' + name + ' — ask me anything. Try a sum, attach a file, or open **Help** for a quick walk.';
  appendMessageToActiveBranch(chat, { id: 'greet-' + Date.now(), role: 'bot', ts: Date.now(), content: line, conf: 0.9, intent: 'welcome' });
  chat.updatedAt = Date.now();
  save();
  renderChatList(); renderMessages();
  return true;
}
