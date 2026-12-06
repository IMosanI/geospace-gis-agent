"""Small synthetic rasters verify math and byte-only resource contracts."""
import hashlib
import struct

import numpy as np
import pytest
from pyproj import Geod
from rasterio.io import MemoryFile
from rasterio.transform import from_origin, Affine

from app import raster_core as core


def geotiff(values, *, nodata=-9999, crs="EPSG:4326", transform=None, scales=None, offsets=None):
    values = np.asarray(values)
    if values.ndim == 2:
        values = values[None]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", height=values.shape[1], width=values.shape[2],
                      count=values.shape[0], dtype=values.dtype, crs=crs,
                      transform=transform or from_origin(110, 25, .01, .01), nodata=nodata) as ds:
            ds.write(values)
            if scales is not None:
                ds.scales = scales
            if offsets is not None:
                ds.offsets = offsets
        return mem.read()


def test_descriptor_calibrated_statistics_and_content_identity():
    blob = geotiff(np.array([[0, 10], [-9999, 20]], dtype="int16"), scales=(.1,), offsets=(-1,))
    d = core.describe(blob, "  synthetic  ")
    assert (d.width, d.height, d.count, d.byte_size) == (2, 2, 1, len(blob))
    assert d.name == "synthetic"
    assert d.version == "sha256:" + hashlib.sha256(blob).hexdigest()
    assert d.crs == "EPSG:4326"
    assert d.transform == [.01, 0, 110, 0, -.01, 25]
    assert d.bounds == pytest.approx((110, 24.98, 110.02, 25))
    b = d.bands[0]
    assert (b.dtype, b.valid_count, b.minimum, b.maximum, b.mean) == ("int16", 3, -1, 1, 0)


def test_separate_band_masks_and_override_calibration():
    blob = geotiff(np.array([[[0, -9999], [10, 20]], [[-9999, 30], [40, 50]]], dtype="int16"),
                   scales=(.1, .2), offsets=(-1, 2))
    with core.opened(blob) as ds:
        red, red_valid = core.band_values(ds, 1)
        nir, nir_valid = core.band_values(ds, 2, scale=.01, offset=0)
        np.testing.assert_array_equal(red_valid, [[True, False], [True, True]])
        np.testing.assert_array_equal(nir_valid, [[False, True], [True, True]])
        np.testing.assert_allclose(red[red_valid], [-1, 0, 1])
        np.testing.assert_allclose(nir[nir_valid], [.3, .4, .5])
        with pytest.raises(ValueError):
            core.band_values(ds, 3)


def test_nan_nodata_and_nonfinite_samples_have_json_safe_statistics():
    blob = geotiff(np.array([[np.nan, np.inf], [0, 1]], dtype="float32"), nodata=np.nan)
    d = core.describe(blob, "NaN synthetic")
    assert d.bands[0].nodata is None
    assert d.bands[0].nodata_is_nan is True
    assert d.bands[0].valid_count == 2
    assert d.bands[0].mean == .5


def test_encode_float32_valid_mask_and_nodata_roundtrip():
    values = np.array([[.25, np.nan], [-.75, 1]], dtype="float64")
    valid = np.array([[True, False], [True, True]])
    transform = from_origin(110, 25, .01, .01)
    blob = core.encode(values, valid, transform, "EPSG:4326", ["synthetic index"])
    with core.opened(blob) as ds:
        assert ds.dtypes == ("float32",)
        assert np.isnan(ds.nodata)
        assert ds.descriptions == ("synthetic index",)
        assert ds.transform == transform
        np.testing.assert_array_equal(ds.read(1), [[.25, core.NODATA], [-.75, 1]])
        np.testing.assert_array_equal(~np.ma.getmaskarray(ds.read(1, masked=True)), valid)
    with pytest.raises(ValueError, match="float32"):
        core.encode([[1e100]], [[True]], transform, "EPSG:4326")


@pytest.mark.parametrize("payload", [b"/etc/passwd", b"<VRTDataset/>", b"not a TIFF"])
def test_reader_rejects_paths_and_non_geotiff_bytes(payload):
    with pytest.raises(ValueError, match="GeoTIFF bytes"):
        with core.opened(payload):
            pass


def test_reader_byte_pixel_crs_and_dtype_limits(monkeypatch):
    blob = geotiff(np.ones((2, 2), dtype="uint8"), nodata=255)
    monkeypatch.setattr(core, "MAX_RASTER_BYTES", len(blob)-1)
    with pytest.raises(ValueError):
        with core.opened(blob):
            pass
    monkeypatch.setattr(core, "MAX_RASTER_BYTES", len(blob))
    monkeypatch.setattr(core, "MAX_PIXELS", 3)
    with pytest.raises(ValueError, match="pixel"):
        with core.opened(blob):
            pass
    monkeypatch.setattr(core, "MAX_PIXELS", 100)
    for blob in (geotiff(np.ones((1, 1), dtype="uint8"), nodata=255, crs=None),
                 geotiff(np.ones((1, 1), dtype="complex64"), nodata=None)):
        with pytest.raises(ValueError):
            with core.opened(blob):
                pass


