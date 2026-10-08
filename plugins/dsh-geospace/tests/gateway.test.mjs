import test from 'node:test';
import assert from 'node:assert/strict';
import { backendOrigin, validateCall } from '../src/gateway.mjs';

test('fixed local backend origin cannot contain credentials, paths or remote URLs', () => {
  assert.equal(backendOrigin(), 'http://127.0.0.1:8768');
  assert.equal(backendOrigin('http://localhost:8000/'), 'http://localhost:8000');
  for (const value of ['https://example.com', 'http://127.0.0.1:8768/path', 'http://name:secret@localhost:8768', 'http://127.0.0.1:8768/?key=x']) assert.throws(() => backendOrigin(value));
});
test('proxy accepts only explicit GIS operations and validated queries', () => {
  assert.equal(validateCall({ method: 'POST', path: '/v1/projects/abc/tasks', body: { tool_id: 'vector.buffer' } }).method, 'POST');
  assert.equal(validateCall({ path: '/v1/projects/abc/tasks/def/events?after=3' }).path.endsWith('after=3'), true);
  assert.equal(validateCall({ path: '/v1/rasters/abc/preview.png?band=2' }).method, 'GET');
  for (const path of ['https://example.com', '//example.com', '/v1/projects/../tools', '/v1/projects/%2e%2e', '/v1/runs', '/v1/projects/x/tasks/y/events?token=x', '/v1/projects/x/tasks/y/events?after=1&after=2']) assert.throws(() => validateCall({ path }));
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/runs', body: {} }));
});
test('body/method/query limits preserve cancellation and revision semantics', () => {
  assert.throws(() => validateCall({ method: 'DELETE', path: '/v1/projects/a/layers/b' }));
  assert.equal(validateCall({ method: 'DELETE', path: '/v1/projects/a/layers/b?revision=2' }).method, 'DELETE');
  assert.throws(() => validateCall({ path: '/health', body: {} }));
  assert.throws(() => validateCall({ method: 'POST', path: '/v1/projects', body: { name: 'x'.repeat(6 * 1024 * 1024) } }));
});
