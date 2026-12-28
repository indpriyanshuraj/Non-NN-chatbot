import { enhanceRich } from '../lib/rich.js';
// aira · src/ui/render.ts
// (auto-split from the single-file build; edit freely)

import { APP_SHORT } from '../config.js';
import { deleteChat, openChat } from '../chat.js';
import { getActiveConversationPath, getMessageActions, msgXid, referMessage, regenerateBotMessage, renderRefChips, setActiveInlineFrom, siblingGroup } from '../graph.js';
import { activeChat, generating, liveUrls, save, setLiveUrls, setStick, state, stick } from '../state.js';
import { boostNote } from '../engine/analyze.js';
import { mdRender } from '../lib/markdown.js';
import { Store } from '../lib/storage.js';
import { $, ICON, el, esc, fmtAgo, fmtBytes, fmtDT, fmtTime, uid, debounce } from '../lib/utils.js';
import { setScroll } from '../lib/drafts.js';
import { openDetails } from './details.js';
import { applyHighlight } from './echo.js';
import { applyA11yComponent } from './a11y-component.js';
import { speak, ttsAvailable } from './voice.js';
import { menuPopup, openModal, promptM, toast } from './overlays.js';

/* ---------- rendering: sidebar ---------- */
/* The search haystack for a chat, lowercased once and kept until the chat actually
   changes. Lowercasing every message of every chat on every keystroke is the most
   expensive thing the sidebar could do, and it is done for a query that is usually
   one or two characters long. */
const haystacks = new Map();
let haystackBuilds = 0;          // how many times the text was actually lowercased
function haystack(c) {
  const sig = (c.updatedAt || 0) + '|' + (c.title || '').length + '|' + ((c.messages && c.messages.length) || 0);
  const hit = haystacks.get(c.id);
  if (hit && hit.sig === sig) return hit.text;
  const text = (c.title + ' ' + (c.messages || []).map(m => m.content || '').join(' ')).toLowerCase();
  haystacks.set(c.id, { sig, text });
  haystackBuilds++;
  return text;
}
/** Introspection for the proofs: the caches must stay bounded and must be reused. */
export function renderCacheInfo() {
  return { haystacks: haystacks.size, haystackBuilds, attUrls: attUrls.size, urls: [...attUrls.keys()] };
}

/** Drop haystacks for chats that no longer exist, so the cache cannot grow forever. */
function pruneHaystacks() {
  if (haystacks.size <= state.chats.length) return;
  const live = new Set(state.chats.map(c => c.id));
  for (const id of haystacks.keys()) if (!live.has(id)) haystacks.delete(id);
}

export function renderChatList() {
  const list = $('#chatList');
  const q = ($('#searchChats').value || '').toLowerCase().trim();
  const match = c => !q || haystack(c).includes(q);
  const wid = state.activeWorkspaceId, pid = state.activeProjectId;
  pruneHaystacks();
  const chats = state.chats
    .filter(c => (c.workspaceId || wid) === wid && (!pid || c.projectId === pid))
    .filter(match).sort((a, b) => b.updatedAt - a.updatedAt);
  list.innerHTML = '';
  const sections = [{ id: null, name: 'Chats' }, ...state.groups.map(g => ({ id: g.id, name: g.name }))];
  let shown = 0;
  for (const g of sections) {
    const items = chats.filter(c => c.groupId === g.id);
    if (!items.length && g.id === null) continue;
    const sec = el('div', 'group-sec');
    const head = el('div', 'group-head');
    head.innerHTML = '<span class="gname">' + esc(g.name) + '</span><span class="gcount">' + items.length + '</span>';
    if (g.id !== null) {
      const mb = el('button', 'icon-btn', ICON.dots);
      mb.style.padding = '3px';
      mb.setAttribute('aria-label', 'Group menu');
      mb.onclick = e => { e.stopPropagation(); const r = mb.getBoundingClientRect(); groupMenu(g.id, r.left, r.bottom + 4); };
      head.appendChild(mb);
    }
    sec.appendChild(head);
    for (const c of items) {
      shown++;
      const it = el('div', 'chat-item' + (c.id === state.activeChatId ? ' active' : ''));
      it.dataset.id = c.id;
      it.innerHTML =
        '<div class="ci-main">' +
        '<div class="ci-title">' + (c.parentId ? '<span class="br" title="branched chat">' + ICON.branch + '</span>' : '') +
        '<span>' + esc(c.title) + '</span></div>' +
        '<div class="ci-sub">' + c.messages.length + ' msg · ' + fmtAgo(c.updatedAt) + '</div></div>';
      const mb = el('button', 'icon-btn ci-menu', ICON.dots);
      mb.setAttribute('aria-label', 'Chat menu');
      mb.onclick = e => { e.stopPropagation(); const r = mb.getBoundingClientRect(); chatMenu(c, r.left - 140, r.bottom + 4); };
      it.appendChild(mb);
      it.onclick = () => openChat(c.id);
      sec.appendChild(it);
    }
    list.appendChild(sec);
  }
  if (!shown) list.appendChild(el('div', 'sb-empty', q ? 'No chats match “' + esc(q) + '”' : 'No chats here yet — start one above'));
}

