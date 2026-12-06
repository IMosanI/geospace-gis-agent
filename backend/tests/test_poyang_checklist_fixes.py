"""Regression tests covering operational checklist fixes ISS-02 through ISS-08."""
import io
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pyproj import CRS
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app import workspace_api
from app.cartography_engine.layout import has_cjk
from app.cartography_engine.models import RasterMapInput
from app.model_builder.models import ModelGraph, NodeId
from app.raster_core import clean_band_name, describe as describe_raster, preview as raster_preview
from app.registry import dispatch
from app.schemas import GeoContext
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
from app.workspace_store import TaskOutputStore, WorkspaceStore


def _save_raster(store, values, *, role="generic", provenance=None, crs="EPSG:32650", transform=None, nodata=-9999.0):
    arr = np.asarray(values, dtype="float32")
    if arr.ndim == 2:
        arr = arr[None]
    with MemoryFile() as mem:
        with mem.open(
            driver="GTiff",
            width=arr.shape[2],
            height=arr.shape[1],
            count=arr.shape[0],
            dtype="float32",
            crs=crs,
            transform=transform or from_origin(400000, 3250000, 100, 100),
            nodata=nodata,
        ) as ds:
            ds.write(arr)
        blob = mem.read()
    descriptor = describe_raster(blob, "Synthetic raster", role=role, provenance=provenance or {})
    store.save_raster(descriptor, blob)
    return {"kind": "raster", "id": descriptor.id}, descriptor, blob


def _drain_task(repo, project_id, task_id):
    claimed = repo.claim_task()
    assert claimed is not None
    task, token = claimed
    assert task.id == task_id
    sink = TaskOutputStore(repo, project_id, task.id, token)
    return dispatch(task.request.tool_id, task.request.input, sink, task.request.context, task.request.prompt, persist_failure=True)


# ISS-02: class_majority preserves mask & stats outputs discrete counts/area/report
def test_iss02_class_majority_mask_and_stats_discrete_report(isolated_store):
    src_ref, _, _ = _save_raster(isolated_store, [[[-0.5, -0.4, 0.4, 0.5], [-0.4, 0.5, 0.4, 0.5], [-0.5, -0.4, 0.4, 0.5]]])
    otsu_rec = dispatch("raster.otsu", {"source": src_ref, "bins": 32}, isolated_store, GeoContext())
    otsu_art = isolated_store.get_artifact(otsu_rec.artifact_id)[0]
    assert otsu_art["raster"]["role"] == "mask"

    maj_rec = dispatch("raster.class_majority", {"source": {"kind": "artifact", "id": otsu_rec.artifact_id}, "window_size": 3}, isolated_store, GeoContext())
    maj_art = isolated_store.get_artifact(maj_rec.artifact_id)[0]
    assert maj_art["raster"]["role"] == "mask"
    assert maj_art["metadata"]["selected_count"] == 6
    assert maj_art["metadata"]["area_km2"] == pytest.approx(0.06)
    assert len(maj_art["metadata"]["report"]["rows"]) == 2

    stats_rec = dispatch("raster.stats", {"source": {"kind": "artifact", "id": maj_rec.artifact_id}}, isolated_store, GeoContext())
    stats_meta = isolated_store.get_artifact(stats_rec.artifact_id)[0]["metadata"]
    assert stats_meta["selected_count"] == 6
    assert stats_meta["area_km2"] == pytest.approx(0.06)
    assert len(stats_meta["report"]["rows"]) == 2

    # Discrete classification (change_matrix 0/1/2/3) stats preserves labels & pixel counts
    before_ref, _, _ = _save_raster(isolated_store, [[1, 1, 0], [0, 1, 0]], role="mask")
    after_ref, _, _ = _save_raster(isolated_store, [[1, 0, 1], [0, 1, 0]], role="mask")
    cm_rec = dispatch("raster.change_matrix", {"before": before_ref, "after": after_ref}, isolated_store, GeoContext())
    cm_stats = dispatch("raster.stats", {"source": {"kind": "artifact", "id": cm_rec.artifact_id}}, isolated_store, GeoContext())
    cm_meta = isolated_store.get_artifact(cm_stats.artifact_id)[0]["metadata"]
    assert cm_meta["classes"] == [0, 1, 2, 3]
    assert cm_meta["class_counts"] == {"0": 2, "1": 1, "2": 1, "3": 2}
    assert all("label" in row for row in cm_meta["report"]["rows"])


