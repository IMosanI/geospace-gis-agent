"""Resource-based cartography uses real geometries and calibrated GeoTIFF pixels."""

import math

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
from pyproj import Geod
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.cartography_engine.models import RasterMapInput, ThematicInput
from app.data import describe_collection
from app.main import app
from app.raster_core import describe as describe_raster
from app.registry import dispatch
from app.schemas import GeoContext


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def save_vector(store, values=(1, 2, 4, 8, None, 8), *, categories=None):
    features = []
    for index, value in enumerate(values):
        west = 114.1 + index * .01
        properties = {"value": value, "name": "District " + str(index), "denominator": 2}
        if categories is not None:
            properties["category"] = categories[index]
        features.append({"type": "Feature", "id": "district-" + str(index), "properties": properties,
                         "geometry": {"type": "Polygon", "coordinates": [[
                             [west, 22.3], [west + .008, 22.3], [west + .008, 22.308],
                             [west, 22.308], [west, 22.3]]]}})
    collection = {"type": "FeatureCollection", "features": features}
    descriptor = describe_collection("Synthetic districts", collection)
    store.save_dataset(descriptor, collection)
    return {"kind": "dataset", "id": descriptor.id}, descriptor, collection


def save_tiff(store, values, *, grid=None, crs="EPSG:4326", scales=None, offsets=None, nodata=-9999):
    values = np.asarray(values, dtype="float64")
    if values.ndim == 2:
        values = values[None]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=values.shape[2], height=values.shape[1],
                      count=values.shape[0], dtype="float64", crs=crs,
                      transform=grid or from_origin(114.1, 22.31, .005, .005), nodata=nodata) as ds:
            ds.write(values)
            if scales is not None:
                ds.scales = scales
            if offsets is not None:
                ds.offsets = offsets
        blob = mem.read()
    descriptor = describe_raster(blob, "Synthetic image")
    store.save_raster(descriptor, blob)
    return {"kind": "raster", "id": descriptor.id}, descriptor, blob


def map_parameters(**changes):
    # Small English figures keep CI deterministic and avoid host CJK dependencies.
    return {"title": "Synthetic map", "preset": "thumbnail", "dpi": 72,
            "graticule": False, "scalebar": False, "north_arrow": False, **changes}


def run_map(api, tool, source, **parameters):
    response = api.post("/v1/runs", json={"tool_id": tool,
                                         "input": {"source": source, **map_parameters(**parameters)}})
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["status"] == "succeeded"
    artifact = api.get("/v1/artifacts/" + record["artifact_id"]).json()
    assert artifact["type"] == "MapLayout"
    return record, artifact


def assert_no_map_writes(store):
    assert store.list_runs() == []
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM artifact_assets").fetchone()[0] == 0


@pytest.mark.parametrize("changes", [
    {"output": "../map.png"}, {"output": "/tmp/map.png"}, {"output": r"C:\map.png"},
    {"output": "C:map.png"}, {"output": "map\n.png"}, {"output": "map.pdf", "fmt": "png"},
    {"extent": [170, -10, -170, 10]}, {"extent": [-179, -10, 179, 10]},
    {"background": "url(https://example.invalid/a)"}, {"dpi": 600, "figsize": [24, 24]},
    {"dpi": True}, {"dpi": "96"}, {"opacity": True},
    {"extent": [True, 22, 115, 23]}, {"extent": ["114", 22, 115, 23]},
    {"figsize": [4, float("nan")]}, {"figsize": [4, "3"]},
])
def test_models_reject_unsafe_paths_and_unbounded_map_canvas(changes):
    with pytest.raises(ValueError):
        ThematicInput(source={"kind": "dataset", "id": "synthetic"}, **changes)


@pytest.mark.parametrize("changes", [
    {"scheme": "manual", "breaks": []}, {"scheme": "manual", "breaks": [2, 1]},
    {"scheme": "categorical", "field": "value", "normalize_by": "area"},
    {"normalize_by": "area"}, {"size_min": 500, "size_max": 10},
    {"classes": True}, {"classes": "3"},
    {"scheme": "manual", "breaks": [True, 8]},
    {"scheme": "manual", "breaks": [float("nan"), 8]},
    {"scheme": "manual", "breaks": ["2", 8]},
])
def test_models_reject_ambiguous_classification_contract(changes):
    with pytest.raises(ValueError):
        ThematicInput(source={"kind": "dataset", "id": "synthetic"}, **changes)


@pytest.mark.parametrize("changes", [
    {"rgb": [1, 2, 17]}, {"rgb": [1, 2, 3], "categorical": True},
    {"categorical": True, "gamma": 2}, {"categorical": True, "vmin": 0, "vmax": 10},
    {"stretch_pct": [98, 2]}, {"vmin": 0}, {"vmin": 10, "vmax": 0},
    {"band": True}, {"band": "1"}, {"rgb": [True, 2, 3]}, {"rgb": [1, "2", 3]},
    {"rgb": [1, 2, 3.0]}, {"rgb": [1, 2, float("nan")]},
    {"stretch_pct": [True, 98]}, {"stretch_pct": ["2", 98]},
    {"stretch_pct": [2, float("nan")]}, {"gamma": True}, {"gamma": "2"},
])
def test_models_reject_invalid_raster_display_contract(changes):
    with pytest.raises(ValueError):
        RasterMapInput(source={"kind": "raster", "id": "synthetic"}, **changes)



@pytest.mark.parametrize("scheme", [
    "quantile", "equal", "natural_breaks", "fisher_jenks", "std_mean", "percentiles",
    "headtail", "boxplot", "geometric", "pretty", "manual", "categorical",
])
def test_all_twelve_classification_schemes_cover_values_and_keep_null_missing(scheme):
    from app.cartography_engine.classification import classify

    values = [1, 2, 4, 8, None, 8]
    classification = classify(values, scheme, classes=4, breaks=[2, 4, 8] if scheme == "manual" else None)
    indices = np.asarray(classification["indices"])
    assert indices.shape == (6,) and indices[4] == -1
    assert np.all(indices[[0, 1, 2, 3, 5]] >= 0)
    assert np.all(indices[[0, 1, 2, 3, 5]] < classification["actual_classes"])
    assert sum(classification["counts"]) == 5
    assert len(classification["labels"]) == classification["actual_classes"]
    if scheme != "categorical":
        assert classification["bins"][-1] >= 8
        assert np.all(np.diff(classification["bins"]) > 0)


