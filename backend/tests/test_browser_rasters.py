"""Real TIFF snapshot/publication contract checks; handlers generate truth only before publication."""
import base64
import copy
import sqlite3
from types import SimpleNamespace
from dataclasses import replace
import numpy as np
import pytest
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import Affine
from app import workspace_api
from app.main import app
from app.raster_core import encode, opened
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore, version
from generate_browser_raster_goldens import source_blob, attach, request_for, truth, generate

@pytest.fixture
def setup(isolated_store,monkeypatch):
    repo=WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api,"runner_for",lambda store:SimpleNamespace(repository=repo))
    project=repo.create_project(ProjectCreate(name="Browser synthetic test"))
    with TestClient(app) as client: yield repo,project.id,client

def payload(repo,project_id,*,tool="raster.index",blob=None,**params):
    blob=blob or source_blob([[[8,2,0],[3,-9999,4]],[[2,8,0],[3,1,2]]],scales=(.1,.2),offsets=(.05,.1))
    ref,binding=attach(repo,project_id,blob)
    return request_for(ref,binding,tool,**params)

def publication(repo,data):
    staged,_=truth(repo.store,data)
    return {**copy.deepcopy(data),"tiff_base64":base64.b64encode(staged.raster[1]).decode(),"metadata":staged.artifact["metadata"]}

def counts(repo):
    with repo.store._connect() as connection:
        return tuple(connection.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in
                     ("gis_tasks","runs","artifacts","gis_task_events","raster_datasets"))

def post(client,project_id,data,publication=False):
    suffix="browser-raster-results" if publication else "browser-raster-input"
    return client.post(f"/v1/projects/{project_id}/{suffix}",json=data)

def test_snapshot_calibration_nodata_and_internal_mask(setup):
    repo,pid,client=setup
    blob=source_blob([[[10,20,-9999],[30,40,50]],[[5,10,15],[20,25,30]]],
                     scales=(.1,.2),offsets=(1,-1),mask=[[1,0,1],[1,1,1]])
    data=payload(repo,pid,blob=blob)
    response=post(client,pid,data); assert response.status_code==200,response.text
    snapshot=response.json()
    for band in snapshot["bands"]:
        values=np.frombuffer(base64.b64decode(band["values_base64"]),dtype="<f8")
        valid=np.frombuffer(base64.b64decode(band["valid_base64"]),dtype="uint8")
        with opened(blob) as ds:
            from app.raster_core import band_values
            expected,mask=band_values(ds,band["index"])
        np.testing.assert_array_equal(valid,mask.ravel())
        np.testing.assert_allclose(values,np.where(mask,expected,0).ravel())
    assert snapshot["semantics"]["calibration"]=={"a_scale":.1,"a_offset":1,"b_scale":.2,"b_offset":-1}
    assert counts(repo)==(0,0,0,0,1)

@pytest.mark.parametrize("tool,params",[("raster.index",{}),("insar.normalize",{"unit":"m/year","positive_direction":"away"})])
def test_publication_never_dispatches_atomic_idempotent_and_artifact_reusable(setup,monkeypatch,tool,params):
    repo,pid,client=setup
    data=payload(repo,pid,tool=tool,**params); output=publication(repo,data)
    monkeypatch.setattr("app.registry.dispatch",lambda *a,**k:pytest.fail("must not dispatch"))
    monkeypatch.setattr("app.spectral_tools.handler",lambda *a,**k:pytest.fail("must not recompute"))
    monkeypatch.setattr("app.raster_tools.insar_normalize",lambda *a,**k:pytest.fail("must not recompute"))
    from app import browser_rasters
    original_registration=browser_rasters.get_registration
    monkeypatch.setattr(browser_rasters,"get_registration",lambda tool_id:replace(
        original_registration(tool_id),handler=lambda *a,**k:pytest.fail("registered handler must not run")))
    response=post(client,pid,output,True); assert response.status_code==201,response.text
    task=response.json(); assert counts(repo)==(1,1,1,1,2)
    assert task["tool_version"] == data["tool_version"]
    assert task["source_snapshot"] == repo.get_project(pid).layers[0].resource.model_dump(mode="json")
    repeat=post(client,pid,output,True); assert repeat.status_code==201 and repeat.json()==task
    assert counts(repo)==(1,1,1,1,2)
    changed=copy.deepcopy(output); changed["request"]["output_name"]="conflict"
    assert post(client,pid,changed,True).status_code==409
    project=repo.get_project(pid); layer=next(x for x in project.layers if x.id==task["output_layer_id"])
    reuse=request_for({"kind":"artifact","id":task["artifact_id"]},
                      {"layer_id":layer.id,"resource":layer.resource.model_dump(mode="json")},"insar.normalize")
    reuse["request"]["request_key"]="reuse"
    assert post(client,pid,reuse).status_code==200
    artifact=repo.store.get_artifact(task["artifact_id"])[0]
    assert artifact["metadata"]["execution"]["validation"]=="client_computed_structurally_validated"

