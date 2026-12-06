import numpy as np
import pytest

from app.imagery_tools import ImageInput, PCAInput, band_plan, classify, principal_components
from app.image_enhancement import majority_filter
from app.registry import SourceState, get_registration
from app.raster_core import opened
from app.registry import dispatch
from app.schemas import GeoContext
from test_terrain_spectral import save_raster


def run(store, tool, source, **params):
    record = dispatch(tool, {"source": source, **params}, store, GeoContext())
    assert record.status == "succeeded"
    artifact = store.get_artifact(record.artifact_id)[0]
    descriptor, blob = store.get_raster(artifact["raster"]["id"])
    assert descriptor.provenance["parents"] == record.sources
    with opened(blob) as dataset:
        return dataset.read(masked=True), descriptor, artifact["metadata"]


def test_reorder_preserves_per_band_masks_units_calibration_and_grid(isolated_store):
    source, original = save_raster(isolated_store, [[[-9999, 1, 2]], [[3, 4, -9999]]],
                                   scales=(2, 3), offsets=(1, 2), units=("m", "cm"))
    data, out, _ = run(isolated_store, "raster.band_subset", source, bands=[2, 1])
    np.testing.assert_equal(data.filled(-9999), [[[11, 14, -9999]], [[-9999, 3, 5]]])
    assert [(band.name, band.unit, band.scale, band.offset) for band in out.bands] == [
        ("Band 2", "cm", 1, 0), ("Band 1", "m", 1, 0)]
    assert (out.transform, out.crs) == (original.transform, original.crs)


def test_pca_on_known_line_and_joint_mask(isolated_store):
    source, _ = save_raster(isolated_store, [[[0, 1, 2, 100]], [[0, 2, 4, -9999]]])
    scores, out, meta = run(isolated_store, "raster.pca", source, components=2)
    np.testing.assert_allclose(scores[:, 0, :3], [[-np.sqrt(5), 0, np.sqrt(5)], [0, 0, 0]], atol=1e-6)
    assert scores.mask[:, 0, -1].all()
    assert [band.name for band in out.bands] == ["PC1", "PC2"]
    np.testing.assert_allclose(meta["explained_variance_ratio"], [1, 0], atol=1e-9)
    np.testing.assert_allclose(meta["means"], [1, 2])


def test_clusters_preserve_nodata_and_separate_equal_brightness_spectra(isolated_store):
    source, _ = save_raster(isolated_store, [[[0, 10, 0, 10, 1]], [[10, 0, 10, 0, -9999]]])
    labels, _, meta = run(isolated_store, "raster.kmeans", source, classes=2)
    np.testing.assert_equal(labels.filled(0), [[[1, 2, 1, 2, 0]]])
    assert meta["class_counts"] == [2, 2] and meta["centers"] == [[0, 10], [10, 0]]


def test_sampled_training_labels_every_valid_pixel_reproducibly():
    values = np.arange(11000, dtype=float)[:, None]
    first, details = classify(values, 4, 10)
    second, repeated = classify(values, 4, 10)
    np.testing.assert_equal(first, second)
    assert details == repeated
    assert details["training_count"] == 8192
    assert sum(details["class_counts"]) == len(values)
    distances = abs(values - np.array(details["centers"]).T)
    np.testing.assert_equal(first[:, 0], 1 + distances.argmin(axis=1))


def test_invalid_band_plans_and_degenerate_spectra(isolated_store):
    source, desc = save_raster(isolated_store, np.ones((2, 2, 2)))
    with pytest.raises(ValueError, match="重复"):
        ImageInput(source=source, bands=[1, 1])
    with pytest.raises(ValueError, match="超过"):
        band_plan(ImageInput(source=source, bands=[3]), desc)
    with pytest.raises(ValueError, match="主成分数"):
        band_plan(PCAInput(source=source, components=3), desc)
    with pytest.raises(ValueError, match="光谱变异"):
        principal_components(np.ones((3, 2)), 1)
    with pytest.raises(ValueError, match="不同光谱"):
        classify(np.ones((5, 2)), 3, 10)