@pytest.mark.parametrize("scheme", ["quantile", "equal", "natural_breaks", "fisher_jenks", "geometric", "pretty"])
def test_constant_values_report_actual_class_count_without_inventing_classes(scheme):
    from app.cartography_engine.classification import classify

    actual = classify([7, None, 7, 7], scheme, classes=9)
    assert actual["actual_classes"] == 1
    assert actual["bins"] == [7] and actual["counts"] == [3]
    np.testing.assert_array_equal(actual["indices"], [0, -1, 0, 0])


def test_manual_break_boundaries_are_inclusive_and_must_cover_maximum():
    from app.cartography_engine.classification import classify

    actual = classify([1, 2, 4, 8, None], "manual", classes=3, breaks=[2, 4, 8])
    np.testing.assert_array_equal(actual["indices"], [0, 0, 1, 2, -1])
    assert actual["counts"] == [2, 1, 1]
    with pytest.raises(ValueError, match="maximum"):
        classify([1, 2, 4, 8], "manual", classes=3, breaks=[2, 4, 7])


@pytest.mark.parametrize("value", [True, "2", "not a number"])
def test_numeric_classification_rejects_boolean_and_text_values(value):
    from app.cartography_engine.classification import classify

    with pytest.raises(ValueError, match="numeric"):
        classify([1, value, 3], "equal", classes=2)


def test_categorical_values_preserve_types_and_null_is_not_a_category():
    from app.cartography_engine.classification import classify

    actual = classify([1, "1", True, None, False, "school", 1], "categorical", classes=4)
    indices = np.asarray(actual["indices"])
    assert actual["actual_classes"] == 5
    assert indices[3] == -1 and indices[0] == indices[6]
    assert len(set(indices[[0, 1, 2, 4, 5]])) == 5
    assert sum(actual["counts"]) == 6
    assert set(actual["category_types"]) == {"number", "string", "boolean"}



@pytest.mark.parametrize("projection", [
    "epsg:999999", "epsg:4978", "+proj=merc", "/tmp/unsafe", "https://example.invalid/crs",
])
def test_projection_rejects_unknown_geocentric_and_arbitrary_specs(projection):
    from app.cartography_engine.projection import choose

    with pytest.raises(ValueError):
        choose(projection, (114.1, 22.3, 114.2, 22.4))


def test_world_spanning_source_bounds_explicitly_require_antimeridian_handling():
    from app.cartography_engine.projection import frame

    with pytest.raises(ValueError, match="antimeridian"):
        frame((-179.9, 10, 179.9, 11))


def test_explicit_vector_extent_really_clips_geometry_before_projection():
    from pyproj import Transformer
    from shapely.geometry import box
    from app.cartography_engine.projection import projected_geometry

    original = box(114.1, 22.3, 114.2, 22.4)
    extent = (114.15, 22.32, 114.18, 22.38)
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    actual = projected_geometry(original, transformer, extent)
    west, south = transformer.transform(extent[0], extent[1])
    east, north = transformer.transform(extent[2], extent[3])
    assert actual.bounds == pytest.approx((west, south, east, north))
    outside = projected_geometry(box(115, 23, 116, 24), transformer, extent)
    assert outside.is_empty



@pytest.mark.parametrize("fmt,media_type", [
    ("png", "image/png"), ("svg", "image/svg+xml"), ("pdf", "application/pdf"), ("jpg", "image/jpeg"),
])
def test_real_vector_export_formats_have_correct_signatures_and_http_assets(api, isolated_store, fmt, media_type):
    from io import BytesIO
    import xml.etree.ElementTree as ET

    source, descriptor, _ = save_vector(isolated_store)
    record, artifact = run_map(api, "map.thematic", source, field="value", scheme="equal",
                               classes=3, fmt=fmt, output="safe-map." + fmt)
    assert record["sources"][0]["id"] == descriptor.id
    assert record["sources"][0]["version"] == descriptor.version
    download = api.get(artifact["download_url"])
    assert download.status_code == 200
    assert download.headers["content-type"].startswith(media_type)
    if fmt in ("png", "jpg"):
        assert download.content.startswith(bytes.fromhex("89504e470d0a1a0a") if fmt == "png" else bytes.fromhex("ffd8"))
        with Image.open(BytesIO(download.content)) as picture:
            assert picture.format == ("PNG" if fmt == "png" else "JPEG")
            assert picture.width >= 200 and picture.height >= 150
            picture.verify()
    elif fmt == "svg":
        assert ET.fromstring(download.content).tag.endswith("svg")
        assert b"<script" not in download.content
    else:
        assert download.content.startswith(b"%PDF-")
    preview = api.get("/v1/artifacts/" + record["artifact_id"] + "/assets/map.png")
    assert preview.status_code == 200 and preview.content.startswith(bytes.fromhex("89504e470d0a1a0a"))
    assert api.get("/v1/artifacts/" + record["artifact_id"] + "/assets/missing.png").status_code == 404


@pytest.mark.parametrize("changes", [
    {"cmap": "../colors"}, {"cmap": "does-not-exist"},
    {"projection": "https://example.invalid/crs"}, {"projection": "epsg:4978"},
    {"projection": "epsg:999999"}, {"scheme": "manual", "breaks": [2, 4, 7]},
])
def test_render_errors_have_no_persisted_run_artifact_or_assets(api, isolated_store, changes):
    source, _, _ = save_vector(isolated_store)
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": source, **map_parameters(field="value", **changes)}})
    assert response.status_code == 422, response.text
    assert_no_map_writes(isolated_store)


@pytest.mark.parametrize("value", [True, "3", "not a number"])
def test_real_numeric_thematic_render_does_not_coerce_bool_or_text(api, isolated_store, value):
    source, _, _ = save_vector(isolated_store, values=(1, value, 8))
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": source, **map_parameters(field="value", scheme="equal")}})
    assert response.status_code == 422, response.text
    assert_no_map_writes(isolated_store)


def test_overlay_sources_are_resolved_with_real_resource_versions(api, isolated_store):
    source, primary, _ = save_vector(isolated_store)
    overlay, boundary, _ = save_vector(isolated_store, values=(10, 20))
    record, artifact = run_map(api, "map.thematic", source, field="value", scheme="equal", overlays=[overlay])
    assert {(s["id"], s["version"]) for s in record["sources"]} == {
        (primary.id, primary.version), (boundary.id, boundary.version)}
    assert artifact["metadata"]["sources"] == record["sources"]


