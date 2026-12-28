// aira · src/app/scope.ts
// Knowledge lives on a SCOPE — a workspace, or a project inside it — while
// `state.knowledge` is a live reference to the active scope's array. These
// helpers mutate that array IN PLACE so the reference never goes stale.

import { state } from '../state.js';

export const knowledge = () => (state && state.knowledge) || [];

export function addKnowledge(doc) {
  if (!state) return doc;
  state.knowledge.push(doc);
  return doc;
}
export function removeKnowledgeWhere(pred) {
  if (!state) return;
  const k = state.knowledge;
  for (let i = k.length - 1; i >= 0; i--) if (pred(k[i])) k.splice(i, 1);
}
export function clearKnowledge() { if (state) state.knowledge.length = 0; }
export function trimKnowledge(max) {
  if (!state) return;
  const k = state.knowledge;
  if (k.length > max) k.splice(0, k.length - max);
}
