"""Real bounded GIS files verify normalization, provenance and transport guards."""

import base64
import hashlib
from io import BytesIO
import json
import struct
import warnings
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from pyogrio import raw
from pyproj import CRS, Transformer
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point

from app import file_resources
from app.main import app


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def envelope(filename, blob, **changes):
    return {"filename": filename, "content_base64": base64.b64encode(blob).decode(), **changes}


def write_points(path, *, driver, crs="EPSG:3857", layer="schools"):
    coordinates = [(114.1694, 22.3193), (114.1744, 22.3193)]
    if crs:
        forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        coordinates = [forward.transform(*p) for p in coordinates]
    else:
        # Missing CRS files still contain real projected source coordinates.
        forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
        coordinates = [forward.transform(*p) for p in coordinates]
    raw.write(path, geometry=np.array([Point(*p).wkb for p in coordinates], dtype=object),
              field_data=[np.array(["学校 A", "学校 B"], dtype=object), np.array([120, 80], dtype=np.int32)],
              fields=["name", "pupils"], layer=layer, driver=driver, geometry_type="Point",
              crs=CRS.from_user_input(crs).to_wkt() if crs else None, encoding="UTF-8")
    return path.read_bytes()


def zip_components(path):
    result = BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for component in sorted(path.parent.glob(path.stem + ".*")):
            archive.write(component, component.name)
    return result.getvalue()


def raster_bytes(*, crs="EPSG:3857", values=None, scales=(.1, .2), offsets=(-1, 2)):
    if values is None:
        values = np.array([[[0, -9999], [10, 20]], [[-9999, 30], [40, 50]]], dtype="int16")
    if values.ndim == 2:
        values = values[None]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=values.shape[2], height=values.shape[1],
                      count=values.shape[0], dtype=values.dtype, crs=crs,
                      transform=from_origin(12700000, 2550000, 100, 100), nodata=-9999) as ds:
            ds.write(values)
            if scales:
                ds.scales = scales
            if offsets:
                ds.offsets = offsets
            ds.set_band_description(1, "Elevation")
            ds.set_band_unit(1, "m")
        return mem.read()


def assert_empty_store(store):
    assert store.list_datasets() == []
    assert store.list_rasters() == []


@pytest.mark.parametrize("suffix,driver", [
    (".fgb", "FlatGeobuf"), (".gpkg", "GPKG"), (".zip", "ESRI Shapefile"),
])
def test_real_projected_vectors_preserve_chinese_attributes_and_provenance(
        api, isolated_store, tmp_path, suffix, driver):
    path = tmp_path / ("schools.shp" if suffix == ".zip" else "schools" + suffix)
    blob = write_points(path, driver=driver)
    if suffix == ".zip":
        blob = zip_components(path)
    payload = envelope("学校" + suffix, blob, name="Imported schools")
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    inspection = inspected.json()
    assert inspection["kind"] == "vector"
    assert len(inspection["layers"]) == 1
    assert inspection["layers"][0]["crs"] == "EPSG:3857"
    assert inspection["layers"][0]["feature_count"] == 2
    assert set(inspection["layers"][0]["fields"]) == {"name", "pupils"}
    assert_empty_store(isolated_store)

    imported = api.post("/v1/files/import", json=payload)
    assert imported.status_code == 201, imported.text
    resource = imported.json()
    descriptor, collection = isolated_store.get_dataset(resource["resource"]["id"])
    assert resource["kind"] == "dataset" and resource["resource"]["version"] == descriptor.version
    assert descriptor.name == "Imported schools" and descriptor.feature_count == 2
    origin = descriptor.provenance
    assert origin["filename"] == "学校" + suffix
    assert origin["source_sha256"] == hashlib.sha256(blob).hexdigest()
    assert origin["source_crs"] == "EPSG:3857" and origin["output_crs"] == "EPSG:4326"
    assert collection["metadata"]["origin"] == origin
    features = {f["properties"]["name"]: f for f in collection["features"]}
    assert features["学校 A"]["properties"]["pupils"] == 120
    assert features["学校 B"]["properties"]["pupils"] == 80
    assert features["学校 A"]["geometry"]["coordinates"] == pytest.approx([114.1694, 22.3193], abs=1e-8)
    assert features["学校 B"]["geometry"]["coordinates"] == pytest.approx([114.1744, 22.3193], abs=1e-8)
    reloaded = api.get("/v1/datasets/" + descriptor.id).json()
    assert reloaded["provenance"] == origin


def test_real_multilayer_geopackage_requires_selection(api, isolated_store, tmp_path):
    path = tmp_path / "multi.gpkg"
    write_points(path, driver="GPKG", layer="schools")
    blob = write_points(path, driver="GPKG", layer="clinics")
    payload = envelope("multi.gpkg", blob)
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    assert {layer["name"] for layer in inspected.json()["layers"]} == {"schools", "clinics"}
    for changes in ({}, {"layer": "not-present"}):
        rejected = api.post("/v1/files/import", json={**payload, **changes})
        assert rejected.status_code == 422
        assert_empty_store(isolated_store)
    selected = api.post("/v1/files/import", json={**payload, "layer": "clinics"})
    assert selected.status_code == 201, selected.text
    assert selected.json()["descriptor"]["provenance"]["layer"] == "clinics"
    assert selected.json()["descriptor"]["feature_count"] == 2


