"""Analytic surfaces and calibrated pixels exercise new terrain/spectral tools."""

import math

from fastapi.testclient import TestClient
import numpy as np
from pyproj import Geod
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import Affine, from_origin

from app.main import app
from app.raster_core import band_values, describe, opened
from app.registry import dispatch
from app.schemas import GeoContext


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def save_raster(store, values, *, crs="EPSG:32648", grid=None, scales=None, offsets=None, units=None):
    values = np.asarray(values, dtype="float64")
    if values.ndim == 2:
        values = values[None]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=values.shape[2], height=values.shape[1],
                      count=values.shape[0], dtype="float64", crs=crs,
                      transform=grid or from_origin(500000, 2500000, 30, 30), nodata=-9999) as ds:
            ds.write(values)
            if scales is not None:
                ds.scales = scales
            if offsets is not None:
                ds.offsets = offsets
            if units is not None:
                ds.units = units
        blob = mem.read()
    descriptor = describe(blob, "Synthetic analytic raster")
    store.save_raster(descriptor, blob)
    return {"kind": "raster", "id": descriptor.id}, descriptor


def plane(grid, east, north, *, horizontal_factor=1, height=5, size=5):
    rows, columns = np.indices((size, size))
    # Coordinates of sample centers are analytic; no derivative helper is used.
    x = (grid.a * (columns + .5) + grid.b * (rows + .5)) * horizontal_factor
    y = (grid.d * (columns + .5) + grid.e * (rows + .5)) * horizontal_factor
    return height + east * x + north * y


def execute(store, tool, source, **parameters):
    record = dispatch(tool, {"source": source, **parameters}, store, GeoContext())
    assert record.status == "succeeded"
    artifact = store.get_artifact(record.artifact_id)[0]
    descriptor, blob = store.get_raster(artifact["raster"]["id"])
    with opened(blob) as ds:
        values, valid = band_values(ds, 1)
        assert ds.scales == (1,) and ds.offsets == (0,)
    assert record.sources == artifact["metadata"]["sources"]
    assert record.sources[0]["id"] == source["id"]
    assert descriptor.provenance["parents"] == record.sources
    return record, artifact, values, valid


@pytest.mark.parametrize("east,north", [(1, 0), (0, 1), (.3, -.4)])
@pytest.mark.parametrize("output_unit", ["degree", "percent"])
def test_projected_planar_slope_has_known_gradient(isolated_store, east, north, output_unit):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, plane(grid, east, north), grid=grid)
    _, artifact, values, valid = execute(isolated_store, "terrain.slope", source,
                                         elevation_unit="m", unit=output_unit)
    magnitude = math.hypot(east, north)
    expected = math.degrees(math.atan(magnitude)) if output_unit == "degree" else magnitude * 100
    assert valid.all()
    np.testing.assert_allclose(values, expected, atol=2e-5)
    assert artifact["metadata"]["output_unit"] == output_unit


def test_rotated_projected_grid_preserves_physical_slope_and_aspect(isolated_store):
    grid = Affine(30, 12, 500000, 8, -25, 2500000)
    source, _ = save_raster(isolated_store, plane(grid, .3, -.4), grid=grid)
    _, _, slope, valid = execute(isolated_store, "terrain.slope", source, elevation_unit="m")
    assert valid.all()
    np.testing.assert_allclose(slope, math.degrees(math.atan(.5)), atol=2e-5)
    _, _, aspect, valid = execute(isolated_store, "terrain.aspect", source, elevation_unit="m")
    assert valid.all()
    # Downslope points northwest: west component .3, north component .4.
    np.testing.assert_allclose(aspect, 360 - math.degrees(math.atan(.3 / .4)), atol=3e-5)


