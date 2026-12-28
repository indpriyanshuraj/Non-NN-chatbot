import { announce, messageLabel, plainForAnnounce } from './a11y-component.js';
// aira · src/ui/echo.ts
// (auto-split from the single-file build; edit freely)

import { REF_RE, attachSibling, buildModelContext, findMsgByXid, msgOf } from '../graph.js';
import { ensurePlugin, pluginGlobal, pluginReady, pluginState } from '../plugins/registry.js';
import { addKnowledge, removeKnowledgeWhere, trimKnowledge } from '../app/scope.js';
import { updateKBStat } from '../main.js';
import { generating, pending, save, setGenerating, state, stick } from '../state.js';
import { BOT_DEFAULTS, setDocs } from '../engine/analyze.js';
import { BotEngine } from '../engine/engine.js';
import { verifyAnswer } from '../engine/skills.js';
import { Store } from '../lib/storage.js';
import { $, ICON, el, esc, pick, uid } from '../lib/utils.js';
import { toast } from './overlays.js';
import { renderChatList, renderMessages, scrollToBottom } from './render.js';

/* ---------- bot (echo stub, kept for echo-mode param) ---------- */

export const MODS = [
  t => t.split(' ').sort(() => Math.random() - 0.5).join(' '),
  t => [...t].map(c => Math.random() < 0.5 ? c.toUpperCase() : c.toLowerCase()).join(''),
  t => [...t].reverse().join(''),
  t => t.split(' ').map(w => Math.random() < 0.22 ? '**' + w + '**' : w).join(' '),
  t => t.split(' ').map(w => Math.random() < 0.18 ? '*' + w + '*' : w).join(' '),
  t => t.split(' ').map((w, i) => i % 4 === 2 ? '~~' + w + '~~' : w).join(' '),
  t => '> ' + t.replace(/\n/g, '\n> ') + '\n\n*(mirrored as a quote)*',
  t => t.replace(/[.!?]*$/, '') + ' — beep boop.',
  t => t.split(/(?<=\S)\s+(?=\S)/).map(s => Math.random() < 0.3 ? '`' + s + '`' : s).join(' '),
];

export function makeBotReply(text) {
  const t = (text || '').length > 600 ? text.slice(0, 600) + '…' : (text || '');
  state.replyCount = (state.replyCount || 0) + 1;
  const mod = pick(MODS)(t);
  return '> *echo #' + state.replyCount + ' — random transform applied*\n\n' + mod +
    '\n\n---\n*This bot is a frontend stub: it mirrors your message with a random transformation. Try `/help` for the built-in local tools.*';
}

import { chunkMarkdown } from '../lib/chunkmd.js';
export { chunkMarkdown };
export function streamReveal(wrap) {
  try {
    const content = wrap.querySelector('.bubble > .content');
    if (!content || !content.children.length) return;
    const blocks = [...content.children];
    blocks.forEach(b => { b.style.display = 'none'; });
    let i = 0;
    (function tick() {
      if (i >= blocks.length) return;
      const b = blocks[i++];
      if (!b.isConnected) return;
      b.style.display = '';
      b.classList.add('sr-in');
      if (stick) scrollToBottom(true);
      setTimeout(tick, Math.min(420, 90 + b.textContent.length * 2.5));
    })();
  } catch (e) { }
}
export function applyHighlight() {
  if (!pluginReady('highlight')) {
    // load on first need; only auto-load once, never retry a failure in a loop
    if (pluginState('highlight') === 'idle') ensurePlugin('highlight').then(ok => { if (ok) applyHighlight(); });
    return;
  }
  const hljs = pluginGlobal('highlight');
  document.querySelectorAll('.content pre code').forEach(c => {
    if (c.dataset.hl) return;
    c.dataset.hl = '1';
    try { hljs.highlightElement(c); } catch (e) { }
  });
}
export function extractChatFacts(chat, text) {
  try {
    const add = (k, v) => {
      chat.facts = chat.facts || [];
      if (chat.facts.length > 80) chat.facts.shift();
      if (!chat.facts.some(f => f.k === k && f.v === v)) chat.facts.push({ k, v, ts: Date.now() });
    };
    let m = text.match(/\bmy name is\s+([A-Za-z][\w'-]{1,24})/i) || text.match(/\bi am\s+(?:called\s+)?([A-Z][\w'-]{1,24})\b/);
    if (m) add('name', m[1]);
    m = text.match(/\bmy (favou?rite [a-z ]{2,20}?) is\s+([^.!?\n]{1,40})/i);
    if (m) add(m[1].trim(), m[2].trim());
  } catch (e) { }
}
/* Ask the Non-NN Assistant daemon (Settings -> Model capabilities -> server URL).
   Retries with backoff when the server is unreachable, and stops on demand. */
