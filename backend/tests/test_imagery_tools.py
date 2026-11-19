import numpy as np
import pytest

from app.imagery_tools import ImageInput, PCAInput, band_plan, classify, principal_components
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
