"""Regressions from the Sentinel-2 Poyang Lake real-data workflow."""
from copy import deepcopy
import base64

from fastapi.testclient import TestClient
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app
from app.project_stac_api import StacPixelImport
from app.raster_core import MAX_RASTER_BYTES, band_values, describe, opened
from app.registry import SourceState
from app.resource_models import StacSearch
from app.spectral_tools import IndexInput, handler, preflight
from app.stac_pixels import StacPixels
from app.stac_resources import StacResources
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore
from generate_browser_raster_goldens import attach, request_for, truth
from test_large_rasters import upload


COG = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/50/R/MT/test/'


def tiff(values, names=(), *, sentinel=False):
    values = np.asarray(values, dtype='uint16')
    if values.ndim == 2:
        values = values[None, :, :]
    count, height, width = values.shape
    with MemoryFile() as mem:
        with mem.open(driver='GTiff', width=width, height=height, count=count, dtype='uint16',
                      crs='EPSG:32650', transform=from_origin(410360, 3268240, 20, 20),
                      nodata=0, tiled=True, blockxsize=128, blockysize=128, compress='deflate') as ds:
            ds.write(values)
            for i, name in enumerate(names, 1):
                ds.set_band_description(i, name)
            if sentinel:
                ds.update_tags(SPACECRAFT_ID='Sentinel-2B')
        return mem.read()


class LocalStac:
    """Transport replay only; the application's catalog and TIFF paths are real."""
    clock = staticmethod(lambda: 0)
    hosts = {'sentinel-cogs.s3.us-west-2.amazonaws.com', 'demo.pygeoapi.io'}

    def __init__(self, asset_key='green', flag=True, url=COG+'B03.tif'):
        self.item = {
            'type': 'Feature', 'id': 'S2B_50RMT_20251121_0_L2A', 'collection': 'sentinel-2-l2a',
            'stac_version': '1.0.0', 'geometry': None,
            'properties': {'datetime': '2025-11-21T02:59:40Z'},
            'assets': {asset_key: {
                'href': url, 'roles': ['data'], 'type': 'image/tiff; application=geotiff; profile=cloud-optimized',
                'eo:bands': [{'common_name': asset_key}],
                'raster:bands': [{'scale': .0001, 'offset': -.1, 'nodata': 0}]}},
        }
        if flag is not None:
            self.item['properties']['earthsearch:boa_offset_applied'] = flag
        self.source = tiff([[1152, 0], [1900, 2000]])

    def get_json(self, url, budget):
        return {'type': 'FeatureCollection', 'features': [self.item], 'links': []}

    def get_binary(self, url, budget, **kwargs):
        return self.source

    def get_range(self, url, budget, start, end, **kwargs):
        part = self.source[start:end+1]
        budget.bytes_left -= len(part)
        return part, len(self.source), '"poyang-local-check"'


@pytest.mark.parametrize('flag,expected_offset', [(True, 0.), (False, -.1), (None, -.1), ('true', -.1)])
def test_earthsearch_boa_offset_already_applied_only_for_boolean_flag(flag, expected_offset):
    http = LocalStac(flag=flag)
    query = StacSearch(bbox=(116.07, 28.99, 116.46, 29.54))
    record = StacResources(http).search(query)['items'][0]
    entry = record['assets'][0]
    assert entry['offset'] == expected_offset
    assert entry['raster_bands'][0]['offset'] == -.1
    assert http.item['assets']['green']['raster:bands'][0]['offset'] == -.1
    request = StacPixelImport(request_key='poyang-calibration', name='BOA green', asset_keys=['green'])
    descriptor, blob = StacPixels(http).fetch(record, request)
    with opened(blob) as source:
        data, valid = band_values(source, 1)
        assert source.scales == (.0001,) and source.offsets == (expected_offset,)
        assert data[0, 0] == pytest.approx(.1152 + expected_offset)
        assert not valid[0, 1]
    info = descriptor.provenance['calibration'][0]
    assert info['offset'] == expected_offset
    if flag is True:
        assert info['declared_offset'] == -.1
        assert info['offset_source'] == 'earthsearch_boa_already_applied'
    else:
        assert 'offset_source' not in info