let retryStopped = false;
export function stopRetrying() { retryStopped = true; }

/* ---------- offline outbox: messages waiting for the server ---------- */
const OUTBOX_KEY = 'aira:outbox';
export function readOutbox() {
  try { return JSON.parse(localStorage.getItem(OUTBOX_KEY) || '[]'); } catch (e) { return []; }
}
function writeOutbox(q) { try { localStorage.setItem(OUTBOX_KEY, JSON.stringify(q)); } catch (e) { } }
export function enqueueOutbox(chatId, text) {
  const q = readOutbox();
  q.push({ chatId, text, ts: Date.now() });
  writeOutbox(q);
  document.dispatchEvent(new CustomEvent('aira:outbox', { detail: { count: q.length } }));
}
export function shiftOutbox() {
  const q = readOutbox();
  const first = q.shift();
  writeOutbox(q);
  document.dispatchEvent(new CustomEvent('aira:outbox', { detail: { count: q.length } }));
  return first;
}

/* ---------- follow-up suggestions ----------
   The server sends suggestions built from the turn itself (subject, numbers,
   citations, route). This local fallback derives the same way from the question
   and answer when the reply came from the local engine. */
function localSuggestions(question, answer, intent) {
  const out = [];
  const q = String(question || '').trim().replace(/[?.!]+$/, '');
  const subject = q.replace(/^(?:what|who|when|where|which|why|how)\s+(?:is|are|was|were|does|do|did)?\s*/i, '')
    .replace(/^(?:the|a|an)\s+/i, '').split(/\s+/).slice(0, 5).join(' ');
  if (subject && intent !== 'error') out.push('Tell me more about ' + subject);
  if (/\d/.test(String(answer || ''))) out.push('Show the steps');
  if (intent === 'computation') out.push('Try another number');
  if (intent === 'tools') out.push('Try another input');
  if (intent === 'definition' && subject) out.push('Use ' + subject + ' in a sentence');
  for (const g of ['Explain that more simply', 'Give me an example', 'What should I ask next?']) {
    if (out.length >= 3) break;
    if (!out.includes(g)) out.push(g);
  }
  return out.slice(0, 3);
}

function resolveServerBase() {
  const explicit = String((state.settings && state.settings.serverBase) || '').trim().replace(/\/+$/, '');
  if (explicit) return explicit;
  if (typeof window !== 'undefined' && /^https?:$/i.test(window.location.protocol) && !/github\.io$/i.test(window.location.hostname)) {
    return window.location.origin;
  }
  return '';
}