@pytest.mark.parametrize("height_unit,factor", [
    ("m", 1), ("cm", .01), ("mm", .001), ("ft", .3048), ("us-ft", 1200 / 3937),
])
def test_horizontal_survey_feet_and_explicit_height_units_are_independent(isolated_store, height_unit, factor):
    grid = from_origin(6300000, 2000000, 30, 30)
    horizontal_factor = 1200 / 3937
    heights_m = plane(grid, .3, .4, horizontal_factor=horizontal_factor)
    source, _ = save_raster(isolated_store, heights_m / factor, grid=grid, crs="EPSG:2227")
    _, artifact, values, valid = execute(isolated_store, "terrain.slope", source,
                                         elevation_unit=height_unit, unit="percent")
    assert valid.all()
    np.testing.assert_allclose(values, 50, atol=2e-5)
    assert artifact["metadata"]["column_spacing_m"] == pytest.approx(30 * horizontal_factor)
    assert artifact["metadata"]["height_unit_factor_to_m"] == pytest.approx(factor)


@pytest.mark.parametrize("east,north,expected", [(0, -1, 0), (-1, 0, 90), (0, 1, 180), (1, 0, 270)])
def test_aspect_reports_downslope_cardinal_azimuth(isolated_store, east, north, expected):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, plane(grid, east, north), grid=grid)
    _, artifact, values, valid = execute(isolated_store, "terrain.aspect", source, elevation_unit="m")
    assert valid.all()
    np.testing.assert_allclose(values, expected, atol=1e-6)
    assert artifact["metadata"]["flat_count"] == 0


def test_flat_aspect_is_minus_one_and_threshold_is_explicit(isolated_store):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, np.full((5, 5), 123.4), grid=grid)
    _, artifact, values, valid = execute(isolated_store, "terrain.aspect", source,
                                         elevation_unit="m", flat_slope_deg=0)
    assert valid.all() and (values == -1).all()
    assert artifact["metadata"]["flat_count"] == 25
    source, _ = save_raster(isolated_store, plane(grid, math.tan(math.radians(.05)), 0), grid=grid)
    _, _, flat, _ = execute(isolated_store, "terrain.aspect", source, elevation_unit="m", flat_slope_deg=.1)
    assert (flat == -1).all()
    _, _, directed, _ = execute(isolated_store, "terrain.aspect", source, elevation_unit="m", flat_slope_deg=.01)
    np.testing.assert_allclose(directed, 270)


def test_elevation_calibration_unit_and_z_factor_are_applied_once(isolated_store):
    grid = from_origin(500000, 2500000, 30, 30)
    heights_m = plane(grid, .3, -.4, height=100)
    # After raw calibration, convert feet to metres and apply 2x exaggeration.
    calibrated_ft = heights_m / (.3048 * 2)
    raw = (calibrated_ft - 100) / .25
    source, _ = save_raster(isolated_store, raw, grid=grid, scales=(.25,), offsets=(100,), units=("ft",))
    _, artifact, values, valid = execute(isolated_store, "terrain.slope", source,
                                         elevation_unit="ft", z_factor=2, unit="percent")
    assert valid.all()
    np.testing.assert_allclose(values, 50, atol=2e-5)
    assert artifact["metadata"]["calibrated_once"] is True
    record = dispatch("terrain.describe", {"source": source, "elevation_unit": "ft", "z_factor": 2},
                      isolated_store, GeoContext())
    metadata = isolated_store.get_artifact(record.artifact_id)[0]["metadata"]
    assert metadata["elevation_statistics_m"]["mean"] == pytest.approx(heights_m.mean())


@pytest.mark.parametrize("direction", ["east", "north"])
def test_geographic_slope_uses_row_specific_ellipsoidal_distance(isolated_store, direction):
    grid = from_origin(110, 60, .1, .1)
    values = np.tile(np.arange(5) * 20, (5, 1))
    if direction == "north":
        values = values.T
    source, _ = save_raster(isolated_store, values, crs="EPSG:4326", grid=grid)
    _, artifact, actual, valid = execute(isolated_store, "terrain.slope", source,
                                         elevation_unit="m", unit="percent")
    assert valid.all()
    geod = Geod(ellps="WGS84")
    expected = []
    for row in range(5):
        latitude = 60 - (row + .5) * .1
        if direction == "east":
            _, _, distance = geod.inv(110, latitude, 110.1, latitude)
        else:
            _, _, distance = geod.inv(110, latitude + .05, 110, latitude - .05)
        expected.append(100 * 20 / distance)
    np.testing.assert_allclose(actual, np.broadcast_to(np.array(expected)[:, None], (5, 5)), rtol=1e-6)
    if direction == "east":
        assert actual[0, 0] > actual[-1, 0]
    assert artifact["metadata"]["horizontal_method"] == "per-row ellipsoidal geographic spacing"