def test_missing_vector_crs_requires_explicit_actual_crs(api, isolated_store, tmp_path):
    path = tmp_path / "unknown.fgb"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        blob = write_points(path, driver="FlatGeobuf", crs=None)
    payload = envelope(path.name, blob)
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200
    assert inspected.json()["layers"][0]["crs"] is None
    rejected = api.post("/v1/files/import", json=payload)
    assert rejected.status_code == 422
    assert "CRS" in rejected.json()["detail"]
    assert_empty_store(isolated_store)
    accepted = api.post("/v1/files/import", json={**payload, "source_crs": "EPSG:3857"})
    assert accepted.status_code == 201, accepted.text
    _, collection = isolated_store.get_dataset(accepted.json()["resource"]["id"])
    coordinates = sorted(f["geometry"]["coordinates"] for f in collection["features"])
    assert coordinates[0] == pytest.approx([114.1694, 22.3193], abs=1e-8)


@pytest.mark.parametrize("kind", ["vector", "raster"])
def test_declared_crs_cannot_be_overridden(api, isolated_store, tmp_path, kind):
    if kind == "vector":
        blob = write_points(tmp_path / "known.fgb", driver="FlatGeobuf")
        filename = "known.fgb"
    else:
        blob, filename = raster_bytes(), "known.tif"
    rejected = api.post("/v1/files/import", json=envelope(filename, blob, source_crs="EPSG:4326"))
    assert rejected.status_code == 422
    assert "conflicts" in rejected.json()["detail"]
    assert_empty_store(isolated_store)


def test_real_geotiff_preserves_per_band_masks_calibration_and_content_identity(api, isolated_store):
    blob = raster_bytes()
    payload = envelope("measurement.tif", blob, name="Measurement")
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    assert {k: inspected.json()[k] for k in ("kind", "width", "height", "count", "crs")} == {
        "kind": "raster", "width": 2, "height": 2, "count": 2, "crs": "EPSG:3857"}
    assert_empty_store(isolated_store)
    imported = api.post("/v1/files/import", json=payload)
    assert imported.status_code == 201, imported.text
    descriptor, normalized = isolated_store.get_raster(imported.json()["resource"]["id"])
    assert descriptor.version == "sha256:" + hashlib.sha256(normalized).hexdigest()
    assert imported.json()["resource"]["version"] == descriptor.version
    assert descriptor.provenance["source_sha256"] == hashlib.sha256(blob).hexdigest()
    assert descriptor.provenance["filename"] == "measurement.tif"
    assert descriptor.crs == "EPSG:3857"
    assert [band.dtype for band in descriptor.bands] == ["float64", "float64"]
    assert [band.valid_count for band in descriptor.bands] == [3, 3]
    assert descriptor.bands[0].name == "Elevation" and descriptor.bands[0].unit == "m"
    assert descriptor.bands[0].mean == pytest.approx(0)
    assert descriptor.bands[1].mean == pytest.approx(10)
    with MemoryFile(normalized) as mem, mem.open() as ds:
        assert ds.driver == "GTiff" and ds.crs.to_string() == "EPSG:3857"
        assert ds.scales == (.1, .2) and ds.offsets == (-1, 2)
        values = ds.read(masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(values),
                                      [[[False, True], [False, False]], [[True, False], [False, False]]])
        np.testing.assert_allclose(values[0].compressed(), [0, 10, 20])
        np.testing.assert_allclose(values[1].compressed(), [30, 40, 50])


def test_real_ascii_grid_requires_crs_and_normalizes_nodata(api, isolated_store):
    blob = b"ncols 2\nnrows 2\nxllcorner 114\nyllcorner 22\ncellsize 0.01\nNODATA_value -9999\n1 2\n-9999 4\n"
    payload = envelope("elevation.asc", blob)
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["driver"] == "AAIGrid" and inspected.json()["crs"] is None
    assert api.post("/v1/files/import", json=payload).status_code == 422
    assert_empty_store(isolated_store)
    accepted = api.post("/v1/files/import", json={**payload, "source_crs": "EPSG:4326"})
    assert accepted.status_code == 201, accepted.text
    descriptor, normalized = isolated_store.get_raster(accepted.json()["resource"]["id"])
    assert descriptor.bands[0].dtype == "float64" and descriptor.bands[0].valid_count == 3
    assert descriptor.bands[0].mean == pytest.approx(7 / 3)
    assert descriptor.provenance["driver"] == "AAIGrid"
    with MemoryFile(normalized) as mem, mem.open() as ds:
        assert ds.crs.to_string() == "EPSG:4326"
        assert np.ma.getmaskarray(ds.read(1, masked=True))[1, 0]