def test_world_spanning_map_source_fails_explicitly_and_without_asset_writes(api, isolated_store):
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"value": 1}, "geometry": {"type": "Point", "coordinates": [179.9, 10]}},
        {"type": "Feature", "properties": {"value": 2}, "geometry": {"type": "Point", "coordinates": [-179.9, 10]}},
    ]}
    descriptor = describe_collection("Crossing synthetic source", collection)
    isolated_store.save_dataset(descriptor, collection)
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": {"kind": "dataset", "id": descriptor.id}, **map_parameters(field="value")}})
    assert response.status_code == 422
    assert "antimeridian" in response.text.lower()
    assert_no_map_writes(isolated_store)


@pytest.mark.parametrize("tool", ["map.thematic", "map.raster"])
def test_cartography_assets_roll_back_if_run_commit_fails(isolated_store, monkeypatch, tool):
    if tool == "map.thematic":
        source, _, _ = save_vector(isolated_store)
        options = {"field": "value", "scheme": "equal"}
    else:
        source, _, _ = save_tiff(isolated_store, [[1, 2], [3, 4]])
        options = {"stretch": "minmax"}
    original = isolated_store.save_run

    def failed(record, artifact, media_type, **kwargs):
        return original(record, {**artifact, "invalid_json": float("nan")}, media_type, **kwargs)

    monkeypatch.setattr(isolated_store, "save_run", failed)
    with pytest.raises(ValueError):
        dispatch(tool, {"source": source, **map_parameters(**options)}, isolated_store, GeoContext())
    assert_no_map_writes(isolated_store)



def test_rgb_render_calibrates_each_band_once_masks_intersection_and_applies_gamma(isolated_store):
    from pyproj import CRS
    from app.cartography_engine.raster import image

    pixels = np.tile([0, 25, 50, 100], (3, 1))
    values = np.array([pixels, pixels, pixels], dtype=float)
    values[1, 1, 2] = -9999
    source, descriptor, blob = save_tiff(isolated_store, values,
        grid=from_origin(114, 22.375, .125, .125), scales=(.01, .02, .03), offsets=(0, .1, .2))
    data = RasterMapInput(source=source, rgb=(3, 1, 2), stretch="minmax", gamma=2, opacity=.8)
    rgba, affine, display = image(data, blob, CRS.from_epsg(4326), descriptor.bounds)
    assert rgba.shape == (3, 4, 4)
    np.testing.assert_allclose(rgba[0, :, :3], np.repeat(np.array([0, .5, math.sqrt(.5), 1])[:, None], 3, axis=1))
    expected_alpha = np.full((3, 4), .8)
    expected_alpha[1, 2] = 0
    np.testing.assert_allclose(rgba[:, :, 3], expected_alpha)
    np.testing.assert_allclose(display["ranges"], [[.2, 3.2], [0, 1], [.1, 2.1]])
    assert display["valid_pixels"] == 11 and display["bands"] == [3, 1, 2]
    assert display["calibration"] == "per-band scales and offsets applied once"


def test_manual_raster_nodata_uses_raw_samples_before_calibration(isolated_store):
    from pyproj import CRS
    from app.cartography_engine.raster import image

    source, descriptor, blob = save_tiff(isolated_store, np.arange(1, 10).reshape(3, 3),
        grid=from_origin(114, 22.375, .125, .125), scales=(.1,), offsets=(.5,))
    data = RasterMapInput(source=source, nodata=5, stretch="minmax")
    rgba, _, display = image(data, blob, CRS.from_epsg(4326), descriptor.bounds)
    assert rgba[1, 1, 3] == 0
    assert display["valid_pixels"] == 8
    np.testing.assert_allclose(display["ranges"], [[.6, 1.4]])


def test_categorical_raster_warps_real_grid_with_nearest_and_no_invented_categories(isolated_store):
    from matplotlib import colormaps
    from pyproj import CRS, Transformer
    from app.cartography_engine.raster import image

    grid = from_origin(12700000, 2550000, 1000, 1000)
    pixels = np.array([[1, 9, 1, 9], [9, 1, 9, 1], [1, 9, 1, 9], [9, 1, 9, 1]])
    source, descriptor, blob = save_tiff(isolated_store, pixels, crs="EPSG:3857", grid=grid)
    data = RasterMapInput(source=source, categorical=True, cmap="tab10")
    rgba, affine, display = image(data, blob, CRS.from_epsg(4326), descriptor.bounds)
    assert display["warped"] is True
    assert display["source_crs"] == "EPSG:3857" and display["target_crs"] == "EPSG:4326"
    assert display["resampling"] == "nearest" and display["categories"] == [1, 9]
    palette = colormaps["tab10"](np.array([0., 1.]))
    colors = rgba[rgba[:, :, 3] > 0]
    assert all(np.any(np.all(np.isclose(palette[:, :3], color[:3]), axis=1)) for color in colors)
    # Locate actual projected pixel centers in the destination geographic grid.
    transform = Transformer.from_crs(3857, 4326, always_xy=True)
    for row, column in [(0, 0), (1, 1), (2, 2), (3, 3)]:
        x, y = grid @ (column + .5, row + .5)
        lon, lat = transform.transform(x, y)
        output_column, output_row = (~affine) @ (lon, lat)
        actual = rgba[int(output_row), int(output_column), :3]
        np.testing.assert_allclose(actual, palette[0, :3])


def test_hillshade_is_reprojected_to_rgb_grid_and_preserves_transparency(isolated_store):
    from pyproj import CRS, Transformer
    from rasterio.transform import from_bounds
    from app.cartography_engine.raster import image, shade

    source, descriptor, blob = save_tiff(isolated_store, np.ones((3, 4, 4)),
        grid=from_origin(114, 22.5, .125, .125))
    data = RasterMapInput(source=source, rgb=(1, 2, 3), stretch="minmax", hillshade_alpha=.5)
    rgba, affine, _ = image(data, blob, CRS.from_epsg(4326), descriptor.bounds)
    projected = Transformer.from_crs(4326, 3857, always_xy=True)
    west, south = projected.transform(114, 22)
    east, north = projected.transform(114.5, 22.5)
    _, _, hillshade_blob = save_tiff(isolated_store, np.full((2, 2), 127.5),
        crs="EPSG:3857", grid=from_bounds(west, south, east, north, 2, 2))
    rgba[0, 0, 3] = 0
    before_alpha = rgba[:, :, 3].copy()
    display = shade(rgba, affine, data, hillshade_blob, CRS.from_epsg(4326))
    assert display["aligned"] is True and display["valid_overlap_pixels"] == 15
    np.testing.assert_array_equal(rgba[:, :, 3], before_alpha)
    np.testing.assert_allclose(rgba[before_alpha > 0, :3], .375, atol=1e-6)