@pytest.mark.parametrize("tool,parameters,expected", [
    ("terrain.slope", {}, 0), ("terrain.aspect", {}, -1),
    ("terrain.hillshade", {"altitude": 30}, 127),
])
def test_nodata_masks_required_neighbors_without_false_cliffs(isolated_store, tool, parameters, expected):
    heights = np.full((5, 5), 100.0)
    heights[2, 2] = -9999
    source, _ = save_raster(isolated_store, heights)
    _, artifact, values, valid = execute(isolated_store, tool, source, elevation_unit="m", **parameters)
    invalid = np.zeros((5, 5), dtype=bool)
    invalid[2, 2] = invalid[1, 2] = invalid[3, 2] = invalid[2, 1] = invalid[2, 3] = True
    np.testing.assert_array_equal(valid, ~invalid)
    np.testing.assert_allclose(values[valid], expected, atol=1e-6)
    assert artifact["metadata"]["excluded_count"] == 5


@pytest.mark.parametrize("azimuth,expected", [(270, 246), (90, 1)])
def test_hillshade_non_45_degree_sun_and_valid_backlit_pixels(isolated_store, azimuth, expected):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, plane(grid, 1, 0), grid=grid)
    _, artifact, values, valid = execute(isolated_store, "terrain.hillshade", source,
                                         elevation_unit="m", azimuth=azimuth, altitude=30)
    # Normal is (-1,0,1)/sqrt(2); west-facing light has cos(30)+sin(30) projection.
    assert valid.all()
    np.testing.assert_array_equal(values, np.full((5, 5), expected))
    assert artifact["metadata"]["altitude"] == 30


def test_multidirectional_hillshade_uses_four_lights_at_requested_altitude(isolated_store):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, plane(grid, .6, -.8), grid=grid)
    _, artifact, values, valid = execute(isolated_store, "terrain.hillshade", source,
                                         elevation_unit="m", altitude=20, multidirectional=True)
    altitude = math.radians(20)
    # Aggregate of 225/270/315/360 degree sun vectors, dotted with plane normal.
    average_light = np.array([-math.cos(altitude) * (1 + math.sqrt(2)) / 4,
                              math.cos(altitude) / 4, math.sin(altitude)])
    normal = np.array([-.6, .8, 1]) / math.sqrt(2)
    expected = math.floor(1 + 254 * max(0, min(1, float(np.dot(normal, average_light)))))
    assert valid.all()
    np.testing.assert_array_equal(values, np.full((5, 5), expected))
    assert artifact["metadata"]["light_azimuths"] == [225, 270, 315, 360]


@pytest.mark.parametrize("index,roles", [
    ("NDVI", ("NIR", "red")), ("NDWI", ("green", "NIR")), ("MNDWI", ("green", "SWIR1")), ("NDBI", ("SWIR", "NIR")),
])
def test_named_indices_use_explicit_band_roles_and_calibration_once(isolated_store, index, roles):
    # A=band 3, B=band 1; band 2 is an irrelevant decoy.
    source, _ = save_raster(isolated_store, np.array([
        [[100, 100], [100, 100]], [[900, 900], [900, 900]], [[500, 500], [500, 500]],
    ]), scales=(.002, 1, .001), offsets=(.05, 0, .1))
    _, artifact, values, valid = execute(isolated_store, "raster.index", source,
                                         index=index, band_a=3, band_b=1)
    # Physical A=.6, B=.25, so index=.35/.85.
    assert valid.all()
    np.testing.assert_allclose(values, 7 / 17, atol=1e-7)
    metadata = artifact["metadata"]
    assert (metadata["band_a_role"], metadata["band_b_role"]) == roles
    assert metadata["band_a"] == 3 and metadata["band_b"] == 1
    assert metadata["calibrated_once"] is True