@pytest.mark.parametrize("filename", [
    "../school.geojson", "/tmp/school.geojson", "folder/school.geojson",
    r"C:\school.geojson", "C:school.geojson", "school\n.geojson", "school\x00.geojson",
])
def test_filename_paths_never_reach_native_decode(api, isolated_store, filename):
    response = api.post("/v1/files/import", json=envelope(filename, b"not decoded"))
    assert response.status_code == 422
    assert "filename" in response.json()["detail"].lower()
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
@pytest.mark.parametrize("payload,status", [
    ({"filename": "a.geojson", "content_base64": "not!base64"}, 422),
    ({"filename": "a.geojson", "content_base64": ""}, 413),
    ({"filename": "a.exe", "content_base64": "YWJj"}, 422),
    ({"filename": "a.geojson", "content_base64": "YWJj", "source_crs": "https://example.invalid/crs"}, 422),
    ({"filename": "a.geojson", "content_base64": "YWJj", "server_path": "/tmp/a"}, 422),
])
def test_invalid_envelopes_are_rejected_without_storage(api, isolated_store, endpoint, payload, status):
    response = api.post("/v1/files/" + endpoint, json=payload)
    assert response.status_code == status
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_file_and_request_limits_are_enforced(api, isolated_store, endpoint):
    # Exercise the real transport limit without generating a native GIS resource.
    response = api.post("/v1/files/" + endpoint, json=envelope("a.tif", b"x" * (16 * 1024 * 1024 + 1)))
    assert response.status_code == 413
    response = api.post("/v1/files/" + endpoint, content=b" " * (24 * 1024 * 1024 + 1),
                        headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert_empty_store(isolated_store)


def make_zip(names):
    output = BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in names:
                archive.writestr(name, b"synthetic")
    return output.getvalue()


@pytest.mark.parametrize("names", [
    ["../school.shp", "school.shx", "school.dbf"],
    ["/school.shp", "school.shx", "school.dbf"],
    [r"nested\school.shp", "school.shx", "school.dbf"],
    ["school.shp", "school.shx", "school.dbf", "SCHOOL.DBF"],
    ["school.shp", "school.shx", "school.dbf", "run.py"],
    ["school.shp", "school.shx"],
    ["school.shp", "other.shx", "school.dbf"],
])
def test_unsafe_zip_components_are_rejected(api, isolated_store, names):
    response = api.post("/v1/files/import", json=envelope("schools.zip", make_zip(names)))
    assert response.status_code == 422
    assert "GIS file could not be decoded" not in response.json()["detail"]
    assert_empty_store(isolated_store)


def test_encrypted_zip_components_are_rejected_before_extraction(api, isolated_store):
    blob = bytearray(make_zip(["school.shp", "school.shx", "school.dbf"]))
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = 0
        while True:
            at = blob.find(signature, at)
            if at < 0:
                break
            flags = struct.unpack_from("<H", blob, at + flag_offset)[0]
            struct.pack_into("<H", blob, at + flag_offset, flags | 1)
            at += len(signature)
    rejected = api.post("/v1/files/import", json=envelope("schools.zip", bytes(blob)))
    assert rejected.status_code == 422
    assert "archive" in rejected.json()["detail"].lower()
    assert_empty_store(isolated_store)


def test_zip_expansion_is_bounded(api, isolated_store):
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("school.shp", b"x" * (32 * 1024 * 1024 + 1))
        archive.writestr("school.shx", b"x")
        archive.writestr("school.dbf", b"x")
    response = api.post("/v1/files/import", json=envelope("schools.zip", output.getvalue()))
    assert response.status_code == 413
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("suffix", [".kml", ".gml", ".gpx"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_entities_and_dtd_are_rejected(api, isolated_store, suffix, encoding):
    text = "<!DOCTYPE kml [<!ENTITY demo \"harmless\">]><kml><name>&demo;</name></kml>"
    payload = envelope("schools" + suffix, text.encode(encoding))
    response = api.post("/v1/files/import", json=payload)
    assert response.status_code == 422
    assert "XML" in response.json()["detail"]
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_vrt_disguised_as_tiff_is_rejected(api, isolated_store, endpoint):
    blob = b"<VRTDataset rasterXSize=\"2\" rasterYSize=\"2\"><SRS>EPSG:4326</SRS></VRTDataset>"
    response = api.post("/v1/files/" + endpoint, json=envelope("danger.tif", blob))
    assert response.status_code == 422
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_raster_pixel_limit_is_checked_before_read(api, isolated_store, monkeypatch, endpoint):
    blob = raster_bytes()
    monkeypatch.setattr(file_resources, "MAX_PIXELS", 3)
    rejected = api.post("/v1/files/" + endpoint, json=envelope("small.tif", blob))
    assert rejected.status_code == 413
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("suffix", [".geojson", ".json", ".kml", ".gpx", ".gml"])
def test_real_text_vector_formats_import_without_attribute_loss(api, isolated_store, tmp_path, suffix):
    changes = {}
    if suffix in (".geojson", ".json"):
        blob = json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]},
             "properties": {"name": "学校 A"}}]}, ensure_ascii=False).encode()
    elif suffix == ".kml":
        blob = (
            "<kml xmlns=\"http://www.opengis.net/kml/2.2\"><Document><Placemark><name>学校 A</name>"
            "<Point><coordinates>114.1694,22.3193</coordinates></Point></Placemark></Document></kml>"
        ).encode()
    elif suffix == ".gpx":
        blob = (
            "<gpx version=\"1.1\" creator=\"synthetic\" xmlns=\"http://www.topografix.com/GPX/1/1\">"
            "<wpt lat=\"22.3193\" lon=\"114.1694\"><name>学校 A</name></wpt></gpx>"
        ).encode()
        # GPX exposes several standard layers even when only waypoints contain data.
        changes["layer"] = "waypoints"
    else:
        blob = write_points(tmp_path / "school.gml", driver="GML", crs="EPSG:4326")
    payload = envelope("school" + suffix, blob, **changes)
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    imported = api.post("/v1/files/import", json=payload)
    assert imported.status_code == 201, imported.text
    _, collection = isolated_store.get_dataset(imported.json()["resource"]["id"])
    matching = [f for f in collection["features"] if "学校 A" in f["properties"].values()]
    assert len(matching) == 1
    assert matching[0]["geometry"]["coordinates"][:2] == pytest.approx([114.1694, 22.3193], abs=1e-8)


