// aira · tests/engine/test21.test.ts
// Phase 6: repair-or-quarantine on read, and build-time catalog validation.
// Both are pure logic, so they run in the Node project.
import { describe, it } from 'vitest';
import * as v from 'valibot';
import { enforceProfileDoc, docNeedsRepair } from '../../src/schema/enforce.js';
import { ToolManifestSchema, AppManifestSchema, CategorySchema, checkCatalogs } from '../../src/schema/catalog.js';
import { ok, assertClean } from '../helpers/ok.js';

const goodChat = (id: string) => ({ id, title: 't', createdAt: 1, updatedAt: 2, messages: [] });

describe('enforcement + catalog validation (Phase 6)', () => {
  it('test21', async () => {
    /* ================= repair: fill in what is merely missing ================= */
    {
      const doc: any = {
        chats: [{ id: 'c1', messages: [{ role: 'user', content: 'hi' }] }],   // no title/ts, message has no id/ts
        workspaces: [{ id: 'w1' }],                                            // no name
        activeChatId: 'c1', activeWorkspaceId: 'w1',
      };
      const { doc: fixed, report } = enforceProfileDoc(doc);
      const chat = fixed.chats[0];
      ok(typeof chat.title === 'string' && chat.title.length > 0, 'repair: a missing chat title is filled in', chat.title);
      ok(typeof chat.createdAt === 'number' && typeof chat.updatedAt === 'number', 'repair: missing timestamps are filled in');
      const msg = chat.messages[0];
      ok(typeof msg.id === 'string' && msg.id.length > 0, 'repair: a message with no id is GIVEN one, not dropped', msg.id);
      ok(typeof msg.ts === 'number', 'repair: a missing message timestamp is filled in');
      ok(msg.content === 'hi', 'repair: existing content is left alone');
      ok(fixed.workspaces[0].name.length > 0, 'repair: a missing workspace name is filled in');
      ok(report.quarantined.length === 0, 'repair: nothing was quarantined for a merely incomplete document', report.quarantined.length);
      ok(report.repaired.length >= 5, 'repair: every repair is reported', report.repaired.join(','));
    }

    /* ================= quarantine: set aside what is unrecognisable ================= */
    {
      const doc: any = {
        chats: [
          goodChat('ok1'),
          'not a chat',                                                   // not an object
          { title: 'no id', messages: [] },                               // no identity
          { id: 'c4', messages: 'nope' },                                 // messages is not an array
          { id: 'c5', messages: [{ role: 'user', content: 'a' }, { role: 'alien', content: 'b' }, null] },
        ],
        workspaces: [{ id: 'w1', name: 'W' }],
        activeChatId: 'no id', activeWorkspaceId: 'w1',     // points at a chat that gets quarantined
      };
      const { doc: fixed, report } = enforceProfileDoc(doc);
      ok(fixed.chats.length === 2, 'quarantine: only the usable chats survive', fixed.chats.length);
      ok(fixed.chats[0].id === 'ok1' && fixed.chats[1].id === 'c5', 'quarantine: the good chats are kept, in order');
      // 3 unusable chats + the 2 unrecognisable messages inside c5 (one has a bad
      // role, one is null) — the report is one list, because a caller wants a count
      ok(report.quarantined.length === 5, 'quarantine: unusable chats AND messages are set aside', report.quarantined.length);
      ok(fixed.chats[1].messages.length === 1, 'quarantine: an unrecognisable message is set aside', fixed.chats[1].messages.length);
      ok(fixed.chats[1].messages[0].role === 'user', 'quarantine: the valid message in that chat survives');
      ok(fixed.activeChatId === 'ok1', 'quarantine: a dangling activeChatId is re-pointed', fixed.activeChatId);
      ok(report.summary.some(s => /unusable/.test(s)), 'quarantine: the report explains itself in words', report.summary.join(' | '));
      // a chat that survives is NOT re-pointed away from
      {
        const { doc: d2 } = enforceProfileDoc({ chats: [goodChat('k1'), goodChat('k2')], workspaces: [{ id: 'w', name: 'W' }], activeChatId: 'k2', activeWorkspaceId: 'w' });
        ok(d2.activeChatId === 'k2', 'quarantine: a VALID activeChatId is left alone', d2.activeChatId);
      }
    }

    /* ================= it never throws, whatever it is handed ================= */
    {
      const inputs: any[] = [null, undefined, 42, 'text', [], {}, { chats: 'no' }, { chats: [null] }, { workspaces: 'no' }];
      let threw = null;
      for (const input of inputs) {
        try { const { doc } = enforceProfileDoc(input); if (typeof doc !== 'object') threw = 'not an object: ' + JSON.stringify(input); }
        catch (e: any) { threw = String(e && e.message) + ' on ' + JSON.stringify(input); }
      }
      ok(threw === null, 'enforce: no input makes it throw', threw);
      const { doc: emptied } = enforceProfileDoc({ chats: 'no', workspaces: 'no' });
      ok(Array.isArray(emptied.chats) && Array.isArray(emptied.workspaces), 'enforce: a non-array is replaced with an array');
      ok(docNeedsRepair({ chats: 'no' }) === true, 'enforce: docNeedsRepair spots a broken document');
      ok(docNeedsRepair({ chats: [goodChat('x')] }) === false, 'enforce: docNeedsRepair passes a healthy one');
    }

    /* ================= the AI-message invariant ================= */
    {
      const doc: any = {
        chats: [{ id: 'c', title: 't', createdAt: 1, updatedAt: 1, messages: [
          { id: 'm1', role: 'bot', content: 'an answer', ts: 1 },
          { role: 'bot', content: 'an answer with no id', ts: 2 },      // must be KEPT, given an id
        ] }],
        workspaces: [{ id: 'w', name: 'W' }], activeWorkspaceId: 'w',
      };
      const { doc: fixed } = enforceProfileDoc(doc);
      ok(fixed.chats[0].messages.length === 2, 'invariant: no message is dropped merely for lacking an id', fixed.chats[0].messages.length);
      ok(fixed.chats[0].messages.every((m: any) => typeof m.id === 'string'), 'invariant: every surviving message has an id');
    }

    /* ================= catalog validation ================= */
    {
      const validTool = {
        id: 'x', name: 'X', category: 'web', description: 'd', version: '1.0.0', size: 1, license: 'MIT',
        source: 'bundled', provides: [{ id: 'x.do', label: 'Do', tool: 'do_x' }],
      };
      ok(v.safeParse(ToolManifestSchema, validTool).success === true, 'catalog: a valid tool entry passes');
      ok(v.safeParse(ToolManifestSchema, { ...validTool, provides: [] }).success === true, 'catalog: provides may be empty (a placeholder)');
      ok(v.safeParse(ToolManifestSchema, { ...validTool, version: 3 }).success === false, 'catalog: a wrong type is rejected');
      ok(v.safeParse(ToolManifestSchema, { ...validTool, source: 'elsewhere' }).success === false, 'catalog: an unknown source is rejected');
      const missing = v.safeParse(ToolManifestSchema, { id: 'y', name: 'Y' });
      ok(missing.success === false, 'catalog: a missing required field is rejected');
      ok(missing.success === false && missing.issues.length >= 3, 'catalog: every missing field is reported at once', missing.success === false ? missing.issues.length : 0);

      const validApp = { id: 'a', kind: 'theme', name: 'A', category: 'themes', description: 'd', version: '1', size: 1, license: 'MIT', source: 'bundled' };
      ok(v.safeParse(AppManifestSchema, validApp).success === true, 'catalog: a valid app entry passes');
      ok(v.safeParse(AppManifestSchema, { ...validApp, kind: 'widget' }).success === false, 'catalog: an unknown plugin kind is rejected');
      ok(v.safeParse(CategorySchema, { id: 'c', name: 'C', blurb: 'b' }).success === true, 'catalog: a category passes');
    }

    /* ================= cross-entry rules ================= */
    {
      const cats = [{ id: 'web', name: 'W', blurb: 'b' }];
      const base = { id: 'x', name: 'X', category: 'web', description: 'd', version: '1', size: 1, license: 'MIT', source: 'bundled', provides: [{ id: 'p', label: 'L', tool: 't' }] };

      ok(checkCatalogs({ tools: [base], apps: [], toolCategories: cats, appCategories: [] }).length === 0, 'rules: a clean catalog reports nothing');
      ok(checkCatalogs({ tools: [base, { ...base }], apps: [], toolCategories: cats, appCategories: [] }).some(p => /duplicate/.test(p)),
         'rules: a duplicate id is caught');
      ok(checkCatalogs({ tools: [{ ...base, category: 'nope' }], apps: [], toolCategories: cats, appCategories: [] }).some(p => /unknown category/.test(p)),
         'rules: an unknown category is caught');
      ok(checkCatalogs({ tools: [{ ...base, provides: [{ id: 'p', label: 'L' }] }], apps: [], toolCategories: cats, appCategories: [] }).some(p => /no tool name/.test(p)),
         'rules: a provided function with no tool name is caught');
      ok(checkCatalogs({ tools: [], apps: [{ id: 'a', kind: 'theme', name: 'A', category: 'themes', description: 'd', version: '1', size: 1, license: 'M', source: 'bundled' }], toolCategories: [], appCategories: [{ id: 'themes', name: 'T', blurb: 'b' }] })
        .some(p => /must carry a palette/.test(p)), 'rules: a theme with no palette is caught');
      ok(checkCatalogs({ tools: [], apps: [{ id: 'a', kind: 'locale', name: 'A', category: 'languages', description: 'd', version: '1', size: 1, license: 'M', source: 'bundled', placeholder: true }], toolCategories: [], appCategories: [{ id: 'languages', name: 'L', blurb: 'b' }] })
        .length === 0, 'rules: an unpublished placeholder locale is allowed through');
    }

    assertClean('test21');
  });
});