@pytest.mark.parametrize("tool,params,expected", [
    ("raster.percent_stretch", {"tail_percent": 25}, [0, 0, 128, 255, 255]),
    ("raster.histogram_equalization", {}, [0, 0, 85, 170, 255]),
])
def test_enhancement_uses_calibrated_samples_and_separate_masks(isolated_store, tool, params, expected):
    source, original = save_raster(isolated_store, [
        [[0, 0, 1, 2, 5, -9999]], [[-9999, 8, 8, 8, 8, 8]]],
        scales=(2, 1), offsets=(3, 0), units=("m", "cm"))
    data, descriptor, meta = run(isolated_store, tool, source, bands=[2, 1], **params)
    np.testing.assert_equal(data.filled(-1), [[[-1, 0, 0, 0, 0, 0]], [[*expected, -1]]])
    assert descriptor.transform == original.transform and descriptor.crs == original.crs
    reg = get_registration(tool)
    planned = reg.preflight(reg.model(source=source, bands=[2, 1], **params),
                            {"source": SourceState(original)}).descriptor
    for desc in (planned, descriptor):
        assert desc.role == "enhanced"
        assert [(b.name, b.unit, b.scale, b.offset) for b in desc.bands] == [
            ("Band 2", None, 1, 0), ("Band 1", None, 1, 0)]
    assert meta["source_bands"] == [2, 1]
    if tool == "raster.percent_stretch":
        assert meta["bands"][1] == {"source_band": 1, "valid_count": 5, "lower": 3, "upper": 7}


@pytest.mark.parametrize("tool", ["raster.percent_stretch", "raster.histogram_equalization"])
def test_empty_band_and_dominant_value(isolated_store, tool):
    source, _ = save_raster(isolated_store, [[[-9999] * 100], [[4] * 99 + [17]]])
    data, _, meta = run(isolated_store, tool, source)
    assert data.mask[0].all() and meta["bands"][0]["valid_count"] == 0
    np.testing.assert_equal(data[1], [[0] * 99 + [255]])


@pytest.mark.parametrize("size", [3, 5, 7])
def test_majority_matches_direct_vote_across_tile_edges(size):
    from collections import Counter

    rng = np.random.default_rng(24)
    classes = rng.choice([-17, 0, 259], size=(132, 130), p=[.32, .21, .47]).astype(float)
    valid = rng.random(classes.shape) > .2
    valid[8:16, 5:13] = False
    values, changed = majority_filter(classes, valid, size)
    expected = np.where(valid, classes, np.nan)
    radius = size // 2
    for y, x in zip(*np.nonzero(valid)):
        area = np.s_[max(0, y-radius):y+radius+1, max(0, x-radius):x+radius+1]
        votes = classes[area][valid[area]]
        label, count = Counter(votes).most_common(1)[0]
        if count * 2 > len(votes):
            expected[y, x] = label
    np.testing.assert_equal(values, expected)
    assert changed == np.count_nonzero(valid & (expected != classes))


def test_class_majority_dispatch_and_integer_validation(isolated_store):
    source, original = save_raster(isolated_store, [
        [[.125] * 3] * 3, [[3,3,3], [3,0,3], [3,3,-9999]]])
    data, out, meta = run(isolated_store, "raster.class_majority", source, band=2)
    np.testing.assert_equal(data.filled(-1), [[[3,3,3],[3,3,3],[3,3,-1]]])
    assert out.role == "classification" and out.transform == original.transform
    assert meta["changed_count"] == 1 and meta["valid_count"] == 8
    for invalid in [.125, 2**24 + 1]:
        with pytest.raises(ValueError, match="整数类别"):
            majority_filter(np.array([[invalid]]), np.ones((1, 1), dtype=bool), 3)


@pytest.mark.parametrize("tool,params", [
    ("raster.class_majority", {"window_size": 4}),
    ("raster.percent_stretch", {"tail_percent": 50}),
    ("raster.histogram_equalization", {"bands": [2, 2]}),
])
def test_new_operation_rejects_invalid_parameters(tool, params):
    with pytest.raises(ValueError):
        get_registration(tool).model(source={"kind": "raster", "id": "ac93b053-f421-4e47-a2ec-c6057d4ca70d"}, **params)