@pytest.mark.parametrize("kind", ["vector", "raster"])
def test_storage_failure_is_distinct_from_invalid_file(api, isolated_store, tmp_path, monkeypatch, kind):
    if kind == "vector":
        blob = write_points(tmp_path / "school.fgb", driver="FlatGeobuf")
        filename, method = "school.fgb", "save_dataset"
    else:
        blob, filename, method = raster_bytes(), "measurement.tif", "save_raster"

    def unavailable(*args, **kwargs):
        raise RuntimeError("private database path and credential")

    monkeypatch.setattr(isolated_store, method, unavailable)
    response = api.post("/v1/files/import", json=envelope(filename, blob))
    assert response.status_code == 503
    assert "storage" in response.json()["detail"].lower()
    assert "private" not in response.text and "credential" not in response.text
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("value,status", [
    (2**53 - 1, 201), (2**53 + 1, 422), (-(2**53 + 1), 422),
])
def test_int64_raster_normalization_preserves_exact_values_or_rejects(api, isolated_store, value, status):
    blob = raster_bytes(values=np.array([[value]], dtype="int64"), scales=(1,), offsets=(0,))
    response = api.post("/v1/files/import", json=envelope("large-integers.tif", blob))
    assert response.status_code == status, response.text
    if status == 201:
        descriptor, normalized = isolated_store.get_raster(response.json()["resource"]["id"])
        assert descriptor.bands[0].minimum == value
        with MemoryFile(normalized) as mem, mem.open() as ds:
            assert int(ds.read(1)[0, 0]) == value
    else:
        assert "exact" in response.json()["detail"]
        assert_empty_store(isolated_store)


def test_vector_feature_limit_rejects_before_storage(api, isolated_store, tmp_path, monkeypatch):
    blob = write_points(tmp_path / "schools.fgb", driver="FlatGeobuf")
    monkeypatch.setattr(file_resources, "MAX_FEATURES", 1)
    response = api.post("/v1/files/import", json=envelope("schools.fgb", blob))
    assert response.status_code == 413
    assert_empty_store(isolated_store)


def test_null_geometries_need_explicit_cleanup(api, isolated_store):
    blob = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]},
         "properties": {"name": "valid"}},
        {"type": "Feature", "geometry": None, "properties": {"name": "null"}},
    ]}).encode()
    response = api.post("/v1/files/import", json=envelope("mixed.geojson", blob))
    assert response.status_code == 422
    assert "null geometries" in response.json()["detail"]
    assert_empty_store(isolated_store)



