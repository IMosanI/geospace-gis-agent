"""Portable layer snapshots: real HTTP, private stores and synthetic spatial data."""

import copy
import hashlib
from io import BytesIO
import json
from types import SimpleNamespace
import warnings
from zipfile import ZipFile, ZIP_DEFLATED

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import workspace_api
from app.main import app
from app.raster_core import opened
from app.registry import dispatch
from app.store import Store, get_store
from app.workspace_models import LayerCreate, LayerStyle, ProjectCreate, ProjectUpdate, RasterDisplay, ResourceRef, TaskCreate
from app.workspace_store import TaskOutputStore, WorkspaceStore
from test_large_rasters import tiff_bytes, upload
from test_raster_display import source as calibrated_raster
from test_workspace_api import dataset_layer


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(workspace_api, "runner_for", lambda store: SimpleNamespace(repository=WorkspaceStore(store)))
    with TestClient(app) as client:
        yield client


def export(api, project_id):
    response = api.get(f"/v1/projects/{project_id}/package")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].split(";")[0] == "application/zip"
    return response.content


def unpack(blob):
    with ZipFile(BytesIO(blob)) as archive:
        return json.loads(archive.read("manifest.json")), {name: archive.read(name) for name in archive.namelist() if name != "manifest.json"}


def pack(manifest, members, extra=()):
    output = BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # Deliberately duplicated malicious ZIP members.
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode())
            for name, body in [*members.items(), *extra]:
                archive.writestr(name, body)
    return output.getvalue()


def import_package(api, blob, key="import-1", name=None):
    return api.post("/v1/project-packages/import", content=blob,
                    params={"name": name} if name is not None else None,
                    headers={"content-type": "application/zip", "X-Geospace-Request-Key": key})


def destination(tmp_path):
    store = Store(tmp_path / "destination" / "test.sqlite3")
    WorkspaceStore(store)
    app.dependency_overrides[get_store] = lambda: store
    return store


def publish(repo, project_id, key, tool, raw_input):
    queued = repo.create_task(project_id, TaskCreate(request_key=key, tool_id=tool, input=raw_input))
    task, token = repo.claim_task()
    assert task.id == queued.id
    run = dispatch(tool, task.request.input, TaskOutputStore(repo, project_id, task.id, token), task.request.context, persist_failure=True)
    assert run.status == "succeeded", run