def test_preview_png_dimensions_follow_mercator_extent():
    blob = geotiff(np.array([[1, 2], [3, -9999]], dtype="int16"),
                   transform=from_origin(110, 60, .1, .1))
    d = core.describe(blob, "preview")
    result = core.preview(blob, d)
    assert result[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", result[16:24])
    bounds = core.transform_bounds("EPSG:4326", "EPSG:3857", *d.bounds)
    ratio = (bounds[2]-bounds[0])/(bounds[3]-bounds[1])
    assert width == max(1, round(512*min(1, ratio)))
    assert height == max(1, round(512*min(1, 1/ratio)))
    assert height > width


def test_area_projected_determinant_and_geographic_latitude():
    valid = np.array([[True, False], [True, True]])
    area, method = core.area(valid, Affine(10, 2, 0, 3, -20, 0), "EPSG:3857")
    assert area == 618
    assert method == "projected grid area"
    transform = from_origin(110, 60, .1, .1)
    actual, method = core.area(valid, transform, "EPSG:4326")
    geod = Geod(ellps="WGS84")
    expected = sum(abs(geod.polygon_area_perimeter([110, 110.1, 110.1, 110],
                   [60-row*.1, 60-row*.1, 59.9-row*.1, 59.9-row*.1])[0])*count
                   for row, count in enumerate([1, 2]))
    assert actual == pytest.approx(expected)
    assert method == "WGS84 ellipsoidal pixel area"
    assert core.area(valid, Affine(.1, .01, 110, 0, -.1, 60), "EPSG:4326") == (None, "area unavailable for this grid")


def test_descriptor_rejects_unmapped_and_polar_extents():
    for transform in (from_origin(179.99, 25, .02, .01),
                      from_origin(110, 89, .01, .01)):
        blob = geotiff(np.ones((2, 2), dtype="uint8"), nodata=255, transform=transform)
        with pytest.raises(ValueError, match="extent"):
            core.describe(blob, "invalid extent")


def test_reader_rejects_zero_scale_transform():
    blob = geotiff(np.ones((2, 2), dtype="uint8"), nodata=255,
                   transform=Affine(0, 0, 110, 0, -.01, 25))
    with pytest.raises(ValueError):
        with core.opened(blob):
            pass


def test_negative_9999_is_valid_and_preview_visible():
    blob = core.encode([[-9999.0, -9998.9998]], [[True, True]],
                       from_origin(110, 25, .01, .01), "EPSG:4326")
    with core.opened(blob) as ds:
        values, valid = core.band_values(ds, 1)
        assert valid.all()
        assert values[0, 0] == -9999
    descriptor = core.describe(blob, "valid negative measurements")
    assert descriptor.bands[0].valid_count == 2
    image = core.preview(blob, descriptor)
    import zlib
    position = 8
    chunks = []
    while position < len(image):
        size = struct.unpack(">I", image[position:position+4])[0]
        if image[position+4:position+8] == b"IDAT":
            chunks.append(image[position+8:position+8+size])
        position += 12 + size
    width, height = struct.unpack(">II", image[16:24])
    raw = zlib.decompress(b"".join(chunks))
    rows = np.frombuffer(raw, dtype="uint8").reshape(height, width*4+1)
    assert (rows[:, 4::4] == 255).all()


def tiff_directory(tags, next_offset=0):
    entries = [struct.pack("<HHII", tag, 4, 1, value) for tag, value in tags.items()]
    return struct.pack("<H", len(entries))+b"".join(entries)+struct.pack("<I", next_offset)


@pytest.mark.parametrize("location", ["main", "next", "subifd"])
def test_oversized_compressed_tile_rejected_before_native_decode(monkeypatch, location):
    # Directory-only synthetic metadata never allocates a tile or touches GDAL.
    oversized = {256: 1, 257: 1, 277: 1, 258: 32, 322: 16384, 323: 16384}
    header = b"II*\x00"+struct.pack("<I", 8)
    if location == "main":
        blob = header+tiff_directory(oversized)
    else:
        parent = {256: 1, 257: 1, 277: 1, 258: 8, 273: 8, 279: 1}
        offset = 8+2+(len(parent)+(location=="subifd"))*12+4
        if location == "subifd":
            parent[330] = offset
        blob = header+tiff_directory(parent, next_offset=offset if location=="next" else 0)+tiff_directory(oversized)
    calls = []
    def no_native_decode(*args, **kwargs):
        calls.append(True)
        raise AssertionError("native decoder was reached")
    monkeypatch.setattr(core, "MemoryFile", no_native_decode)
    with pytest.raises(ValueError, match="decoded block"):
        with core.opened(blob):
            pass
    assert calls == []


def test_tiff_block_byte_ceiling_independent_of_pixel_ceiling():
    header = b"II*\x00"+struct.pack("<I", 8)
    blob = header+tiff_directory({256: 1, 257: 1, 277: 16, 258: 64, 322: 512, 323: 512})
    with pytest.raises(ValueError, match="decoded block"):
        core.checked_tiff_blocks(blob)
