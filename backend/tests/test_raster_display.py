from base64 import b64encode
from io import BytesIO
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError
from fastapi.testclient import TestClient
from rasterio.enums import ColorInterp
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from app.main import app
from app import workspace_api
from app.raster_core import describe, preview
from app.raster_display import rgba_samples, render_preview
from app.workspace_models import RasterDisplay, ProjectCreate, LayerCreate, LayerStyle, LayerUpdate, ResourceRef
from app.workspace_store import WorkspaceStore


def source(count=3):
    data = np.array([[[0, 10], [20, -999]], [[20, 10], [0, -999]], [[0, 0], [20, -999]]], dtype="float64")[:count]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=2, height=2, count=count, dtype="float64", crs="EPSG:4326",
                      transform=from_bounds(0, 0, 0.02, 0.02, 2, 2), nodata=-999) as ds:
            ds.write(data)
            ds.scales = tuple([0.5, 2, 1][:count])
            ds.offsets = tuple([10, 0, 5][:count])
            ds.units = tuple(["m", "reflectance", "m"][:count])
        blob = mem.read()
    return describe(blob, "calibrated"), blob


def test_rgb_channels_masks_and_gamma_are_actual_pixel_values():
    display = RasterDisplay(mode="rgb")
    arrays = [np.array([[0., 10.], [20., 1000.]]),
              np.array([[20., 10.], [0., 1000.]]),
              np.array([[0., 0.], [20., 1000.]])]
    masks = [np.array([[True, True], [True, False]])] * 3
    rgba = rgba_samples(arrays, masks, display)
    assert rgba.tolist() == [[[0,255,0,255],[128,128,0,255]],[[255,0,255,255],[0,0,0,0]]]
    manual = RasterDisplay(stretch="manual", minimum=0., maximum=100., gamma=2.)
    gray = rgba_samples([np.array([[25.]])], [np.array([[True]])], manual)
    assert gray[0,0].tolist() == [128,128,128,255]


def test_preview_reads_calibration_and_nodata_then_reprojects_to_web_mercator():
    descriptor, blob = source()
    display = RasterDisplay(mode="rgb", stretch="manual", minimum=0., maximum=100.)
    output = np.asarray(Image.open(BytesIO(render_preview(blob, descriptor, display))))
    assert max(output.shape[:2]) == 512
    assert output[64,64].tolist() == [26,102,13,255]
    assert output[-64,-64].tolist() == [0,0,0,0]
    # The source bytes and resource metadata are unchanged by display.
    _, again = source()
    assert blob == again
    assert descriptor.bands[0].scale == 0.5 and descriptor.bands[0].offset == 10.


def test_rgb_requires_validity_in_every_selected_channel():
    values = [np.ones((1,2))] * 3
    masks = [np.ones((1,2), dtype=bool), np.array([[True,False]]), np.ones((1,2), dtype=bool)]
    result = rgba_samples(values, masks, RasterDisplay(mode="rgb"))
    assert result[0,:,3].tolist() == [255,0]


def preview_uploaded_tiff(blob, name):
    with TestClient(app) as client:
        saved = client.post("/v1/files/import", json={"filename": name + ".tif", "content_base64": b64encode(blob).decode("ascii")})
        assert saved.status_code == 201, saved.text
        raster_id = saved.json()["resource"]["id"]
        image = client.get(f"/v1/rasters/{raster_id}/preview.png")
    assert image.status_code == 200, image.text
    return np.asarray(Image.open(BytesIO(image.content)))


# Deliberately test source alpha alongside NoData. The preview reads alpha separately.
@pytest.mark.filterwarnings("ignore:The dataset's nodata attribute is shadowing the alpha band:rasterio.errors.NodataShadowWarning")
def test_original_rgb_uses_declared_band_order_byte_levels_and_source_alpha(isolated_store):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=2, height=2, count=4, dtype="uint8", crs="EPSG:3857",
                      transform=from_bounds(0, 0, 100, 100, 2, 2)) as ds:
            ds.colorinterp = (ColorInterp.blue, ColorInterp.red, ColorInterp.green, ColorInterp.alpha)
            ds.write(np.array([[[32, 48], [32, 48]], [[160, 170], [160, 170]],
                               [[64, 90], [64, 90]], [[128, 0], [128, 0]]], dtype="uint8"))
        blob = mem.read()
    image = preview_uploaded_tiff(blob, "Camera RGB")
    assert image[64, 64].tolist() == [160, 64, 32, 128]
    assert image[64, -64, 3] == 0