@pytest.fixture
def vector_package(api, isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Portable points"))
    dataset_layer(repo, project.id)
    return export(api, project.id)


def files(store):
    return {str(path.relative_to(store.path.parent)) for path in store.path.parent.rglob("*")
            if path.is_file() and path.name not in {store.path.name, store.path.name + "-wal", store.path.name + "-shm", store.path.name + "-journal"}}


def assert_empty(store):
    assert WorkspaceStore(store).list_projects() == []
    assert store.list_datasets() == []
    assert store.list_rasters() == []
    assert store.list_runs() == []
    assert files(store) == set()


def test_mixed_snapshot_roundtrip_is_independent_preserves_science_and_can_be_analyzed(api, isolated_store, tmp_path):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Synthetic mixed project"))
    first, vector, _ = dataset_layer(repo, project.id, "Points")
    repo.add_layer(project.id, LayerCreate(name="Shared points", visible=False, resource=first.resource,
                                          style=LayerStyle(color="#123456", opacity=0.25)))
    raster, blob = calibrated_raster()
    isolated_store.save_raster(raster, blob)
    repo.add_layer(project.id, LayerCreate(name="RGB calibrated", resource=ResourceRef(kind="raster", id=raster.id, version=raster.version),
                                          style=LayerStyle(raster=RasterDisplay(mode="rgb", red=3, green=2, blue=1, gamma=1.5))))
    managed_blob, _ = tiff_bytes(4, 3)
    upload_id = upload(api, managed_blob, filename="utm-elevation.tif")
    response = api.post(f"/v1/files/uploads/{upload_id}/finalize", json={"name": "Managed elevation"})
    assert response.status_code == 201, response.text
    repo.add_layer(project.id, LayerCreate(name="Managed elevation", resource=ResourceRef.model_validate(response.json()["resource"])))
    publish(repo, project.id, "vector-result", "vector.buffer", {"source": {"kind": "dataset", "id": vector.id}, "distance": 100, "unit": "m"})
    publish(repo, project.id, "raster-result", "raster.threshold", {"source": {"kind": "raster", "id": raster.id}, "minimum": 0., "maximum": 100.})
    current = repo.get_project(project.id)
    original = repo.update_project(project.id, ProjectUpdate(revision=current.revision,
        view={"center": [114.17, 22.32], "zoom": 11.5, "basemap": "blank", "crs": "EPSG:4326", "mode": "3d", "bearing": 31., "pitch": 52.},
        layer_order=[layer.id for layer in reversed(current.layers)]))
    expected = [repo.layer_content(project.id, layer.id) for layer in original.layers]
    expected_tiffs = {layer.resource.id: isolated_store.get_raster(content["descriptor"]["id"])[1]
                      for layer, content in zip(original.layers, expected) if content["kind"] == "raster"}
    expected_tiffs = {key: value.path.read_bytes() if hasattr(value, "path") else value for key, value in expected_tiffs.items()}
    blob = export(api, project.id)
    manifest, members = unpack(blob)
    assert (manifest["format"], manifest["version"], manifest["scope"]) == ("geospace-project", "1.3.0", "layer-snapshot")
    assert manifest["origin_project"] == {"id": original.id, "revision": original.revision}
    assert manifest["project"]["view"] == original.view.model_dump(mode="json")
    assert len(manifest["project"]["layers"]) == 6 and len(manifest["resources"]) == 5
    assert len({resource["key"] for resource in manifest["resources"]}) == 5
    assert set(members) == {resource["path"] for resource in manifest["resources"]}
    for resource in manifest["resources"]:
        payload = members[resource["path"]]
        assert resource["byte_size"] == len(payload)
        assert resource["sha256"] == hashlib.sha256(payload).hexdigest()
        assert resource["origin"] in [layer.resource.model_dump() for layer in original.layers]
        assert resource["path"].startswith("resources/")
        assert resource["path"].endswith(".tif" if resource["kind"] == "raster" else ".geojson")
        if resource["kind"] == "raster":
            assert payload == expected_tiffs[resource["origin"]["id"]]
    # Make original managed TIFF paths and DB unavailable before another Store imports.
    isolated_store.path.rename(isolated_store.path.with_suffix(".unavailable"))
    (isolated_store.path.parent / "rasters").rename(isolated_store.path.parent / "unavailable-rasters")
    target = destination(tmp_path)
    imported = import_package(api, blob, name="Recovered mixed project")
    assert imported.status_code == 201, imported.text
    receipt = imported.json()
    restored = receipt["project"]
    assert receipt["summary"] == {"layers": 6, "resources": 5}
    assert receipt["reused"] is False
    assert restored["name"] == "Recovered mixed project" and restored["id"] != original.id
    assert restored["view"] == original.view.model_dump(mode="json")
    assert {layer["id"] for layer in restored["layers"]}.isdisjoint(layer.id for layer in original.layers)
    mapping = {entry["source"]["id"]: entry["resource"] for entry in receipt["resource_map"]}
    assert len(mapping) == 5
    assert all(mapping[layer.resource.id]["id"] != layer.resource.id for layer in original.layers)
    shared = [layer for layer in restored["layers"] if layer["name"] in ("Points", "Shared points")]
    assert shared[0]["resource"] == shared[1]["resource"]
    for layer, before, content in zip(restored["layers"], original.layers, expected):
        assert {key: layer[key] for key in ("name", "visible", "style")} == {key: before.model_dump(mode="json")[key] for key in ("name", "visible", "style")}
        assert layer["resource"] == mapping[before.resource.id]
        assert layer["resource"]["kind"] == ("dataset" if content["kind"] == "vector" else "raster")
        response = api.get(f"/v1/projects/{restored['id']}/layers/{layer['id']}/content")
        assert response.status_code == 200, response.text
        after = response.json()
        if content["kind"] == "vector":
            assert after["geojson"] == content["geojson"]
        else:
            for key in ("width", "height", "count", "crs", "transform", "bounds", "bands"):
                assert after["descriptor"][key] == content["descriptor"][key]
            download = api.get(after["download_url"])
            assert download.status_code == 200 and download.content == expected_tiffs[before.resource.id]
            _, handle = target.get_raster(layer["resource"]["id"])
            with opened(handle) as ds:
                assert ds.count == content["descriptor"]["count"]
                assert ds.read().size > 0
    assert WorkspaceStore(target).list_tasks(restored["id"]) == []
    assert target.list_runs() == []
    restarted = Store(target.path, recover_workflows=False)
    app.dependency_overrides[get_store] = lambda: restarted
    assert api.get(f"/v1/projects/{restored['id']}").json() == restored
    for layer in restored["layers"]:
        assert api.get(f"/v1/projects/{restored['id']}/layers/{layer['id']}/content").status_code == 200
    vector_ref = next(layer["resource"] for layer in restored["layers"] if layer["resource"]["kind"] == "dataset")
    raster_ref = next(layer["resource"] for layer in restored["layers"] if layer["resource"]["kind"] == "raster")
    for tool, ref in (("data.describe", vector_ref), ("raster.stats", raster_ref)):
        result = api.post("/v1/runs", json={"tool_id": tool, "input": {"source": {"kind": ref["kind"], "id": ref["id"]}}})
        assert result.status_code == 201, result.text
        assert result.json()["status"] == "succeeded", result.json()


def test_retry_is_durable_and_conflicting_payload_or_name_does_not_duplicate(api, vector_package, tmp_path):
    target = destination(tmp_path)
    first = import_package(api, vector_package, name="Recovered")
    assert first.status_code == 201, first.text
    app.dependency_overrides[get_store] = lambda: Store(target.path, recover_workflows=False)
    retry = import_package(api, vector_package, name="Recovered")
    assert retry.status_code in (200, 201), retry.text
    assert retry.json()["reused"] is True
    assert {key: retry.json()[key] for key in ("project", "summary", "resource_map")} == {key: first.json()[key] for key in ("project", "summary", "resource_map")}
    assert import_package(api, vector_package, name="Changed").status_code == 409
    manifest, members = unpack(vector_package)
    manifest["project"]["name"] = "Different content"
    assert import_package(api, pack(manifest, members), name="Recovered").status_code == 409
    assert len(WorkspaceStore(target).list_projects()) == 1
    assert len(target.list_datasets()) == 1


@pytest.mark.parametrize("fault", ["missing", "duplicate", "traversal", "hash", "invalid_geometry", "resource_size", "resource_count", "manifest_size", "invalid_style"])
def test_invalid_package_is_rejected_without_partial_resources(api, vector_package, tmp_path, fault):
    manifest, members = unpack(vector_package)
    item = manifest["resources"][0]
    extra = []
    if fault == "missing":
        del members[item["path"]]
    elif fault == "duplicate":
        extra.append((item["path"], members[item["path"]]))
    elif fault == "traversal":
        extra.append(("../escape.geojson", b"untrusted"))
    elif fault == "hash":
        item["sha256"] = "0" * 64
    elif fault == "invalid_geometry":
        data = json.loads(members[item["path"]])
        data["features"][0]["geometry"] = {"type": "Point", "coordinates": [181, 95]}
        members[item["path"]] = json.dumps(data).encode()
        item.update(byte_size=len(members[item["path"]]), sha256=hashlib.sha256(members[item["path"]]).hexdigest())
    elif fault == "resource_size":
        item["byte_size"] = 2 * 1024 ** 3 + 1
    elif fault == "resource_count":
        manifest["resources"] = [copy.deepcopy(item) for _ in range(101)]
    elif fault == "manifest_size":
        manifest["project"]["name"] = "x" * (2 * 1024 ** 2)
    elif fault == "invalid_style":
        manifest["project"]["layers"][0]["style"]["opacity"] = 2.
    target = destination(tmp_path)
    response = import_package(api, pack(manifest, members, extra))
    assert response.status_code in (413, 422), response.text
    assert_empty(target)
    assert not (target.path.parent.parent / "escape.geojson").exists()


@pytest.mark.parametrize("key", [None, "", "../escape", "a" * 129])
def test_import_requires_bounded_request_key(api, vector_package, tmp_path, key):
    target = destination(tmp_path)
    headers = {"content-type": "application/zip"}
    if key is not None:
        headers["X-Geospace-Request-Key"] = key
    response = api.post("/v1/project-packages/import", content=vector_package, headers=headers)
    assert response.status_code == 422, response.text
    assert_empty(target)


def test_database_failure_rolls_back_resources_and_cleans_tiff_files(api, isolated_store, tmp_path):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Rollback synthetic data"))
    dataset_layer(repo, project.id)
    descriptor, blob = calibrated_raster()
    isolated_store.save_raster(descriptor, blob)
    repo.add_layer(project.id, LayerCreate(name="Raster", resource=ResourceRef(kind="raster", id=descriptor.id, version=descriptor.version)))
    package = export(api, project.id)
    target = destination(tmp_path)
    with target._connect() as connection:
        connection.execute("CREATE TRIGGER reject_package_project BEFORE INSERT ON gis_projects BEGIN SELECT RAISE(ABORT, 'injected package commit failure'); END")
    response = import_package(api, package, key="recoverable-failure")
    assert response.status_code == 503, response.text
    assert_empty(target)
    with target._connect() as connection:
        connection.execute("DROP TRIGGER reject_package_project")
    retry = import_package(api, package, key="recoverable-failure")
    assert retry.status_code == 201, retry.text
    assert retry.json()["reused"] is False
    assert retry.json()["summary"] == {"layers": 2, "resources": 2}


@pytest.mark.parametrize("failure,status", [("missing", 404), ("version", 409)])
def test_export_rejects_unavailable_pinned_resource(api, isolated_store, failure, status):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name="Unavailable resource"))
    _, descriptor, _ = dataset_layer(repo, project.id)
    before = repo.get_project(project.id)
    with isolated_store._connect() as connection:
        if failure == "missing":
            connection.execute("DELETE FROM datasets WHERE id=?", (descriptor.id,))
        else:
            descriptor.version = "changed-version"
            connection.execute("UPDATE datasets SET descriptor=? WHERE id=?", (descriptor.model_dump_json(), descriptor.id))
    response = api.get(f"/v1/projects/{project.id}/package")
    assert response.status_code == status, response.text
    assert repo.get_project(project.id) == before


