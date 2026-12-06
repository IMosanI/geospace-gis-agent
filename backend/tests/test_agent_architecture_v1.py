"""Regression & architecture tests for P0+P1 AI-agent optimizations."""
import sqlite3
import time
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin

from app import workspace_api
from app.data import describe_collection
from app.main import app
from app.model_builder.models import ModelGraph, ModelRunCreate, ModelSave
from app.model_builder.runtime import advance_models
from app.model_builder.store import ModelRepository
from app.preflight import preflight_task
from app.raster_core import describe as describe_raster
from app.store import Store
from app.task_runtime import TaskRunner
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore


def _make_sample_tiff_bytes(values=None, width=16, height=16, crs="EPSG:32650", x0=380000.0, y0=3200160.0, res=10.0):
    arr = values if values is not None else np.linspace(-0.3, 0.7, width * height, dtype=np.float32).reshape(1, height, width)
    with rasterio.MemoryFile() as mem:
        with mem.open(
            driver="GTiff",
            width=width,
            height=height,
            count=arr.shape[0],
            dtype="float32",
            crs=crs,
            transform=from_origin(x0, y0, res, res),
            nodata=-9999.0,
        ) as dst:
            dst.write(arr)
            for idx in range(arr.shape[0]):
                dst.set_band_description(idx + 1, f"Band_{idx + 1}")
        return mem.read()


def _seed_project(repo):
    project = repo.create_project(ProjectCreate(name="Agent Arch Project"))
    geo = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "id": "f1", "properties": {"name": "Poyang", "area_km2": 100.0}, "geometry": {"type": "Point", "coordinates": [115.77, 28.92]}},
        ],
    }
    vec_desc = describe_collection("Stations", geo)
    repo.store.save_dataset(vec_desc, geo)
    project = repo.add_layer(project.id, LayerCreate(name="Stations", resource=ResourceRef(kind="dataset", id=vec_desc.id, version=vec_desc.version)))

    tiff_bytes = _make_sample_tiff_bytes()
    ras_desc = describe_raster(tiff_bytes, "MNDWI_Grid")
    repo.store.save_raster(ras_desc, tiff_bytes)
    project = repo.add_layer(project.id, LayerCreate(name="MNDWI_Grid", resource=ResourceRef(kind="raster", id=ras_desc.id, version=ras_desc.version)))
    return project


