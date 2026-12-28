"""Offline unit tests. A deterministic decoder isolates prompt and georeferencing logic."""
from pathlib import Path
import runpy

import numpy as np
import pytest
from pyproj import Transformer
from rasterio import Affine
from rasterio.features import rasterize
from shapely.geometry import shape

from app.coordinates import transform
from app.raster_core import describe, encode, opened, band_values
from app.registry import SourceState

PLUGIN = Path(__file__).resolve().parents[1]
entry = runpy.run_path(str(PLUGIN / 'geospace_plugin.py'))
engine = entry['ENGINE']
Segment = entry['Segment']
ref = {'kind': 'raster', 'id': 'example'}


@pytest.mark.parametrize('invalid', [
    {}, {'negative': [[1, 1]]}, {'box': [10, 10, 1, 1]}, {'positive': [[True, 1]]},
    {'positive': [[0.9, 1]]}, {'positive': [[1, 1]], 'negative': [[1, 1]]},
    {'positive': [[2, 2]], 'box': [3, 3, 8, 8]}, {'positive': [[1, 1]] * 33},
    {'box': [0, 0, 5, 5], 'window': [0, 0, 1025, 512]},
])
def test_invalid_prompts(invalid):
    with pytest.raises(ValueError):
        Segment(source=ref, **invalid)


class Store:
    matrix = Affine(1.5, 0, -12000000, 0, -2, 4000000)

    def __init__(self):
        data = np.arange(128 * 128).reshape(128, 128)
        valid = np.ones(data.shape, bool)
        valid[24:29, 23:27] = False
        self.blob = encode(data, valid, self.matrix, 'EPSG:3857')
        self.desc = describe(self.blob, 'sample')

    def get_raster(self, rid):
        assert rid == ref['id']
        return self.desc, self.blob


@pytest.mark.parametrize('invalid', [
    {'positive': [[1, 1]], 'bands': [1, 2, 3]}, {'positive': [[1, 1]], 'window': [12, 20, 40, 110]},
    {'positive': [[100, 1]], 'window': [12, 20, 40, 40]}, {'positive': [[25, 25]]},
])
def test_invalid_patch_never_reaches_inference(invalid):
    with pytest.raises(ValueError):
        entry['process'](Segment(source=ref, **invalid), Store(), 'preview')


def test_components_preserve_holes_and_reject_small_or_unmarked_regions():
    pixels = np.zeros((8, 10), bool)
    pixels[0:4, 0:4] = pixels[0:3, 5:8] = pixels[5, 0] = True
    pixels[2, 2] = False
    filtered = engine['components'](pixels, 2, [(1, 2), (0, 5)])
    assert filtered.sum() == 15 and not filtered[2, 2]
    assert engine['components'](pixels, 2, []).sum() == 24


def test_patch_output_agrees_with_preview_and_vector_roundtrip(monkeypatch):
    class Decoder:
        def run(self, names, feeds):
            np.testing.assert_array_equal(feeds['input_labels'], [[[1, 0, 2, 3]]])
            np.testing.assert_allclose(feeds['input_points'], [[[[160, 160], [640, 320], [32, 32], [960, 480]]]])
            masks = np.full((1, 1, 3, 256, 256), -3, dtype='float32')
            masks[0, 0, 0] = 3
            masks[0, 0, 1, :100, :110] = 3
            return np.array([[[.99, .8, .5]]]), masks

    env = engine['predict'].__globals__
    monkeypatch.setitem(env, 'sessions', lambda: (None, Decoder()))
    monkeypatch.setitem(env, 'encode', lambda encoder, rgb, size: {})
    store = Store()
    data = Segment(source=ref, window=[8, 10, 64, 32], positive=[[10, 10]], negative=[[40, 20]], box=[2, 2, 60, 30])
    preview = entry['process'](data, store, 'preview')
    assert preview['candidate'] == 2  # the high scoring first mask includes a negative point
    approved = Segment.model_validate(preview['input'])
    vector, mask = entry['module_definition']().registrations
    state = mask.preflight(approved, {'source': SourceState(store.desc)})
    result = mask.handler(approved, store)
    feature_collection, _ = vector.handler(approved, store)
    with opened(result.raster[1]) as ds:
        assert ds.transform == store.matrix @ Affine.translation(8, 10)
        assert state.descriptor.transform == list(ds.transform)[:6]
        assert ds.shape == (32, 64) and ds.crs.to_epsg() == 3857
        values, valid = band_values(ds, 1)
        assert (~valid).sum() == 20 and not valid[15, 16]
        assert values[10, 10] == 1 and values[1, 1] == 0
        assert int(values[valid].sum()) == preview['selected_pixels']
        project = Transformer.from_crs(4326, ds.crs, always_xy=True).transform
        geoms = [transform(project, shape(f['geometry'])) for f in feature_collection['features']]
        restored = rasterize(geoms, out_shape=ds.shape, transform=ds.transform)
        np.testing.assert_array_equal(restored, valid & (values == 1))
    with pytest.raises(ValueError, match='预览'):
        mask.handler(approved.model_copy(update={'preview_digest': 'f' * 64}), store)


def test_no_download_when_missing_models(tmp_path, monkeypatch):
    monkeypatch.setitem(engine['setup'], 'HOME', tmp_path)
    with pytest.raises(ValueError, match='setup_slimsam'):
        engine['sessions']()
    assert not list(tmp_path.iterdir())
