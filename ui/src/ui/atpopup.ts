// aira · src/ui/atpopup.ts
// One shared mention popup for two triggers:
//   @  → reference an uploaded file
//   /  → pick a local tool / command
//
// Lifecycle rule (fixes the old "stays open / reopens" bug): the popup OPENS
// only when the trigger character is actually typed at the caret. It never
// opens from a click or from moving the caret into an existing token, and once
// it is closed (Esc, selection, blur, caret leaving the token) it stays closed
// until a *new* trigger character is typed.

import { attachSibling, buildModelContext } from '../graph.js';
import { save, setStick, state } from '../state.js';
import { Store } from '../lib/storage.js';
import { $, el, esc, fmtBytes, uid } from '../lib/utils.js';
import { aesDecrypt, aesEncrypt, shaHex, totp } from '../tools/crypto.js';
import { HELP_MD } from '../tools/dispatch.js';
import { TOOLS } from '../api/tools.js';
import { evalMath, fmtNum } from '../tools/mathlib.js';
import { zipCreate, zipRead } from '../tools/zip.js';
import { autosize, updateSend } from './composer.js';
import { botRespond } from './echo.js';
import { toast } from './overlays.js';
import { input, renderChatList, renderMessages } from './render.js';

/* ---------- command catalogue (derived from the tool registry, so the popup,
   the Help panel and the palette all list exactly the same commands) ---------- */
export const COMMANDS = TOOLS.filter(t => !!t.command).map(t => ({
  cmd: t.command as string,
  desc: t.description,
  arg: t.params.map(p => (p.required ? '<' + p.name + '>' : '[' + p.name + ']')).join(' '),
  name: t.name,
}));

/* ---------- popup state ---------- */
export let atState = null;      // { kind:'files'|'cmds', start, filter, sel }
let prevVal = '';               // last composer value seen (for "just typed" detection)

export function atPopEl() { return $('#atPop'); }
export function closeAtPop() { atState = null; const p = atPopEl(); if (p) p.remove(); }

export function openAtPop(kind, start, filter) {
  atState = { kind, start, filter: filter || '', sel: 0 };
  renderAtPop();
}

function currentItems() {
  if (!atState) return [];
  const q = (atState.filter || '').toLowerCase();
  if (atState.kind === 'cmds') {
    return COMMANDS.filter(c => !q || c.cmd.slice(1).toLowerCase().startsWith(q) || c.cmd.toLowerCase().includes(q));
  }
  const docs = (state.knowledge || []).slice().reverse();
  return docs.filter(d => !q || d.name.toLowerCase().includes(q));
}

export function renderAtPop() {
  let p = atPopEl();
  if (!p) {
    p = el('div', 'at-pop');
    p.id = 'atPop';
    p.setAttribute('role', 'listbox');
    $('#composer').appendChild(p);
  }
  p.innerHTML = '';
  if (!atState) { p.remove(); return; }

  if (atState.kind === 'cmds') {
    const all = currentItems().slice(0, 8);
    p.appendChild(el('div', 'at-head', 'Commands · ↑↓ select · Enter insert · Esc close'));
    if (!all.length) { p.appendChild(el('div', 'at-empty', 'No command matches “/' + esc(atState.filter) + '”')); return; }
    all.forEach((c, idx) => {
      const it = el('div', 'at-item' + (idx === atState.sel ? ' sel' : ''));
      it.setAttribute('role', 'option');
      const ico = el('span', 'at-ico cmd', '/');
      const nm = el('span', 'at-name', esc(c.cmd));
      const mt = el('span', 'at-meta', esc(c.desc));
      it.append(ico, nm, mt);
      it.onmousedown = e => { e.preventDefault(); insertCmd(c.cmd); };
      p.appendChild(it);
    });
    const sel = p.querySelector('.at-item.sel');
    if (sel && typeof sel.scrollIntoView === 'function') sel.scrollIntoView({ block: 'nearest' });
    return;
  }

  const docs = (state.knowledge || []).slice().reverse();
  if (!docs.length) { p.appendChild(el('div', 'at-empty', 'No uploaded files yet — attach one and it becomes referenceable with @')); return; }
  p.appendChild(el('div', 'at-head', 'Files · ↑↓ select · Enter insert · Esc close'));
  const hits = currentItems().slice(0, 8);
  if (!hits.length) { p.appendChild(el('div', 'at-empty', 'No file matches “' + esc(atState.filter) + '”')); return; }
  hits.forEach((d, idx) => {
    const it = el('div', 'at-item' + (idx === atState.sel ? ' sel' : ''));
    it.setAttribute('role', 'option');
    const ico = el('span', 'at-ico', d.type === 'csv' ? '▦' : d.type === 'json' ? '{}' : '≡');
    const nm = el('span', 'at-name', esc(d.name));
    const mt = el('span', 'at-meta', fmtBytes(d.size || 0));
    it.append(ico, nm, mt);
    it.onmousedown = e => { e.preventDefault(); insertAtFile(d.name); };
    p.appendChild(it);
  });
  const sel = p.querySelector('.at-item.sel');
  if (sel && typeof sel.scrollIntoView === 'function') sel.scrollIntoView({ block: 'nearest' });
}