@pytest.mark.parametrize("policy,expected_mask,expected_values,clipped", [
    ("mask", [True, False, False, False, False, False, True, True], [.6, 0, 0], 0),
    ("allow_clipped", [True, False, True, False, False, False, True, True], [.6, 1, 0, 0], 1),
])
def test_spectral_masks_zero_denominator_and_negative_reflectance_policy(
        isolated_store, policy, expected_mask, expected_values, clipped):
    source, _ = save_raster(isolated_store, np.array([
        [[80, 0, -20, 40], [-9999, 50, 30, 5]],
        [[20, 0, 10, -40], [20, -9999, 30, 5]],
    ]), scales=(.01, .01), offsets=(0, 0))
    _, artifact, values, valid = execute(isolated_store, "raster.index", source,
                                         index=" ndvi ", band_a=1, band_b=2, negative_reflectance=policy)
    np.testing.assert_array_equal(valid.ravel(), expected_mask)
    np.testing.assert_allclose(values[valid], expected_values, atol=1e-7)
    assert artifact["metadata"]["clipped_count"] == clipped
    assert artifact["metadata"]["negative_pixel_count"] == 2


@pytest.mark.parametrize("tool,parameters,message", [
    ("terrain.slope", {}, "elevation_unit"),
    ("terrain.slope", {"elevation_unit": "m", "band": 2}, "band"),
    ("terrain.describe", {"elevation_unit": "m", "band": 2}, "band"),
    ("terrain.aspect", {"elevation_unit": "m", "band": 2}, "band"),
    ("terrain.hillshade", {"elevation_unit": "m", "band": 2}, "band"),
    ("terrain.slope", {"elevation_unit": "m", "z_factor": 0}, "z_factor"),
    ("terrain.slope", {"elevation_unit": "m"}, "conflicts"),
    ("raster.index", {"index": "NDVI", "band_a": 1, "band_b": 1}, "distinct"),
    ("raster.index", {"index": "NDVI", "band_a": 1, "band_b": 2}, "band"),
])
def test_invalid_parameters_have_no_run_artifact_or_output_raster(
        api, isolated_store, tool, parameters, message):
    source, _ = save_raster(isolated_store, np.ones((3, 3)), units=("ft",))
    response = api.post("/v1/runs", json={"tool_id": tool, "input": {"source": source, **parameters}})
    assert response.status_code == 422, response.text
    assert message in response.text
    assert isolated_store.list_runs() == []
    assert len(isolated_store.list_rasters()) == 1
    with isolated_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_rotated_geographic_dem_is_rejected_with_reprojection_guidance(api, isolated_store):
    source, _ = save_raster(isolated_store, np.ones((3, 3)), crs="EPSG:4326",
                             grid=Affine(.01, .002, 110, .001, -.01, 25))
    response = api.post("/v1/runs", json={"tool_id": "terrain.slope",
                                         "input": {"source": source, "elevation_unit": "m"}})
    assert response.status_code == 422
    assert "reproject" in response.text
    assert isolated_store.list_runs() == []


@pytest.mark.parametrize("tool,parameters", [
    ("terrain.slope", {"elevation_unit": "m"}),
    ("raster.index", {"index": "NDVI", "band_a": 1, "band_b": 2}),
])
def test_staged_outputs_are_atomic_with_run_and_artifact(isolated_store, monkeypatch, tool, parameters):
    source, _ = save_raster(isolated_store, np.array([np.ones((3, 3)), np.full((3, 3), 2)]))
    original = isolated_store.save_run

    def fail_serialization(record, artifact, media_type, **kwargs):
        return original(record, {**artifact, "invalid_json": float("nan")}, media_type, **kwargs)

    monkeypatch.setattr(isolated_store, "save_run", fail_serialization)
    with pytest.raises(ValueError):
        dispatch(tool, {"source": source, **parameters}, isolated_store, GeoContext())
    assert isolated_store.list_runs() == []
    assert len(isolated_store.list_rasters()) == 1
    with isolated_store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0


