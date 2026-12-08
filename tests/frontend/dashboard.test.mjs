import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, runInContext } from 'node:vm';

// The dashboard is a set of plain scripts sharing globals, loaded in the order index.html lists them.
const web = new URL('../../web/', import.meta.url);
const parts = [...readFileSync(new URL('index.html', web), 'utf8').matchAll(/<script defer src="\/assets\/(js\/[a-z]+\.js)">/g)];
const code = parts.map(([, path]) => readFileSync(new URL(path, web), 'utf8')).join('\n').replace(/\ninitialize\(\);\s*$/, '');

function harness(fetch) {
  const timers = [];
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) elements.set(id, { value: '', addEventListener() {} });
    return elements.get(id);
  };
  const context = createContext({
    fetch, AbortSignal, document: { hidden: true, getElementById: element },
    setInterval(callback) { timers.push(callback); },
  });
  runInContext(code, context);
  return { context, timers };
}

test('requests send the session cookie, never a stored key, and explain non-JSON errors', async () => {
  const { context } = harness(async (_, options) => {
    assert.equal(Object.hasOwn(options.headers, 'X-Operator-Key'), false);
    assert.equal(options.credentials, 'same-origin');
    return { ok: false, status: 502, json: async () => { throw new SyntaxError('Unexpected HTML'); } };
  });
  await assert.rejects(runInContext("api('/api/demo', {})", context), /unexpected response \(HTTP 502\)/);
});

test('hidden tabs do not poll missions, weather, or field records', async () => {
  let count = 0;
  const { context, timers } = harness(async () => { count++; });
  runInContext("config = { mock: false, public: true }; mission = { id: 'live' }; fieldData = {}; user = { role: 'admin' }", context);
  await Promise.all(timers.map(timer => timer()));
  assert.equal(count, 0);
  assert.equal(timers.length, 3);
});

test('signed-out pages do not poll even when visible', async () => {
  let count = 0;
  const { context, timers } = harness(async () => { count++; });
  runInContext("document.hidden = false; config = { mock: true }; mission = { id: 'x', orders: [] }", context);
  await Promise.all(timers.map(timer => timer()));
  assert.equal(count, 0);
});

test('role ranks gate operator and admin features', () => {
  const { context } = harness(async () => ({}));
  const check = (role, needed) => runInContext(`user = { role: '${role}' }; can('${needed}')`, context);
  assert.equal(check('viewer', 'operator'), false);
  assert.equal(check('driver', 'operator'), false);
  assert.equal(check('operator', 'operator'), true);
  assert.equal(check('operator', 'admin'), false);
  assert.equal(check('admin', 'operator'), true);
  assert.equal(runInContext("user = null; can('viewer')", context), false);
});

test('engine labels only count working Gemini as AI', () => {
  const { context } = harness(async () => ({}));
  assert.equal(runInContext("isAi('gemini-2.5-flash via Google ADK')", context), true);
  assert.equal(runInContext("isAi('Rule-based parser (Gemini unavailable)')", context), false);
  assert.equal(runInContext("isAi('Rule-based parser')", context), false);
});