def test_geodesic_area_normalization_uses_square_kilometres_and_latitude(isolated_store, api):
    from app.cartography_engine.vector import normalize

    features = []
    geod = Geod(ellps="WGS84")
    expected = []
    for latitude in (22, 60):
        ring = [[114, latitude], [114.1, latitude], [114.1, latitude + .1],
                [114, latitude + .1], [114, latitude]]
        features.append({"type": "Feature", "properties": {"value": 1000},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
        area, _ = geod.polygon_area_perimeter([p[0] for p in ring], [p[1] for p in ring])
        expected.append(1000 / (abs(area) / 1_000_000))
    values, metadata = normalize(features, [1000, 1000], "area")
    np.testing.assert_allclose(values, expected, rtol=1e-10)
    assert values[1] > values[0]
    assert "square kilometre" in metadata["unit"]
    collection = {"type": "FeatureCollection", "features": features}
    descriptor = describe_collection("Area oracle", collection)
    isolated_store.save_dataset(descriptor, collection)
    _, artifact = run_map(api, "map.thematic", {"kind": "dataset", "id": descriptor.id},
                           field="value", normalize_by="area", scheme="equal")
    classified = artifact["metadata"]["classification"]
    assert classified["minimum"] == pytest.approx(min(expected))
    assert classified["maximum"] == pytest.approx(max(expected))


def test_denominator_field_normalization_masks_zero_and_missing_denominators():
    from app.cartography_engine.vector import normalize

    features = [{"properties": {"denominator": denominator}} for denominator in (2, 0, None, -1)]
    values, metadata = normalize(features, [8, 8, 8, 8], "denominator")
    assert values == [4, None, None, None]
    assert metadata["invalid_denominators"] == 3


def test_capabilities_are_executable_metadata_and_formats_are_registered(api):
    response = api.post("/v1/runs", json={"tool_id": "map.capabilities", "input": {}})
    assert response.status_code == 201, response.text
    artifact = api.get("/v1/artifacts/" + response.json()["artifact_id"]).json()
    assert artifact["type"] == "DatasetSummary"
    assert len(artifact["classification_schemes"]) == 12
    assert set(artifact["formats"]) == {"png", "svg", "pdf", "jpg", "tiff"}
    assert "viridis" in artifact["colormaps"]
    assert response.json()["sources"] == []
    modules = api.get("/v1/modules").json()["modules"]
    tools = api.get("/v1/tools").json()["tools"]
    assert len(modules) == 12 and len(tools) == 94
    assert {t["module_id"] for t in tools if t["id"] in {"map.compose", "map.thematic", "map.raster", "map.capabilities"}} == {"map.cartography"}


def test_missing_glyph_font_returns_explicit_error_instead_of_silent_boxes(api, isolated_store, monkeypatch):
    from app.cartography_engine import layout

    source, _, _ = save_vector(isolated_store)
    # Make every font report ASCII-only coverage without depending on CI fonts.
    real_font = layout.FT2Font

    class AsciiFont:
        def __init__(self, filename):
            self.family_name = real_font(filename).family_name

        def get_charmap(self):
            return {code: code for code in range(32, 127)}

    monkeypatch.setattr(layout, "FT2Font", AsciiFont)
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": source, **map_parameters(field="value", scheme="equal", title="学校")}})
    assert response.status_code == 422
    assert "font" in response.text.lower() and "covers" in response.text.lower()
    assert_no_map_writes(isolated_store)



def test_nullable_properties_and_absent_field_render_as_missing_features(api, isolated_store):
    source, descriptor, collection = save_vector(isolated_store, values=(1, 2, 4, 8))
    collection["features"][1]["properties"] = None
    collection["features"][2]["properties"] = {"name": "Missing field"}
    # Replace the fixture with a newly versioned valid nullable-properties resource.
    descriptor = describe_collection("Nullable property fixture", collection)
    isolated_store.save_dataset(descriptor, collection)
    source = {"kind": "dataset", "id": descriptor.id}
    _, artifact = run_map(api, "map.thematic", source, field="value", label_field="name", scheme="equal")
    assert artifact["metadata"]["missing_features"] == 2
    assert sum(artifact["metadata"]["classification"]["counts"]) == 2


def test_real_rgb_map_persists_aligned_hillshade_and_overlay_source_versions(api, isolated_store):
    source, image_descriptor, _ = save_tiff(isolated_store,
        np.array([np.arange(16).reshape(4, 4)] * 3), grid=from_origin(114, 22.5, .125, .125),
        scales=(.01, .02, .03), offsets=(0, .1, .2))
    hillshade, shade_descriptor, _ = save_tiff(isolated_store, np.full((2, 2), 127.5),
        grid=from_origin(114, 22.5, .25, .25))
    overlay, vector_descriptor, _ = save_vector(isolated_store, values=(1, 2))
    record, artifact = run_map(api, "map.raster", source, rgb=[3, 1, 2], stretch="minmax",
                               gamma=2, hillshade=hillshade, overlays=[overlay])
    assert {(item["id"], item["version"]) for item in record["sources"]} == {
        (image_descriptor.id, image_descriptor.version), (shade_descriptor.id, shade_descriptor.version),
        (vector_descriptor.id, vector_descriptor.version)}
    assert artifact["metadata"]["sources"] == record["sources"]
    display = artifact["metadata"]["display"]
    assert display["rgb"] is True and display["bands"] == [3, 1, 2]
    assert display["hillshade"]["aligned"] is True and display["hillshade"]["valid_overlap_pixels"] > 0
    assert artifact["metadata"]["legend_type"] == "RGB no scalar legend"
    preview = api.get(artifact["preview_url"])
    assert preview.status_code == 200 and preview.content.startswith(bytes.fromhex("89504e470d0a1a0a"))


def test_real_categorical_map_exports_nearest_warp_metadata_and_discrete_legend(api, isolated_store):
    source, descriptor, _ = save_tiff(isolated_store, [[1, 9, 1, 9], [9, 1, 9, 1],
                                                      [1, 9, 1, 9], [9, 1, 9, 1]],
        crs="EPSG:3857", grid=from_origin(12700000, 2550000, 1000, 1000))
    record, artifact = run_map(api, "map.raster", source, categorical=True, cmap="tab10",
                               projection="platecarree", fmt="svg")
    display = artifact["metadata"]["display"]
    assert display["source_crs"] == "EPSG:3857" and display["target_crs"] == "EPSG:4326"
    assert display["resampling"] == "nearest" and display["categories"] == [1, 9]
    assert artifact["metadata"]["legend_type"] == "categorical"
    assert record["sources"][0]["version"] == descriptor.version
    assert api.get(artifact["download_url"]).headers["content-type"].startswith("image/svg+xml")



def test_categorical_json_numbers_unify_int_float_and_disambiguate_label_collisions():
    from app.cartography_engine.classification import classify

    actual = classify([1, 1.0, "1", True, "true", None], "categorical", classes=4)
    indices = np.asarray(actual["indices"])
    assert actual["actual_classes"] == 4 and indices[0] == indices[1]
    assert indices[5] == -1
    assert len(set(indices[[0, 2, 3, 4]])) == 4
    assert len(set(actual["labels"])) == 4
    assert any(label == "1 (number)" for label in actual["labels"])
    assert any(label == "1 (string)" for label in actual["labels"])
    assert any(label == "true (boolean)" for label in actual["labels"])
    assert sum(actual["counts"]) == 5


@pytest.mark.parametrize("symbol", ["proportional", "graduated"])
def test_point_symbol_legends_report_real_area_sizes_separately_from_color_field(api, isolated_store, symbol):
    features = [
        {"type": "Feature", "id": index, "properties": {"value": index + 1, "size": size},
         "geometry": {"type": "Point", "coordinates": [114.1 + index * .01, 22.3]}}
        for index, size in enumerate((10, 20, 40))
    ]
    collection = {"type": "FeatureCollection", "features": features}
    descriptor = describe_collection("Point size fixture", collection)
    isolated_store.save_dataset(descriptor, collection)
    _, artifact = run_map(api, "map.thematic", {"kind": "dataset", "id": descriptor.id},
        field="value", size_field="size", symbol=symbol, scheme="equal", classes=3,
        size_min=10, size_max=400, fmt="svg")
    legend = artifact["metadata"]["size_legend"]
    assert len(legend) == 3
    assert artifact["metadata"]["legend_type"] == "discrete classes and symbol areas"
    if symbol == "proportional":
        assert [entry["value"] for entry in legend] == [10, 25, 40]
        np.testing.assert_allclose([entry["area_pt2"] for entry in legend], [100, 250, 400])
    else:
        assert all("value_range" in entry for entry in legend)
        np.testing.assert_allclose([entry["area_pt2"] for entry in legend], [10, 205, 400])
    svg = api.get(artifact["download_url"])
    assert svg.status_code == 200 and b"Size:" in svg.content


def test_nonlinear_raster_extent_masks_pixels_outside_actual_wgs84_rectangle(isolated_store):
    from pyproj import Transformer
    from app.cartography_engine.projection import choose
    from app.cartography_engine.raster import image

    source, _, blob = save_tiff(isolated_store, np.ones((64, 64)),
        grid=from_origin(100, 35, .15625, .15625))
    bounds = (103, 28, 107, 32)
    crs, _, projected = choose("albers", bounds)
    data = RasterMapInput(source=source, extent=bounds, projection="albers", stretch="minmax")
    rgba, affine, display = image(data, blob, crs, projected)
    rows, columns = np.indices(rgba.shape[:2])
    x = affine.c + (columns + .5) * affine.a
    y = affine.f + (rows + .5) * affine.e
    longitude, latitude = Transformer.from_crs(crs, 4326, always_xy=True).transform(x, y)
    inside = (longitude >= bounds[0]) & (longitude <= bounds[2]) & (latitude >= bounds[1]) & (latitude <= bounds[3])
    assert np.any(~inside), "fixture must include projected-envelope cells outside the curved geographic frame"
    assert np.any(rgba[:, :, 3] > 0)
    assert not np.any(rgba[~inside, 3] > 0)
    assert display["valid_pixels"] == int(np.sum(rgba[:, :, 3] > 0))



def test_map_task_publication_rolls_back_assets_and_receipt_then_can_retry(isolated_store, monkeypatch):
    import sqlite3
    from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
    from app.workspace_store import TaskOutputStore, WorkspaceStore

    source, descriptor, _ = save_vector(isolated_store)
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Map task fixture"))
    repo.add_layer(project.id, LayerCreate(name="Source districts",
        resource=ResourceRef(kind="dataset", id=descriptor.id, version=descriptor.version)))
    task = repo.create_task(project.id, TaskCreate(request_key="cartography-task", tool_id="map.thematic",
        input={"source": source, **map_parameters(field="value", scheme="equal")}))
    running, token = repo.claim_task(lease_seconds=120)
    sink = TaskOutputStore(repo, project.id, task.id, token)
    original = repo._save_task
    with monkeypatch.context() as patch:
        def failed(connection, task_record, detail=None):
            original(connection, task_record, detail)
            raise sqlite3.OperationalError("synthetic task publication failure")

        patch.setattr(repo, "_save_task", failed)
        with pytest.raises(sqlite3.OperationalError):
            dispatch(task.request.tool_id, task.request.input, sink, task.request.context)
    assert_no_map_writes(isolated_store)
    assert repo.get_task(project.id, task.id) == running
    assert len(repo.get_project(project.id).layers) == 1
    record = dispatch(task.request.tool_id, task.request.input, sink, task.request.context)
    published = repo.get_task(project.id, task.id)
    assert published.status == "succeeded"
    assert published.run_id == record.id and published.artifact_id == record.artifact_id
    assert published.output_layer_id is None
    metadata = isolated_store.get_artifact(record.artifact_id)[0]["metadata"]
    assert metadata["project_id"] == project.id and metadata["project_name"] == project.name
    assert metadata["task_id"] == task.id
    assert isolated_store.get_asset(record.artifact_id, "map.png")[0].startswith(bytes.fromhex("89504e470d0a1a0a"))



def test_overlay_resources_must_belong_to_same_project_before_map_task_creation(isolated_store):
    from app.registry import ToolError
    from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
    from app.workspace_store import WorkspaceStore

    source, main_descriptor, _ = save_vector(isolated_store)
    overlay, overlay_descriptor, _ = save_vector(isolated_store, values=(10, 20))
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Primary map project"))
    other = repo.create_project(ProjectCreate(name="Overlay owner project"))
    repo.add_layer(project.id, LayerCreate(name="Primary source",
        resource=ResourceRef(kind="dataset", id=main_descriptor.id, version=main_descriptor.version)))
    repo.add_layer(other.id, LayerCreate(name="Foreign boundary",
        resource=ResourceRef(kind="dataset", id=overlay_descriptor.id, version=overlay_descriptor.version)))
    request = TaskCreate(request_key="overlay-membership", tool_id="map.thematic",
        input={"source": source, **map_parameters(field="value", scheme="equal", overlays=[overlay])})
    with pytest.raises(ToolError, match="belong") as error:
        repo.create_task(project.id, request)
    assert error.value.status_code == 422
    assert repo.list_tasks(project.id) == []
    assert_no_map_writes(isolated_store)
    # Explicitly adding the versioned boundary to this project authorizes its use.
    repo.add_layer(project.id, LayerCreate(name="Authorized boundary",
        resource=ResourceRef(kind="dataset", id=overlay_descriptor.id, version=overlay_descriptor.version)))
    accepted = repo.create_task(project.id, request)
    assert accepted.status == "queued" and accepted.request.input["overlays"] == [overlay]
    from app.workspace_store import TaskOutputStore
    running, token = repo.claim_task(lease_seconds=120)
    record = dispatch(running.request.tool_id, running.request.input,
                      TaskOutputStore(repo, project.id, running.id, token), running.request.context)
    assert record.status == "succeeded"
    assert {(item["id"], item["version"]) for item in record.sources} == {
        (main_descriptor.id, main_descriptor.version), (overlay_descriptor.id, overlay_descriptor.version)}
    assert repo.get_task(project.id, running.id).status == "succeeded"


def test_missing_overlay_workflow_is_rejected_in_preflight_without_map_writes(api, isolated_store):
    source, _, _ = save_vector(isolated_store)
    response = api.post("/v1/workflows", json={
        "schema_version": "1.0.0", "name": "Missing overlay fixture", "nodes": [
            {"id": "map", "tool_id": "map.thematic",
             "input": {"source": source, **map_parameters(field="value", scheme="equal",
                overlays=[{"kind": "dataset", "id": "not-a-resource"}])}},
        ]})
    assert response.status_code == 422, response.text
    assert "not found" in response.text.lower()
    assert isolated_store.list_workflows() == []
    assert_no_map_writes(isolated_store)


def test_z_polygon_renders_without_dropping_coordinates_or_changing_source_identity(api, isolated_store):
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "z-polygon", "properties": {"value": 10},
         "geometry": {"type": "Polygon", "coordinates": [[
            [114.1, 22.3, 10], [114.11, 22.3, 12], [114.11, 22.31, 14],
            [114.1, 22.31, 16], [114.1, 22.3, 10]]]}}
    ]}
    descriptor = describe_collection("Z coordinate fixture", collection)
    isolated_store.save_dataset(descriptor, collection)
    record, artifact = run_map(api, "map.thematic", {"kind": "dataset", "id": descriptor.id}, field="value")
    saved_descriptor, saved_collection = isolated_store.get_dataset(descriptor.id)
    assert saved_collection == collection
    assert saved_descriptor.version == descriptor.version == record["sources"][0]["version"]
    assert all(len(position) == 3 for position in saved_collection["features"][0]["geometry"]["coordinates"][0])
    assert api.get(artifact["download_url"]).status_code == 200