def test_empty_project_and_nan_raster_with_corrected_crs_roundtrip(api,isolated_store,tmp_path):
    from app.file_api import UploadFinalize
    from app import large_rasters
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    repo=WorkspaceStore(isolated_store)
    empty=repo.create_project(ProjectCreate(name='Empty snapshot'))
    empty_blob=export(api,empty.id)
    values=np.array([[1,np.nan],[3,4]],dtype='float32')
    with MemoryFile() as memory:
        with memory.open(driver='GTiff',width=2,height=2,count=1,dtype='float32',crs='EPSG:3857',transform=from_origin(105,30,.01,.01),nodata=np.nan) as ds:
            ds.write(values,1);ds.scales=(.01,);ds.offsets=(.2,);ds.units=('mm/year',)
        blob=memory.read()
    uploaded=upload(api,blob,filename='corrected.tif')
    imported=large_rasters.finalize(isolated_store,uploaded,UploadFinalize(name='Corrected LOS',source_crs='EPSG:4326',override_source_crs=True))
    project=repo.create_project(ProjectCreate(name='Corrected CRS'))
    repo.add_layer(project.id,LayerCreate(name='LOS',resource=ResourceRef.model_validate(imported['resource'])))
    package=export(api,project.id)
    target=destination(tmp_path)
    restored_empty=import_package(api,empty_blob,key='empty').json()
    assert restored_empty['summary']=={'layers':0,'resources':0}
    assert restored_empty['project']['layers']==[]
    response=import_package(api,package,key='corrected');assert response.status_code==201,response.text
    layer=response.json()['project']['layers'][0]
    descriptor,handle=target.get_raster(layer['resource']['id'])
    assert descriptor.crs=='EPSG:4326' and descriptor.provenance['source_crs_override'] is True
    assert descriptor.bands[0].nodata_is_nan and descriptor.bands[0].scale==.01 and descriptor.bands[0].offset==.2
    assert descriptor.bands[0].unit=='mm/year'
    with opened(handle) as ds:
        assert ds.crs.to_epsg()==4326
        np.testing.assert_allclose(ds.read(1),values,equal_nan=True)