function basicClientFallback(text) {
  const q = String(text || '').trim();
  const low = q.toLowerCase();
  if (/^(hi|hello|hey|namaste)\b/.test(low)) {
    return { md: 'Hello! The server is currently unreachable, so only **basic offline fallback** is active (time, date, simple `+ - * /`).', conf: 0.6, intent: 'fallback' };
  }
  if (/\b(time|clock)\b/.test(low) && /\b(what|now|current)\b/.test(low)) {
    return { md: 'Local browser time: **' + new Date().toLocaleTimeString() + '** *(offline fallback)*.', conf: 0.9, intent: 'fallback' };
  }
  if (/\b(date|today)\b/.test(low) && /\b(what|today)\b/.test(low)) {
    return { md: "Today's browser date: **" + new Date().toDateString() + '** *(offline fallback)*.', conf: 0.9, intent: 'fallback' };
  }
  const simpleMath = q.replace(/^(?:calculate|compute|what is)\s+/i, '').replace(/[?=]+$/g, '').trim();
  if (/^[-+]?\d+(?:\.\d+)?\s*[+\-*/]\s*[-+]?\d+(?:\.\d+)?$/.test(simpleMath)) {
    const m = simpleMath.match(/^([-+]?\d+(?:\.\d+)?)\s*([+\-*/])\s*([-+]?\d+(?:\.\d+)?)$/);
    if (m) {
      const a = Number(m[1]), op = m[2], b = Number(m[3]);
      if (op === '/' && b === 0) return { md: 'Division by zero is undefined *(offline fallback)*.', conf: 0.9, intent: 'fallback' };
      const val = op === '+' ? a + b : (op === '-' ? a - b : (op === '*' ? a * b : a / b));
      return { md: '`' + simpleMath + '` = **' + String(Number(val.toFixed(6))) + '** *(basic offline fallback)*.', conf: 0.85, intent: 'fallback' };
    }
  }
  return null;
}

async function askServer(base, text, chat, refs, onStatus) {
  const caps = (state.settings && state.settings.caps) || {};
  const model = String((state.settings && state.settings.model) || 'auto');
  const maxRetries = Math.max(0, Number(caps.maxRetries ?? 1));
  retryStopped = false;
  for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
    try {
      const resp = await fetch(base + '/answer', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ session_id: chat.id, text, options: { model } }),
      });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      const data = await resp.json();
      if (onStatus) onStatus(null);
      return {
        md: String(data.answer || '(no answer)'),
        conf: typeof data.confidence === 'number' ? data.confidence : null,
        intent: data.route_class || 'server',
        model: data.model || model,
        sources: caps.citations === false ? [] : (data.citations || []).map((c) => ({ title: c.title || c.source || 'source', url: c.url })),
        thinking: caps.thinking === false ? [] : (data.thinking || []),
        suggestions: Array.isArray(data.suggestions) ? data.suggestions : [],
        traceStages: caps.trace === false ? [] : (data.trace || []).map((t) => ({
          stage: t.stage, decision: t.decision, score: t.score, ms: t.elapsed_ms,
        })),
      };
    } catch (e) {
      const last = attempt >= maxRetries || retryStopped;
      if (last) {
        if (onStatus) onStatus(null);
        const basic = basicClientFallback(text);
        if (basic) return basic;
        return {
          md: '⚠️ Could not reach the Non-NN server at `' + base + '` (' + String((e && e.message) || e) + '). Start the daemon (`python3 -m assistant --port 8080`) — your message is queued to retry. Only basic time/date/`+ - * /` fallback runs on the client.',
          conf: 0.1,
          intent: 'error',
          queued: true,
        };
      }
      const wait = 800 * Math.pow(2, attempt);
      if (onStatus) onStatus({ attempt: attempt + 1, of: maxRetries, waitMs: wait });
      await new Promise((r) => setTimeout(r, wait));
      if (retryStopped) {
        if (onStatus) onStatus(null);
        return { md: '⏹️ Stopped retrying. Start the server and send the message again when ready.', conf: 0.1, intent: 'error' };
      }
    }
  }
  return { md: '⚠️ Server unreachable.', conf: 0.1, intent: 'error' };
}

