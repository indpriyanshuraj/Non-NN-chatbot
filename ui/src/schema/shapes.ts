// aira · src/schema/shapes.ts
// The shapes we trust storage to return. Defined once, used twice: at runtime on
// read (below), and — from Phase 6 — exported to JSON Schema to validate the
// plugin catalogs at build time.
//
// These are LOOSE objects on purpose. The project's storage rule is that readers
// tolerate missing fields and ignore unknown ones, so a schema that stripped
// unknown keys would silently rewrite data. Loose means "check what we know,
// carry everything else through untouched".

import * as v from 'valibot';

const id = v.string();
const when = v.number();
const nullish = (s: any) => v.optional(v.nullable(s));

export const AttachmentSchema = v.looseObject({
  id: v.optional(id),
  name: v.optional(v.string()),
  type: v.optional(v.string()),
  size: v.optional(v.number()),
});

export const MessageSchema = v.looseObject({
  id,
  role: v.union([v.literal('user'), v.literal('bot'), v.literal('tool')]),
  content: v.string(),
  ts: when,
  parentId: nullish(id),
  attachments: v.optional(v.array(AttachmentSchema)),
});

export const ChatSchema = v.looseObject({
  id,
  title: v.string(),
  messages: v.array(MessageSchema),
  createdAt: when,
  updatedAt: when,
  workspaceId: nullish(id),
  projectId: nullish(id),
  groupId: nullish(id),
  parentId: nullish(id),
});

export const KnowledgeSchema = v.looseObject({
  id,
  name: v.string(),
  type: v.optional(v.string()),
  text: v.optional(v.string()),
  size: v.optional(v.number()),
  addedAt: v.optional(when),
});

export const ProjectSchema = v.looseObject({
  id,
  name: v.string(),
  instructions: v.optional(v.string()),
  memory: v.optional(v.array(v.unknown())),
  knowledge: v.optional(v.array(KnowledgeSchema)),
});

export const WorkspaceSchema = v.looseObject({
  id,
  name: v.string(),
  instructions: v.optional(v.string()),
  memory: v.optional(v.array(v.unknown())),
  knowledge: v.optional(v.array(KnowledgeSchema)),
  projects: v.optional(v.array(ProjectSchema)),
  groupId: nullish(id),
});

export const SettingsSchema = v.looseObject({
  maxFileMB: v.optional(v.number()),
  keepDrafts: v.optional(v.boolean()),
  toolsUnlockLevel: v.optional(v.number()),
  apiBase: v.optional(v.string()),
  preset: v.optional(v.nullable(v.string())),
  theme: v.optional(v.string()),
  locale: v.optional(v.string()),
});

/** One profile's stored document — the whole of a user's state. */
export const ProfileDocSchema = v.looseObject({
  chats: v.array(ChatSchema),
  workspaces: v.array(WorkspaceSchema),
  activeChatId: nullish(id),
  activeWorkspaceId: nullish(id),
  activeProjectId: nullish(id),
  groups: v.optional(v.array(v.unknown())),
  workspaceGroups: v.optional(v.array(v.unknown())),
  memory: v.optional(v.array(v.unknown())),
  settings: v.optional(SettingsSchema),
  replyCount: v.optional(v.number()),
});

/** The at-rest envelope a locked profile writes instead of plaintext. */
export const EncryptedDocSchema = v.looseObject({
  enc: v.literal(1),
  iv: v.string(),
  ct: v.string(),
});

export const isEncryptedShape = (doc: any) => v.is(EncryptedDocSchema, doc);

export const SCHEMAS = {
  profileDoc: ProfileDocSchema,
  chat: ChatSchema,
  message: MessageSchema,
  workspace: WorkspaceSchema,
  settings: SettingsSchema,
} as const;
export type ShapeName = keyof typeof SCHEMAS;
