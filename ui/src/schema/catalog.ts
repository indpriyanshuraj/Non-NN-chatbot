// aira · src/schema/catalog.ts
// Schemas for the two plugin catalogs.
//
// These are used at BUILD time, not at runtime: a malformed catalog entry is a
// build failure rather than something a user discovers as a missing tool. The
// runtime already tolerates a bad entry (the loader skips what it cannot use), but
// the point of catching it here is that it never ships in the first place.

import * as v from 'valibot';

export const ToolProvideSchema = v.looseObject({
  id: v.string(),
  label: v.string(),
  tool: v.string(),
});

export const ToolManifestSchema = v.looseObject({
  id: v.string(),
  name: v.string(),
  category: v.string(),
  description: v.string(),
  version: v.string(),
  size: v.number(),
  license: v.string(),
  source: v.union([v.literal('bundled'), v.literal('remote')]),
  installedByDefault: v.optional(v.boolean()),
  placeholder: v.optional(v.boolean()),
  capabilities: v.optional(v.array(v.string())),
  provides: v.array(ToolProvideSchema),
  tags: v.optional(v.array(v.string())),
  url: v.optional(v.string()),
  sri: v.optional(v.string()),
});

export const AppManifestSchema = v.looseObject({
  id: v.string(),
  kind: v.union([v.literal('theme'), v.literal('locale'), v.literal('library'), v.literal('accessibility')]),
  name: v.string(),
  category: v.string(),
  description: v.string(),
  version: v.string(),
  size: v.number(),
  license: v.string(),
  source: v.union([v.literal('bundled'), v.literal('remote')]),
  installedByDefault: v.optional(v.boolean()),
  placeholder: v.optional(v.boolean()),
  builtIn: v.optional(v.boolean()),
  tags: v.optional(v.array(v.string())),
  theme: v.optional(v.looseObject({ mode: v.union([v.literal('dark'), v.literal('light')]), vars: v.record(v.string(), v.string()) })),
  locale: v.optional(v.looseObject({ code: v.string(), name: v.string(), dir: v.union([v.literal('ltr'), v.literal('rtl')]), strings: v.record(v.string(), v.string()) })),
});

export const CategorySchema = v.looseObject({ id: v.string(), name: v.string(), blurb: v.string() });

/** Cross-entry rules a per-entry schema cannot express. */
export function checkCatalogs(input: { tools: any[]; apps: any[]; toolCategories: any[]; appCategories: any[] }): string[] {
  const problems: string[] = [];
  const ids = new Set<string>();

  for (const t of input.tools) {
    if (ids.has(t.id)) problems.push('duplicate catalog id: ' + t.id);
    ids.add(t.id);
    for (const p of t.provides || []) if (!p.tool) problems.push(t.id + ': a provided function has no tool name');
  }
  const toolCatIds = new Set(input.toolCategories.map(c => c.id));
  for (const t of input.tools) {
    if (!toolCatIds.has(t.category)) problems.push(t.id + ': unknown category "' + t.category + '"');
  }

  for (const a of input.apps) {
    if (ids.has(a.id)) problems.push('duplicate catalog id: ' + a.id);
    ids.add(a.id);
    if (a.kind === 'theme' && !a.theme && !a.placeholder && !a.builtIn) problems.push(a.id + ': a theme must carry a palette');
    if (a.kind === 'locale' && !a.locale && !a.placeholder && !a.builtIn) problems.push(a.id + ': a locale must carry strings');
  }
  const appCatIds = new Set(input.appCategories.map(c => c.id));
  for (const a of input.apps) {
    if (!appCatIds.has(a.category)) problems.push(a.id + ': unknown category "' + a.category + '"');
  }

  return problems;
}