/* ---------- insertion ---------- */
function replaceToken(insertText) {
  if (!atState) return;
  const i = input();
  const before = i.value.slice(0, atState.start);
  const after = i.value.slice(atState.start + 1 + (atState.filter || '').length);
  i.value = before + insertText + after;
  const pos = (before + insertText).length;
  closeAtPop();
  prevVal = i.value;
  i.setSelectionRange(pos, pos);
  autosize(); updateSend(); i.focus();
}
export function insertAtFile(name) { replaceToken('@' + name + ' '); }
export function insertCmd(cmd) { replaceToken(cmd + ' '); }

/* ---------- trigger detection ---------- */
function tokens() {
  const i = input();
  const pos = i.selectionStart != null ? i.selectionStart : i.value.length;
  const before = i.value.slice(0, pos);
  const mAt = before.match(/@([A-Za-z0-9_.\- ]*)$/);
  const mSl = before.match(/(^|[\s\n])\/([A-Za-z0-9_-]*)$/);
  return {
    pos,
    at: mAt ? { start: pos - mAt[0].length, filter: mAt[1] } : null,
    slash: mSl ? { start: pos - mSl[2].length - 1, filter: mSl[2] } : null,
  };
}

export function atInputCheck() {
  const i = input();
  const { pos, at, slash } = tokens();
  const ch = i.value[pos - 1];
  const justTyped = (ch === '@' || ch === '/') && prevVal[pos - 1] !== ch;
  prevVal = i.value;

  if (atState) {                                  // already open → refresh, or close if the caret left the token
    const tok = atState.kind === 'files' ? at : slash;
    if (!tok || tok.start !== atState.start) { closeAtPop(); return; }
    atState.filter = tok.filter;
    const n = currentItems().length;
    if (atState.sel > n - 1) atState.sel = Math.max(0, n - 1);
    renderAtPop();
    return;
  }
  if (!justTyped) return;                         // never open from click / caret move
  if (ch === '@' && at && at.start === pos - 1) { openAtPop('files', at.start, at.filter); return; }
  if (ch === '/' && slash && slash.start === pos - 1) { openAtPop('cmds', slash.start, slash.filter); }
}

export function atKeydown(e) {
  if (!atState) return false;
  const p = atPopEl();
  const n = p ? p.querySelectorAll('.at-item').length : 0;
  if (e.key === 'Escape') { closeAtPop(); return true; }
  if (!n) return false;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    atState.sel = (atState.sel + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
    renderAtPop();
    return true;
  }
  if (e.key === 'Enter' || e.key === 'Tab') {
    e.preventDefault();
    const p2 = atPopEl();
    const sel = p2 && p2.querySelector('.at-item.sel');
    if (sel) {
      if (atState.kind === 'cmds') insertCmd(sel.querySelector('.at-name').textContent);
      else insertAtFile(sel.querySelector('.at-name').textContent);
    }
    return true;
  }
  return false;
}