def test_store_uses_wal_mode(tmp_path):
    db_path = tmp_path / "wal_check.sqlite3"
    store = Store(db_path)
    with sqlite3.connect(db_path) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_warm_worker_pool_reuses_process_and_bypasses_python_run(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = _seed_project(repo)
    runner = TaskRunner(repo, concurrency=1).start()
    try:
        # 1st task cold-boots the single warm worker; subsequent 2 tasks reuse it quickly.
        for idx in range(3):
            t = repo.create_task(
                project.id,
                TaskCreate(
                    request_key=f"warm-buf-{idx}",
                    tool_id="vector.buffer",
                    input={"coordinate": [115.77 + idx * 0.01, 28.92], "distance": 100 + idx, "unit": "m"},
                    publish_layer=False,
                ),
            )
            runner.notify()
            deadline = time.monotonic() + 20
            while repo.get_task(project.id, t.id).status not in ("succeeded", "failed"):
                assert time.monotonic() < deadline
                runner.wait_state_change(0.5)
            assert repo.get_task(project.id, t.id).status == "succeeded"

        idle_deadline = time.monotonic() + 2.0
        while not runner._idle_warm and time.monotonic() < idle_deadline:
            time.sleep(0.02)
        assert len(runner._idle_warm) == 1
        warm_worker = runner._idle_warm[0]
        assert warm_worker.jobs_run == 3
        warm_pid = warm_worker.process.pid

        # Wait slightly? Dispatch one more and verify exact PID reuse.
        t4 = repo.create_task(
            project.id,
            TaskCreate(
                request_key="warm-buf-4",
                tool_id="vector.buffer",
                input={"coordinate": [115.80, 28.95], "distance": 250, "unit": "m"},
                publish_layer=False,
            ),
        )
        runner.notify()
        deadline = time.monotonic() + 10
        while repo.get_task(project.id, t4.id).status not in ("succeeded", "failed"):
            assert time.monotonic() < deadline
            runner.wait_state_change(0.5)
        assert repo.get_task(project.id, t4.id).status == "succeeded"
        idle_deadline = time.monotonic() + 2.0
        while not runner._idle_warm and time.monotonic() < idle_deadline:
            time.sleep(0.02)
        assert runner._idle_warm[0].process.pid == warm_pid
        assert runner._idle_warm[0].jobs_run == 4

        # python.run must NEVER enter warm pool (isolated one-shot process & human review boundary)
        from app.registry import get_registration
        py_task = repo.create_task(
            project.id,
            TaskCreate(request_key="py-1", tool_id="python.run", input={"code": "result = {}", "inputs": []}),
        )
        assert not runner._warm_eligible(py_task, get_registration("python.run"))
    finally:
        runner.stop()
        assert len(runner._idle_warm) == 0


def test_advance_models_schedules_parallel_branches_in_single_tick(isolated_store):
    repo = WorkspaceStore(isolated_store)
    models = ModelRepository(repo)
    p = _seed_project(repo)
    vec_layer_id = p.layers[0].id
    graph = ModelGraph.model_validate({
        "name": "One-tick parallel",
        "nodes": [
            {"id": "in1", "kind": "input", "layer_id": vec_layer_id},
            {"id": "b1", "kind": "tool", "tool_id": "vector.buffer", "parameters": {"distance": 100, "unit": "m"}},
            {"id": "b2", "kind": "tool", "tool_id": "vector.buffer", "parameters": {"distance": 200, "unit": "m"}},
            {"id": "out", "kind": "output", "label": "B2Out"},
        ],
        "edges": [
            {"id": "e1", "source": "in1", "target": "b1", "target_port": "source"},
            {"id": "e2", "source": "in1", "target": "b2", "target_port": "source"},
            {"id": "e3", "source": "b2", "target": "out", "target_port": "source"},
        ],
    })
    saved = models.save_model(p.id, ModelSave(graph=graph))
    run = models.create_run(p.id, ModelRunCreate(model_id=saved.id, revision=1, request_key="one-tick"))
    progressed = advance_models(models, batch=True)
    assert progressed is True
    cur = models.get_run(p.id, run.id)
    steps = {s.id: s for s in cur.steps}
    assert steps["in1"].status == "succeeded"
    assert steps["b1"].status == "queued" and steps["b2"].status == "queued"


def test_tiered_context_summary_vs_full(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    p = _seed_project(repo)
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        full = client.get(f"/v1/projects/{p.id}/context?detail=full").json()
        summary = client.get(f"/v1/projects/{p.id}/context?detail=summary").json()
        assert len(summary["layers"]) == 2
        assert "descriptor" in full["layers"][0]
        assert "descriptor" not in summary["layers"][0]
        assert "summary" in summary["layers"][1]
        assert summary["layers"][1]["summary"]["width"] == 16
        assert "Station" not in str(summary["layers"][0]["summary"])  # fields summary keeps schema names, not feature rows
        assert any("area_km2:" in f for f in summary["layers"][0]["summary"]["fields"])


def test_context_aware_tool_search_with_compact_schema(isolated_store):
    repo = WorkspaceStore(isolated_store)
    p = repo.create_project(ProjectCreate(name="Vector only"))
    geo = {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "f1", "properties": {"a": 1}, "geometry": {"type": "Point", "coordinates": [115.77, 28.92]}}]}
    d = describe_collection("Pts", geo)
    repo.store.save_dataset(d, geo)
    repo.add_layer(p.id, LayerCreate(name="Pts", resource=ResourceRef(kind="dataset", id=d.id, version=d.version)))

    with TestClient(app) as client:
        res = client.post(
            "/v1/tools/search",
            json={"query": "buffer", "include_compact_schema": True, "project_id": p.id},
        )
        assert res.status_code == 200
        hit = res.json()["tools"][0]
        assert hit["id"] == "vector.buffer"
        assert "compact_schema" in hit and "distance" in hit["compact_schema"]["fields"]
        assert hit["project_fit"]["compatible"] is True

        ras_res = client.post(
            "/v1/tools/search",
            json={"query": "otsu", "include_compact_schema": True, "project_id": p.id},
        ).json()["tools"][0]
        assert ras_res["project_fit"]["compatible"] is False
        assert "raster" in ras_res["project_fit"]["missing_kinds"]