@pytest.mark.parametrize("mutation,status",[
    (lambda p:p.update(engine_version="future"),409),(lambda p:p.update(tool_version="2.0.0"),409),
    (lambda p:p["request"].update(implementation_id="server"),409),
    (lambda p:p["sources"]["source"]["resource"].update(version="sha256:"+"0"*64),409),
    (lambda p:p["sources"]["source"].update(layer_id="foreign"),409),
    (lambda p:p["request"]["input"].update(band_a=2),422),
    (lambda p:p["request"]["input"].update(band_a=True),422),
    (lambda p:p["request"]["input"].update(path="/tmp/free-path"),422),
])
def test_bad_schema_versions_and_bindings_write_nothing(setup,mutation,status):
    repo,pid,client=setup; data=payload(repo,pid); before=counts(repo)
    mutation(data)
    assert post(client,pid,data).status_code==status
    assert counts(repo)==before

def test_project_isolation(setup):
    repo,pid,client=setup; data=payload(repo,pid)
    foreign=repo.create_project(ProjectCreate(name="Foreign project"))
    assert post(client,foreign.id,data).status_code==409

@pytest.mark.parametrize("kind",["budget","rotation","unknown_crs"])
def test_grid_budget_rotation_and_unknown_epsg_are_rejected(setup,kind):
    repo,pid,client=setup
    options={}
    values=np.ones((2,2,3))
    if kind=="budget": values=np.ones((2,513,512))
    if kind=="rotation": options["transform"]=Affine(.01,.001,113,.001,-.01,24)
    if kind=="unknown_crs": options.update(crs="+proj=longlat +a=6371000 +b=6371000 +no_defs",transform=Affine(.01,0,113,0,-.01,24))
    data=payload(repo,pid,blob=source_blob(values,**options))
    response=post(client,pid,data)
    assert response.status_code==(413 if kind=="budget" else 422),response.text

@pytest.mark.parametrize("kind",["base64","grid","nodata","dtype","count","range","metadata","unit"])
def test_output_structure_and_metadata_rejections_are_atomic(setup,kind):
    repo,pid,client=setup
    data=payload(repo,pid,tool="insar.normalize" if kind=="unit" else "raster.index")
    output=publication(repo,data)
    if kind=="base64": output["tiff_base64"]="not!base64"
    elif kind=="metadata": output["metadata"]["calibrated_once"]=False
    else:
        with opened(base64.b64decode(output["tiff_base64"])) as ds:
            arr=ds.read(); transform=ds.transform; crs=ds.crs; unit=ds.units
        if kind=="grid": transform=Affine(transform.a,0,transform.c+.01,0,transform.e,transform.f)
        if kind=="count": arr=np.repeat(arr,2,axis=0)
        if kind=="range": arr[0,0,0]=2
        with MemoryFile() as mem:
            with mem.open(driver="GTiff",width=arr.shape[2],height=arr.shape[1],count=arr.shape[0],
                          dtype="float64" if kind=="dtype" else "float32",crs=crs,transform=transform,
                          nodata=-9999 if kind=="nodata" else float("nan")) as ds:
                ds.write(arr)
                if unit[0] is not None: ds.units=tuple("mm" if kind=="unit" else unit[0] for _ in range(arr.shape[0]))
            output["tiff_base64"]=base64.b64encode(mem.read()).decode()
    before=counts(repo); revision=repo.get_project(pid).revision
    response=post(client,pid,output,True); assert response.status_code==422,response.text
    assert counts(repo)==before and repo.get_project(pid).revision==revision

