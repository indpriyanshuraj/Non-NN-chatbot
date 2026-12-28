// aira · scripts/validate-catalogs.mjs
// Build-time catalog validation.
//
// A malformed catalog entry is a BUILD failure, not something a user discovers as a
// missing tool. The runtime tolerates a bad entry (the loader skips what it cannot
// use), but the point of catching it here is that it never ships.
//
// The catalogs are TypeScript modules, so they are bundled first and then validated
// in Node — the same approach the rest of the build takes.
import { rolldown } from 'rolldown';
import { mkdir, writeFile, rm } from 'node:fs/promises';
import path from 'node:path';
const root = process.cwd();
const tmp = path.join(root, '.build', 'catalogs.mjs');

/* Everything comes through the bundle — Node cannot import a .ts file, and bundling
   the schemas alongside the catalogs also guarantees they are validated against the
   exact same source the app compiles. */
const entry = `
export { CATALOG, CATEGORIES } from '${root}/src/plugins/tools/catalog.ts';
export { APP_CATALOG, APP_CATEGORIES } from '${root}/src/plugins/catalogs/app.ts';
export * as schema from '${root}/src/schema/catalog.ts';
export * as v from 'valibot';
`;

const b = await rolldown({ input: 'catalogs-entry', cwd: root, platform: 'node', logLevel: 'silent',
  plugins: [{ name: 'entry', resolveId: (id) => (id === 'catalogs-entry' ? '\0catalogs-entry' : null),
              load: (id) => (id === '\0catalogs-entry' ? entry : null) }] });
const { output } = await b.generate({ format: 'esm', codeSplitting: false });
await b.close();

await mkdir(path.dirname(tmp), { recursive: true });
await writeFile(tmp, output.find(o => o.type === 'chunk').code);
const mod = await import(tmp + '?t=' + Date.now());
await rm(tmp, { force: true });

const { v, schema } = mod;
const { ToolManifestSchema, AppManifestSchema, CategorySchema, checkCatalogs } = schema;

const problems = [];
const check = (schema, list, label) => {
  list.forEach((entry, i) => {
    const r = v.safeParse(schema, entry);
    if (!r.success) {
      const first = r.issues[0];
      const at = first && first.path ? first.path.map(p => p.key).join('.') : '';
      problems.push(`${label}[${i}] ${entry && entry.id ? entry.id : '(no id)'}: ${at ? at + ' ' : ''}${first && first.message}`);
    }
  });
};
check(ToolManifestSchema, mod.CATALOG, 'tool');
check(AppManifestSchema, mod.APP_CATALOG, 'app');
check(CategorySchema, mod.CATEGORIES, 'toolCategory');
check(CategorySchema, mod.APP_CATEGORIES, 'appCategory');
problems.push(...checkCatalogs({
  tools: mod.CATALOG, apps: mod.APP_CATALOG,
  toolCategories: mod.CATEGORIES, appCategories: mod.APP_CATEGORIES,
}));

if (problems.length) {
  console.error('catalog validation FAILED:');
  for (const p of problems) console.error('  ✗ ' + p);
  process.exit(1);
}
console.log(`[aira] catalogs valid — ${mod.CATALOG.length} tool entries, ${mod.APP_CATALOG.length} app entries, ` +
  `${mod.CATALOG.reduce((a, e) => a + e.provides.length, 0)} provided functions`);