def test_polar_parallel_is_projected_as_curved_line_instead_of_endpoint_chord():
    from pyproj import Transformer
    from shapely.geometry import LineString, Point
    from app.cartography_engine.projection import projected_geometry

    transformer = Transformer.from_crs(4326, 3413, always_xy=True)
    original = LineString([(-45, 78), (45, 78)])
    actual = projected_geometry(original, transformer, (-45, 77, 45, 79))
    midpoint = Point(*transformer.transform(0, 78))
    endpoint_chord = LineString([transformer.transform(-45, 78), transformer.transform(45, 78)])
    assert endpoint_chord.distance(midpoint) > 100000
    assert actual.distance(midpoint) < 2
    assert len(actual.coords) > 2



def test_failed_render_keeps_overlay_source_versions_in_failed_run(isolated_store):
    source, primary, _ = save_vector(isolated_store)
    overlay, boundary, _ = save_vector(isolated_store, values=(10, 20))
    record = dispatch("map.thematic", {"source": source, **map_parameters(
        field="value", scheme="equal", overlays=[overlay], cmap="unknown-fixture-colormap")},
        isolated_store, GeoContext(), persist_failure=True)
    assert record.status == "failed" and record.artifact_id is None
    assert {(item["id"], item["version"]) for item in record.sources} == {
        (primary.id, primary.version), (boundary.id, boundary.version)}
    assert isolated_store.get_run(record.id).sources == record.sources
    with isolated_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM artifact_assets").fetchone()[0] == 0