export function chatMenu(c, x, y) {
  menuPopup(x, y, [
    { label: 'Rename', icon: ICON.pencil, fn: () => promptM('Rename chat', c.title).then(v => { if (v) { c.title = v; save(); renderChatList(); renderTitle(); } }) },
    { label: 'Move to group…', icon: ICON.folder, fn: () => moveToGroupModal(c) },
    { label: 'Details', icon: ICON.info, fn: () => openDetails(c) },
    { sep: true },
    { label: 'Delete chat', icon: ICON.trash, danger: true, fn: () => deleteChat(c) },
  ]);
}

export function groupMenu(gid, x, y) {
  const g = state.groups.find(x => x.id === gid);
  if (!g) return;
  menuPopup(x, y, [
    { label: 'Rename group', icon: ICON.pencil, fn: () => promptM('Rename group', g.name).then(v => { if (v) { g.name = v; save(); renderChatList(); } }) },
    { label: 'Delete group (keep chats)', icon: ICON.trash, danger: true, fn: () => {
        state.chats.forEach(c => { if (c.groupId === gid) c.groupId = null; });
        state.groups = state.groups.filter(x => x.id !== gid);
        save(); renderChatList(); toast('Group deleted — chats moved to Chats', 'ok');
      } },
  ]);
}

export function moveToGroupModal(chat) {
  const { box, close } = openModal('<h3>Move to group</h3>');
  const mk = (id, name) => {
    const r = el('div', 'opt-row' + (chat.groupId === id ? ' on' : ''));
    r.innerHTML = '<span>' + esc(name) + '</span><span class="ck">' + ICON.check + '</span>';
    r.onclick = () => { chat.groupId = id; save(); renderChatList(); close(); };
    return r;
  };
  box.appendChild(mk(null, 'No group (Chats)'));
  for (const g of state.groups) box.appendChild(mk(g.id, g.name));
  const ng = el('button', 'btn', '<span>' + ICON.plus + '</span> New group');
  ng.style.marginTop = '10px'; ng.style.width = '100%';
  ng.onclick = async () => {
    const name = await promptM('New group name', '', 'e.g. Work, Projects…');
    if (!name) return;
    const g = { id: uid(), name, createdAt: Date.now() };
    state.groups.push(g);
    chat.groupId = g.id;
    save(); renderChatList(); close();
  };
  box.appendChild(ng);
}

/* ---------- rendering: messages ---------- */
export const input = () => $('#input');

export function renderTitle() {
  const c = activeChat();
  $('#chatTitle').textContent = c ? c.title : APP_SHORT;
  $('#chatSub').textContent = c
    ? c.messages.length + ' message' + (c.messages.length === 1 ? '' : 's') + ' · updated ' + fmtAgo(c.updatedAt) +
      (c.parentId ? ' · branched' : '')
    : 'local-first · nothing leaves your browser';
}

export function dayLabel(ts) {
  const d = new Date(ts), t = new Date(), y = new Date(Date.now() - 864e5);
  if (d.toDateString() === t.toDateString()) return 'Today';
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  return d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
}