def test_terrain_artifact_reference_can_chain_and_preserves_source_version(isolated_store):
    grid = from_origin(500000, 2500000, 30, 30)
    source, descriptor = save_raster(isolated_store, plane(grid, 1, 0), grid=grid)
    record, slope, _, _ = execute(isolated_store, "terrain.slope", source, elevation_unit="m")
    assert record.sources[0]["version"] == descriptor.version
    reference = {"kind": "artifact", "id": record.artifact_id}
    stats_run = dispatch("raster.stats", {"source": reference}, isolated_store, GeoContext())
    stats = isolated_store.get_artifact(stats_run.artifact_id)[0]
    assert stats["metadata"]["mean"] == pytest.approx(45)
    assert stats_run.sources == [{"kind": "artifact", "id": record.artifact_id,
                                 "version": slope["raster"]["version"], "raster_id": slope["raster"]["id"]}]


@pytest.mark.parametrize("count", [1, 2])
def test_module_registration_and_router_context_are_raster_specific(api, isolated_store, monkeypatch, count):
    from app import main

    source, descriptor = save_raster(isolated_store, np.array([np.ones((3, 3)), np.full((3, 3), 2)])[:count])
    tools = {t["id"]: t for t in api.get("/v1/tools").json()["tools"]}
    assert {tools[t]["module_id"] for t in ("terrain.describe", "terrain.slope", "terrain.aspect", "terrain.hillshade")} == {"terrain.analysis"}
    assert tools["raster.index"]["module_id"] == "spectral.analysis"
    seen = []

    def unavailable(goal, candidates, **metadata):
        seen.append((candidates, metadata))
        raise main.JevUnavailable("synthetic unavailable")

    monkeypatch.setattr(main, "choose_tool", unavailable)
    response = api.post("/v1/decisions/tool", json={"goal": "Calculate DEM slope", "raster_id": source["id"]})
    assert response.status_code == 503
    candidates, metadata = seen[0]
    candidate_ids = {c["id"] for c in candidates}
    assert {"terrain.slope", "terrain.aspect", "terrain.hillshade"}.issubset(candidate_ids)
    assert ("raster.index" in candidate_ids) is (count >= 2)
    assert metadata["raster"]["id"] == descriptor.id
    assert metadata["raster"]["version"] == descriptor.version
    assert "pixels" not in metadata["raster"]



def test_allowed_negative_spectral_values_keep_bounded_ratio_without_clipping(isolated_store):
    source, _ = save_raster(isolated_store, np.array([
        [[-8, -2], [-8, -2]], [[-2, -8], [-2, -8]],
    ]))
    _, artifact, values, valid = execute(isolated_store, "raster.index", source,
                                         index="NDWI", band_a=1, band_b=2,
                                         negative_reflectance="allow_clipped")
    assert valid.all()
    np.testing.assert_allclose(values, [[.6, -.6], [.6, -.6]], atol=1e-7)
    assert artifact["metadata"]["clipped_count"] == 0
    assert artifact["metadata"]["negative_pixel_count"] == 4



@pytest.mark.parametrize("declared_unit,message", [
    ("km", "conflicts"), ("degree", "not a supported"), ("%", "not a supported"),
    ("mm/year", "not a supported"), ("mm-year", "not a supported"),
])
def test_declared_nonmatching_elevation_units_fail_runtime_and_preflight(
        api, isolated_store, declared_unit, message):
    from app.registry import SourceState, get_registration

    source, descriptor = save_raster(isolated_store, np.ones((3, 3)), units=(declared_unit,))
    payload = {"source": source, "elevation_unit": "m"}
    registration = get_registration("terrain.slope")
    validated = registration.model.model_validate(payload)
    with pytest.raises(ValueError, match=message):
        registration.preflight(validated, {"source": SourceState(descriptor)})
    response = api.post("/v1/runs", json={"tool_id": "terrain.slope", "input": payload})
    assert response.status_code == 422
    assert message in response.text
    assert isolated_store.list_runs() == []
    assert len(isolated_store.list_rasters()) == 1