def test_geometric_constant_values_require_positive_data_and_keep_one_real_class():
    from app.cartography_engine.classification import classify

    for value in (0, -1):
        with pytest.raises(ValueError, match="positive"):
            classify([value, value, None], "geometric", classes=5)
    actual = classify([3, None, 3], "geometric", classes=5)
    assert actual["actual_classes"] == 1 and actual["bins"] == [3] and actual["counts"] == [2]


@pytest.mark.parametrize("symbol", ["proportional", "graduated"])
def test_independent_missing_symbol_size_is_omitted_and_declared_in_legend(api, isolated_store, symbol):
    import xml.etree.ElementTree as ET

    features = [
        {"type": "Feature", "id": index, "properties": {"value": index + 1, "size": size},
         "geometry": {"type": "Point", "coordinates": [114.1 + index * .01, 22.3]}}
        for index, size in enumerate((10, None, 40))
    ]
    collection = {"type": "FeatureCollection", "features": features}
    descriptor = describe_collection("Missing point size fixture", collection)
    isolated_store.save_dataset(descriptor, collection)
    _, artifact = run_map(api, "map.thematic", {"kind": "dataset", "id": descriptor.id},
        field="value", size_field="size", symbol=symbol, scheme="equal", classes=3, fmt="svg")
    assert artifact["metadata"]["excluded_size_count"] == 1
    assert artifact["metadata"]["missing_features"] == 0
    svg = api.get(artifact["download_url"]).content
    assert b"No size data (1, omitted)" in svg
    root = ET.fromstring(svg)
    point_collections = [element for element in root.iter()
                         if element.get("id", "").startswith("PathCollection_")]
    assert len(point_collections) == 2
    assert isolated_store.get_dataset(descriptor.id)[1] == collection