def test_raster_calibration_tampering_is_not_silently_imported(api,isolated_store,tmp_path):
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='Calibration integrity'))
    descriptor,blob=calibrated_raster();isolated_store.save_raster(descriptor,blob)
    repo.add_layer(project.id,LayerCreate(name='Raster',resource=ResourceRef(kind='raster',id=descriptor.id,version=descriptor.version)))
    manifest,members=unpack(export(api,project.id));manifest['resources'][0]['descriptor']['bands'][0]['scale']=999.
    target=destination(tmp_path);response=import_package(api,pack(manifest,members))
    assert response.status_code==422,response.text
    assert_empty(target)


def test_selected_dem_is_remapped_to_the_new_layer_on_package_import(api, isolated_store):
    from test_terrain_tiles import dem
    from app.raster_core import describe
    repo = WorkspaceStore(isolated_store)
    p = repo.create_project(ProjectCreate(name='3D DEM'))
    blob = dem('m')
    d = describe(blob,'Ground')
    isolated_store.save_raster(d,blob)
    ref = ResourceRef(kind='raster',id=d.id,version=d.version)
    for name in ['Reference','Chosen surface']:
        p = repo.add_layer(p.id,LayerCreate(name=name,resource=ref))
    p = repo.update_project(p.id,ProjectUpdate(revision=p.revision,view={'mode':'3d','terrain_source':p.layers[1].id,'vertical_exaggeration':5,'elevation_base':250.5,'elevation_clamp_base':True}))
    response = import_package(api, export(api,p.id), key='import-terrain')
    assert response.status_code == 201,response.text
    restored = response.json()['project']
    assert restored['view']['vertical_exaggeration'] == 5.0
    assert restored['view']['elevation_base'] == 250.5
    assert restored['view']['elevation_clamp_base'] is True
    assert restored['view']['terrain_source'] == restored['layers'][1]['id'] != p.layers[1].id
    p = repo.update_layer(p.id,p.layers[1].id,revision=p.revision,delete=True)
    assert p.view.terrain_source == 'auto'