/* ---------- local tools ---------- */
export async function execTool(cmd, rest, msg) {
  switch (cmd) {
    case '/help':
      return { name: 'help', input: '', output: HELP_MD };
    case '/web': {
      const { ensureConsent } = await import('./consent.js');
      if (!(await ensureConsent())) throw new Error('web lookups are switched off');
      const { tryWebLookup } = await import('../tools/web.js');
      const r = await tryWebLookup(rest);
      if (!r) throw new Error('nothing to look up — try: /web capital of Peru');
      return {
        name: 'web.lookup', input: rest, output: r.output,
        sources: r.sources || [],
        trace: { provider: r.meta && r.meta.provider, url: r.meta && r.meta.url, status: r.meta && r.meta.status, ms: r.meta && r.meta.ms, cached: !!(r.meta && r.meta.cached), code: r.meta && r.meta.code },
      };
    }
    case '/math': case '/calc': {
      const r = evalMath(rest);
      return { name: 'math', input: rest, output: '`' + rest + '` =\n\n```\n' + fmtNum(r) + '\n```' };
    }
    case '/sha1': case '/sha256': case '/sha384': case '/sha512': case '/hash': {
      let algo = cmd.slice(1).toUpperCase(), text = rest;
      if (cmd === '/hash') {
        const parts = rest.split(/\s+/);
        const cand = (parts[0] || '').toUpperCase().replace(/^SHA(\d)/, 'SHA-$1');
        if (['SHA-1', 'SHA-256', 'SHA-384', 'SHA-512'].includes(cand)) { algo = cand; text = rest.slice(parts[0].length).trim(); }
        else algo = 'SHA-256';
      }
      const h = await shaHex(algo, text);
      return { name: 'hash.' + algo.toLowerCase(), input: text, output: '**' + algo + '** digest:\n\n```\n' + h + '\n```' };
    }
    case '/totp': {
      const parts = rest.split(/\s+/);
      const secret = parts[0];
      if (!secret) throw new Error('usage: /totp <base32-secret> [digits] [period]');
      const digits = Math.min(10, Math.max(6, parseInt(parts[1]) || 6));
      const period = Math.min(300, Math.max(5, parseInt(parts[2]) || 30));
      const r = await totp(secret, digits, period);
      return {
        name: 'totp', input: secret,
        output: 'Current code: **`' + r.code + '`**  ·  valid ~' + r.remaining + 's  ·  ' + digits + ' digits / ' + period + 's period',
        rerun: '/totp ' + secret + ' ' + digits + ' ' + period,
      };
    }
    case '/aes': {
      const m = rest.match(/^(\S+)\s+(\S+)\s+([\s\S]+)$/);
      if (!m) throw new Error('usage: /aes enc|dec <key> <text>');
      const [, mode, pass, text] = m;
      if (mode === 'enc') {
        const c = await aesEncrypt(pass, text);
        return { name: 'aes.encrypt', input: text.slice(0, 120), output: 'Ciphertext (ENC1 = AES-256-GCM, PBKDF2-SHA256 ×150k):\n\n```\n' + c + '\n```' };
      }
      if (mode === 'dec') {
        let p;
        try { p = await aesDecrypt(pass, text.trim()); }
        catch (e) { throw new Error('decryption failed — wrong key or corrupted payload'); }
        return { name: 'aes.decrypt', input: '••••••••', output: 'Plaintext:\n\n```\n' + p + '\n```' };
      }
      throw new Error('mode must be "enc" or "dec"');
    }
    case '/zip': {
      const name = (rest || 'archive.zip').trim();
      const files = [];
      for (const a of (msg.attachments || [])) {
        const b = await Store.get('files', a.id);
        if (b) files.push({ name: a.name, bytes: new Uint8Array(await b.arrayBuffer()) });
      }
      if (!files.length) throw new Error('attach one or more files to the /zip message first');
      const blob = await zipCreate(files);
      const fid = uid();
      await Store.set('files', fid, blob);
      const zname = /\.zip$/i.test(name) ? name : name + '.zip';
      return {
        name: 'zip.create', input: files.map(f => f.name).join(', '),
        output: 'Created **' + zname + '** — ' + files.length + ' file(s), ' + fmtBytes(blob.size) +
          (typeof CompressionStream !== 'undefined' ? ' (deflate)' : ' (stored)'),
        actions: [{ fileId: fid, name: zname, size: blob.size }],
      };
    }
    case '/unzip': {
      const z = (msg.attachments || []).find(a => a.type === 'application/zip' || /\.zip$/i.test(a.name));
      if (!z) throw new Error('attach a .zip file to the /unzip message first');
      return extractTool(z);
    }
    default:
      return null;
  }
}

export async function extractTool(z) {
  const b = await Store.get('files', z.id);
  if (!b) throw new Error('file data missing');
  const files = await zipRead(await b.arrayBuffer());
  const actions = [];
  for (const f of files) {
    const fid = uid();
    await Store.set('files', fid, new Blob([f.bytes]));
    actions.push({ fileId: fid, name: f.name, size: f.bytes.length });
  }
  return {
    name: 'zip.extract', input: z.name,
    output: 'Extracted **' + files.length + '** file(s) from `' + z.name + '` (' + fmtBytes(z.size) + '):',
    actions,
  };
}

export async function extractAttachment(chat, z, holderMsg) {
  try {
    const t = await extractTool(z);
    attachSibling(chat, holderMsg ? holderMsg.id : null, { id: uid(), role: 'tool', ts: Date.now(), content: '', tool: t });
    chat.updatedAt = Date.now();
    setStick(true);
    save(); renderMessages(); renderChatList();
  } catch (e) {
    toast('Extraction failed: ' + (e.message || e), 'err');
  }
}

export async function handleCommand(chat, msg) {
  const raw = msg.content.trim();
  const sp = raw.search(/\s/);
  const cmd = (sp < 0 ? raw : raw.slice(0, sp)).toLowerCase();
  const rest = sp < 0 ? '' : raw.slice(sp + 1).trim();
  const push = async t => {
    attachSibling(chat, msg.id, { id: uid(), role: 'tool', ts: Date.now(), content: '', tool: t });
    chat.updatedAt = Date.now();
    setStick(true);
    save(); renderMessages(); renderChatList();
  };
  try {
    const t = await execTool(cmd, rest, msg);
    if (t) await push(t);
    else botRespond(chat, { text: 'Unknown command `' + cmd + '`. Try `/help`.', parentMsgId: msg.id, contextMessages: buildModelContext(chat, { throughMessageId: msg.id }).messages });
  } catch (e) {
    await push({ name: (cmd.slice(1) || 'error'), input: rest, output: '**Error:** ' + (e.message || String(e)) });
  }
}