def test_sqlite_failure_after_raster_insert_rolls_back_every_table(setup,monkeypatch):
    repo,pid,client=setup; output=publication(repo,payload(repo,pid)); before=counts(repo); revision=repo.get_project(pid).revision
    original=repo.store._save_run_in
    def fail(connection,*args,**kwargs):
        original(connection,*args,**kwargs)
        raise sqlite3.OperationalError("synthetic fail after actual staged raster insert")
    monkeypatch.setattr(repo.store,"_save_run_in",fail)
    assert post(client,pid,output,True).status_code==503
    assert counts(repo)==before and repo.get_project(pid).revision==revision

def test_all_nodata_publication_and_golden_regeneration(setup):
    repo,pid,client=setup
    output=publication(repo,payload(repo,pid,blob=source_blob(np.full((2,2,3),-9999.))))
    assert post(client,pid,output,True).status_code==201
    from pathlib import Path
    import json
    fixture=Path(__file__).resolve().parents[2]/"packages/gis-core/tests/fixtures/browser-raster-golden.json"
    assert generate()==json.loads(fixture.read_text())

@pytest.mark.parametrize("override_crs",[False,True])
def test_small_managed_uploaded_source_prepares_and_metadata_lookup_reads_no_blob(setup,monkeypatch,override_crs):
    repo,pid,client=setup
    from app.workspace_models import LayerCreate,ResourceRef
    from app.large_rasters import ManagedRasterFile
    from rasterio.transform import from_origin
    blob=source_blob([[[8,2,0],[3,-9999,4]],[[2,8,0],[3,1,2]]],
                     crs="EPSG:3857" if override_crs else "EPSG:4326",
                     transform=from_origin(113,24,.01,.01),scales=(.1,.2),offsets=(.05,.1))
    started=client.post("/v1/files/uploads",json={"filename":"synthetic-small.tif","size":len(blob)})
    assert started.status_code==201,started.text
    uid=started.json()["id"]; url="/v1/files/uploads/"+uid
    chunk=client.post(url+"/chunks",json={"offset":0,"content_base64":base64.b64encode(blob).decode()})
    assert chunk.status_code==200,chunk.text
    options={"name":"Managed synthetic source"}
    if override_crs: options.update(source_crs="EPSG:4326",override_source_crs=True)
    finalized=client.post(url+"/finalize",json=options)
    assert finalized.status_code==201,finalized.text
    resource=finalized.json()["resource"]
    descriptor,handle=repo.store.get_raster(resource["id"])
    assert isinstance(handle,ManagedRasterFile) and descriptor.crs=="EPSG:4326"
    ref=ResourceRef(kind="raster",id=descriptor.id,version=descriptor.version)
    with monkeypatch.context() as context:
        context.setattr(repo.store,"get_raster",lambda *a,**k:pytest.fail("metadata lookup must not load raster blob"))
        info=repo.resource_info(ref,metadata_only=True)
        assert info["descriptor"]["id"]==descriptor.id
    project=repo.add_layer(pid,LayerCreate(name=descriptor.name,resource=ref))
    layer=project.layers[-1]
    data=request_for({"kind":"raster","id":descriptor.id},{"layer_id":layer.id,"resource":ref.model_dump(mode="json")})
    response=post(client,pid,data); assert response.status_code==200,response.text
    snapshot=response.json()
    assert snapshot["grid"]["epsg"]==4326 and snapshot["grid"]["projected"] is False
    assert snapshot["grid"]["transform"]==descriptor.transform
    values=np.frombuffer(base64.b64decode(snapshot["bands"][0]["values_base64"]),dtype="<f8")
    np.testing.assert_allclose(values,[.85,.25,.05,.35,0,.45])

@pytest.mark.parametrize("field",["minimum","maximum","mean"])
@pytest.mark.parametrize("claim",["incorrect","null","boolean"])
def test_output_statistics_reject_false_claims_without_writes(setup,field,claim):
    repo,pid,client=setup; output=publication(repo,payload(repo,pid))
    actual=output["metadata"][field]
    output["metadata"][field]={"incorrect":actual+.25,"null":None,"boolean":True}[claim]
    before=counts(repo);revision=repo.get_project(pid).revision
    response=post(client,pid,output,True)
    assert response.status_code==422,response.text
    assert counts(repo)==before and repo.get_project(pid).revision==revision

