import test from 'node:test';
import assert from 'node:assert/strict';
import {validateCall} from '../src/gateway.mjs';
import {createToolCatalog} from '../src/workbench/toolCatalog.mjs';

test('interactive raster panels require an explicit schema marker', () => {
  const [plain, raster] = createToolCatalog([
    {id:'vendor.plain', input_schema:{}},
    {id:'vendor.preview', input_schema:{'x-geospace-panel':'raster'}},
  ]);
  assert.equal(plain.catalog.boxId, 'extensions');
  assert.equal(raster.catalog.boxId, 'imagery');
  assert.equal(raster.catalog.set, '影像分割');
});

test('only the project-scoped POST for previews is exposed', () => {
  const path = '/v1/projects/abc/tool-panel';
  assert.equal(validateCall({method:'POST', path, body:{}}).path, path);
  assert.throws(() => validateCall({path}));
  for (const invalid of ['/v1/tool-panel', path + '/arbitrary', path + '?file=1']) {
    assert.throws(() => validateCall({method:'POST', path:invalid, body:{}}));
  }
});