def test_original_single_band_uses_source_palette_or_grayscale(isolated_store):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=2, height=2, count=1, dtype="uint8", crs="EPSG:3857",
                      transform=from_bounds(0, 0, 100, 100, 2, 2)) as ds:
            ds.write(np.array([[1, 2], [1, 2]], dtype="uint8"), 1)
            ds.write_colormap(1, {1: (12, 34, 56, 255), 2: (78, 90, 120, 255)})
        blob = mem.read()
    indexed = preview_uploaded_tiff(blob, "Indexed image")
    assert indexed[64, 64].tolist() == [12, 34, 56, 255]
    assert indexed[64, -64].tolist() == [78, 90, 120, 255]
    gray_descriptor, gray_blob = source(count=1)
    gray = np.asarray(Image.open(BytesIO(preview(gray_blob, gray_descriptor))))
    assert gray[64, -64].tolist() == [128, 128, 128, 255]
    assert gray[-64, -64, 3] == 0


@pytest.mark.parametrize("payload", [
    {"gamma":float("nan")}, {"gamma":0.}, {"gamma":True}, {"band":True}, {"band":17},
    {"stretch":"manual", "minimum":10., "maximum":10.},
    {"stretch":"manual", "minimum":0., "maximum":float("inf")},
    {"stretch":"manual", "minimum":"0 m", "maximum":1.},
    {"unit":"feet"}, {"palette":"arbitrary"}, {"mode":"rgba"},
])
def test_display_rejects_invalid_numbers_ranges_or_unrecognized_units(payload):
    with pytest.raises(ValidationError):
        RasterDisplay.model_validate(payload)


def add_raster(repo, count=3, style=None):
    descriptor, blob = source(count)
    repo.store.save_raster(descriptor, blob)
    project = repo.create_project(ProjectCreate(name="Raster display test"))
    project = repo.add_layer(project.id, LayerCreate(name="Raster", resource=ResourceRef(kind="raster", id=descriptor.id, version=descriptor.version), style=style or LayerStyle()))
    return project, descriptor, blob