/* Attachment object URLs, keyed by attachment id.
   A blob URL is stable for a given blob, so re-creating one on every render is pure
   churn — and worse, it makes an <img>/<video> re-fetch and re-paint, so media
   visibly flashes each time anything re-renders. The URL is created once and reused;
   it is revoked when the attachment is no longer on screen. */
const attUrls = new Map();

/** Revoke every live URL. Used when the whole view is going away (profile switch). */
export function revokeUrls() {
  for (const u of attUrls.values()) { try { URL.revokeObjectURL(u); } catch (e) { } }
  attUrls.clear();
  liveUrls.forEach(u => URL.revokeObjectURL(u));
  setLiveUrls([]);
}

/** Revoke only the URLs whose attachments have left the screen. */
function pruneAttUrls(keep) {
  for (const [id, u] of attUrls) {
    if (keep.has(id)) continue;
    try { URL.revokeObjectURL(u); } catch (e) { }
    attUrls.delete(id);
  }
}

export function renderMessages() {
  const chat = activeChat();
  const list = $('#msgList');
  const activeMsgs = chat ? getActiveConversationPath(chat) : [];
  /* Keep the URLs for exactly the attachments that are about to be drawn. */
  const keep = new Set();
  for (const m of activeMsgs) for (const a of (m.attachments || [])) keep.add(a.id);
  pruneAttUrls(keep);
  list.innerHTML = '';
  if (!chat || !activeMsgs.length) {
    list.appendChild(el('div', 'empty-state',
      '<div class="big">◈</div><div>' + (chat ? 'This chat is empty — just start typing.<br>Type <b>@</b> for a file, <b>/</b> for a tool, or open <b>Help</b> from the menu.' : 'Create or select a chat from the sidebar.') + '</div>'));
  }
  let lastDay = null;
  for (const m of activeMsgs) {
    const day = new Date(m.ts).toDateString();
    if (day !== lastDay) {
      list.appendChild(el('div', 'day-div', '<span>' + dayLabel(m.ts) + '</span>'));
      lastDay = day;
    }
    list.appendChild(messageEl(m, chat));
  }
  renderTitle();
  applyHighlight();
  applyA11yComponent();
  if (pendingScroll != null) {
    const v = pendingScroll; pendingScroll = null;
    requestAnimationFrame(() => { const e2 = msgsEl(); if (e2) e2.scrollTop = v; });
  } else if (stick) scrollToBottom(true);
}