def test_portable_scene_history_rekeys_bookmarks_and_undo(api,isolated_store,tmp_path):
    repo=WorkspaceStore(isolated_store)
    original=repo.create_project(ProjectCreate(name="Portable scene"))
    layer,_,_=dataset_layer(repo,original.id,"Station")
    def run(pid,action,**args):
        base='/v1/projects/'+pid
        rev=api.get(base).json()['revision']
        r=api.post(base+'/map-command',json=dict(action=action,revision=rev,**args))
        assert r.status_code==200,r.text
        return r.json()
    run(original.id,'group',members=[layer.id],name='Survey/Sites')
    run(original.id,'bookmark',name='home')
    run(original.id,'snapshot',name='before')
    run(original.id,'layer',layer_id=layer.id,favorite=True,visible=False,origin='agent')
    blob=export(api,original.id)
    assert layer.id.encode() not in json.dumps(unpack(blob)[0]['map_history']).encode()
    destination(tmp_path)
    result=import_package(api,blob)
    assert result.status_code==201,result.text
    project=result.json()['project']
    pid=project['id']
    new=project['layers'][0]['id']
    state=api.get('/v1/projects/'+pid+'/map-state').json()
    assert new!=layer.id and state['flags'][new]['favorite']
    assert state['history'][-1]['origin']=='agent'
    assert state['saved']=={'before':'snapshot','home':'bookmark'}
    assert run(pid,'undo')['workspace']['panes'][0]['layers'][0]['visible']
    assert not run(pid,'redo')['workspace']['panes'][0]['layers'][0]['visible']
    restored=run(pid,'restore',name='before')
    assert restored['workspace']['groups'][1]['members']==[new]
    assert restored['workspace']['panes'][0]['layers'][0]['visible']
    run(pid,'restore',name='home')
