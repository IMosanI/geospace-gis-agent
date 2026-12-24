"""Preserve QA classes in copies and reject ambiguous true-color inference."""
import base64
from types import SimpleNamespace

from fastapi.testclient import TestClient
import numpy as np
import pytest
from rasterio.enums import ColorInterp
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.band_roles import spectral_info
from app.file_api import ImportProjection
from app.import_projection import warp
from app.main import app
from app.raster_display import source_display


def _tiff(data, descriptions=None, colors=None, tags=None):
    with MemoryFile() as mem:
        _, height, width = data.shape
        with mem.open(driver='GTiff', width=width, height=height, count=data.shape[0],
                      dtype=data.dtype, crs='EPSG:32650', transform=from_origin(333000, 2860000, 20, 20)) as ds:
            ds.write(data)
            if descriptions:
                ds.descriptions = descriptions
            if colors:
                ds.colorinterp = colors
            if tags:
                ds.update_tags(**tags)
        return mem.read()


def _cells():
    y, x = np.indices((24, 30))
    return np.stack([(17*x+3*y) % 59, (x*x+7*y) % 41, np.where((x+y) % 2, 4, 6)]).astype('uint16')


def _project(data, filename, method=None):
    request = ImportProjection(target_crs='EPSG:32650', resolution=27, resampling=method)
    with MemoryFile(data) as src, MemoryFile() as dst:
        with src.open() as ds:
            info = spectral_info(ds, filename)
            original = SimpleNamespace(name=filename, crs=ds.crs, provenance={'spectral': info})
        methods = warp(src.name, dst.name, original, request)
        with dst.open() as out:
            return info, methods, out.read(masked=True)


@pytest.mark.parametrize('filename, tags, method', [
    ('SCL.tif', {}, None),
    ('LC09_20251121_QA_PIXEL.TIF', {}, 'cubic'),
    ('renamed.tif', {'BAND_NAME': 'Scene Classification'}, None),
])
def test_categorical_asset_keeps_codes(filename, tags, method):
    info, methods, values = _project(_tiff(_cells()[2:], tags=tags), filename, method)
    assert info['mask_indices'] == [1]
    assert methods == ['nearest']
    assert set(np.unique(values[0].compressed())) == {4, 6}


@pytest.mark.parametrize('method, science', [(None, 'bilinear'), ('cubic', 'cubic'), ('nearest', 'nearest')])
def test_science_and_mask_have_independent_resampling(method, science):
    data = _tiff(_cells(), ('Green', 'SWIR 1', 'QA60'),
                 (ColorInterp.gray, ColorInterp.undefined, ColorInterp.blue))
    info, methods, values = _project(data, 'science_and_mask.tif', method)
    assert info['mask_indices'] == [3]
    assert info['roles']['green'] == 1 and info['roles']['swir1'] == 2
    assert 3 not in info['available']
    assert methods == [science, science, 'nearest']
    assert set(np.unique(values[2].compressed())) == {4, 6}
    for signal in values[:2]:
        sample = signal.compressed()
        assert bool(np.any(np.abs(sample - np.rint(sample)) > 1e-7)) == (science != 'nearest')


def test_duplicate_color_labels_dont_override_preview_or_produce_a_true_color_preset():
    data = _tiff(_cells()[[0, 1, 0, 2]], ('B04', 'B03', 'B02', 'second red'),
                 (ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.red))
    with MemoryFile(data) as mem, mem.open() as ds:
        assert ds.colorinterp.count(ColorInterp.red) == 2
        info = spectral_info(ds, 'Sentinel-2.tif', thumbnails=True)
        assert info['recognized'] is False and info['warning']
        assert 'red' not in info['roles']
        assert all('red' not in template for template in info['templates'].values())
        assert info['rgb'] == [1, 2, 3]  # fallback preview, not the mislabeled preset
        historic = {'rgb': [4, 2, 3], 'available': [1, 2, 3, 4], 'recognized': True}
        display, _, _ = source_display(ds, 'source', historic)
        assert (display.red, display.green, display.blue) == (1, 2, 3)


@pytest.mark.parametrize('managed', [False, True])
def test_file_import_reports_methods_for_projected_geotiff(managed):
    source = _tiff(_cells(), ('Green', 'SWIR 1', 'QA60'))
    blob = base64.b64encode(source).decode()
    filename = 'image_stack.tif'
    request = {'target_crs': 'EPSG:32650', 'resolution': 27}
    with TestClient(app) as client:
        if managed:
            session = client.post('/v1/files/uploads', json={'filename': filename, 'size': len(source)})
            assert session.is_success, session.text
            path = '/v1/files/uploads/' + session.json()['id']
            chunk = client.post(path + '/chunks', json={'offset': 0, 'content_base64': blob})
            assert chunk.is_success, chunk.text
            response = client.post(path + '/finalize', json=request)
        else:
            response = client.post('/v1/files/import', json={
                **request, 'filename': filename, 'content_base64': blob,
            })
        assert response.is_success, response.text
        result = response.json()['descriptor']
        provenance = result['provenance']
        assert provenance['resampling'] == 'mixed'
        assert provenance['resampling_by_band'] == ['bilinear', 'bilinear', 'nearest']
        fetched = client.get('/v1/rasters/' + result['id'] + '/download.tif')
        assert fetched.is_success, fetched.text
        with MemoryFile(fetched.content) as mem, mem.open() as projected:
            assert projected.res == (27, 27)
            assert set(np.unique(projected.read(3, masked=True).compressed())) == {4, 6}


def test_stateless_reprojection_checks_selected_qa_bands_only():
    source = _tiff(_cells(), ('Green', 'SWIR 1', 'QA60'))
    params = {
        'upload': {'filename': 'scene.tif', 'content_base64': base64.b64encode(source).decode()},
        'format': 'gtiff', 'target_crs': 'EPSG:3857', 'resampling': 'bilinear',
    }
    with TestClient(app) as client:
        for selection in ({}, {'bands': [3]}, {'bands': [3, 1]}):
            rejected = client.post('/v1/files/convert', json={**params, **selection})
            assert rejected.status_code == 422 and 'nearest' in rejected.text
        projected = client.post('/v1/files/convert', json={**params, 'bands': [2, 1]})
        assert projected.status_code == 200, projected.text
        with MemoryFile(projected.content) as mem, mem.open() as ds:
            values = ds.read(masked=True).compressed()
            assert ds.count == 2 and np.any(values != np.rint(values))