def test_orthographic_auto_decorations_move_into_valid_frame_and_explicit_invalid_fails(api, isolated_store):
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "visible-polygon", "properties": {"value": 10},
         "geometry": {"type": "Polygon", "coordinates": [
             [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}}
    ]}
    descriptor = describe_collection("Orthographic visible fixture", collection)
    isolated_store.save_dataset(descriptor, collection)
    source = {"kind": "dataset", "id": descriptor.id}
    _, artifact = run_map(api, "map.thematic", source, field="value", projection="orthographic",
                           extent=[-80, -80, 80, 80], scalebar=True, north_arrow=True)
    decorations = artifact["metadata"]["decorations"]
    assert decorations["scalebar"]["distance_m"] > 0
    lon, lat = decorations["scalebar"]["anchor_wgs84"]
    assert math.isfinite(lon) and math.isfinite(lat) and -80 <= lon <= 80 and -80 <= lat <= 80
    assert decorations["north_arrow"]["method"] == "local geodesic true north"
    before = len(isolated_store.list_runs())
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": source, **map_parameters(field="value", projection="orthographic",
            extent=[-80, -80, 80, 80], scalebar=True, north_arrow=False,
            scalebar_position="lower_left")}})
    assert response.status_code == 422
    assert "decoration position" in response.text.lower()
    assert len(isolated_store.list_runs()) == before



def test_none_stretch_preserves_dn_0_to_255_rgb_range_instead_of_clipping_to_0_to_1(isolated_store):
    from pyproj import CRS
    from app.cartography_engine.raster import image

    pixels = np.tile([0, 64, 128, 255], (2, 1))
    source, descriptor, blob = save_tiff(isolated_store, np.array([pixels] * 3),
        grid=from_origin(114, 22.25, .125, .125))
    data = RasterMapInput(source=source, rgb=(1, 2, 3), stretch="none")
    rgba, _, display = image(data, blob, CRS.from_epsg(4326), descriptor.bounds)
    np.testing.assert_allclose(display["ranges"], [[0, 255]] * 3)
    np.testing.assert_allclose(rgba[0, :, :3],
        np.repeat(np.array([0, 64 / 255, 128 / 255, 1])[:, None], 3, axis=1))
    assert rgba[0, 1, 0] < rgba[0, 2, 0] < 1


def test_scene_coordinate_budget_is_shared_across_primary_and_overlay_before_allocation(
        api, isolated_store, monkeypatch):
    from pyproj import Transformer
    from shapely.geometry import shape
    from app.cartography_engine import projection

    source, _, primary = save_vector(isolated_store, values=(1,))
    overlay, _, boundary = save_vector(isolated_store, values=(2,))
    bounds = (114.099, 22.299, 114.109, 22.309)
    transformer = Transformer.from_crs(4326, 3857, always_xy=True)
    # Each tiny geometry fits alone; their combined scene must not get fresh budgets.
    for collection in (primary, boundary):
        projection.projected_geometry(shape(collection["features"][0]["geometry"]),
            transformer, bounds, projection.RenderBudget(limit=10))
    monkeypatch.setattr(projection, "MAX_SCENE_COORDINATES", 10)
    segmentize = projection.segmentize
    allocations = []

    def counted(*args, **kwargs):
        allocations.append(1)
        return segmentize(*args, **kwargs)

    monkeypatch.setattr(projection, "segmentize", counted)
    response = api.post("/v1/runs", json={"tool_id": "map.thematic", "input": {
        "source": source, **map_parameters(field="value", overlays=[overlay], scheme="equal")}})
    assert response.status_code == 422, response.text
    assert "coordinate budget" in response.text
    assert len(allocations) == 1
    assert_no_map_writes(isolated_store)



def test_32_category_bottom_legend_stays_inside_figure_and_above_source_footer():
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.legend import Legend
    from matplotlib.patches import Patch
    from app.cartography_engine.layout import LOCK,rc_context,prepare,legend,export
    from app.cartography_engine.projection import choose
    data=ThematicInput(source={"kind":"dataset","id":"fixture"},title="Categorical map",legend_loc="outside bottom",source_label="Synthetic categories")
    bounds=(114,22,115,23);crs,transformer,projected=choose("platecarree",bounds)
    with LOCK,rc_context({"text.usetex":False,"axes.unicode_minus":False}):
        fig,ax,canvas=prepare(data,bounds,crs,transformer,projected)
        legend(ax,data,[Patch(label="Category "+str(index)) for index in range(32)])
        assets,font=export(fig,data)
        actual=fig.findobj(match=Legend)[0].get_window_extent(fig.canvas.get_renderer())
        w,h=fig.canvas.get_width_height()
        assert actual.x0>=1 and actual.x1<=w-1 and actual.y1<=h-1 and actual.y0>=h*.12
        assert assets["map.png"][0].startswith(bytes([137,80,78,71]))
        fig.clear()


def test_publication_manual_series_keeps_empty_classes_and_exact_colors(api, isolated_store):
    a, _, _ = save_vector(isolated_store, (1, 2, 3))
    b, _, _ = save_vector(isolated_store, (7, 8, 9))
    options=dict(field='value', scheme='manual', class_min=0, breaks=[3,6,10],
                 classes=3, cmap='Blues', layout_style='publication', preset='print', dpi=100,
                 title='Population density (synthetic)', source_label='Teaching fixture, equivalent units',
                 graticule=True, scalebar=True, north_arrow=True)
    record_a, first=run_map(api,'map.thematic',a,**options)
    _,second=run_map(api,'map.thematic',b,**options)
    am,bm=first['metadata'],second['metadata']
    assert am['classification']['counts']==[3,0,0] and bm['classification']['counts']==[0,0,3]
    assert am['classification']['labels']==bm['classification']['labels']==['[0, 3]','(3, 6]','(6, 10]']
    assert am['class_colors']==bm['class_colors']
    scale=am['decorations']['scalebar']
    a_lon,a_lat=scale['anchor_wgs84'];b_lon,b_lat=scale['endpoint_wgs84']
    assert Geod(ellps='WGS84').inv(a_lon,a_lat,b_lon,b_lat)[2]==pytest.approx(scale['distance_m'],rel=1e-7)
    assert first['downloads']['recipe.json'].endswith('/assets/recipe.json')
    recipe=api.get(first['downloads']['recipe.json']).json()
    assert recipe['tool_id']=='map.thematic' and recipe['input']['class_min']==0
    assert recipe['sources'][0]['version']==record_a['sources'][0]['version']
    assert recipe['projection_wkt'] and recipe['rendered_metadata']['layout_qa']==am['layout_qa']
    assert api.get(first['download_url']).content.startswith(b'\x89PNG')
    assert any(issue['code']=='print_dpi_below_300' for issue in am['layout_qa'])


