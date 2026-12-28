"""Run real ONNX inference and verify GIS artifacts in a temporary workspace."""
import argparse
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from shapely.geometry import shape

from app.coordinates import transform
from app.raster_core import describe, opened

ROOT = Path(__file__).resolve().parents[1]


def run(image, x, y, work):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.store import get_store
    assert 'onnxruntime' not in sys.modules
    descriptor = describe(image, 'Test RGB')
    store = get_store()
    store.save_raster(descriptor, image)
    with TestClient(app) as client:
        path = '/v1/projects/' + client.post('/v1/projects', json={'name':'Test'}).json()['id']
        source = {'kind':'raster', 'id':descriptor.id, 'version':descriptor.version}
        layer = client.post(path+'/layers', json={'name':'Test RGB','resource':source}).json()['layers'][0]
        body = {'tool_id':'ai.slimsam.segment', 'action':'open', 'layer_id':layer['id'], 'version':source['version']}
        def post(**update):
            return client.post(path+'/tool-panel', json={**body, **update})

        assert '<canvas' in post().json()['html']
        assert post(version='obsolete').status_code == 409
        assert post(layer_id='absent').status_code == 404
        other = client.post('/v1/projects', json={'name': 'Empty'}).json()['id']
        assert client.post('/v1/projects/'+other+'/tool-panel', json=body).status_code == 404
        assert post(tool_id='raster.ndvi').status_code == 404
        assert post(action='preview', params={'source':source}).status_code == 422
        assert post(action='preview', params={'negative':[[0,0]]}).status_code == 422
        assert post(action='image').json()['image'].startswith('data:image/png')
        assert 'onnxruntime' not in sys.modules
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            response = post(action='preview', params={'positive':[[x,y]]})
            timings.append(round(time.perf_counter()-start, 3))
            assert response.status_code == 200, response.text[:300]
            preview = response.json()
        assert len(client.get(path).json()['layers']) == 1
        assert not client.get(path+'/tasks').json()['tasks']
        rgba = Image.open(BytesIO(base64.b64decode(preview['overlay'].split(',')[1])))
        expected = np.asarray(rgba)[:, :, 3] > 0
        assert expected[y, x] and int(expected.sum()) == preview['selected_pixels']
        results = []
        for output in ('segment', 'mask'):
            task = {'tool_id':'ai.slimsam.'+output, 'input':preview['input']}
            preflight = client.post(path+'/tasks/preflight', json=task).json()
            assert preflight['valid'], preflight
            response = client.post(path+'/tasks', json={**task,'request_key':output,'output_name':output})
            assert 'id' in response.json(), response.text[:300]
            done = client.get(path+'/tasks/'+response.json()['id']+'/wait?timeout=50').json()
            assert done['status'] == 'succeeded' and done['output_layer_id'], done
            result = client.get('/v1/artifacts/'+done['artifact_id']).json()
            assert result['metadata']['preview_digest'] == preview['input']['preview_digest']
            # Artifact IDs can refer to either vector or raster data.
            published = next(item for item in client.get(path).json()['layers'] if item['id']==done['output_layer_id'])
            layer_image = post(action='image', layer_id=published['id'], version=published['resource']['version'])
            assert layer_image.status_code == (200 if output=='mask' else 422)
            results.append(result)
        vector, mask = results
        with opened(store.get_raster(mask['raster']['id'])[1]) as ds:
            assert list(ds.transform)[:6] == descriptor.transform
            values = ds.read(1, masked=True).filled(0)
            project = Transformer.from_crs(4326, ds.crs, always_xy=True).transform
            geoms = [transform(project, shape(f['geometry'])) for f in vector['features']]
            restored = rasterize(geoms, out_shape=ds.shape, transform=ds.transform)
            assert not np.count_nonzero(expected != values)
            assert not np.count_nonzero(expected != restored)
        print(json.dumps(dict(preview_seconds=timings, regions=len(geoms), pixels=int(expected.sum()),
                              mask_differences=0, vector_differences=0)))
    # Reopen the same workspace in a new process without loading the extension.
    code = """
from fastapi.testclient import TestClient
from app.main import app
import sys
with TestClient(app) as client:
    assert not any(t['id'].startswith('ai.slimsam.') for t in client.get('/v1/tools').json()['tools'])
    path = sys.argv[1]
    layers = client.get(path).json()['layers']
    assert len(layers) == 3
    contents = [client.get(path+'/layers/'+layer['id']+'/content').json() for layer in layers]
    assert sorted(c['kind'] for c in contents) == ['raster','raster','vector']
    for c in contents:
        if c['kind']=='raster': assert client.get(c['download_url']).status_code==200
        else: assert c['geojson']['features']
    assert 'onnxruntime' not in sys.modules
"""
    for enabled in (False, True):
        env = {**os.environ, 'GEOSPACE_PLUGIN_DIRS':str(ROOT) if enabled else '',
               'GEOSPACE_DISABLED_MODULES':'ai.slimsam' if enabled else '', 'GEOSPACE_SLIMSAM_HOME':str(work/'empty')}
        subprocess.run([sys.executable, '-c', code, path], check=True, env=env, timeout=30)
    print('已验证无插件和停用插件时可重新读取全部结果。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tiff', type=Path)
    parser.add_argument('x', type=int)
    parser.add_argument('y', type=int)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        os.environ.update(GEOSPACE_STATE_DIR=tmp, GEOSPACE_PLUGIN_DIRS=str(ROOT), GEOSPACE_DISABLED_MODULES='')
        run(args.tiff.read_bytes(), args.x, args.y, Path(tmp))
