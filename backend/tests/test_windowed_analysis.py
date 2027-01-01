"""Window edges, NoData and global statistics must agree with the array algorithms."""
from types import SimpleNamespace

from affine import Affine
import numpy as np
import pytest

from app import large_rasters, windowed_rasters as tiled
from app.density_cost import accumulated, disk_distance
from app.raster_core import opened
from app.raster_grid import Grid, RasterGrid
from app.registry import dispatch
from app.schemas import GeoContext
from test_large_rasters import api
from test_raster_grid import save


def analyze(store, tool, **params):
    record = dispatch('raster.' + tool, params, store, GeoContext())
    body = store.get_artifact(record.artifact_id)[0]
    with opened(store.get_raster(body['raster']['id'])[1], allow_large=True) as ds:
        return ds.read(masked=True), body['metadata']


@pytest.mark.parametrize('tool,options', [
    ('normalize', {'direction': 'negative'}), ('jenks', {'classes': 4, 'sample_size': 100}),
    ('otsu', {}), ('band_subset', {'bands': [2, 1]}), ('pca', {'components': 2}),
    ('kmeans', {'classes': 4}), ('percent_stretch', {}), ('histogram_equalization', {}),
    ('ndvi', {}), ('index', {'index': 'NDWI', 'band_a': 1, 'band_b': 2}),
    ('class_majority', {}),
])
def test_matches_whole_array(isolated_store, monkeypatch, tool, options):
    rng = np.random.default_rng(98)
    x = rng.integers(1, 400, (2, 33, 35))
    if tool == 'class_majority':
        x = (x[:1] > 170).astype(int)
    x[:, :8, :8] = -9999
    x[:, 14:18, 9] = -9999
    x[-1, 19:, 17:19] = -9999
    source = save(isolated_store, x, scale=1 if tool == 'class_majority' else .002)
    expected, meta = analyze(isolated_store, tool, source=source, **options)
    monkeypatch.setattr(tiled, 'TILE', 8)
    monkeypatch.setattr(tiled, 'MAX_PIXELS', 128)
    actual, summary = analyze(isolated_store, tool, source=source, **options)
    assert summary['processing'] == 'windowed'
    np.testing.assert_array_equal(actual.mask, expected.mask)
    np.testing.assert_allclose(actual.compressed(), expected.compressed(), rtol=1e-6, atol=1e-7)
    for key in ('breaks', 'class_counts', 'selected_count', 'otsu_threshold', 'changed_count'):
        if key in meta:
            assert summary[key] == meta[key]