def test_preflight_self_repair_diagnostics_and_cache(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    p = _seed_project(repo)

    # 1. Unknown tool suggests candidates
    unk = preflight_task(repo, p.id, tool_id="vector.buffre", raw_input={})
    assert unk["valid"] is False
    assert unk["issues"][0]["code"] == "unknown_tool"
    assert len(unk["issues"][0]["candidates"]) > 0

    # 2. Missing vector field returns real field candidates
    bad_field = preflight_task(
        repo,
        p.id,
        tool_id="vector.query",
        raw_input={"source": {"layer": "Stations"}, "field": "nonexistent", "operator": "eq", "value": "x"},
    )
    assert bad_field["valid"] is False
    assert bad_field["issues"][0]["code"] == "unknown_field"
    assert "area_km2" in bad_field["issues"][0]["candidates"]

    # 3. Band index out of range lists available bands
    bad_band = preflight_task(
        repo,
        p.id,
        tool_id="raster.threshold",
        raw_input={"source": {"layer": "MNDWI_Grid"}, "band": 4, "minimum": 0.0, "maximum": 1.0},
    )
    assert bad_band["valid"] is False
    assert bad_band["issues"][0]["code"] == "band_out_of_range"
    assert bad_band["issues"][0]["available_bands"][0]["name"] == "Band_1"

    # 4. Deterministic cache hit in _create_task_in + HTTP /preflight + /wait
    runner = TaskRunner(repo).start()
    try:
        with TestClient(app) as client:
            first = client.post(
                f"/v1/projects/{p.id}/tasks",
                json={
                    "request_key": "cache-run-1",
                    "tool_id": "raster.threshold",
                    "input": {"source": {"kind": "raster", "id": p.layers[1].resource.id}, "minimum": 0.0, "maximum": 1.0},
                    "publish_layer": False,
                    "use_cache": True,
                },
            ).json()
            runner.notify()
            waited = client.get(f"/v1/projects/{p.id}/tasks/{first['id']}/wait?timeout=20").json()
            assert waited["status"] == "succeeded"

            pf = client.post(
                f"/v1/projects/{p.id}/tasks/preflight",
                json={
                    "tool_id": "raster.threshold",
                    "input": {"source": {"layer": "MNDWI_Grid"}, "minimum": 0.0, "maximum": 1.0},
                    "use_cache": True,
                },
            ).json()
            assert pf["valid"] is True and pf["cache_hit"] is True and pf["cached_artifact_id"] == waited["artifact_id"]

            cached = client.post(
                f"/v1/projects/{p.id}/tasks",
                json={
                    "request_key": "cache-run-2",
                    "tool_id": "raster.threshold",
                    "input": {"source": {"kind": "raster", "id": p.layers[1].resource.id}, "minimum": 0.0, "maximum": 1.0},
                    "publish_layer": False,
                    "use_cache": True,
                },
            ).json()
            assert cached["status"] == "succeeded"
            assert cached["artifact_id"] == waited["artifact_id"]
            assert cached["execution"]["cache_hit"] is True

            # Explicit use_cache=False forces fresh execution & new artifact_id
            uncached = client.post(
                f"/v1/projects/{p.id}/tasks",
                json={
                    "request_key": "cache-run-3",
                    "tool_id": "raster.threshold",
                    "input": {"source": {"kind": "raster", "id": p.layers[1].resource.id}, "minimum": 0.0, "maximum": 1.0},
                    "publish_layer": False,
                    "use_cache": False,
                },
            ).json()
            runner.notify()
            waited_uncached = client.get(f"/v1/projects/{p.id}/tasks/{uncached['id']}/wait?timeout=20").json()
            assert waited_uncached["status"] == "succeeded"
            assert waited_uncached["artifact_id"] != waited["artifact_id"]
    finally:
        runner.stop()


def test_declarative_ephemeral_pipeline_dry_run_execution_cache_and_guards(isolated_store):
    repo = WorkspaceStore(isolated_store)
    p = _seed_project(repo)
    steps = [
        {
            "id": "mask",
            "tool_id": "raster.threshold",
            "input": {"source": {"layer": "MNDWI_Grid"}, "minimum": 0.0, "maximum": 1.0},
            "output_name": "Water_Mask",
            "publish": False,
        },
        {
            "id": "stats",
            "tool_id": "raster.stats",
            "input": {"source": {"step": "mask"}, "band": 1},
            "output_name": "Water_Stats",
            "publish": False,
        },
        {
            "id": "map",
            "tool_id": "map.raster",
            "input": {"source": {"step": "mask"}, "categorical": True, "title": "Water", "preset": "thumbnail", "fmt": "png"},
            "output_name": "Water_Map",
            "publish": False,
        },
    ]

    with TestClient(app) as client:
        # 1. Cycle / python.run / browser guards fail compilation cleanly with 422
        cyc = client.post(
            f"/v1/projects/{p.id}/pipelines",
            json={
                "steps": [
                    {"id": "a", "tool_id": "raster.threshold", "input": {"source": {"step": "b"}, "minimum": 0.0, "maximum": 1.0}},
                    {"id": "b", "tool_id": "raster.threshold", "input": {"source": {"step": "a"}, "minimum": 0.0, "maximum": 1.0}},
                ]
            },
        )
        assert cyc.status_code == 422

        py = client.post(
            f"/v1/projects/{p.id}/pipelines",
            json={"steps": [{"id": "s1", "tool_id": "python.run", "input": {"code": "x=1", "inputs": []}}]},
        )
        assert py.status_code == 422

        # 2. dry_run=True writes zero tasks & zero layers
        dry = client.post(f"/v1/projects/{p.id}/pipelines", json={"dry_run": True, "steps": steps})
        assert dry.status_code == 200
        assert dry.json()["valid"] is True and dry.json()["order"] == ["mask", "stats", "map"]
        assert repo.list_tasks(p.id) == []

        # 3. Full pipeline run in 1 HTTP call (intermediate steps stay off layer list)
        res = client.post(f"/v1/projects/{p.id}/pipelines", json={"name": "Lake Pipe", "steps": steps})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "succeeded"
        assert len(body["steps"]) == 3
        assert len(repo.get_project(p.id).layers) == 2
        assert body["steps"][1]["summary"]["report"]["rows"]

        # 4. Repeating the pipeline gets 100% cache_hit=True!
        res2 = client.post(f"/v1/projects/{p.id}/pipelines", json={"name": "Lake Pipe", "steps": steps})
        assert res2.status_code == 200
        assert all(s["cache_hit"] for s in res2.json()["steps"])


def test_all_registered_tools_have_zh_cn_localizations_and_aliases():
    from app.modules import bootstrap
    from app.registry import list_tools
    from app.catalog_search import ToolSearchInput, search_tools

    bootstrap()
    specs = list_tools()
    missing = [s.id for s in specs if "zh-CN" not in s.localizations]
    assert missing == []

    for q, expected in [
        ("空间连接", "vector.spatial_join"),
        ("泰森多边形", "vector.voronoi"),
        ("创建渔网", "vector.create_grid"),
        ("按掩膜提取", "raster.clip_mask"),
        ("分区统计", "raster.zonal"),
        ("多环缓冲", "vector.multiple_ring_buffer"),
        ("Extract by Mask", "raster.clip_mask"),
        ("Fishnet", "vector.create_grid"),
    ]:
        hit = search_tools(specs, ToolSearchInput(query=q, limit=5))
        assert hit["tools"] and hit["tools"][0]["id"] == expected


def test_cartography_preflight_catches_invalid_fields_bands_and_colormaps(isolated_store):
    repo = WorkspaceStore(isolated_store)
    p = _seed_project(repo)

    # map.thematic catches bad field & bad colormap with self-repair candidates
    bad_field = preflight_task(
        repo, p.id, tool_id="map.thematic", raw_input={"source": {"layer": "Stations"}, "field": "missing_col"}
    )
    assert bad_field["valid"] is False
    assert bad_field["issues"][0]["code"] == "unknown_field"
    assert "area_km2" in bad_field["issues"][0]["candidates"]

    bad_cmap = preflight_task(
        repo, p.id, tool_id="map.thematic", raw_input={"source": {"layer": "Stations"}, "field": "area_km2", "cmap": "not_a_cmap"}
    )
    assert bad_cmap["valid"] is False
    assert bad_cmap["issues"][0]["code"] == "unknown_colormap"
    assert "viridis" in bad_cmap["issues"][0]["candidates"]

    # map.raster catches out-of-range band & bad colormap
    bad_band = preflight_task(
        repo, p.id, tool_id="map.raster", raw_input={"source": {"layer": "MNDWI_Grid"}, "band": 5}
    )
    assert bad_band["valid"] is False
    assert bad_band["issues"][0]["code"] == "band_out_of_range"
    assert bad_band["issues"][0]["available_bands"][0]["name"] == "Band_1"

    # map.compose passes valid vector source
    ok_comp = preflight_task(repo, p.id, tool_id="map.compose", raw_input={"source": {"layer": "Stations"}})
    assert ok_comp["valid"] is True


def test_compact_schema_includes_disambiguation_guidance_and_minimal_examples():
    from app.modules import bootstrap
    from app.registry import get_registration, list_tools
    from app.catalog_search import ToolSearchInput, search_tools

    bootstrap()
    specs = list_tools()

    res_calc = search_tools(specs, ToolSearchInput(query="raster.calculator", include_compact_schema=True), registry_lookup=get_registration)
    calc_hit = next(t for t in res_calc["tools"] if t["id"] == "raster.calculator")
    assert "example" in calc_hit["compact_schema"]

    res_int = search_tools(specs, ToolSearchInput(query="vector.intersection", include_compact_schema=True), registry_lookup=get_registration)
    int_hit = next(t for t in res_int["tools"] if t["id"] == "vector.intersection")
    assert int_hit["guidance"]["preferred_tool"] == "vector.overlay_intersection"

    # Default legacy search still excludes compact_schema and guidance
    legacy = search_tools(specs, ToolSearchInput(query="vector.intersection"))
    assert "compact_schema" not in legacy["tools"][0] and "guidance" not in legacy["tools"][0]


def test_preflight_did_you_mean_cross_tool_aliases(isolated_store):
    repo = WorkspaceStore(isolated_store)
    p = _seed_project(repo)

    r1 = preflight_task(
        repo, p.id, tool_id="raster.threshold", raw_input={"source": {"layer": "MNDWI_Grid"}, "min_value": 0.0, "maximum": 1.0}
    )
    assert r1["valid"] is False
    assert any(iss.get("did_you_mean") == "minimum" for iss in r1["issues"])

    r2 = preflight_task(
        repo, p.id, tool_id="raster.clip", raw_input={"source": {"layer": "MNDWI_Grid"}, "extent": [115.7, 28.9, 115.8, 29.0]}
    )
    assert r2["valid"] is False
    assert r2["issues"][0]["did_you_mean"] == "bbox"

    r3 = preflight_task(
        repo, p.id, tool_id="map.raster", raw_input={"source": {"layer": "MNDWI_Grid"}, "colormap": "viridis"}
    )
    assert r3["valid"] is False
    assert r3["issues"][0]["did_you_mean"] == "cmap"