@pytest.mark.parametrize("suffix", [".geojson", ".json", ".gml", ".kml", ".gpx", ".fgb", ".gpkg"])
@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_renamed_ogrvrt_is_rejected_before_any_gdal_vector_call(
        api, isolated_store, tmp_path, monkeypatch, suffix, endpoint):
    source = tmp_path / "source.geojson"
    source.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "synthetic"},
         "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}}]}))
    vrt = (
        "<OGRVRTDataSource><OGRVRTLayer name=\"schools\">"
        "<SrcDataSource relativeToVRT=\"0\">" + str(source) + "</SrcDataSource>"
        "<GeometryType>wkbPoint</GeometryType></OGRVRTLayer></OGRVRTDataSource>"
    ).encode()

    def forbidden(*args, **kwargs):
        pytest.fail("untrusted OGRVRT must be rejected before a GDAL vector call")

    monkeypatch.setattr(file_resources.pyogrio, "list_layers", forbidden)
    monkeypatch.setattr(file_resources.pyogrio, "read_info", forbidden)
    monkeypatch.setattr(file_resources.raw, "read", forbidden)
    response = api.post("/v1/files/" + endpoint, json=envelope("renamed" + suffix, vrt))
    assert response.status_code == 422
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_ogrvrt_disguised_as_zipped_shapefile_is_rejected_before_gdal(
        api, isolated_store, monkeypatch, endpoint):
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("schools.shp", b"<OGRVRTDataSource/>")
        archive.writestr("schools.shx", b"synthetic")
        archive.writestr("schools.dbf", b"synthetic")

    def forbidden(*args, **kwargs):
        pytest.fail("invalid Shapefile signature must be rejected before GDAL")

    monkeypatch.setattr(file_resources.pyogrio, "list_layers", forbidden)
    monkeypatch.setattr(file_resources.pyogrio, "read_info", forbidden)
    monkeypatch.setattr(file_resources.raw, "read", forbidden)
    response = api.post("/v1/files/" + endpoint, json=envelope("schools.zip", output.getvalue()))
    assert response.status_code == 422
    assert "Shapefile signature" in response.json()["detail"]
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("feature_id,property_id", [(0, "property-zero"), (42, 9001), ("school-a", "keep-me")])
@pytest.mark.parametrize("root_type", ["Feature", "FeatureCollection"])
def test_geojson_preserves_numeric_and_string_feature_ids_and_properties_id(
        api, isolated_store, feature_id, property_id, root_type):
    feature = {"type": "Feature", "id": feature_id,
               "properties": {"id": property_id, "name": "学校 A", "nested": {"values": [1, None, True]}},
               "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}}
    body = feature if root_type == "Feature" else {"type": "FeatureCollection", "features": [feature]}
    response = api.post("/v1/files/import", json=envelope("identity.geojson", json.dumps(body).encode()))
    assert response.status_code == 201, response.text
    _, collection = isolated_store.get_dataset(response.json()["resource"]["id"])
    actual = collection["features"][0]
    assert type(actual["id"]) is type(feature_id) and actual["id"] == feature_id
    assert actual["properties"] == feature["properties"]
    assert actual["geometry"] == feature["geometry"]


@pytest.mark.parametrize("feature_id,property_id", [(0, "property-zero"), (42, 9001), ("school-a", "keep-me")])
def test_projected_geojson_changes_coordinates_and_preserves_feature_identity(
        api, isolated_store, feature_id, property_id):
    forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    coordinates = list(forward.transform(114.1694, 22.3193))
    properties = {"id": property_id, "name": "学校 A", "pupils": 120}
    body = {"type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:3857"}},
            "features": [{"type": "Feature", "id": feature_id, "properties": properties,
                          "geometry": {"type": "Point", "coordinates": coordinates}}]}
    response = api.post("/v1/files/import", json=envelope("projected.json", json.dumps(body).encode()))
    assert response.status_code == 201, response.text
    descriptor, collection = isolated_store.get_dataset(response.json()["resource"]["id"])
    actual = collection["features"][0]
    assert type(actual["id"]) is type(feature_id) and actual["id"] == feature_id
    assert actual["properties"] == properties
    assert actual["geometry"]["coordinates"] == pytest.approx([114.1694, 22.3193], abs=1e-8)
    assert descriptor.provenance["source_crs"] == "EPSG:3857"
    assert descriptor.provenance["output_crs"] == "EPSG:4326"
    assert "crs" not in collection



@pytest.mark.parametrize("prefix", ["", "gml:"])
@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_ogrvrt_cannot_bypass_gml_root_guard_using_gml_namespace(
        api, isolated_store, tmp_path, monkeypatch, prefix, endpoint):
    source = tmp_path / "source.geojson"
    source.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "synthetic"},
         "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}}]}))
    namespace = "xmlns:gml" if prefix else "xmlns"
    vrt = (
        "<" + prefix + "OGRVRTDataSource " + namespace + "=\"http://www.opengis.net/gml\">"
        "<" + prefix + "OGRVRTLayer name=\"schools\">"
        "<" + prefix + "SrcDataSource relativeToVRT=\"0\">" + str(source)
        + "</" + prefix + "SrcDataSource><" + prefix + "GeometryType>wkbPoint</"
        + prefix + "GeometryType></" + prefix + "OGRVRTLayer></" + prefix + "OGRVRTDataSource>"
    ).encode()

    def forbidden(*args, **kwargs):
        pytest.fail("GML namespace must not allow OGRVRT to reach GDAL")

    monkeypatch.setattr(file_resources.pyogrio, "list_layers", forbidden)
    monkeypatch.setattr(file_resources.pyogrio, "read_info", forbidden)
    monkeypatch.setattr(file_resources.raw, "read", forbidden)
    response = api.post("/v1/files/" + endpoint, json=envelope("namespace-bypass.gml", vrt))
    assert response.status_code == 422
    assert "XML root" in response.json()["detail"]
    assert_empty_store(isolated_store)