export function messageEl(m, chat) {
  const wrap = el('div', 'msg ' + m.role);
  wrap.dataset.id = m.id;
  wrap.appendChild(el('div', 'avatar', m.role === 'user' ? ICON.user : m.role === 'tool' ? ICON.tool : ICON.bot));
  const bub = el('div', 'bubble');
  if (m.role === 'bot' && m.conf != null) {
    const pct = Math.round(m.conf * 100);
    const lvl = m.conf >= 0.7 ? 'hi' : m.conf >= 0.45 ? 'mid' : 'lo';
    bub.appendChild(el('div', 'conf-row',
      '<span class="conf-int" title="routing confidence — how strongly the pattern router matched, not a guarantee of correctness">' + esc(m.intent || 'answer') + '</span>' +
      '<div class="conf-track"><i class="c-' + lvl + '" style="width:' + pct + '%"></i></div>' +
      '<span class="conf-pct">' + pct + '%</span>'));
  }
  if (m.role === 'bot' && m.route) {
    const det = el('details', 'route-det');
    const probs = (m.route.probs || []).slice(0, 3).map(p => '<span class="rp">' + esc(p.i) + ' <b>' + Math.round(p.p * 100) + '%</b></span>').join('');
    let inner = '<summary>routing</summary><div class="rp-row">' + probs + '</div>';
    if (m.route.matched && m.route.matched.sim >= 25) inner += '<div class="rp-ex">closest example: &ldquo;' + esc(m.route.matched.q) + '&rdquo; (' + m.route.matched.sim + '% similar &rarr; ' + esc(m.route.matched.intent) + ')</div>';
    if (m.route.tokens && m.route.tokens.length) inner += '<div class="rp-tk">tokens: ' + m.route.tokens.map(t => '<code>' + esc(t) + '</code>').join(' ') + ' &middot; ' + esc(m.route.shape) + ' &middot; POS: ' + esc(m.route.engine || 'builtin') + '</div>';
    if (m.route.args) inner += '<div class="rp-ex">params: ' + Object.entries(m.route.args).map(([k, v]) => esc(k) + '=<b>' + esc(String(v)) + '</b>').join(' &middot; ') + '</div>';
    if (m.route.boostNote) inner += '<div class="rp-ex">📂 ' + esc(m.route.boostNote) + '</div>';
    if (m.route.outcome) inner += '<div class="rp-ex">outcome: ' + esc(m.route.outcome) + '</div>';
    if (m.trace && (m.trace.provider || m.trace.code)) {
      inner += '<div class="rp-ex">🌐 ' + esc(m.trace.provider || 'network') +
        (m.trace.status ? ' · HTTP ' + esc(String(m.trace.status)) : '') +
        (m.trace.ms != null ? ' · ' + esc(String(m.trace.ms)) + 'ms' : '') +
        (m.trace.cached ? ' · cached' : '') +
        (m.trace.code ? ' · ' + esc(m.trace.code) : '') + '</div>';
      if (m.trace.url) inner += '<div class="rp-tk"><code>' + esc(String(m.trace.url).slice(0, 120)) + '</code></div>';
    }
    det.innerHTML = inner;
    bub.appendChild(det);
  }
  if (m.sources && m.sources.length) {
    const src = el('div', 'sources');
    src.innerHTML = '<span class="src-lab">Sources</span>' + m.sources.slice(0, 4).map(s2 =>
      '<a class="src" href="' + esc(s2.url) + '" target="_blank" rel="noopener noreferrer">' + esc(s2.title || s2.url) + '</a>').join('');
    bub.appendChild(src);
  }
  if (m.attachments && m.attachments.length) {
    const att = el('div', 'attachments');
    renderAttachments(m, att);
    bub.appendChild(att);
  }
  if (m.role === 'tool' && m.tool) bub.appendChild(toolCard(m));
  else {
    if (m.role === 'bot' && Array.isArray(m.thinking) && m.thinking.length) {
      const det = document.createElement('details');
      det.className = 'thinking';
      const sum = document.createElement('summary');
      sum.textContent = 'Thinking';
      det.appendChild(sum);
      const ol = document.createElement('ol');
      ol.className = 'thinking-list';
      for (const line of m.thinking) {
        const li = document.createElement('li');
        li.textContent = String(line);
        ol.appendChild(li);
      }
      det.appendChild(ol);
      bub.appendChild(det);
    }
    const content = el('div', 'content');
    content.innerHTML = renderRefChips(mdRender(m.content));
    try { enhanceRich(content); } catch (e) { /* plain markdown still shows */ }
    bub.appendChild(content);
    if (m.role === 'bot' && Array.isArray(m.traceStages) && m.traceStages.length) {
      const tr = el('button', 'bq-btn trace-btn', 'Trace');
      tr.title = 'Show the pipeline trace as a graph';
      tr.setAttribute('aria-label', 'Show the pipeline trace graph');
      tr.onclick = () => showTraceGraph(m.traceStages);
      bub.appendChild(tr);
    }
    if (m.role === 'bot' && Array.isArray(m.suggestions) && m.suggestions.length) {
      const sug = el('div', 'suggestions');
      sug.setAttribute('role', 'group');
      sug.setAttribute('aria-label', 'Suggested follow-ups');
      for (const text of m.suggestions) {
        const chip = el('button', 'sug-chip', esc(text));
        chip.type = 'button';
        chip.onclick = () => document.dispatchEvent(new CustomEvent('aira:suggest', { detail: String(text) }));
        sug.appendChild(chip);
      }
      bub.appendChild(sug);
    }
  }
  if (chat && m.parentId !== undefined) {
    const sibs = siblingGroup(chat, m);
    if (sibs.length > 1) {
      const idx = sibs.findIndex(x => x.id === m.id);
      const row = el('div', 'br-nav');
      const prev = el('button', 'bn-btn', '‹');
      const next = el('button', 'bn-btn', '›');
      prev.disabled = idx === 0; next.disabled = idx === sibs.length - 1;
      prev.setAttribute('aria-label', 'Previous alternative');
      next.setAttribute('aria-label', 'Next alternative');
      const lab = el('span', 'bn-lab', (idx + 1) + ' / ' + sibs.length);
      const go = d => {
        const nx = sibs[idx + d];
        if (!nx || generating) return;
        setActiveInlineFrom(chat, nx.id);
        renderMessages();
      };
      prev.onclick = () => go(-1); next.onclick = () => go(1);
      row.append(prev, lab, next);
      bub.appendChild(row);
    }
  }
  if ((m.role === 'bot' || m.role === 'user') && chat) {
    const qa = el('div', m.role === 'bot' ? 'bot-quick' : 'user-quick');
    const cp = el('button', 'bq-btn', ICON.copy);
    cp.title = 'Copy'; cp.setAttribute('aria-label', 'Copy this message'); cp.setAttribute('data-hint', 'Copy this message');
    cp.onclick = () => copyText(m.content);
    const rf = el('button', 'bq-btn', ICON.quote);
    rf.title = 'Refer to this message (@»' + msgXid(m) + ')'; rf.setAttribute('aria-label', 'Reference this message');
    rf.setAttribute('data-hint', 'Reference this message — it becomes a chip you can build on');
    rf.onclick = () => referMessage(chat, m);
    qa.append(cp, rf);
    if (m.role === 'bot' && ttsAvailable()) {
      const spk = el('button', 'bq-btn', ICON.speaker);
      spk.title = 'Read aloud'; spk.setAttribute('aria-label', 'Read this message aloud'); spk.setAttribute('data-hint', 'Read this message aloud');
      spk.onclick = () => speak(m.content);
      qa.append(spk);
    }
    if (m.role === 'bot' && m.parentId) {
      const rg = el('button', 'bq-btn', ICON.refresh);
      rg.title = 'Regenerate — new branch (original preserved)'; rg.setAttribute('aria-label', 'Regenerate as a new branch');
      rg.setAttribute('data-hint', 'Regenerate as a new branch — the original and its replies are kept');
      rg.onclick = () => regenerateBotMessage(chat, m);
      qa.append(rg);
    }
    bub.appendChild(qa);
  }
  if (m.actions && m.actions.length) {
    const row = el('div', 'tool-actions');
    for (const a of m.actions) {
      const b = el('button', 'tool-act', ICON.dl + '<span>' + esc(a.name) + ' &middot; ' + fmtBytes(a.size) + '</span>');
      b.dataset.file = a.fileId; b.dataset.fname = a.name;
      b.setAttribute('data-hint', 'Download ' + a.name);
      row.appendChild(b);
    }
    bub.appendChild(row);
  }
  const meta = el('div', 'meta');
  meta.innerHTML = '<span class="time" title="' + esc(fmtDT(m.ts)) + '">' + fmtTime(m.ts) + '</span>' +
    (m.edited ? '<span class="edited">edited ' + fmtTime(m.editedAt || m.ts) + '</span>' : '');
  const acts = el('button', 'icon-btn m-actions', ICON.dots);
  acts.setAttribute('aria-label', 'Message actions');
  acts.setAttribute('data-hint', 'More actions — branch, edit, delete, details');
  acts.onclick = e => { e.stopPropagation(); const r = acts.getBoundingClientRect(); messageMenu(chat, m, r.left - 150, r.bottom + 4, wrap); };
  meta.appendChild(acts);
  bub.appendChild(meta);
  wrap.appendChild(bub);
  return wrap;
}

