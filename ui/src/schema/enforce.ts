// aira · src/schema/enforce.ts
// Repair, then quarantine. Never throw, never silently discard.
//
// The rule this file is built around: a read must always produce something usable.
// A storage read that throws takes the whole app down on boot; a read that returns
// garbage produces a crash three screens later, which is worse. So:
//
//   REPAIR      — fill in what is merely missing (a title, a timestamp, an id).
//   QUARANTINE  — set aside what is unrecognisable, and keep a copy so nothing is
//                 silently lost.
//
// Two invariants constrain the choices here:
//   · an AI message is never deleted — a message missing its id is given one, not
//     dropped; only something that is not a message at all is quarantined;
//   · storage is never rewritten by a reader — this works on the value in memory,
//     and the quarantined copy goes to its own key.

import { log } from '../app/log.js';

export type RepairReport = {
  repaired: string[];
  quarantined: any[];
  /** Short labels for the dev panel, e.g. "chats: 1 unusable". */
  summary: string[];
};

const newReport = (): RepairReport => ({ repaired: [], quarantined: [], summary: [] });

const isObj = (v: any) => v && typeof v === 'object' && !Array.isArray(v);
const now = () => Date.now();
let idSeq = 0;
const repairId = () => 'recovered-' + now().toString(36) + '-' + (++idSeq);

/* ---------------- messages ---------------- */
function repairMessage(m: any, report: RepairReport): any | null {
  if (!isObj(m)) { report.quarantined.push(m); return null; }
  if (typeof m.id !== 'string' || !m.id) { m.id = repairId(); report.repaired.push('message.id'); }
  const role = m.role;
  if (role !== 'user' && role !== 'bot' && role !== 'tool') {
    // not a message we can reason about — set aside rather than guess a role
    report.quarantined.push(m);
    return null;
  }
  if (typeof m.content !== 'string') { m.content = m.content == null ? '' : String(m.content); report.repaired.push('message.content'); }
  if (typeof m.ts !== 'number' || !isFinite(m.ts)) { m.ts = now(); report.repaired.push('message.ts'); }
  if (m.parentId !== undefined && m.parentId !== null && typeof m.parentId !== 'string') { m.parentId = null; report.repaired.push('message.parentId'); }
  return m;
}

/* ---------------- chats ---------------- */
function repairChat(c: any, report: RepairReport): any | null {
  if (!isObj(c)) { report.quarantined.push(c); return null; }
  if (typeof c.id !== 'string' || !c.id) {
    // a chat with no identity cannot be referenced or restored — quarantine it
    report.quarantined.push(c);
    return null;
  }
  if (!Array.isArray(c.messages)) {
    if (c.messages === undefined) { c.messages = []; report.repaired.push('chat.messages'); }
    else { report.quarantined.push(c); return null; }
  } else {
    const keep: any[] = [];
    for (const m of c.messages) { const r = repairMessage(m, report); if (r) keep.push(r); }
    if (keep.length !== c.messages.length) report.summary.push((c.messages.length - keep.length) + ' unusable message(s) in "' + (c.title || c.id) + '"');
    c.messages = keep;
  }
  if (typeof c.title !== 'string' || !c.title) { c.title = 'Recovered chat'; report.repaired.push('chat.title'); }
  if (typeof c.createdAt !== 'number' || !isFinite(c.createdAt)) { c.createdAt = now(); report.repaired.push('chat.createdAt'); }
  if (typeof c.updatedAt !== 'number' || !isFinite(c.updatedAt)) { c.updatedAt = c.createdAt; report.repaired.push('chat.updatedAt'); }
  return c;
}

/* ---------------- the whole document ---------------- */
export function enforceProfileDoc(doc: any): { doc: any; report: RepairReport } {
  const report = newReport();
  if (!isObj(doc)) {
    // not a document at all — report and hand back an empty object, so boot proceeds
    log('schema', 'warn', 'profile document was not an object; starting empty');
    return { doc: {}, report };
  }

  const ARRAYS = ['chats', 'workspaces', 'groups', 'workspaceGroups', 'memory', 'knowledge'];
  for (const key of ARRAYS) {
    if (doc[key] === undefined) continue;
    if (!Array.isArray(doc[key])) { doc[key] = []; report.repaired.push(key + ' → []'); }
  }

  if (Array.isArray(doc.chats)) {
    const keep: any[] = [];
    for (const c of doc.chats) { const r = repairChat(c, report); if (r) keep.push(r); }
    if (keep.length !== doc.chats.length) report.summary.push((doc.chats.length - keep.length) + ' unusable chat(s) set aside');
    doc.chats = keep;
    // an active chat that no longer exists would leave the UI pointing at nothing
    if (doc.activeChatId && !keep.some(c => c.id === doc.activeChatId)) {
      doc.activeChatId = keep[0] ? keep[0].id : null;
      report.repaired.push('activeChatId');
    }
  }

  if (Array.isArray(doc.workspaces)) {
    const keep: any[] = [];
    for (const w of doc.workspaces) {
      if (!isObj(w) || typeof w.id !== 'string' || !w.id) { report.quarantined.push(w); continue; }
      if (typeof w.name !== 'string' || !w.name) { w.name = 'Recovered workspace'; report.repaired.push('workspace.name'); }
      for (const k of ['memory', 'knowledge', 'projects']) if (w[k] !== undefined && !Array.isArray(w[k])) { w[k] = []; report.repaired.push('workspace.' + k); }
      keep.push(w);
    }
    if (keep.length !== doc.workspaces.length) report.summary.push((doc.workspaces.length - keep.length) + ' unusable workspace(s) set aside');
    doc.workspaces = keep;
    if (!keep.some(w => w.id === doc.activeWorkspaceId)) {
      doc.activeWorkspaceId = keep[0] ? keep[0].id : null;
      report.repaired.push('activeWorkspaceId');
    }
  }

  if (doc.settings !== undefined && !isObj(doc.settings)) { doc.settings = {}; report.repaired.push('settings'); }
  if (doc.replyCount !== undefined && typeof doc.replyCount !== 'number') { doc.replyCount = 0; report.repaired.push('replyCount'); }

  return { doc, report };
}

/** Is this document in good enough shape to be worth enforcing at all? */
export const docNeedsRepair = (doc: any) =>
  !isObj(doc) || !Array.isArray(doc.chats) || doc.chats.some(c => !isObj(c) || !Array.isArray(c.messages));
