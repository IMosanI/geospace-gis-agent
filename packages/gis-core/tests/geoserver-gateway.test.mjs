import test from 'node:test';
import assert from 'node:assert/strict';
import { validateCall } from '../src/gateway.mjs';

const base = '/v1/projects/project-one/geoserver/connections';
test('GeoServer gateway exposes only scoped connection and declared publishing actions', () => {
  for (const path of [base, base + '/connection-one/workspaces']) assert.doesNotThrow(() => validateCall({ path }));
  for (const path of [base, ...['reconnect', 'disconnect', 'workspaces', 'catalog', 'publish-shapefile', 'publish-postgis', 'remove-layer', 'map-layers', 'wms-info'].map(action => base + '/connection-one/' + action)]) {
    assert.doesNotThrow(() => validateCall({ method: 'POST', path, body: {} }));
  }
});

test('GeoServer gateway blocks arbitrary URL, REST passthrough, unknown action and unsupported verbs', () => {
  for (const path of [
    'https://maps.example/geoserver/rest/workspaces', '//maps.example/geoserver',
    '/v1/geoserver/connections', base + '/connection-one/rest/workspaces', base + '/connection-one/publish',
    base + '/connection-one/delete-store', base + '/connection-one/unknown',
    base + '/connection-one/catalog?url=https://other.example', base + '/connection-one/catalog#fragment',
    base + '/../../other/geoserver/connections', base + '/connection%2Fother/catalog', base + '/connection\\other/catalog',
  ]) assert.throws(() => validateCall({ method: 'POST', path, body: {} }), path);
  for (const method of ['GET', 'PUT', 'PATCH', 'DELETE']) assert.throws(() => validateCall({ method, path: base + '/connection-one/remove-layer' }));
  assert.throws(() => validateCall({ path: base, url: 'https://other.example' }));
});
