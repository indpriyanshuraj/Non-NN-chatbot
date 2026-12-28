// aira · tests/ui/test8.test.ts
// Converted from test8.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test8 (v6/v7): branch matrix + permissions + /help + @popup + refs', () => {
  it('test8', async () => {
// ---- test8 (v6/v7): branch matrix + permissions + /help + @popup + refs ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'file:///scratch/work/aira-backup.html',
    beforeParse(w) {
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(700);
  // first run shows the setup wizard — dismiss it before asserting on the app
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());
  const $ = s => w.document.querySelector(s);
  const visibleTexts = () => [...w.document.querySelectorAll('#msgList .msg')].map(m => m.className.includes('user') ? 'U' : 'B');
  const chatOf = () => w.eval('AIRA.state.chats.find(c => c.id === AIRA.state.activeChatId)');
  async function typeAndSend(text) {
    $('#input').value = text;
    await w.eval('AIRA.send()');
    for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
    await sleep(50);
  }
  async function regen(msgId) {
    w.eval('AIRA.regenerateBotMessage(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + msgId + '"))');
    for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
    await sleep(50);
  }
  ok(w.eval('AIRA.state.chats.length') > 0, 'boot: state ready', 'no chats');
  ok(!!w.eval('AIRA.WordMath'), 'WordMath embedded');

  // ---- /help fix ----
  await typeAndSend('/help');
  const hc = chatOf();
  ok(hc.messages.length >= 2, 'help: user + tool msg exist (no welcome wall)', hc.messages.length);
  ok(w.document.querySelectorAll('#msgList .msg').length >= 2, 'help: tool message RENDERS on path', w.document.querySelectorAll('#msgList .msg').length);
  ok(!!w.document.querySelector('.tool-card'), 'help: tool card visible');

  // ---- T1 simple regenerate ----
  w.eval('AIRA.newChat(true)');
  await typeAndSend('What is 6 times 7?');
  const chat1 = chatOf();
  const botA = chat1.messages.filter(m => m.role === 'bot')[0];
  ok(/42/.test(botA.content), 'T1: correct answer 42', botA.content.slice(0, 80));
  await regen(botA.id);
  const c1 = chatOf();
  ok(c1.messages.length === 3, 'T1: regenerate adds sibling (3 total)', c1.messages.length);
  const regenBot = c1.messages.filter(m => m.role === 'bot').find(m => m.id !== botA.id);
  ok(regenBot.parentId === botA.parentId, 'T1: regenerated is SIBLING of original');
  ok(c1.activeLeafId === regenBot.id, 'T1: active endpoint = regenerated');
  ok(botA.content === c1.messages.find(m => m.id === botA.id).content, 'T1: original answer unchanged');
  ok(visibleTexts().join('') === 'UB', 'T1: renders one path', visibleTexts().join(''));
  ok(/42/.test(regenBot.content), 'T1: deterministic regen still 42');

  // ---- T2 regenerate with future ----
  w.eval('AIRA.newChat(true)');
  await typeAndSend('What is photosynthesis?');
  await typeAndSend('Explain it in one sentence.');
  await typeAndSend('Give me an analogy.');
  const chat2 = chatOf();
  ok(chat2.messages.length === 6, 'T2: 6 linear messages', chat2.messages.length);
  const botB = chat2.messages[3];
  await regen(botB.id);
  const c2 = chatOf();
  ok(c2.messages.length === 7, 'T2: +1 after regen (7)', c2.messages.length);
  const path2 = w.eval('JSON.stringify(AIRA.getActiveConversationPath(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId)).map(m=>m.role))');
  ok(path2 === '["user","bot","user","bot"]', 'T2: active path ends at regenerated answer', path2);
  const analogyU = c2.messages[4];   // user "Give me an analogy." — stayed on ORIGINAL answer's path
  const analogyB = c2.messages[5];
  ok(analogyU.parentId === botB.id, 'T2: analogy question stays child of ORIGINAL answer', analogyU.parentId);
  ok(analogyB.parentId === analogyU.id, 'T2: analogy answer stays in the old future');
  ok(!w.eval('AIRA.getActiveConversationPath(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId))').some(m => m.id === analogyB.id || m.id === analogyU.id), 'T2: old future NOT on active path');
  const regen1 = c2.messages.filter(m => m.role === 'bot' && m.parentId === botB.parentId && m.id !== botB.id)[0];
  const swOut = w.eval('(function(){ var c = AIRA.state.chats.find(x=>x.id===AIRA.state.activeChatId); var r = AIRA.setActiveInlineFrom(c, "' + botB.id + '"); return JSON.stringify({r:r, path:AIRA.getActiveConversationPath(c).map(function(m){return m.role}), leaf:c.activeLeafId}); })()');
  const sw = JSON.parse(swOut);
  ok(sw.r === true && sw.path.length === 6, 'T2d: switching to ORIGINAL answer restores its full future (6)', swOut);

  // ---- T3 edit user message ----
  w.eval('AIRA.newChat(true)');
  await typeAndSend('What is 10 + 5?');
  await typeAndSend('Explain why.');
  const chat3 = chatOf();
  const user1 = chat3.messages[0];
  ok(/15/.test(chat3.messages[1].content), 'T3: original answer 15');
  w.eval('AIRA.startEdit(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + user1.id + '"))');
  ok(!$('#editBanner').hidden, 'T3: edit banner visible');
  $('#input').value = 'What is 10 + 7?';
  await w.eval('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  const c3 = chatOf();
  ok(c3.messages.length === 6, 'T3: 4 original + edited user + new answer = 6', c3.messages.length);
  const users = c3.messages.filter(m => m.role === 'user');
  const editedUser = users[users.length - 1];
  ok(editedUser.parentId === null && editedUser.id !== user1.id, 'T3: edited message is a sibling root', editedUser.parentId);
  ok(/10 \+ 7/.test(editedUser.content) && editedUser.edited === true, 'T3: edited content + marker');
  ok(user1.content === 'What is 10 + 5?', 'T3: ORIGINAL user message unchanged');
  const bots3 = c3.messages.filter(m => m.role === 'bot');
  const newAnswer = bots3[bots3.length - 1];
  ok(newAnswer.parentId === editedUser.id, 'T3: regenerated answer is child of EDITED message');
  ok(/17/.test(newAnswer.content), 'T3: new answer = 17', newAnswer.content.slice(0, 80));
  ok(bots3.length === 3, 'T3: all bot answers preserved (3)');
  const pathE = w.eval('JSON.stringify(AIRA.getActiveConversationPath(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId)).map(m=>m.content||""))');
  ok(pathE.includes('10 + 7') && !pathE.includes('10 + 5'), 'T3: active path shows edited branch');

  // ---- T4 multiple regenerations ----
  w.eval('AIRA.newChat(true)');
  await typeAndSend('Explain recursion briefly.');
  const chat4 = chatOf();
  const b4 = chat4.messages[1];
  for (let i = 0; i < 3; i++) await regen(chatOf().messages.filter(m => m.role === 'bot')[0].id);
  const c4 = chatOf();
  const sibCount = w.eval('AIRA.childrenOf(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages[0].id).length');
  ok(sibCount === 4, 'T4: 4 alternatives after 3 regens', sibCount);
  const navLab = [...w.document.querySelectorAll('.bn-lab')].map(x => x.textContent.trim());
  ok(navLab.includes('4 / 4'), 'T4: nav shows 4/4', navLab.join(','));
  ok(c4.messages.length === 5, 'T4: 5 messages total', c4.messages.length);

  // ---- T5 continue from regenerated ----
  await typeAndSend('what did I just ask you about');
  const c5 = chatOf();
  const lastBot = c5.messages[c5.messages.length - 1];
  ok(/recursion/i.test(lastBot.content), 'T5: context resolved from active branch', lastBot.content.slice(0, 100));
  ok(w.eval('AIRA.getActiveConversationPath(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId))').length === 4, 'T5: active path U,B,U,B = 4');

  // ---- T7 AI delete prevention ----
  const c7 = chatOf();
  const botMsg = c7.messages.find(m => m.role === 'bot');
  const acts = w.eval('JSON.stringify(AIRA.getMessageActions(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + botMsg.id + '")).map(a=>a.label))');
  ok(!/delete/i.test(acts) && !/edit/i.test(acts), 'T7: bot menu has no Delete/Edit', acts);
  ok(/regenerate/i.test(acts), 'T7: bot menu has Regenerate');
  const before7 = c7.messages.length;
  await w.eval('AIRA.deleteUserMessage(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + botMsg.id + '"))');
  await sleep(100);
  ok(chatOf().messages.length === before7, 'T7: direct delete call REJECTED at logic layer');
  const userActs = w.eval('JSON.stringify(AIRA.getMessageActions(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.role==="user")).map(a=>a.label))');
  ok(/delete/i.test(userActs) && /edit/i.test(userActs), 'T7: user menu has Edit + Delete');

  // ---- T8 whole-chat branch ----
  const nChats = w.eval('AIRA.state.chats.length');
  const lastUserMsg = chatOf().messages.filter(m => m.role === 'user')[0];
  w.eval('AIRA.branchFrom(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), "' + lastUserMsg.id + '")');
  ok(w.eval('AIRA.state.chats.length') === nChats + 1, 'T8: branchFrom created a NEW chat');
  ok(chatOf().parentId, 'T8: new chat has parentId');

  // ---- legacy chat compat ----
  w.eval('AIRA.state.chats.push({ id: "legacy1", title: "Legacy", groupId: null, createdAt: Date.now(), updatedAt: Date.now(), messages: [ { id: "lm1", role: "user", content: "hi", ts: Date.now() }, { id: "lm2", role: "bot", content: "hello", ts: Date.now() } ] }); AIRA.state.activeChatId = "legacy1"; AIRA.save();');
  ok(w.eval('AIRA.getActiveConversationPath(AIRA.state.chats.find(c=>c.id==="legacy1"))').length === 2, 'legacy: linear chat renders with NO migration (tolerant reader)');
  await typeAndSend('second question');
  const legAfter = w.eval('AIRA.state.chats.find(c=>c.id==="legacy1")');
  ok(legAfter.messages.length === 4 && legAfter.messages[2].parentId === 'lm2', 'legacy: continued (graph fields written lazily on first write)');

  // ---- v7: @file popup ----
  w.eval('AIRA.newChat(true)');
  w.eval('AIRA.state.knowledge.push({ id: "k1", name: "metals.txt", type: "text", text: "Gold is dense.", size: 40, addedAt: Date.now() }); AIRA.state.knowledge.push({ id: "k2", name: "notes.csv", type: "csv", text: "a,b\\n1,2", size: 30, addedAt: Date.now() }); AIRA.save();');
  $('#input').value = 'what does @';
  await w.eval('AIRA.atInputCheck()');
  await sleep(50);
  ok(!!$('#atPop'), 'AT: popup opens on @');
  const items = [...w.document.querySelectorAll('#atPop .at-item')].map(x => x.querySelector('.at-name').textContent);
  ok(items.includes('metals.txt') && items.includes('notes.csv'), 'AT: lists uploaded files', items.join(','));
  $('#input').value = 'what does @met';
  await w.eval('AIRA.atInputCheck()');
  await sleep(50);
  const items2 = [...w.document.querySelectorAll('#atPop .at-item')].map(x => x.querySelector('.at-name').textContent);
  ok(items2.length === 1 && items2[0] === 'metals.txt', 'AT: filters as you type', items2.join(','));
  w.eval('AIRA.insertAtFile("metals.txt")');
  ok($('#input').value.includes('@metals.txt '), 'AT: selection inserts token', $('#input').value);
  ok(!$('#atPop'), 'AT: popup closes after insert');
  $('#input').value = '';

  // ---- v7: message references ----
  await typeAndSend('What is 9 times 6?');
  const refChat = chatOf();
  const botRef = refChat.messages.filter(m => m.role === 'bot').pop();
  ok(/54/.test(botRef.content), 'REF: base answer 54', botRef.content.slice(0, 60));
  const xid = w.eval('AIRA.msgXid(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + botRef.id + '"))');
  ok(/^[a-z0-9]+-[0-9a-f]{6}$/.test(xid), 'REF: xid format ts-hash', xid);
  // refer button on bot message
  w.eval('AIRA.referMessage(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.id==="' + botRef.id + '"))');
  ok($('#input').value.includes('@»' + xid), 'REF: refer button inserts token', $('#input').value);
  $('#input').value = $('#input').value + ' what does that equal again?';
  await w.eval('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  const refChat2 = chatOf();
  const refAnswer = refChat2.messages.filter(m => m.role === 'bot').pop();
  ok(/54/.test(refAnswer.content), 'REF: engine sees the referenced message content (54)', refAnswer.content.slice(0, 120));
  const refUserMsg = refChat2.messages.filter(m => m.role === 'user').pop();
  ok(/@»/.test(refUserMsg.content), 'REF: sent message keeps token for display');
  await w.eval('AIRA.renderMessages()');
  await sleep(50);
  const chip = w.document.querySelector('.msg-ref');
  ok(!!chip, 'REF: token renders as boxed chip');
  ok(chip && chip.textContent.trim().length > 0 && chip.textContent.length <= 30, 'REF: chip shows first-words label', chip && chip.textContent);
  // user message has refer button too
  ok(w.document.querySelectorAll('.user-quick').length >= 1, 'REF: user messages have refer buttons');
  ok(w.document.querySelectorAll('.bot-quick').length >= 1, 'REF: bot messages have quick row');
    assertClean('test8');
  });
});
