// aira · src/tools/dispatch.ts
// (auto-split from the single-file build; edit freely)

import { I } from '../lib/utils.js';
import { totp } from './crypto.js';

/* ---------- tools: dispatch ---------- */
export const HELP_MD = [
  '**Local tools — MCP-style, 100% in your browser:**',
  '',
  '- `/math <expr>` — calculator. `/math 2^10 + sqrt(144) * pi`',
  '- `/sha256 <text>` — also `/sha1`, `/sha384`, `/sha512`, or `/hash <algo> <text>`',
  '- `/totp <base32-secret> [digits] [period]` — RFC 6238 one-time code',
  '- `/aes enc <key> <text>` and `/aes dec <key> <cipher>` — AES-256-GCM + PBKDF2',
  '- `/zip <name.zip>` — archive the files attached to the same message',
  '- `/unzip` — or hit **Extract** on any .zip attachment',
  '',
  'You can also just ask in plain English — parameters are read from your sentence: *“sha512 of ‘secret text’”*, *“encrypt ‘hi’ with password hunter2”*, *“8-digit totp every 60 seconds for JBSWY3DPEHPK3PXP”*, *“zip the notes file and call it backup.zip”*. Uploaded files stay in my knowledge base — type **@** in the composer to pick one, or refer to it by name (*“what does elements.csv say about iron”*), type (*“the csv”*), position (*“the second file”*) or topic (*“the file about metals”*); ask *“what files do you have”* to list them.',
  '',
  '**Branches & editing** — regenerating an answer or editing one of your messages creates a new *inline branch* inside the same chat — the original and its whole future path are preserved, never overwritten. Use the **‹ n/m ›** control on a message to switch between alternatives, *“Branch from here”* to continue differently from any point, and *“Branch chat from here”* to fork a separate sidebar chat (that one is a new chat, kept separate on purpose).',
  '',
  'Also built in: math with steps, grammar & POS analysis, chemistry (molar mass, elements — teach me more!), unit conversion, sentiment, summarization of uploaded files, CSV stats, yes/no questions with evidence, multi-step requests (*compute 2+3 then multiply by 4*), chat memory, find & replace, text transforms, downloadable file generation, streaming answers, and a confidence bar + routing probabilities on every answer.',
  '',
  '**Teach me** — I stay taught (saved in localStorage): `learn: prime number is divisible only by 1 and itself` &middot; `learn element: xenon Xe 54 131.29` &middot; `remember: my project deadline is Friday`. I ask back whether I understood — yes locks it in, no unlearns it.',
].join('\n');