# ISS-03: publish_layer=False + unpublished input chaining + auto-hide >= 10 + atomic visibility
def test_iss03_publish_layer_unpublished_chaining_autohide_and_batch_visibility(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    p = repo.create_project(ProjectCreate(name="Poyang audit"))
    src_ref, desc, _ = _save_raster(isolated_store, [[[-0.5, 0.5], [-0.4, 0.6]]])
    repo.add_layer(p.id, LayerCreate(name="Composite", resource=ResourceRef(kind="raster", id=desc.id, version=desc.version)))

    # 1. Run task with publish_layer=False
    t1 = repo.create_task(p.id, TaskCreate(request_key="step-1", tool_id="raster.otsu", input={"source": src_ref}, output_name="Hidden mask", publish_layer=False))
    assert t1.publish_layer is False
    rec1 = _drain_task(repo, p.id, t1.id)
    assert rec1.status == "succeeded"
    assert repo.get_task(p.id, t1.id).output_layer_id is None
    assert len(repo.get_project(p.id).layers) == 1

    # 2. Chain unpublished artifact into downstream task in same project
    t2 = repo.create_task(p.id, TaskCreate(request_key="step-2", tool_id="raster.stats", input={"source": {"kind": "artifact", "id": rec1.artifact_id}}, output_name="Stats from hidden", publish_layer=False))
    rec2 = _drain_task(repo, p.id, t2.id)
    assert rec2.status == "succeeded"

    # 3. Add layers up to 10 -> next task-published layer auto-hides (visible=False)
    for i in range(9):
        repo.add_layer(p.id, LayerCreate(name=f"Layer {i}", resource=ResourceRef(kind="raster", id=desc.id, version=desc.version)))
    assert len(repo.get_project(p.id).layers) == 10
    t3 = repo.create_task(p.id, TaskCreate(request_key="step-3", tool_id="raster.otsu", input={"source": src_ref}, output_name="Auto hidden output"))
    _drain_task(repo, p.id, t3.id)
    latest = repo.get_project(p.id)
    created_layer = next(l for l in latest.layers if l.id == repo.get_task(p.id, t3.id).output_layer_id)
    assert created_layer.visible is False

    # 4. Atomic batch layer_visibility via REST API
    with TestClient(workspace_api.app if hasattr(workspace_api, "app") else __import__("app.main", fromlist=["app"]).app) as client:
        all_ids = [l.id for l in latest.layers]
        res = client.patch(f"/v1/projects/{p.id}", json={"revision": latest.revision, "layer_visibility": {lid: (lid == created_layer.id) for lid in all_ids}})
        assert res.status_code == 200
        updated = res.json()
        assert sum(1 for l in updated["layers"] if l["visible"]) == 1
        assert next(l for l in updated["layers"] if l["id"] == created_layer.id)["visible"] is True
        assert client.patch(f"/v1/projects/{p.id}", json={"revision": updated["revision"], "layer_visibility": {"missing-id": False}}).status_code == 404
        assert client.patch(f"/v1/projects/{p.id}", json={"revision": updated["revision"], "layer_visibility": {created_layer.id: "yes"}}).status_code == 422


# ISS-04: mask & change_matrix & classification preview render value 0 transparent + clean band truncation
def test_iss04_discrete_preview_transparency_and_band_name_truncation(isolated_store):
    _, mask_desc, mask_blob = _save_raster(isolated_store, [[0, 1], [0, 1]], role="mask")
    img_mask = Image.open(io.BytesIO(raster_preview(mask_blob, mask_desc)))
    alpha_mask = np.asarray(img_mask)[:, :, 3]
    assert np.any(alpha_mask == 0) and np.any(alpha_mask > 0)

    cm_prov = {"operation": {"operation": "change_matrix", "binary_mode": True}}
    cm_grid = np.tile([[0, 0, 1, 1], [0, 0, 1, 1], [2, 2, 3, 3], [2, 2, 3, 3]], (2, 2))
    _, cm_desc, cm_blob = _save_raster(isolated_store, cm_grid, role="classification", provenance=cm_prov)
    arr_cm = np.asarray(Image.open(io.BytesIO(raster_preview(cm_blob, cm_desc))))
    assert np.any(arr_cm[:, :, 3] == 0)
    opaque_colors = {tuple(int(v) for v in px) for px in arr_cm[arr_cm[:, :, 3] > 0]}
    assert opaque_colors == {(229, 77, 66, 230), (16, 185, 129, 235), (29, 111, 214, 230)}

    _, gen_desc, gen_blob = _save_raster(isolated_store, [[0, 0, 2, 2], [0, 0, 2, 2], [4, 4, 0, 0], [4, 4, 0, 0]], role="classification")
    arr_gen = np.asarray(Image.open(io.BytesIO(raster_preview(gen_blob, gen_desc))))
    assert np.any(arr_gen[:, :, 3] == 0) and np.any(arr_gen[:, :, 3] > 0)

    truncated = clean_band_name("变化转移 / Otsu二值提取 / 2020洪涝 (2020-07-01) -> 2022枯水 (2", limit=32)
    assert len(truncated) <= 32 and truncated.endswith("…") and not truncated.endswith("(2…")


# ISS-05: category_labels explicit + inferred, halo metadata, Chinese footer when map contains CJK
def test_iss05_cartography_category_labels_halo_and_localization(isolated_store):
    before_ref, _, _ = _save_raster(isolated_store, [[1, 1, 0], [0, 1, 0]], role="mask")
    after_ref, _, _ = _save_raster(isolated_store, [[1, 0, 1], [0, 1, 0]], role="mask")
    cm_rec = dispatch("raster.change_matrix", {"before": before_ref, "after": after_ref}, isolated_store, GeoContext())
    cm_ref = {"kind": "artifact", "id": cm_rec.artifact_id}

    validated = RasterMapInput(source=cm_ref, categorical=True, category_labels={0: "Non-water", 1: "Loss", "3": "Stable"})
    assert validated.category_labels == {"0": "Non-water", "1": "Loss", "3": "Stable"}

    # Infer English labels from report provenance so CI without CJK font stays deterministic
    prov = {"operation": {"report": {"rows": [{"code": 0, "label": "None"}, {"code": 1, "label": "Loss"}, {"code": 2, "label": "Gain"}, {"code": 3, "label": "Stable"}]}}}
    inferred_grid = np.tile([[0, 0, 1, 1], [0, 0, 1, 1], [2, 2, 3, 3], [2, 2, 3, 3]], (2, 2))
    inferred_ref, _, _ = _save_raster(isolated_store, inferred_grid, role="classification", provenance=prov)
    rec = dispatch("map.raster", {
        "source": inferred_ref, "title": "Water change", "categorical": True,
        "preset": "thumbnail", "dpi": 72, "graticule": False, "scalebar": True, "north_arrow": True,
    }, isolated_store, GeoContext())
    art = isolated_store.get_artifact(rec.artifact_id)[0]
    assert art["metadata"]["display"]["category_labels"] == {"0": "None", "1": "Loss", "2": "Gain", "3": "Stable"}
    assert art["metadata"]["decorations"]["scalebar"]["halo"] is True
    assert art["metadata"]["decorations"]["north_arrow"]["halo"] is True

    # Verify localized_crs_name directly without requiring host CJK fonts
    from app.cartography_engine.layout import localized_crs_name
    albers = CRS.from_proj4("+proj=aea +lat_0=0 +lon_0=116 +lat_1=25 +lat_2=31 +datum=WGS84 +units=m")
    assert "等面积投影" in localized_crs_name(albers, True)
    assert has_cjk("鄱阳湖")


# ISS-08: Symmetric POST /models/validate and POST /models acceptance
def test_iss08_symmetric_model_validate_and_save_contracts(isolated_store, monkeypatch):
    from app.main import app
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=repo))
    p = repo.create_project(ProjectCreate(name="Symmetry"))
    graph = {"version": 1, "name": "Empty", "nodes": [{"id": "out", "kind": "output", "label": "Out"}], "edges": []}
    with TestClient(app) as client:
        r_bare = client.post(f"/v1/projects/{p.id}/models/validate", json=graph)
        r_wrap = client.post(f"/v1/projects/{p.id}/models/validate", json={"graph": graph})
        assert r_bare.status_code == 200 and r_wrap.status_code == 200
        assert r_bare.json() == r_wrap.json()

        s_bare = client.post(f"/v1/projects/{p.id}/models", json=graph)
        assert s_bare.status_code == 201 and s_bare.json()["graph"]["name"] == "Empty"
        s_wrap = client.post(f"/v1/projects/{p.id}/models", json={"graph": {**graph, "name": "Wrapped"}})
        assert s_wrap.status_code == 201 and s_wrap.json()["graph"]["name"] == "Wrapped"