def test_fixed_categorical_color_domain_is_independent_of_observed_classes(api, isolated_store):
    a,_,_=save_tiff(isolated_store,[[0,0],[0,1]])
    b,_,_=save_tiff(isolated_store,[[1,1],[1,1]])
    mode=dict(categorical=True,category_labels={'0':'Non-water','1':'Water','2':'Other'},
              category_colors={'0':'#ecebe5','1':'#2476ab','2':'#b77144'})
    _,first=run_map(api,'map.raster',a,**mode)
    _,second=run_map(api,'map.raster',b,**mode)
    for item in (first,second):
        display=item['metadata']['display']
        assert display['categories']==[0,1,2]
        assert display['category_palette']==mode['category_colors']
        assert display['category_labels']==mode['category_labels']
        assert display['category_counts'][2]==0
        assert sum(display['category_counts'])==display['valid_pixels']
        assert display['resampling']=='nearest' and display['fixed_category_domain']
    assert second['metadata']['display']['category_counts'][0]==0
    before=len(isolated_store.list_runs())
    response=api.post('/v1/runs',json={'tool_id':'map.raster','input':{
        'source':a,**map_parameters(categorical=True,category_colors={'0':'#ecebe5'})}})
    assert response.status_code==422 and 'does not cover' in response.text
    assert len(isolated_store.list_runs())==before


def test_publication_rejects_long_clipped_title_without_creating_artifacts(api,isolated_store):
    ref,_,_=save_vector(isolated_store)
    response=api.post('/v1/runs',json={'tool_id':'map.thematic','input':{
        'source':ref,**map_parameters(layout_style='publication',title='W'*100,legend=False)}})
    assert response.status_code==422 and 'Publication layout' in response.text
    assert_no_map_writes(isolated_store)


@pytest.mark.parametrize('colors',[{}, {'0':'red'}, {'0':'#aaaaaa','0.0':'#bbbbbb'}, {'NaN':'#aaaaaa'}])
def test_invalid_color_domain_fails_contract(colors):
    with pytest.raises(ValueError):
        RasterMapInput(source={'kind':'raster','id':'sample'},categorical=True,category_colors=colors)


def test_raster_decoration_avoids_occupied_corner_and_legend():
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from app.cartography_engine.layout import corner,raster_occupancy
    fig=Figure(figsize=(8,8));FigureCanvasAgg(fig);ax=fig.add_axes([.1,.1,.8,.8])
    ax.set_xlim(0,100);ax.set_ylim(0,100)
    mask=np.ones((100,100),dtype=bool);mask[:30,70:]=False
    name,_=corner('auto',[],ax,kind='north',occupied=raster_occupancy(mask))
    assert name=='upper_right'
    name,_=corner('auto',[],ax,kind='north',occupied=raster_occupancy(mask),avoid=[(.7,.7,1,1)])
    assert name!='upper_right'


def test_classification_precision_does_not_print_distinct_bounds_identically():
    from app.cartography_engine.classification import classify
    result=classify([1.00000001,1.00000002,1.00000003],'manual',breaks=[1.00000001,1.00000002,1.00000003],class_min=1.)
    assert len(set(result['labels']))==3
    assert result['labels'][1]=='(1.00000001, 1.00000002]'


def test_publication_graticule_ticks_are_actual_wgs84_intersections():
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from pyproj import Transformer
    from app.cartography_engine.layout import publication_grid
    from app.cartography_engine.projection import choose
    bounds=(116.08,29,116.46,29.54)
    crs,projection,limits=choose('epsg:32650',bounds)
    fig=Figure(figsize=(8,8));FigureCanvasAgg(fig);ax=fig.add_axes([.1,.1,.8,.8])
    ax.set_xlim(limits[0],limits[2]);ax.set_ylim(limits[1],limits[3])
    assert publication_grid(ax,bounds,projection,limits)
    inverse=Transformer.from_crs(crs,4326,always_xy=True)
    for coord,label in zip(ax.get_xticks(),ax.get_xticklabels()):
        lon,_=inverse.transform(coord,limits[1])
        number=float(label.get_text().split('°')[0])
        assert lon==pytest.approx(number,abs=1e-6)
    for coord,label in zip(ax.get_yticks(),ax.get_yticklabels()):
        _,lat=inverse.transform(limits[0],coord)
        number=float(label.get_text().split('°')[0])
        assert lat==pytest.approx(number,abs=1e-6)


def test_publication_six_maps_clear_frame_and_share_only_matching_legends(api, isolated_store):
    source, _, _ = save_tiff(isolated_store, [[0, 1], [1, 0]])
    options = dict(layout_style='publication', preset='print', figsize=(85/25.4, 80/25.4),
                   dpi=150, title='', legend_loc='upper right', categorical=True,
                   scalebar=True, north_arrow=True, graticule=True, fmt='tiff')
    record, art = run_map(api, 'map.raster', source, **options, category_labels={'0':'Dry','1':'Water'})
    meta = art['metadata']
    for name in ('scalebar', 'north_arrow'):
        assert meta['decorations'][name]['position'] == 'header'
    top, bottom = meta['canvas']['panel_legend']['band']
    assert 0.5 < top < bottom <= 1
    assert api.get(art['downloads']['map.tiff']).content[:2] in (b'II', b'MM')
    panels = [dict(kind='map', asset=record['artifact_id']) for _ in range(6)]
    spec = dict(width=180, height=235, shared=True, dpi=120, panels=panels)
    assert api.post('/v1/figures', json=spec).status_code == 200
    other, _ = run_map(api, 'map.raster', source, **options, category_labels={'0':'Land','1':'Water'})
    panels[-1]['asset'] = other['artifact_id']
    assert api.post('/v1/figures', json=spec).status_code == 422


def test_continuous_publication_scale_sharing(api,isolated_store):
    ref,_,_=save_tiff(isolated_store,[[.2,.5],[.7,.9]])
    opts=dict(layout_style='publication',preset='print',dpi=150,figsize=(85/25.4,88/25.4),
              legend_loc='outside bottom',legend_title='RSEI',vmin=0,graticule=True,cmap='YlGn')
    first,art=run_map(api,'map.raster',ref,**opts,vmax=1)
    assert art['metadata']['canvas']['panel_legend']['entries']['limits']==[0,1]
    panels=[dict(kind='map',asset=first['artifact_id']) for _ in range(3)]
    sheet=dict(panels=panels,width=180,height=85,columns=3,shared=True,dpi=120)
    assert api.post('/v1/figures',json=sheet).status_code==200
    second,_=run_map(api,'map.raster',ref,**opts,vmax=.95)
    panels[-1]['asset']=second['artifact_id']
    assert api.post('/v1/figures',json=sheet).status_code==422