@pytest.mark.parametrize('endpoint,key,url', [
    ('https://demo.pygeoapi.io', 'green', COG+'B03.tif'),
    ('https://earth-search.aws.element84.com/v1', 'scl', COG+'SCL.tif'),
    ('https://earth-search.aws.element84.com/v1', 'green',
     'https://sentinel-cogs.s3.us-west-2.amazonaws.com/unmodified/B03.tif'),
])
def test_boa_correction_not_inferred_for_other_providers_or_assets(endpoint, key, url):
    http = LocalStac(key, url=url)
    query = StacSearch(endpoint=endpoint, bbox=(116.07, 28.99, 116.46, 29.54))
    record = StacResources(http).search(query)['items'][0]
    assert record['assets'][0]['offset'] == -.1
    _, blob = StacPixels(http).fetch(record, StacPixelImport(request_key='no-correction', name='band', asset_keys=[key]))
    with opened(blob) as source:
        assert source.offsets == (-.1,)
        assert band_values(source, 1)[0][0, 0] == pytest.approx(.0152)


@pytest.mark.parametrize('width,height,count,valid,case', [
    (1025, 1024, 2, False, 'pixel-cap'),
    (915, 917, 5, False, 'cell-cap'),
    (1024, 1024, 4, True, 'at-cap'),
])
def test_mndwi_preflight_and_execution_on_real_managed_tiff(
        isolated_store, width, height, count, valid, case):
    blob = tiff(np.full((count, height, width), 1000, dtype='uint16'))
    with TestClient(app) as client:
        upload_id = upload(client, blob, filename=f'{case}.tif')
        result = client.post(f'/v1/files/uploads/{upload_id}/finalize',
                             json={'name': case})
        assert result.status_code == 201, result.text
        descriptor_json = result.json()['descriptor']
        assert descriptor_json['provenance']['storage'] == 'managed_original_tiff'
        resource = result.json()['resource']
        project = client.post('/v1/projects', json={'name': 'Poyang budget test'}).json()
        added = client.post(f"/v1/projects/{project['id']}/layers", json={'name': case, 'resource': resource})
        assert added.is_success, added.text
        preview = client.post(f"/v1/projects/{project['id']}/tasks/preflight",
                              json={'tool_id': 'raster.index', 'input': {
                                  'source': {'layer': case}, 'index': 'MNDWI', 'band_a': 1, 'band_b': 2}})
        assert preview.is_success, preview.text
        outcome = preview.json()
        assert outcome['valid'], outcome
        actual = client.post('/v1/runs', json={'tool_id':'raster.index','input':{
            'source':resource,'index':'MNDWI','band_a':1,'band_b':2}})
        assert actual.status_code==201,actual.text
        body=isolated_store.get_artifact(actual.json()['artifact_id'])[0]
        assert body['metadata']['valid_count']==width*height
        assert body['metadata']['mean']==0
        if not valid:
            assert body['metadata']['processing']=='windowed'
            _, source = isolated_store.get_raster(resource['id'])
            with pytest.raises(ValueError, match='crop or split'):
                with opened(source):
                    pytest.fail('unbounded array readers must still reject a large raster')


def test_spectral_preflight_permits_windowed_io_above_inline_limit():
    small = describe(tiff([[[3, 4]], [[1, 2]]]), 'small')
    state = SourceState(small.model_copy(update={'byte_size': MAX_RASTER_BYTES + 1}))
    data = IndexInput(source={'kind': 'raster', 'id': small.id}, index='MNDWI', band_a=1, band_b=2)
    assert preflight(data, {'source': state}).descriptor.count==1


@pytest.mark.parametrize('names,sentinel,expected_roles', [
    (('B03', 'B11'), True, ('green', 'swir1')),
    (('green', 'swir16'), False, ('green', 'swir1')),
    ((), False, None),
])
def test_index_expected_roles_are_separate_from_actual_roles_and_warning_is_advisory(
        isolated_store, names, sentinel, expected_roles):
    raw = tiff([[[3, 4]], [[1, 2]]], names, sentinel=sentinel)
    source = describe(raw, 'Poyang source')
    isolated_store.save_raster(source, raw)
    for a, b in ((1, 2), (2, 1)):
        data = IndexInput(source={'kind': 'raster', 'id': source.id}, index='MNDWI', band_a=a, band_b=b)
        assert preflight(data, {'source': SourceState(source)}).descriptor.count == 1
        staged = handler(data, isolated_store)
        md = staged.artifact['metadata']
        assert (md['band_a_role'], md['band_b_role']) == ('green', 'SWIR1')
        if expected_roles:
            assert (md['band_a_expected_role'], md['band_b_expected_role']) == ('green', 'SWIR1')
            assert (md['band_a_actual_role'], md['band_b_actual_role']) == (
                expected_roles if a == 1 else expected_roles[::-1])
        else:
            assert 'band_a_actual_role' not in md and 'band_b_actual_role' not in md
        assert bool(staged.artifact['warnings']) == bool(expected_roles and a == 2)
        if expected_roles and a == 2:
            assert md['band_role_warning'] in staged.artifact['warnings']
        with opened(staged.raster[1]) as source_ds:
            # Reversing bands changes the computed result's sign, not validity.
            assert band_values(source_ds, 1)[0][0, 0] == pytest.approx(.5 if a == 1 else -.5)