export async function botRespond(chat, opts) {
  opts = opts || {};
  const parentMsg = opts.parentMsgId ? msgOf(chat, opts.parentMsgId) : null;
  let text = opts.text !== undefined ? opts.text : (parentMsg ? parentMsg.content : '');
  // message references: resolve @»xid tokens to their source messages, feed as context
  const ctxRefs = [];
  if (REF_RE.test(text)) {
    REF_RE.lastIndex = 0;
    let mm; const seen = new Set();
    while ((mm = REF_RE.exec(text))) {
      if (seen.has(mm[1])) continue;
      seen.add(mm[1]);
      const src = findMsgByXid(chat, mm[1]);
      if (src && src.id !== (parentMsg && parentMsg.id)) ctxRefs.push({ xid: mm[1], role: src.role, content: String(src.content || '').slice(0, 400) });
    }
    REF_RE.lastIndex = 0;
    text = text.replace(REF_RE, '').replace(/\s{2,}/g, ' ').trim();
    if (ctxRefs.length) {
      text += '\n\n[referring to earlier ' + ctxRefs.map(r => (r.role === 'user' ? 'user message' : 'answer') + ': "' + r.content.replace(/\n/g, ' ').slice(0, 200) + '"').join(' ; ') + ']';
    }
  }
  const chatId = chat.id, parentMsgId = opts.parentMsgId || null;
  const regen = !!opts.regenOf;
  setGenerating(true);
  const typing = el('div', 'msg bot typing');
  typing.innerHTML = '<div class="avatar">' + ICON.bot + '</div><div class="bubble"><span class="dot"></span><span class="dot"></span><span class="dot"></span></div>';
  $('#msgList').appendChild(typing);
  scrollToBottom(true);
  const t0 = Date.now();
  const params = Object.assign({}, BOT_DEFAULTS, (state.settings && state.settings.bot) || {});
  // context = resolved active path (or the explicit path captured with the operation)
  const contextMessages = opts.contextMessages || buildModelContext(chat, opts.parentMsgId ? { throughMessageId: opts.parentMsgId } : {}).messages;
  const ctx = {
    newDocs: opts.newDocs || [],
    attachments: (parentMsg && parentMsg.attachments) || opts.attachments || [],
    params,
    getFile: id => Store.get('files', id),
    storeFile: async blob => { const id = uid(); await Store.set('files', id, blob); return id; },
    docs: state.knowledge || [],
    history: contextMessages,
    facts: chat.facts || [],
    noClarify: new Set((chat.brainPrefs && chat.brainPrefs.noClarify) || []),
    refs: ctxRefs,
    chat,
  };
  // pending clarification (normal sends only): value -> rerun with it; rejection -> never ask again
  if (chat.pending && !regen && parentMsg) {
    const pending = chat.pending;
    chat.pending = null;
    const u = text.trim();
    const rejected = /^(?:no|never ?mind|skip|cancel|stop|forget it|just do it|do it anyway|don'?t ask|nah)\b/i.test(u) && u.split(/\s+/).length <= 6;
    if (rejected) {
      chat.brainPrefs = chat.brainPrefs || {};
      (chat.brainPrefs.noClarify = chat.brainPrefs.noClarify || []).push(pending.tool);
      ctx.noClarify.add(pending.tool);
      text = pending.original || text;
    } else if (u.length <= 80) {
      text = pending.original || text;
      ctx.clarifyValue = u.replace(/^(?:the |it'?s |key (?:is |: )?|password (?:is |: )?|secret (?:is |: )?)/i, '').replace(/[?.]+$/, '');
    }
    save();
  }
  // pending learn-verification: yes -> lock in, no -> unlearn
  let verifyRes = null;
  if (chat.verify && !regen && parentMsg) {
    const v = chat.verify;
    chat.verify = null;
    const u = text.trim();
    if (/^(?:yes|yep|yeah|correct|right|exactly|perfect|good|true|ok|okay|y)\b/i.test(u) && u.split(/\s+/).length <= 6) verifyRes = BotEngine.verifyAnswer(v.term, true);
    else if (/^(?:no|nope|wrong|not quite|nah|false|n)\b/i.test(u) && u.split(/\s+/).length <= 8) verifyRes = BotEngine.verifyAnswer(v.term, false);
    save();
  }
  let res;
  if (params.echo) {
    res = { md: makeBotReply(text), conf: null, intent: 'echo' };
  } else if (verifyRes) {
    res = verifyRes;
  } else {
    const serverBase = resolveServerBase();
    if (serverBase) {
      res = await askServer(serverBase, text, chat, ctxRefs, (note) => {
        if (!note) { typing.innerHTML = '<div class="avatar">' + ICON.bot + '</div><div class="bubble"><span class="dot"></span><span class="dot"></span><span class="dot"></span></div>'; return; }
        typing.innerHTML = '';
        const bubble = el('div', 'bubble retry-note');
        bubble.textContent = 'Server unreachable — retrying in ' + Math.round(note.waitMs / 100) / 10 + 's (attempt ' + note.attempt + '/' + note.of + ') ';
        const stop = el('button', 'btn', 'Stop retrying');
        stop.onclick = () => { stopRetrying(); };
        bubble.appendChild(stop);
        typing.appendChild(bubble);
      });
    } else {
      res = basicClientFallback(text) || {
        md: '⚠️ No server URL configured. Open *Settings → Model capabilities → Non-NN server URL* and point to `http://127.0.0.1:8080` so all AI tasks run on the server. (Only basic time, date, and `+ - * /` fallback run locally.)',
        conf: 0.1,
        intent: 'error',
      };
    }
  }
  const wait = Math.max(0, 450 + Math.random() * 500 - (Date.now() - t0));
  setTimeout(() => {
    typing.remove();
    // async safety: the target chat/branch must still exist before committing
    const liveChat = state.chats.find(c => c.id === chatId);
    if (!liveChat || (parentMsgId && !msgOf(liveChat, parentMsgId))) {
      setGenerating(false);
      toast('Branch changed while responding — answer dropped (originals intact)', 'err');
      announce('Answer dropped — the branch changed while it was being written.', true);
      return;
    }
    const botMsg = { id: uid(), role: 'bot', content: res.clarify || res.verify ? res.md : chunkMarkdown(res.md), ts: Date.now() };
    if (res.conf != null) botMsg.conf = res.conf;
    if (res.intent) botMsg.intent = res.intent;
    if (res.actions) botMsg.actions = res.actions;
    if (res.route) botMsg.route = res.route;
    if (res.sources && res.sources.length) botMsg.sources = res.sources;
    if (res.trace) botMsg.trace = res.trace;
    if (res.thinking && res.thinking.length) botMsg.thinking = res.thinking;
    if (res.traceStages && res.traceStages.length) botMsg.traceStages = res.traceStages;
    if (res.intent && res.intent !== 'error') botMsg.suggestions = (res.suggestions && res.suggestions.length)
      ? res.suggestions.slice(0, 3)
      : localSuggestions(text, res.md, res.intent);
    if (res.queued) enqueueOutbox(chatId, text);
    attachSibling(liveChat, parentMsgId, botMsg);   // inline branch sibling; becomes active endpoint
    if (res.clarify) { liveChat.pending = res.clarify; }
    if (res.verify) { liveChat.verify = res.verify; }
    liveChat.updatedAt = Date.now();
    setGenerating(false);
    save(); renderChatList(); renderMessages();
    streamReveal(document.querySelector('.msg[data-id="' + botMsg.id + '"]'));
    applyHighlight();
    /* The screen reader hears one sentence per reply — never the whole list, which is
       why this is here and not on the list itself. */
    announce(messageLabel('bot') + ': ' + plainForAnnounce(botMsg.content).slice(0, 160));
  }, wait);
}
export async function ingestAttachments(atts) {
  const added = [];
  for (const a of atts) {
    const isText = /^(text\/|application\/(json|xml|csv))/i.test(a.type) || /\.(txt|md|csv|json|tsv|log|text)$/i.test(a.name);
    if (!isText || a.size > 1.5 * 1024 * 1024 || !a.size) continue;
    let text;
    try { text = await a.blob.text(); } catch (e) { continue; }
    if (!text || !text.trim()) continue;
    const type = (/\.csv$/i.test(a.name) || a.type === 'text/csv') ? 'csv' : 'text';
    removeKnowledgeWhere(k => k.name === a.name && k.size === a.size);
    addKnowledge({ id: uid(), name: a.name, type, text, size: a.size, addedAt: Date.now() });
    added.push(a.name);
  }
  if (added.length) {
    trimKnowledge(20);
    save();
    updateKBStat();
  }
  return added;
}