@pytest.mark.parametrize("driver,suffix,has_nodata", [
    ("HFA", ".img", True), ("JP2OpenJPEG", ".jp2", False),
])
def test_real_img_and_lossless_jp2_preserve_declared_pixels_and_projected_grid(
        api, isolated_store, tmp_path, driver, suffix, has_nodata):
    from rasterio.shutil import copy as copy_raster

    values = np.arange(64, dtype="int16").reshape(8, 8)
    if has_nodata:
        values[1, 1] = -9999
    grid = from_origin(500000, 2500000, 30, 30)
    target = tmp_path / ("synthetic" + suffix)
    options = {"QUALITY": 100, "REVERSIBLE": "YES", "RESOLUTIONS": 1} if driver == "JP2OpenJPEG" else {}
    with MemoryFile() as source:
        with source.open(driver="GTiff", width=8, height=8, count=1, dtype="int16",
                         crs="EPSG:32648", transform=grid, nodata=-9999 if has_nodata else None) as ds:
            ds.write(values, 1)
        copy_raster(source.name, target, driver=driver, **options)
    # Send the main file bytes only, exactly as the browser upload does.
    blob = target.read_bytes()
    payload = envelope("synthetic" + suffix, blob)
    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["driver"] == driver
    assert inspected.json()["crs"] == "EPSG:32648"
    assert inspected.json()["width"] == inspected.json()["height"] == 8
    assert_empty_store(isolated_store)
    imported = api.post("/v1/files/import", json=payload)
    assert imported.status_code == 201, imported.text
    descriptor, normalized = isolated_store.get_raster(imported.json()["resource"]["id"])
    valid = values != -9999 if has_nodata else np.ones(values.shape, dtype=bool)
    assert descriptor.crs == "EPSG:32648"
    assert descriptor.provenance["driver"] == driver
    assert descriptor.provenance["source_sha256"] == hashlib.sha256(blob).hexdigest()
    assert descriptor.bands[0].dtype == "float64"
    assert descriptor.bands[0].valid_count == int(valid.sum())
    assert descriptor.bands[0].mean == pytest.approx(float(values[valid].mean()))
    assert descriptor.version == "sha256:" + hashlib.sha256(normalized).hexdigest()
    with MemoryFile(normalized) as result, result.open() as ds:
        assert ds.driver == "GTiff" and ds.crs.to_string() == "EPSG:32648"
        assert ds.transform == grid
        actual = ds.read(1, masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(actual), ~valid)
        np.testing.assert_array_equal(actual.compressed(), values[valid])

def test_direct_shapefile_components_use_bounded_archive_validation(api, isolated_store, tmp_path):
    path = tmp_path / "schools.shp"
    write_points(path, driver="ESRI Shapefile")
    components = [envelope(p.name, p.read_bytes()) for p in sorted(tmp_path.glob("schools.*"))]
    payload = {"filename": "schools.zip", "components": components}
    inspection = api.post("/v1/files/inspect", json=payload)
    assert inspection.status_code == 200, inspection.text
    assert inspection.json()["layers"][0]["crs"] == "EPSG:3857"
    result = api.post("/v1/files/import", json=payload)
    assert result.status_code == 201, result.text
    _, collection = isolated_store.get_dataset(result.json()["resource"]["id"])
    feature = next(f for f in collection["features"] if f["properties"]["name"] == "学校 A")
    assert feature["geometry"]["coordinates"] == pytest.approx([114.1694, 22.3193], abs=1e-8)


@pytest.mark.parametrize("component_name", ["../schools.prj", "schools.py", "schools\\prj"])
def test_direct_components_cannot_bypass_archive_guards(api, isolated_store, component_name):
    components = [envelope(name, b"synthetic") for name in ["schools.shp", "schools.shx", "schools.dbf", component_name]]
    result = api.post("/v1/files/inspect", json={"filename": "schools.zip", "components": components})
    assert result.status_code == 422
    assert_empty_store(isolated_store)


def test_missing_shapefile_components_are_named(api, isolated_store):
    result = api.post("/v1/files/inspect", json=envelope("schools.zip", make_zip(["schools.shp", "schools.prj"])))
    assert result.status_code == 422
    assert ".shx" in result.json()["detail"] and ".dbf" in result.json()["detail"]
    assert_empty_store(isolated_store)


def test_explicit_correction_of_wrong_geojson_crs_preserves_provenance(api, isolated_store):
    xy = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform(114.1694, 22.3193)
    body = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
            "features": [{"type": "Feature", "id": 7, "properties": {"name": "school"},
                          "geometry": {"type": "Point", "coordinates": list(xy)}}]}
    payload = envelope("wrong.geojson", json.dumps(body).encode(), source_crs="EPSG:3857")
    assert api.post("/v1/files/import", json=payload).status_code == 422
    result = api.post("/v1/files/import", json={**payload, "override_source_crs": True})
    assert result.status_code == 201, result.text
    descriptor, collection = isolated_store.get_dataset(result.json()["resource"]["id"])
    assert descriptor.provenance["declared_source_crs"] == "EPSG:4326"
    assert descriptor.provenance["source_crs"] == "EPSG:3857"
    assert descriptor.provenance["source_crs_override"] is True
    assert collection["features"][0]["geometry"]["coordinates"] == pytest.approx([114.1694, 22.3193], abs=1e-8)


def test_override_requires_explicit_crs(api, isolated_store):
    payload = envelope("known.tif", raster_bytes(), override_source_crs=True)
    result = api.post("/v1/files/import", json=payload)
    assert result.status_code == 422
    assert "requires" in result.json()["detail"]
    assert_empty_store(isolated_store)

def invalid_polygon_payload(coordinates, **changes):
    return envelope("invalid.geojson", json.dumps({"type": "FeatureCollection",
        "features": [{"type": "Feature", "id": 12, "properties": {"name": "keep"},
        "geometry": {"type": "Polygon", "coordinates": [coordinates]}}]}).encode(), **changes)