export async function renderAttachments(m, container) {
  for (const a of (m.attachments || [])) {
    const card = el('div', 'att');
    let blob = null;
    try { blob = await Store.get('files', a.id); } catch (e) {}
    const isImg = (a.type || '').startsWith('image/');
    const isVid = (a.type || '').startsWith('video/');
    const isAud = (a.type || '').startsWith('audio/');
    const isZip = (a.type === 'application/zip' || /\.(zip|apk|jar|docx|xlsx|pptx)$/i.test(a.name));
    const cached = attUrls.get(a.id);
    const urlFor = () => {
      if (cached) return cached;
      const u = URL.createObjectURL(blob); attUrls.set(a.id, u); liveUrls.push(u); return u;
    };
    if (blob && isImg) {
      const url = urlFor();
      const im = new Image();
      im.className = 'att-img'; im.alt = a.name; im.loading = 'lazy'; im.src = url;
      im.onclick = () => lightbox(url, a.name + ' · ' + fmtBytes(a.size));
      card.appendChild(im);
    } else if (blob && isVid) {
      const v = document.createElement('video');
      const vurl = urlFor();
      v.controls = true; v.playsInline = true; v.preload = 'metadata'; v.src = vurl;
      card.appendChild(v);
    } else if (blob && isAud) {
      const au = document.createElement('audio');
      const aurl = urlFor();
      au.controls = true; au.preload = 'metadata'; au.src = aurl;
      card.appendChild(au);
    } else {
      card.appendChild(el('div', 'att-file',
        '<span class="fi">' + (isZip ? ICON.zip : ICON.file) + '</span>' +
        '<div class="fn"><div class="fname" title="' + esc(a.name) + '">' + esc(a.name) + '</div>' +
        '<div class="fsize">' + fmtBytes(a.size) + (blob ? '' : ' · file data missing') + '</div></div>' +
        (isZip && blob ? '<button class="fex" data-extract="' + esc(a.id) + '">Extract</button>' : '') +
        '<button class="fdl" data-file="' + esc(a.id) + '" data-fname="' + esc(a.name) + '" aria-label="Download">' + ICON.dl + '</button>'));
    }
    container.appendChild(card);
  }
}