def test_declared_kilometre_elevation_is_converted_to_metres_exactly_once(isolated_store):
    from app.registry import SourceState, get_registration

    grid = from_origin(500000, 2500000, 30, 30)
    heights_m = plane(grid, .3, .4, height=3000)
    source, descriptor = save_raster(isolated_store, heights_m / 1000, grid=grid, units=("km",))
    registration = get_registration("terrain.slope")
    data = registration.model.model_validate({"source": source, "elevation_unit": "km", "unit": "percent"})
    state = registration.preflight(data, {"source": SourceState(descriptor)})
    assert state.descriptor.bands[0].unit == "percent"
    _, artifact, values, valid = execute(isolated_store, "terrain.slope", source,
                                         elevation_unit="km", unit="percent")
    assert valid.all()
    np.testing.assert_allclose(values, 50, atol=2e-5)
    assert artifact["metadata"]["height_unit_factor_to_m"] == 1000


@pytest.mark.parametrize("units", [None, ("",)])
def test_missing_band_unit_allows_explicit_manual_metres(isolated_store, units):
    from app.registry import SourceState, get_registration

    grid = from_origin(500000, 2500000, 30, 30)
    source, descriptor = save_raster(isolated_store, plane(grid, 1, 0), grid=grid, units=units)
    registration = get_registration("terrain.slope")
    data = registration.model.model_validate({"source": source, "elevation_unit": "m"})
    state = registration.preflight(data, {"source": SourceState(descriptor)})
    assert state.descriptor.bands[0].unit == "degree"
    _, _, values, valid = execute(isolated_store, "terrain.slope", source, elevation_unit="m")
    assert valid.all()
    np.testing.assert_allclose(values, 45, atol=1e-6)


def test_multidirectional_backlit_directions_cannot_cancel_frontlit_illumination(isolated_store):
    grid = from_origin(500000, 2500000, 30, 30)
    source, _ = save_raster(isolated_store, plane(grid, 1, 3), grid=grid)
    # Normal (-1,-3,1)/sqrt(11): 225/270 face the plane; 315/360 face away.
    for azimuth, expected in [(225, 208), (270, 109), (315, 1), (360, 1)]:
        _, _, single, valid = execute(isolated_store, "terrain.hillshade", source,
                                      elevation_unit="m", altitude=45, azimuth=azimuth)
        assert valid.all()
        np.testing.assert_array_equal(single, np.full((5, 5), expected))
    _, _, multiple, valid = execute(isolated_store, "terrain.hillshade", source,
                                    elevation_unit="m", altitude=45, multidirectional=True)
    # Only the two positive analytic dot products contribute to illumination.
    illumination = ((2 + 1 / math.sqrt(2)) + math.sqrt(2)) / (4 * math.sqrt(11))
    expected = math.floor(1 + 254 * illumination)
    assert valid.all()
    np.testing.assert_array_equal(multiple, np.full((5, 5), expected))
    assert abs(expected - (208 + 109 + 1 + 1) / 4) <= 1


@pytest.mark.parametrize("tool,parameters,expected_unit", [
    ("terrain.slope", {"elevation_unit": "m", "unit": "degree"}, "degree"),
    ("terrain.slope", {"elevation_unit": "m", "unit": "percent"}, "percent"),
    ("terrain.aspect", {"elevation_unit": "m"}, "degree"),
    ("terrain.hillshade", {"elevation_unit": "m"}, None),
    ("raster.index", {"index": "NDVI", "band_a": 1, "band_b": 2}, None),
])
def test_preflight_units_match_real_output_instead_of_copying_source_height_units(
        isolated_store, tool, parameters, expected_unit):
    from app.registry import SourceState, get_registration

    source, descriptor = save_raster(isolated_store, np.array([np.ones((3, 3)), np.full((3, 3), 2)]),
                                     units=("m", "m"))
    registration = get_registration(tool)
    data = registration.model.model_validate({"source": source, **parameters})
    preview = registration.preflight(data, {"source": SourceState(descriptor)}).descriptor
    assert preview.count == 1
    assert preview.bands[0].unit == expected_unit
    _, artifact, _, _ = execute(isolated_store, tool, source, **parameters)
    assert artifact["raster"]["bands"][0]["unit"] == expected_unit