def test_invalid_geometry_repair_is_explicit_and_audited(api, isolated_store):
    payload = invalid_polygon_payload([[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]])
    rejected = api.post("/v1/files/import", json=payload)
    assert rejected.status_code == 422
    assert "invalid geometry topology" in rejected.json()["detail"]
    assert_empty_store(isolated_store)
    result = api.post("/v1/files/import", json={**payload, "repair_geometry": True})
    assert result.status_code == 201, result.text
    descriptor, collection = isolated_store.get_dataset(result.json()["resource"]["id"])
    assert descriptor.provenance["repaired_feature_count"] == 1
    assert descriptor.provenance["geometry_repair"] == "shapely.make_valid"
    assert descriptor.provenance["source_crs"] == "EPSG:4326"
    feature = collection["features"][0]
    assert feature["id"] == 12 and feature["properties"] == {"name": "keep"}
    assert feature["geometry"]["type"] == "MultiPolygon"


@pytest.mark.parametrize("coordinates,message", [
    ([[0, 0], [2, 0], [2, 2], [1, 2], [1, 3], [1, 2], [0, 2], [0, 0]], "unsupported"),
    ([[200, 0], [202, 2], [200, 2], [202, 0], [200, 0]], "WGS84"),
])
def test_repair_cannot_bypass_geometry_types_or_coordinate_bounds(api, isolated_store, coordinates, message):
    result = api.post("/v1/files/import", json=invalid_polygon_payload(coordinates, repair_geometry=True))
    assert result.status_code == 422
    assert message in result.json()["detail"]
    assert_empty_store(isolated_store)


def test_direct_shapefile_bundle_hash_does_not_depend_on_selection_order(tmp_path):
    from app.file_api import FileUpload
    path = tmp_path / "schools.shp"
    write_points(path, driver="ESRI Shapefile")
    parts = [envelope(p.name, p.read_bytes()) for p in sorted(tmp_path.glob("schools.*"))]
    a = file_resources.decode_upload(FileUpload(filename="schools.zip", components=parts))[1]
    b = file_resources.decode_upload(FileUpload(filename="schools.zip", components=parts[::-1]))[1]
    assert a == b

def test_direct_shapefile_missing_components_are_named(api, isolated_store):
    result = api.post("/v1/files/inspect", json={"filename": "schools.zip", "components": [envelope("schools.shp", b"synthetic")]})
    assert result.status_code == 422
    assert ".shx" in result.json()["detail"] and ".dbf" in result.json()["detail"]
    assert_empty_store(isolated_store)

@pytest.mark.parametrize("coordinates,expected,count", [
    ([180 + 1e-10, 20], [180, 20], 1),
    ([-180 - 1e-8, -90 - 1e-8], [-180, -90], 2),
    ([180 + 1e-8, 90 + 1e-8], [180, 90], 2),
])
def test_boundary_roundoff_clamping_requires_explicit_repair(api, isolated_store, coordinates, expected, count):
    body = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
        "geometry": {"type": "Point", "coordinates": coordinates}}]}
    payload = envelope("boundary.geojson", json.dumps(body).encode())
    rejected = api.post("/v1/files/import", json=payload)
    assert rejected.status_code == 422 and "WGS84" in rejected.json()["detail"]
    assert_empty_store(isolated_store)
    accepted = api.post("/v1/files/import", json={**payload, "repair_geometry": True})
    assert accepted.status_code == 201, accepted.text
    descriptor, collection = isolated_store.get_dataset(accepted.json()["resource"]["id"])
    assert collection["features"][0]["geometry"]["coordinates"] == expected
    assert descriptor.provenance["clamped_coordinate_count"] == count
    assert descriptor.provenance["repaired_feature_count"] == 0


@pytest.mark.parametrize("coordinates", [[180 + 2e-8, 0], [0, -90 - 2e-8], [181, 0]])
def test_repair_keeps_true_coordinate_overflow_rejected(api, isolated_store, coordinates):
    body = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
        "geometry": {"type": "Point", "coordinates": coordinates}}]}
    response = api.post("/v1/files/import", json=envelope("outside.geojson", json.dumps(body).encode(), repair_geometry=True))
    assert response.status_code == 422 and "WGS84" in response.json()["detail"]
    assert_empty_store(isolated_store)


def write_multilayer_gdb(gdb_dir):
    from shapely.geometry import Polygon
    wkt = CRS.from_epsg(3857).to_wkt()
    forward = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    pts = [forward.transform(114.1694, 22.3193), forward.transform(114.1744, 22.3193)]
    raw.write(
        gdb_dir,
        geometry=np.array([Point(*p).wkb for p in pts], dtype=object),
        field_data=[np.array(["站点 A", "站点 B"], dtype=object), np.array([12, 34], dtype=np.int32)],
        fields=["name", "count"],
        layer="pts",
        driver="OpenFileGDB",
        geometry_type="Point",
        crs=wkt,
    )
    poly = Polygon([
        forward.transform(114.16, 22.31),
        forward.transform(114.18, 22.31),
        forward.transform(114.18, 22.33),
        forward.transform(114.16, 22.33),
        forward.transform(114.16, 22.31),
    ])
    raw.write(
        gdb_dir,
        geometry=np.array([poly.wkb], dtype=object),
        field_data=[np.array(["园区一"], dtype=object)],
        fields=["zone"],
        layer="polys",
        driver="OpenFileGDB",
        geometry_type="Polygon",
        crs=wkt,
    )