export function toolCard(m) {
  const t = m.tool;
  const card = el('div', 'tool-card');
  card.appendChild(el('div', 'tool-head',
    '<span class="tool-ic">' + ICON.tool + '</span><span class="tool-name">' + esc(t.name) + '</span>' +
    '<span class="tool-tag">local tool</span>'));
  if (t.input) card.appendChild(el('div', 'tool-in', '<span>input</span><code>' + esc(String(t.input).slice(0, 300)) + '</code>'));
  const out = el('div', 'content');
  out.innerHTML = mdRender(t.output || '');
  card.appendChild(out);
  if (t.trace && (t.trace.provider || t.trace.code)) {
    card.appendChild(el('div', 'tool-trace', '🌐 ' + esc(t.trace.provider || 'network') +
      (t.trace.status ? ' · HTTP ' + esc(String(t.trace.status)) : '') +
      (t.trace.ms != null ? ' · ' + esc(String(t.trace.ms)) + 'ms' : '') +
      (t.trace.cached ? ' · cached' : '') + (t.trace.code ? ' · ' + esc(t.trace.code) : '')));
  }
  if (t.sources && t.sources.length) {
    const src = el('div', 'sources');
    src.innerHTML = '<span class="src-lab">Sources</span>' + t.sources.slice(0, 4).map(s2 =>
      '<a class="src" href="' + esc(s2.url) + '" target="_blank" rel="noopener noreferrer">' + esc(s2.title || s2.url) + '</a>').join('');
    card.appendChild(src);
  }
  if (t.rerun) {
    const b = el('button', 'tool-act rerun', ICON.refresh + '<span>Refresh code</span>');
    b.dataset.rerun = t.rerun;
    card.appendChild(b);
  }
  if (t.actions && t.actions.length) {
    const row = el('div', 'tool-actions');
    for (const a of t.actions) {
      const b = el('button', 'tool-act', ICON.dl + '<span>' + esc(a.name) + ' · ' + fmtBytes(a.size) + '</span>');
      b.dataset.file = a.fileId; b.dataset.fname = a.name;
      row.appendChild(b);
    }
    card.appendChild(row);
  }
  return card;
}

export function messageMenu(chat, m, x, y, anchor) {
  menuPopup(x, y, getMessageActions(chat, m), anchor);
}

export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast('Copied', 'ok'); }
  catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); toast('Copied', 'ok'); } catch (e2) { toast('Copy failed', 'err'); }
    ta.remove();
  }
}

export function lightbox(src, cap) {
  const lb = $('#lightbox');
  lb.innerHTML = '<img src="' + src + '" alt=""><div class="lb-cap">' + esc(cap || '') + '</div>';
  lb.hidden = false;
  lb.onclick = () => { lb.hidden = true; lb.innerHTML = ''; };
}

