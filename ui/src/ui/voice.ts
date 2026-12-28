// aira · src/ui/voice.ts
// Voice input (dictation) and output (read aloud) via the browser Speech APIs.
//
// Availability is a plugin concern: if the `speech` plugin is off or the browser
// exposes nothing, the controls stay hidden. Dictation on some browsers streams
// audio to the vendor's servers, so the first use says so plainly.

import { $, ICON } from '../lib/utils.js';
import { pluginReady } from '../plugins/registry.js';
import { autosize, updateSend } from './composer.js';
import { toast } from './overlays.js';
import { input } from './render.js';

type AnyRec = any;

const SR = () => (globalThis as any).SpeechRecognition || (globalThis as any).webkitSpeechRecognition;
const synth = () => (globalThis as any).speechSynthesis;

export const sttAvailable = () => pluginReady('speech') && !!SR();
export const ttsAvailable = () => pluginReady('speech') && !!synth();

/* Dictation streams audio to the browser vendor on engines that use
   webkitSpeechRecognition (Chrome/Edge); Safari and others differ. We only warn
   where the streaming behaviour actually applies. */
export const dictationIsRemote = () => !!(globalThis as any).webkitSpeechRecognition && !(globalThis as any).SpeechRecognition;

let rec: AnyRec = null;
let listening = false;
let warned = false;

function updateMicUI() {
  const b = $('#btnMic');
  if (!b) return;
  b.classList.toggle('rec', listening);
  b.setAttribute('aria-label', listening ? 'Stop dictation' : 'Dictate');
  b.setAttribute('data-hint', listening ? 'Listening… tap to stop' : 'Dictate — transcribe your voice into the message box');
}

export function stopDictation() {
  try { if (rec) rec.stop(); } catch (e) { }
  listening = false; updateMicUI();
}

export function startDictation() {
  if (!sttAvailable()) { toast('Dictation is not available in this browser', 'err'); return; }
  if (listening) return stopDictation();
  const Ctor = SR();
  rec = new Ctor();
  rec.lang = (navigator && navigator.language) || 'en-IN';
  rec.interimResults = true;
  rec.continuous = false;
  const i = input();
  const base = i.value;

  rec.onresult = (e: any) => {
    let txt = '';
    for (let k = e.resultIndex; k < e.results.length; k++) txt += e.results[k][0].transcript;
    i.value = (base ? base.replace(/\s+$/, '') + ' ' : '') + txt;
    autosize(); updateSend();
  };
  rec.onend = () => { listening = false; updateMicUI(); };
  rec.onerror = (e: any) => {
    listening = false; updateMicUI();
    if (e && e.error && e.error !== 'aborted' && e.error !== 'no-speech') toast('Dictation error: ' + e.error, 'err');
  };
  listening = true; updateMicUI();
  try { rec.start(); } catch (e) { listening = false; updateMicUI(); }

  if (dictationIsRemote() && !warned) {
    warned = true;
    toast('Dictation on this browser may send your audio to the browser vendor’s servers', 'err');
  }
}

/* ---------- read aloud ---------- */
export function stripForSpeech(md: string) {
  return String(md || '')
    .replace(/```[\s\S]*?```/g, ' code block ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' image ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[*_~#>|]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function speak(text: string) {
  const s = synth();
  if (!s || !ttsAvailable()) { toast('Read-aloud is not available in this browser', 'err'); return; }
  try {
    s.cancel();
    const u = new (globalThis as any).SpeechSynthesisUtterance(stripForSpeech(text).slice(0, 4000));
    u.lang = (navigator && navigator.language) || 'en-IN';
    s.speak(u);
  } catch (e) { toast('Read-aloud failed', 'err'); }
}
export function stopSpeaking() { const s = synth(); if (s) try { s.cancel(); } catch (e) { } }
export const isSpeaking = () => { const s = synth(); return !!(s && s.speaking); };

/* ---------- wiring ---------- */
export function initVoice() {
  const mic = $('#btnMic');
  if (!mic) return;
  mic.innerHTML = ICON.mic;
  mic.onclick = () => (listening ? stopDictation() : startDictation());
  refreshVoiceUI();
}
export function refreshVoiceUI() {
  const mic = $('#btnMic');
  if (!mic) return;
  mic.hidden = !sttAvailable();
  updateMicUI();
}