def test_style_is_layer_local_persisted_and_original_preview_is_preserved(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project, descriptor, blob = add_raster(repo)
    layer = project.layers[0]
    original = repo.layer_content(project.id, layer.id)
    assert original["preview_url"] == "/v1/rasters/" + descriptor.id + "/preview.png"
    assert layer.style.opacity == 1
    assert original["preview_raster_style"] is None
    with TestClient(app) as client:
        image = client.get(original["preview_url"])
        rgb = np.asarray(Image.open(BytesIO(image.content)))
        assert rgb[64, 64].tolist() == [0, 255, 0, 255]
        assert image.content != client.get(original["preview_url"] + "?band=1").content
    saved = repo.update_layer(project.id, layer.id, LayerUpdate(revision=project.revision, style=LayerStyle(raster=RasterDisplay(mode="rgb"), opacity=0.4)))
    assert saved.layers[0].style.raster.mode == "rgb"
    reloaded = WorkspaceStore(isolated_store).get_project(project.id)
    assert reloaded.layers[0].style.opacity == 0.4
    assert repo.layer_content(project.id, layer.id)["preview_url"] == "/v1/projects/" + project.id + "/layers/" + layer.id + "/preview.png"
    assert isolated_store.get_raster(descriptor.id)[1] == blob
    reset = repo.update_layer(project.id, layer.id, LayerUpdate(revision=saved.revision, style=LayerStyle(raster=None)))
    assert reset.layers[0].style.raster is None
    assert repo.layer_content(project.id, layer.id)["preview_url"] == original["preview_url"]


def test_layer_preview_endpoint_is_binary_and_band_guard_uses_real_source_count(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    project, descriptor, _ = add_raster(repo, count=1)
    lid = project.layers[0].id
    with TestClient(app) as client:
        path = "/v1/projects/" + project.id + "/layers/" + lid
        for config in [{"mode":"rgb"}, {"band":2}]:
            failed = client.patch(path, json={"revision":project.revision,"style":{"raster":config}})
            assert failed.status_code == 422
        saved = client.patch(path, json={"revision":project.revision,"style":{"raster":{"mode":"single","band":1}}})
        assert saved.status_code == 200
        image = client.get(path + "/preview.png")
        legend = json.loads(image.headers["X-Geospace-Raster-Legend"])
        assert legend == {"minimum": 10., "maximum": 20., "gamma": 1., "colors": [[0, 0, 0], [255, 255, 255]]}
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        assert image.content.startswith(bytes([137,80,78,71,13,10,26,10]))
        other = repo.create_project(ProjectCreate(name="Other"))
        assert client.get("/v1/projects/" + other.id + "/layers/" + lid + "/preview.png").status_code == 404


def test_versioned_preview_never_returns_pixels_from_a_new_style(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    project, _, _ = add_raster(repo, style=LayerStyle(raster=RasterDisplay(band=1)))
    path = f"/v1/projects/{project.id}/layers/{project.layers[0].id}"
    with TestClient(app) as client:
        def preview_state():
            content = client.get(path + "/content").json()
            return content, content["preview_url"] + "?style=" + content["preview_style_version"]

        first, old_url = preview_state()
        assert first["preview_raster_style"]["band"] == 1
        old_image = client.get(old_url)
        assert old_image.status_code == 200
        saved = client.patch(path, json={"revision": project.revision, "style": {"raster": {"band": 2, "palette": "heat"}}})
        assert saved.status_code == 200
        current, new_url = preview_state()
        assert current["preview_raster_style"]["band"] == 2 and new_url != old_url
        assert client.get(old_url).status_code == 409
        image = client.get(new_url)
        assert image.status_code == 200 and image.content != old_image.content
        assert json.loads(image.headers["X-Geospace-Raster-Legend"])["maximum"] == 40
        reset = client.patch(path, json={"revision": saved.json()["revision"], "style": {"raster": None}})
        assert reset.status_code == 200
        assert client.get(new_url).status_code == 409
        original = client.get(path + "/content").json()
        assert original["preview_style_version"] is None
        assert client.get(original["preview_url"]).status_code == 200


def test_layer_cannot_apply_raster_display_to_vector(isolated_store):
    from app.data import describe_collection
    from app.registry import ToolError
    repo = WorkspaceStore(isolated_store)
    body = {"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[0,0]}}]}
    descriptor = describe_collection("Point", body)
    isolated_store.save_dataset(descriptor, body)
    project = repo.create_project(ProjectCreate(name="Vector"))
    with pytest.raises(ToolError, match="raster layer"):
        repo.add_layer(project.id, LayerCreate(name="Point", resource=ResourceRef(kind="dataset", id=descriptor.id, version=descriptor.version), style=LayerStyle(raster=RasterDisplay())))


def test_original_analysis_preview_keeps_the_tools_selected_band(isolated_store):
    from app.registry import dispatch
    from app.schemas import GeoContext
    from app.workspace_store import version
    repo = WorkspaceStore(isolated_store)
    project, descriptor, _ = add_raster(repo)
    run = dispatch("raster.describe", {"source":{"kind":"raster","id":descriptor.id},"band":2}, isolated_store, GeoContext())
    artifact = isolated_store.get_artifact(run.artifact_id)[0]
    saved = repo.add_layer(project.id, LayerCreate(name="Band 2 result", resource=ResourceRef(kind="artifact",id=run.artifact_id,version=version(artifact))))
    content = repo.layer_content(project.id, saved.layers[-1].id)
    assert content["preview_url"].endswith("/preview.png?band=2")
    assert saved.layers[-1].style.raster is None


def test_managed_path_preview_uses_bounded_reads_and_preserves_calibration(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from app.large_rasters import ManagedRasterFile
    from app import raster_display
    descriptor, blob = source()
    path = tmp_path / "managed.tif"
    path.write_bytes(blob)
    handle = ManagedRasterFile(path=path, byte_size=len(blob), effective_crs=descriptor.crs)
    original = raster_display.opened
    reads = []
    @contextmanager
    def tracked(source_handle, *, allow_large=False):
        assert source_handle is handle and allow_large
        with original(source_handle, allow_large=allow_large) as ds:
            class Proxy:
                def __getattr__(self, name):
                    return getattr(ds, name)
                def read(self, *args, **kwargs):
                    reads.append(kwargs["out_shape"])
                    assert max(kwargs["out_shape"]) <= 512
                    return ds.read(*args, **kwargs)
            yield Proxy()
    monkeypatch.setattr(raster_display, "opened", tracked)
    display = RasterDisplay(mode="rgb", stretch="manual", minimum=0., maximum=100.)
    pixels = np.asarray(Image.open(BytesIO(render_preview(handle, descriptor, display))))
    assert pixels[64,64].tolist() == [26,102,13,255]
    assert reads == [(2,2)] * 3
    assert path.read_bytes() == blob