@pytest.mark.parametrize("field",["valid_count","excluded_count","negative_pixel_count","clipped_count"])
@pytest.mark.parametrize("claim",["float","boolean"])
def test_output_pixel_counts_require_integer_not_boolean_or_float(setup,field,claim):
    repo,pid,client=setup; output=publication(repo,payload(repo,pid))
    # Float equality previously let excluded_count pass despite its wrong JSON type.
    output["metadata"][field]=float(output["metadata"][field]) if claim=="float" else bool(output["metadata"][field])
    before=counts(repo)
    response=post(client,pid,output,True)
    assert response.status_code==422,response.text
    assert counts(repo)==before

def test_all_nodata_statistics_require_null(setup):
    repo,pid,client=setup
    output=publication(repo,payload(repo,pid,blob=source_blob(np.full((2,2,3),-9999.))))
    assert all(output["metadata"][key] is None for key in ("minimum","maximum","mean"))
    output["metadata"]["mean"]=0
    before=counts(repo)
    assert post(client,pid,output,True).status_code==422
    assert counts(repo)==before

@pytest.mark.parametrize("damage",["extra_samples","truncated_directory","invalid_compressed_strip"])
def test_real_corrupted_tiffs_are_422_and_rollback_instead_of_500(setup,damage):
    import struct
    from rasterio.errors import RasterioError
    from app.browser_rasters import single_ifd
    from app.raster_core import checked_tiff_blocks
    repo,pid,client=setup;output=publication(repo,payload(repo,pid))
    blob=bytearray(base64.b64decode(output["tiff_base64"]))
    endian="<" if blob[:2]==b"II" else ">"
    ifd=struct.unpack_from(endian+"I",blob,4)[0]
    if damage=="truncated_directory": blob=blob[:ifd+3]
    else:
        entries={}
        for i in range(struct.unpack_from(endian+"H",blob,ifd)[0]):
            pos=ifd+2+i*12;entries[struct.unpack_from(endian+"H",blob,pos)[0]]=pos
        if damage=="extra_samples":
            # A single-band alpha declaration must be forbidden even where GDAL ignores it.
            struct.pack_into(endian+"HHIHH",blob,entries[42112],338,3,1,2,0)
        else:
            start=struct.unpack_from(endian+"I",blob,entries[273]+8)[0]
            length=struct.unpack_from(endian+"I",blob,entries[279]+8)[0]
            blob[start:start+length]=b"\x00"*length
            # Directory and block bounds are valid; the native decoder must detect the corruption.
            single_ifd(bytes(blob));checked_tiff_blocks(bytes(blob))
            with pytest.raises(RasterioError):
                with opened(bytes(blob)) as ds: ds.read(1)
    output["tiff_base64"]=base64.b64encode(blob).decode()
    before=counts(repo);revision=repo.get_project(pid).revision
    response=post(client,pid,output,True)
    assert response.status_code==422,response.text
    assert counts(repo)==before and repo.get_project(pid).revision==revision


def test_browser_calibration_accepts_equivalent_json_numbers_only(setup):
    repo, pid, client = setup
    blob = source_blob([[[8, 2, -9999]], [[2, 8, 0]]])
    result = publication(repo, payload(repo, pid, blob=blob, index='MNDWI'))
    calibration = {'a_scale': 1, 'b_scale': 1, 'a_offset': 0, 'b_offset': 0}
    before = counts(repo)
    for bad in (
        {**calibration, 'a_scale': True}, {**calibration, 'b_offset': False},
        {**calibration, 'a_scale': '1'}, {**calibration, 'b_scale': 1.0000000001},
        {**calibration, 'extra': 0}, {'a_scale': 1}, None, [1, 0, 1, 0],
    ):
        result['metadata']['calibration'] = bad
        rejected = post(client, pid, result, True)
        assert rejected.status_code == 422 and 'calibration' in rejected.text
        assert counts(repo) == before
    result['metadata']['calibration'] = calibration
    saved = post(client, pid, result, True)
    assert saved.status_code == 201, saved.text
    assert post(client, pid, result, True).json() == saved.json()
    restored = repo.get_project(pid)
    assert saved.json()['output_layer_id'] in {layer.id for layer in restored.layers}
    artifact = repo.store.get_artifact(saved.json()['artifact_id'])[0]
    assert artifact['raster']['bands'][0]['valid_count'] == 2
