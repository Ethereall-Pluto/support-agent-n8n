// Tests for the JavaScript inside the n8n Code nodes.
// The code is read straight from the workflow JSON, so the tests check exactly
// what n8n runs. Run with: node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const agent = JSON.parse(readFileSync(new URL('../workflows/support-agent.json', import.meta.url)));
const report = JSON.parse(readFileSync(new URL('../workflows/daily-report.json', import.meta.url)));

const codeOf = (workflow, name) => workflow.nodes.find(n => n.name === name).parameters.jsCode;

// Runs a Code node body the way n8n does: with $input and $('Node') helpers.
function runCode(code, inputItems, nodeOutputs = {}) {
  const $input = { all: () => inputItems, first: () => inputItems[0] };
  const $ = name => {
    const items = nodeOutputs[name];
    return { all: () => items, first: () => items[0] };
  };
  return new Function('$input', '$', code)($input, $);
}

const config = { companyName: 'Test Shop', operatorChatId: '999', sheetId: 'sheet', knowledgeBase: 'kb' };
const update = (chatId, text, from = { first_name: 'Olena' }) =>
  ({ json: { message: { chat: { id: chatId }, from, text }, config } });

test('Config node attaches settings and the knowledge base to every item', () => {
  const out = runCode(codeOf(agent, 'Config'), [{ json: { message: {} } }]);
  assert.equal(out[0].json.config.companyName, 'Svitlo Home');
  assert.match(out[0].json.config.knowledgeBase, /Returns and exchanges/);
});

test('customer question goes to the agent', () => {
  const [item] = runCode(codeOf(agent, 'Route Message'), [update(42, 'How long is delivery?')]);
  assert.equal(item.json.route, 2);
  assert.equal(item.json.chatId, '42');
  assert.equal(item.json.user, 'Olena');
});

test('/start gets the welcome route', () => {
  const [item] = runCode(codeOf(agent, 'Route Message'), [update(42, '/start')]);
  assert.equal(item.json.route, 1);
});

test('operator /reply is routed, other operator chatter is ignored', () => {
  const out = runCode(codeOf(agent, 'Route Message'), [
    update(999, '/reply 42 Your parcel left today'),
    update(999, 'ok, I will take this one'),
  ]);
  assert.equal(out.length, 1);
  assert.equal(out[0].json.route, 0);
});

test('non-text messages are skipped', () => {
  const sticker = { json: { message: { chat: { id: 42 }, from: {}, sticker: {} }, config } };
  assert.deepEqual(runCode(codeOf(agent, 'Route Message'), [sticker]), []);
});

test('/reply is parsed into target chat and text', () => {
  const [item] = runCode(codeOf(agent, 'Parse /reply'), [{ json: { chatId: '999', text: '/reply 42 Hello there\nsecond line' } }]);
  assert.equal(item.json.valid, true);
  assert.equal(item.json.targetChatId, '42');
  assert.equal(item.json.replyText, 'Hello there\nsecond line');
});

test('malformed /reply returns usage help to the operator', () => {
  const [item] = runCode(codeOf(agent, 'Parse /reply'), [{ json: { chatId: '999', text: '/reply hello' } }]);
  assert.equal(item.json.valid, false);
  assert.match(item.json.replyText, /Format/);
});

test('agent answer is merged with the original message', () => {
  const source = [{ json: { chatId: '42', user: 'Olena', text: 'Where is my order?', config } }];
  const agentOut = [{ json: { output: { reply: 'An operator will check.', category: 'order', escalate: true, escalation_reason: 'needs order data' } } }];
  const [item] = runCode(codeOf(agent, 'Collect Answer'), agentOut, { 'Route Message': source });
  assert.equal(item.json.chatId, '42');
  assert.equal(item.json.escalate, true);
  assert.equal(item.json.category, 'order');
  assert.ok(item.json.timestamp);
});

test('daily report counts only today and computes the assistant share', () => {
  const today = new Date().toISOString();
  const rows = [
    { timestamp: today, category: 'delivery', escalated: 'FALSE' },
    { timestamp: today, category: 'delivery', escalated: 'FALSE' },
    { timestamp: today, category: 'order', escalated: 'TRUE' },
    { timestamp: '2020-01-01T10:00:00Z', category: 'returns', escalated: 'FALSE' },
  ].map(json => ({ json }));
  const [out] = runCode(codeOf(report, 'Build Report'), rows, { 'Config (summary)': [{ json: { config } }] });
  assert.match(out.json.text, /Questions: 3/);
  assert.match(out.json.text, /Answered by the assistant: 2 \(67%\)/);
  assert.match(out.json.text, /delivery: 2/);
  assert.equal(out.json.operatorChatId, '999');
});

test('every connection points to an existing node', () => {
  for (const wf of [agent, report]) {
    const names = new Set(wf.nodes.map(n => n.name));
    for (const [from, outputs] of Object.entries(wf.connections)) {
      assert.ok(names.has(from), `unknown source ${from}`);
      for (const branch of Object.values(outputs).flat()) {
        for (const c of branch) assert.ok(names.has(c.node), `unknown target ${c.node}`);
      }
    }
  }
});