/* ---------- scrolling ---------- */
export const msgsEl = () => $('#messages');
let pendingScroll = null;
export function setPendingScroll(v) { pendingScroll = v; }

let jumpShowT = null, jumpHideT = null;
function clearJumpTimers() { clearTimeout(jumpShowT); clearTimeout(jumpHideT); jumpShowT = jumpHideT = null; }
export function hideJump() { clearJumpTimers(); const b = $('#jumpBtn'); if (b) b.classList.remove('show'); }

export function scrollToBottom(force) {
  const elx = msgsEl();
  if (force) elx.scrollTop = elx.scrollHeight;
  hideJump();
}

export function initScroll() {
  msgsEl().addEventListener('scroll', () => {
    const elx = msgsEl();
    const dist = elx.scrollHeight - elx.scrollTop - elx.clientHeight;
    setStick(dist < 130);
    if (state.activeChatId) saveScroll(state.activeChatId, elx.scrollTop);
    const b = $('#jumpBtn');
    if (dist <= 350) { hideJump(); return; }            // at the bottom → never show
    if (b.classList.contains('show')) {                 // already shown → linger 3s after the last scroll
      clearTimeout(jumpHideT);
      jumpHideT = setTimeout(hideJump, 3000);
      return;
    }
    if (!jumpShowT) jumpShowT = setTimeout(() => {       // appears only after ~2s of scrolling
      jumpShowT = null;
      b.classList.add('show');
      clearTimeout(jumpHideT);
      jumpHideT = setTimeout(hideJump, 3000);
    }, 2000);
  });
}

const saveScroll = debounce((chatId, top) => { try { setScroll(chatId, top); } catch (e) { } }, 300);



/* ---------- pipeline trace graph ---------- */
function showTraceGraph(stages: any[]) {
  const overlay = el('div', 'trace-modal');
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-label', 'Pipeline trace');
  const box = el('div', 'trace-box');
  const head = el('div', 'trace-head');
  head.textContent = 'Pipeline trace — ' + stages.length + ' stages';
  const close = el('button', 'icon-btn', '×');
  close.setAttribute('aria-label', 'Close trace');
  close.onclick = () => overlay.remove();
  head.appendChild(close);
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const rowH = 64, pad = 16, w = 420;
  svg.setAttribute('width', String(w));
  svg.setAttribute('height', String(pad * 2 + stages.length * rowH));
  svg.setAttribute('viewBox', '0 0 ' + w + ' ' + (pad * 2 + stages.length * rowH));
  stages.forEach((st, i) => {
    const y = pad + i * rowH;
    const rect = document.createElementNS(ns, 'rect');
    rect.setAttribute('x', '10'); rect.setAttribute('y', String(y));
    rect.setAttribute('width', String(w - 20)); rect.setAttribute('height', '44');
    rect.setAttribute('rx', '10');
    rect.setAttribute('class', 'trace-node');
    svg.appendChild(rect);
    const label = document.createElementNS(ns, 'text');
    label.setAttribute('x', '24'); label.setAttribute('y', String(y + 19));
    label.setAttribute('class', 'trace-label');
    label.textContent = String(st.stage || '');
    svg.appendChild(label);
    const sub = document.createElementNS(ns, 'text');
    sub.setAttribute('x', '24'); sub.setAttribute('y', String(y + 35));
    sub.setAttribute('class', 'trace-sub');
    sub.textContent = String(st.decision || '') + (st.score != null ? ' · ' + Math.round(Number(st.score) * 100) + '%' : '') + (st.ms != null ? ' · ' + Number(st.ms).toFixed(1) + ' ms' : '');
    svg.appendChild(sub);
    if (i < stages.length - 1) {
      const line = document.createElementNS(ns, 'line');
      line.setAttribute('x1', String(w / 2)); line.setAttribute('y1', String(y + 44));
      line.setAttribute('x2', String(w / 2)); line.setAttribute('y2', String(y + rowH));
      line.setAttribute('class', 'trace-edge');
      svg.appendChild(line);
    }
  });
  box.append(head, svg);
  overlay.appendChild(box);
  overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.remove(); });
  document.body.appendChild(overlay);
}
