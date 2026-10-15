import test from 'node:test';
import assert from 'node:assert/strict';
import { apply } from '../src/host.mjs';

test('published DSH compiler accepts all eleven tools and exact authenticated routes', () => {
  const tools = [], routes = [], contexts = [], sections = [];
  const ctx = { on(){}, tools: { register: t => tools.push(t) }, connection: { fetch: { register: r => routes.push(r) } }, systemPrompt: { context: c => contexts.push(c), section: s => sections.push(s) }, sessionController: { resolveAgent: () => { throw new Error('not invoked'); } } };
  apply(ctx, { backendUrl: 'http://127.0.0.1:8768' });
  assert.deepEqual(tools.map(t => t.name), ['gis_status','gis_projects','gis_context','gis_source','gis_tools','gis_qgis_tools','gis_model','gis_run','gis_task','gis_import_geojson','gis_result']);
  assert.deepEqual(routes.map(r => r.path), ['/api/geospace/project-package','/api/geospace/engine','/api/geospace/status','/api/geospace/request','/api/geospace/download','/api/geospace/references','/api/geospace/context']);
  assert.deepEqual(routes.map(r=>r.methods),[['GET','POST'],['GET'],['GET'],['POST'],['GET'],['POST'],['POST']]);
  assert.equal(contexts[0].text({}), '');
  assert.equal(contexts[0].text({ scope: {} }), '');
  assert.equal(sections[0].interpolate, false);
});