def test_browser_publication_adds_source_role_warning_for_older_client(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Poyang browser roles'))
    reference, binding = attach(repo, project.id, tiff([[[3, 4]], [[1, 2]]], ('B03', 'B11'), sentinel=True))
    payload = request_for(reference, binding, index='MNDWI', band_a=2, band_b=1)
    staged, _ = truth(isolated_store, payload)
    metadata = deepcopy(staged.artifact['metadata'])
    for key in ('band_a_expected_role', 'band_b_expected_role', 'band_a_actual_role', 'band_b_actual_role', 'band_role_warning'):
        metadata.pop(key, None)
    metadata['warnings'] = []
    with TestClient(app) as client:
        response = client.post(f'/v1/projects/{project.id}/browser-raster-results',
                               json={**payload, 'metadata': metadata,
                                     'tiff_base64': base64.b64encode(staged.raster[1]).decode()})
        assert response.status_code == 201, response.text
        artifact = isolated_store.get_artifact(response.json()['artifact_id'])[0]
    assert artifact['metadata']['band_a_expected_role'] == 'green'
    assert artifact['metadata']['band_a_actual_role'] == 'swir1'
    assert artifact['metadata']['band_role_warning'] in artifact['warnings']


def test_valid_project_dry_run_warns_before_running_swapped_named_bands(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Poyang dry-run band roles'))
    reference, _ = attach(repo, project.id, tiff([[[3, 4]], [[1, 2]]], ('B03', 'B11'), sentinel=True))
    with TestClient(app) as client:
        for a, b in ((1, 2), (2, 1)):
            result = client.post(f'/v1/projects/{project.id}/tasks/preflight', json={
                'tool_id': 'raster.index', 'input': {'source': reference, 'index': 'MNDWI', 'band_a': a, 'band_b': b}})
            assert result.is_success, result.text
            payload = result.json()
            assert payload['valid'] and payload['issues'] == []
            if a == 1:
                assert not payload.get('warnings')
            else:
                warning, = payload['warnings']
                assert (warning['code'], warning['band_a_expected_role'], warning['band_a_actual_role']) == (
                    'spectral_band_role_mismatch', 'green', 'swir1')


@pytest.mark.parametrize('names, a, b, codes', [
    (('B03', 'B11'), 1, 2, []),
    (('B03', 'B11'), 2, 1, ['spectral_band_role_mismatch']),
    ((), 1, 2, ['spectral_band_role_unknown']),
    (('B11', 'unspecified'), 1, 2, ['spectral_band_role_mismatch', 'spectral_band_role_unknown']),
])
def test_model_and_task_preflight_agree_on_named_missing_and_partial_roles(isolated_store, names, a, b, codes):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='MNDWI role review'))
    ref, binding = attach(repo, project.id, tiff([[[3, 4]], [[1, 2]]], names, sentinel=True))
    root = f'/v1/projects/{project.id}'
    params = {'index': 'MNDWI', 'band_a': a, 'band_b': b}
    graph = {'name': 'MNDWI', 'nodes': [
        {'id': 'image', 'kind': 'input', 'layer_id': binding['layer_id']},
        {'id': 'index', 'kind': 'tool', 'tool_id': 'raster.index', 'parameters': params},
        {'id': 'out', 'kind': 'output'}], 'edges': [
        {'id': 'in', 'source': 'image', 'target': 'index', 'target_port': 'source'},
        {'id': 'result', 'source': 'index', 'target': 'out', 'target_port': 'source'}]}
    with TestClient(app) as client:
        single = client.post(root+'/tasks/preflight', json={
            'tool_id': 'raster.index', 'input': {**params, 'source': ref}}).json()
        check = client.post(root+'/models/validate', json={'graph': graph}).json()
        assert single['valid'] and check['valid'] and not check['issues']
        assert [w['code'] for w in check['warnings']] == codes
        assert check['warnings'] == [dict(w, node_id='index') for w in single.get('warnings', [])]
        assert check['input_review']['expected_inputs'] == {'image': binding['resource']}
        params['band_b'] = 99
        invalid = client.post(root+'/models/validate', json=graph).json()
        assert not invalid['valid'] and 'input_review' not in invalid
