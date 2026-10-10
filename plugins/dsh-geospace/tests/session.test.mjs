import test from 'node:test';
import assert from 'node:assert/strict';
import { submitGisPrompt } from '../src/session.mjs';
function fixture(receipt = { ok: true }) {
  const calls = [];
  const ctx = {
    sessions: {
      refresh: async () => calls.push('refresh'),
      list: { getSnapshot: () => ({ ids: ['existing'] }) },
      create: async ({ cwd }) => { calls.push(['create', cwd]); return 'new'; },
      using: async (id, options, callback) => { calls.push(['using', id]); await callback({ binding: { session: {
        beginSubmission: () => ({ requestId: 'request', abandon: () => calls.push('abandon') }),
        prompt: async (...args) => { calls.push(['prompt', ...args]); if (receipt instanceof Error) throw receipt; return receipt; },
      } } }); },
    },
    uiWorkspace: { openSession: id => calls.push(['open', id]) },
  };
  const args = { savedId: 'existing', cwd: '/isolated/project', text: '学校周围1千米缓冲区', signal: new AbortController().signal,
    remember: id => calls.push(['remember', id]), bind: async id => calls.push(['bind', id]) };
  return { ctx, args, calls };
}
test('public session submission refreshes catalog, binds project and stays in place after acceptance', async () => {
  const f = fixture(); await submitGisPrompt(f.ctx, f.args);
  assert.equal(f.calls[0], 'refresh'); assert.ok(!f.calls.some(v => v[0] === 'create'));
  const prompt = f.calls.find(v => v[0] === 'prompt');
  assert.deepEqual(prompt[1], [{ type: 'text', text: f.args.text }]);
  assert.equal(prompt[4], 'request'); assert.equal(f.calls.some(v=>v[0]==='open'),false);
});
test('deleted remembered session is replaced in isolated GIS workspace', async () => {
  const f = fixture(); f.args.savedId = 'deleted'; await submitGisPrompt(f.ctx, f.args);
  assert.ok(f.calls.some(v => v[0] === 'create' && v[1] === f.args.cwd));
  assert.ok(f.calls.some(v => v[0] === 'bind' && v[1] === 'new'));
});
test('rejected and thrown prompts retire the echo and keep GIS errors visible', async () => {
  for (const error of [{ ok: false, error: { message: 'model unavailable' } }, new Error('transport failed')]) {
    const f = fixture(error); await assert.rejects(submitGisPrompt(f.ctx, f.args));
    assert.ok(f.calls.includes('abandon')); assert.ok(!f.calls.some(v => v[0] === 'open'));
  }
});
test('aborted submission does not create or bind a session', async () => {
  const f = fixture(); const abort = new AbortController(); abort.abort(); f.args.signal = abort.signal;
  await assert.rejects(submitGisPrompt(f.ctx, f.args)); assert.equal(f.calls.length, 0);
});

test('opening the full conversation is an explicit action after acceptance',async()=>{const f=fixture();await submitGisPrompt(f.ctx,{...f.args,navigate:true});assert.deepEqual(f.calls.at(-1),['open','existing']);});