def test_matrix_with_empty_tiles_and_different_local_classes(isolated_store, monkeypatch):
    y, x = np.indices((32, 26))
    a = (x // 8) + 10
    b = (y // 9) + 21
    a[:10, :12] = -9999
    b[20:, 7:14] = -9999
    args = dict(before=save(isolated_store, a), after=save(isolated_store, b))
    expected, _ = analyze(isolated_store, 'change_matrix', **args)
    monkeypatch.setattr(tiled, 'TILE', 8)
    monkeypatch.setattr(tiled, 'MAX_PIXELS', 128)
    actual, meta = analyze(isolated_store, 'change_matrix', **args)
    np.testing.assert_array_equal(actual.mask, expected.mask)
    np.testing.assert_array_equal(actual.compressed(), expected.compressed())
    counts = {(row['from_class'], row['to_class']): row['pixel_count'] for row in meta['report']['rows']}
    for pair, count in counts.items():
        assert count == np.count_nonzero((a == pair[0]) & (b == pair[1]))
    assert sum(counts.values()) == np.count_nonzero((a != -9999) & (b != -9999))


@pytest.mark.parametrize('links,corner,limit', [(4, False, None), (8, False, 200), (8, True, None)])
def test_disk_graph_equivalent(isolated_store, links, corner, limit):
    values = np.random.default_rng(23).uniform(.05, 1.5, (34, 17))
    valid = values > .2
    valid[10:14, 3:13] = False
    valid[0, 0] = valid[-1, -1] = True
    grid = Grid('EPSG:32648', Affine(30, 0, 0, 0, -20, 3000), 17, 34)
    args = values, valid, [0, values.size - 1], grid, links, corner, limit
    np.testing.assert_allclose(disk_distance(isolated_store, *args), accumulated(*args))


def test_grid_and_file_admission_based_on_available_space(api, isolated_store, monkeypatch):
    free = 64 * 1024**3
    monkeypatch.setattr(large_rasters.shutil, 'disk_usage', lambda path: SimpleNamespace(free=free))
    RasterGrid(crs='EPSG:32648', bounds=[500000, 3000000, 570000, 3070000], cell_size=1.)
    tiled.check_space(isolated_store, 70000, 70000)
    path = '/v1/files/uploads'
    request = {'filename': 'original.tif', 'size': 2**30 + 1}
    start = api.post(path, json=request)
    assert start.status_code == 201
    assert api.delete(path + '/' + start.json()['id']).status_code == 200
    free = 200 * 1024**2
    assert api.post(path, json=request).status_code == 507
    with pytest.raises(ValueError, match='磁盘空间'):
        tiled.check_space(isolated_store, 70000, 70000)


def test_desktop_interchange_and_map(isolated_store, monkeypatch, tmp_path):
    from pyproj import CRS
    from app.cartography_engine.models import RasterMapInput
    from app.cartography_engine.raster import image
    from app.qgis_processing.executor import prepare_raster

    source = save(isolated_store, np.arange(600).reshape(30, 20), scale=.5, offset=2)
    descriptor, blob = isolated_store.get_raster(source['id'])
    options = RasterMapInput(source=source)
    with opened(blob) as ds:
        extent = ds.bounds
    args = options, blob, CRS.from_user_input(descriptor.crs), extent
    expected = image(*args)[0]
    monkeypatch.setattr(tiled, 'MAX_PIXELS', 128)
    monkeypatch.setattr(tiled, 'TILE', 8)
    np.testing.assert_allclose(image(*args)[0], expected)
    path = tmp_path / 'handoff.tif'
    prepare_raster(blob, path)
    staged = tiled.stage_external_tiff(isolated_store, tiled.external_tiff(path), 'test', 'generic', [], {})
    try:
        desc, handle = staged.raster
        assert isinstance(handle, tiled.OutputFile)
        with opened(handle, allow_large=True) as ds:
            np.testing.assert_array_equal(ds.read(1), np.arange(600).reshape(30, 20) * .5 + 2)
            assert ds.scales == (1.,)
    finally:
        staged.discard_output()
    assert not handle.path.exists()


def test_arcpy_bridge_trims_aligned_border(isolated_store, monkeypatch):
    import rasterio
    from app.arcpy_engine import bridge
    from app.resource_models import ReprojectInput

    image = np.arange(580).reshape(29, 20)
    source = save(isolated_store, image)
    monkeypatch.setattr(bridge, 'path_for', str)
    monkeypatch.setattr(tiled, 'TILE', 8)

    def project(payload):
        with rasterio.open(payload['template']) as ds:
            profile = dict(ds.profile, width=ds.width+2, height=ds.height+2, dtype='float64',
                           nodata=np.nan, transform=ds.transform @ Affine.translation(-1, -1))
        with rasterio.open(payload['output'], 'w', **profile) as dst:
            dst.write(np.pad(image.astype(float), 1, constant_values=np.nan), 1)
        return {}

    monkeypatch.setattr(bridge, 'invoke', project)
    data = ReprojectInput(source=source, target_crs='EPSG:32650')
    staged = bridge.execute_raster('raster.reproject', data, isolated_store)
    try:
        with opened(staged.raster[1], allow_large=True) as ds:
            np.testing.assert_array_equal(ds.read(1), image)
    finally:
        staged.discard_output()