@pytest.mark.parametrize("flat_layout", [False, True])
def test_real_multilayer_filegdb_zip_inspect_and_import(api, isolated_store, tmp_path, flat_layout):
    gdb_dir = tmp_path / "parcels.gdb"
    write_multilayer_gdb(gdb_dir)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(gdb_dir.iterdir()):
            arcname = item.name if flat_layout else f"parcels.gdb/{item.name}"
            archive.write(item, arcname)
    blob = buf.getvalue()
    payload = envelope("parcels.gdb.zip", blob)

    inspected = api.post("/v1/files/inspect", json=payload)
    assert inspected.status_code == 200, inspected.text
    layers = {layer["name"]: layer for layer in inspected.json()["layers"]}
    assert set(layers) == {"pts", "polys"}
    assert layers["pts"]["driver"] == "OpenFileGDB"
    assert layers["pts"]["feature_count"] == 2
    assert set(layers["pts"]["fields"]) == {"name", "count"}
    assert_empty_store(isolated_store)

    # Multi-layer FGDB requires explicit layer selection
    rejected = api.post("/v1/files/import", json=payload)
    assert rejected.status_code == 422
    assert "multiple layers" in rejected.json()["detail"]
    assert_empty_store(isolated_store)

    imported = api.post("/v1/files/import", json={**payload, "layer": "pts"})
    assert imported.status_code == 201, imported.text
    descriptor, collection = isolated_store.get_dataset(imported.json()["resource"]["id"])
    assert descriptor.name == "parcels"
    assert descriptor.provenance["driver"] == "OpenFileGDB"
    assert descriptor.provenance["layer"] == "pts"
    assert descriptor.provenance["source_crs"] == "EPSG:3857"
    assert descriptor.provenance["output_crs"] == "EPSG:4326"
    assert len(collection["features"]) == 2
    by_name = {f["properties"]["name"]: f for f in collection["features"]}
    assert by_name["站点 A"]["properties"]["count"] == 12
    assert by_name["站点 A"]["geometry"]["coordinates"] == pytest.approx([114.1694, 22.3193], abs=1e-7)


@pytest.mark.parametrize("endpoint", ["inspect", "import"])
def test_spoofed_filegdb_zip_is_rejected_before_any_gdal_call(api, isolated_store, monkeypatch, endpoint):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("spoof.gdb/a00000001.gdbtable", b"<OGRVRTDataSource/>")
        archive.writestr("spoof.gdb/a00000001.gdbtablx", b"\x03\x00\x00\x00" + b"\x00" * 12)

    def forbidden(*args, **kwargs):
        pytest.fail("spoofed File Geodatabase must be rejected before GDAL")

    monkeypatch.setattr(file_resources.pyogrio, "list_layers", forbidden)
    monkeypatch.setattr(file_resources.pyogrio, "read_info", forbidden)
    monkeypatch.setattr(file_resources.raw, "read", forbidden)

    response = api.post("/v1/files/" + endpoint, json=envelope("spoof.gdb.zip", buf.getvalue()))
    assert response.status_code == 422
    assert "File Geodatabase signature" in response.json()["detail"]
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("member_name,expected_status", [
    ("fake.gdb/evil.vrt", 422),
    ("../escape.gdb/a00000001.gdbtable", 422),
    ("a.gdb/sub/a00000001.gdbtable", 422),
    ("a.gdb/a00000001.gdbtable", 422),
])
def test_unsafe_filegdb_zip_members_rejected_before_gdal(api, isolated_store, monkeypatch, member_name, expected_status):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("a.gdb/a00000001.gdbtable", b"\x03\x00\x00\x00" + b"\x00" * 12)
        archive.writestr("a.gdb/a00000001.gdbtablx", b"\x03\x00\x00\x00" + b"\x00" * 12)
        if member_name != "a.gdb/a00000001.gdbtable":
            archive.writestr(member_name, b"bad")
        else:
            # Missing a00000001.gdbtablx when replaced with another bad member
            pass
    if member_name == "a.gdb/a00000001.gdbtable":
        # symlink entry with valid looking names
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            info = zipfile.ZipInfo("a.gdb/a00000001.gdbtable")
            info.external_attr = 0o120777 << 16
            archive.writestr(info, b"../etc/passwd")
            archive.writestr("a.gdb/a00000001.gdbtablx", b"\x03\x00\x00\x00")

    def forbidden(*args, **kwargs):
        pytest.fail("unsafe FGDB member must not reach GDAL")

    monkeypatch.setattr(file_resources.pyogrio, "list_layers", forbidden)
    monkeypatch.setattr(file_resources.pyogrio, "read_info", forbidden)
    monkeypatch.setattr(file_resources.raw, "read", forbidden)

    response = api.post("/v1/files/import", json=envelope("bad.gdb.zip", buf.getvalue()))
    assert response.status_code == expected_status
    assert_empty_store(isolated_store)


@pytest.mark.parametrize("blob, hint", [
    (b'{\n "type": }', '第 2 行第 10 列'),
    (b'{"name":"\xff"}', 'UTF-8'),
    (b'{}', '顶层 type'),
    (b'{"type":"FeatureCollection","features":{}}', 'features 数组'),
])
def test_inspect_geojson_repair_hint(api, blob, hint):
    response = api.post('/v1/files/inspect', json=envelope('broken.geojson', blob))
    assert response.status_code == 422
    assert hint in response.json()['detail']
