"""QGIS generic processing contracts run without a QGIS installation in CI."""

from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.data import describe_collection
from app.main import app
from app.providers import qgis
from app.qgis_processing.contract import compile_contract, safe_crs, scalar
from app.qgis_processing.models import QgisRunInput
from app.raster_core import describe as describe_raster
from app.registry import ToolError


@pytest.fixture(autouse=True)
def isolated_qgis(monkeypatch):
    monkeypatch.setattr(qgis, "executable", lambda: None)
    monkeypatch.setattr(qgis, "_cache", {})


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def parameter(type_id, *, optional=False, destination=False, default=None, **definition):
    return {"type": {"id": type_id}, "optional": optional, "is_destination": destination,
            "default_value": default, "description": "Synthetic parameter",
            "raw_definition": definition}


def algorithm_help(identifier="native:synthetic", *, extra=None, output_type="sink"):
    return {"algorithm_details": {"id": identifier},
            "parameters": {"INPUT": parameter("source"), "OUTPUT": parameter(output_type, destination=True),
                           **(extra or {})}}


def request_payload(**changes):
    return {"algorithm_id": "native:synthetic",
            "sources": [{"kind": "dataset", "id": "synthetic"}],
            "bindings": {"INPUT": "vector:0"}, **changes}


def save_vector(store):
    body = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "source-a", "properties": {"name": "学校 A", "population": 120},
         "geometry": {"type": "Point", "coordinates": [114.1694, 22.3193]}},
        {"type": "Feature", "id": "source-b", "properties": {"name": "学校 B", "population": 80},
         "geometry": {"type": "Point", "coordinates": [114.1744, 22.3193]}},
    ]}
    descriptor = describe_collection("Synthetic schools", body)
    store.save_dataset(descriptor, body)
    return {"kind": "dataset", "id": descriptor.id}, descriptor, body


def save_raster(store):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=3, height=3, count=1, dtype="int16",
                      crs="EPSG:32650", transform=from_origin(200000, 2500000, 30, 30), nodata=-9999) as ds:
            ds.write(np.array([[1, 2, 3], [4, -9999, 6], [7, 8, 9]], dtype="int16"), 1)
        blob = mem.read()
    descriptor = describe_raster(blob, "Synthetic numeric image")
    store.save_raster(descriptor, blob)
    return {"kind": "raster", "id": descriptor.id}, descriptor, blob


def alignment_help():
    return {'algorithm_details':{'id':'native:alignsingleraster','name':'Align raster'},'parameters':{
        'INPUT':parameter('raster'),'REFERENCE_LAYER':parameter('raster'),
        'CRS':parameter('crs',optional=True),
        'EXTENT':parameter('extent',optional=True),
        'RESAMPLING_METHOD':parameter('enum',default=5,options=['Nearest','Bilinear','Cubic','Spline','Lanczos','Average']),
        'RESCALE':parameter('boolean',default=False),
        'OUTPUT':parameter('rasterDestination',destination=True)}}


def test_alignment_passes_different_crs_rasters_unchanged_to_qgis(isolated_store,monkeypatch):
    from app.registry import dispatch
    from app.schemas import GeoContext
    reference,descriptor,blob=save_raster(isolated_store)
    with MemoryFile(blob) as source:
        with source.open() as ds:
            profile={**ds.profile,'crs':'EPSG:32649'};values=ds.read()
        with MemoryFile() as destination:
            with destination.open(**profile) as ds:ds.write(values)
            other_blob=destination.read()
    other=describe_raster(other_blob,'Different source CRS');isolated_store.save_raster(other,other_blob)
    monkeypatch.setattr(qgis,'executable',lambda:Path('/synthetic/qgis_process'))
    monkeypatch.setattr(qgis,'algorithm_help',lambda identifier:alignment_help())
    def invoke(command,identifier,parameters,**kwargs):
        assert command=='run' and identifier=='native:alignsingleraster'
        assert parameters['EXTENT']=='200000.0,200090.0,2499910.0,2500000.0 [EPSG:32650]'
        with MemoryFile(Path(parameters['INPUT']).read_bytes()) as mem:
            with mem.open() as ds:assert ds.crs.to_epsg()==32649
        with MemoryFile(Path(parameters['REFERENCE_LAYER']).read_bytes()) as mem:
            with mem.open() as ds:assert ds.crs.to_epsg()==32650
        Path(parameters['OUTPUT']).write_bytes(blob)
    monkeypatch.setattr(qgis,'invoke',invoke)
    record=dispatch('qgis.run',{'algorithm_id':'native:alignsingleraster',
        'rasters':[{'kind':'raster','id':other.id},reference],
        'bindings':{'INPUT':'raster:0','REFERENCE_LAYER':'raster:1'},'parameters':{'EXTENT':[200000.,2499910.,200090.,2500000.]}},isolated_store,GeoContext())
    artifact=isolated_store.get_artifact(record.artifact_id)[0]
    assert artifact['metadata']['calculation_crs']=='EPSG:32650'
    assert artifact['raster']['crs']=='EPSG:32650' and len(artifact['metadata']['sources'])==2
    assert 'retain each input CRS' in compile_contract(alignment_help())['crs_policy']


@pytest.mark.parametrize('value',['0,1,0,1','/private/file',[0,0,1],[1,0,0,1],[0,0,float('inf'),1],[False,0,1,1]])
def test_alignment_extent_requires_structured_finite_target_coordinates(value):
    node=compile_contract(alignment_help())['parameters']['EXTENT']
    assert node['kind']=='extent'
    with pytest.raises(ToolError):scalar(node,value)
    other=algorithm_help(extra={'EXTENT':parameter('extent')})
    assert compile_contract(other)['supported'] is False


def test_mixed_raster_crs_remain_rejected_for_other_algorithms():
    from types import SimpleNamespace
    from app.qgis_processing.executor import calculation_crs
    rasters=[(SimpleNamespace(crs='EPSG:32649'),None,None),(SimpleNamespace(crs='EPSG:32650'),None,None)]
    data=QgisRunInput.model_validate({'algorithm_id':'native:synthetic','rasters':[{'kind':'raster','id':'a'},{'kind':'raster','id':'b'}],
        'bindings':{'INPUT':'raster:0','REFERENCE_LAYER':'raster:1'}})
    with pytest.raises(ToolError,match='share a CRS'):calculation_crs(data,[],rasters,{},compile_contract(alignment_help()))
    data.algorithm_id='native:alignsingleraster'
    assert calculation_crs(data,[],rasters,{},compile_contract(alignment_help())).to_epsg()==32650
    assert calculation_crs(data,[],rasters,{'CRS':'EPSG:32648'},compile_contract(alignment_help())).to_epsg()==32648
    data.calculation_crs='EPSG:32649'
    with pytest.raises(ToolError,match='target CRS'):calculation_crs(data,[],rasters,{},compile_contract(alignment_help()))


def assert_no_processing_writes(store):
    assert store.list_runs() == []
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM artifact_assets").fetchone()[0] == 0


def test_help_contract_exposes_resource_parents_bounds_enum_and_service_owned_outputs():
    help = algorithm_help(extra={
        "RASTER": parameter("raster"),
        "LAYERS": parameter("multilayer", layer_type=-2),
        "DISTANCE": parameter("distance", min=0, max=100000, default=1000),
        "SEGMENTS": parameter("number", data_type=0, min=1, max=100),
        "FIELD": parameter("field", parent_layer="INPUT", allow_multiple=False),
        "BAND": parameter("band", parent_layer="RASTER"),
        "MODE": parameter("enum", options=["First", "Second"], allow_multiple=False),
    })
    contract = compile_contract(help)
    assert contract["supported"] is True and contract["tool_id"] == "qgis.run"
    assert contract["parameters"]["INPUT"]["resource_kind"] == "vector"
    assert contract["parameters"]["RASTER"]["resource_kind"] == "raster"
    assert contract["parameters"]["LAYERS"]["resource_kind"] == "multiple"
    assert contract["parameters"]["FIELD"]["parent"] == "INPUT"
    assert contract["parameters"]["BAND"]["parent"] == "RASTER"
    assert contract["parameters"]["MODE"]["options"] == ["First", "Second"]
    assert contract["parameters"]["SEGMENTS"]["integer"] is True
    assert contract["outputs"] == {"OUTPUT": {"kind": "vector", "label": "Synthetic parameter"}}
    assert "OUTPUT" not in contract["parameters"]


@pytest.mark.parametrize("type_id,name", [
    ("file", "FILE"), ("expression", "EXPRESSION"), ("script", "SCRIPT"),
    ("string", "SQL"), ("string", "INPUT_PATH"), ("string", "COORDINATE_OPERATION"),
])
def test_required_unsafe_parameter_families_prevent_execution_contract(type_id, name):
    contract = compile_contract(algorithm_help(extra={name: parameter(type_id)}))
    assert contract["supported"] is False
    assert contract["status"] == "catalog_only"
    assert contract["parameters"][name]["kind"] == "unsupported"
    assert contract["parameters"][name]["default"] is None


def test_optional_unsupported_parameter_is_not_an_execution_backdoor():
    contract = compile_contract(algorithm_help(extra={"SCRIPT": parameter("script", optional=True, default="/private/script.py")}))
    assert contract["supported"] is True
    node = contract["parameters"]["SCRIPT"]
    assert node["kind"] == "unsupported" and node["default"] is None
    with pytest.raises(ToolError, match="not supported"):
        scalar(node, "/private/changed.py")


@pytest.mark.parametrize("help", [
    algorithm_help("python:custom"),
    algorithm_help(output_type="fileDestination"),
    {"algorithm_details": {"id": "native:synthetic"}, "parameters": {
        "OUTPUT": parameter("sink", destination=True)}},
])
def test_non_native_nonspatial_or_resource_free_algorithms_are_catalog_only(help):
    assert compile_contract(help)["supported"] is False


@pytest.mark.parametrize("changes", [
    {"algorithm_id": "native:buffer;echo owned"}, {"algorithm_id": "gdal:warp"},
    {"bindings": {"INPUT": "/tmp/private.gpkg"}}, {"bindings": {"INPUT": "vector:1"}},
    {"bindings": {"INPUT": "raster:0"}}, {"bindings": {"INPUT": "vector:-1"}},
    {"bindings": {"INPUT": []}}, {"bindings": {}},
    {"parameters": {"INPUT": "/tmp/private.gpkg"}}, {"output_parameter": "../OUTPUT"},
    {"bindings": {"INPUT;COMMAND": "vector:0"}}, {"parameters": {"script.py": "x"}},
    {"calculation_crs": "+proj=utm"}, {"parameters": {"VALUE": float("nan")}},
    {"parameters": {"VALUE": 2**53}},
])
def test_resource_binding_model_rejects_paths_injection_missing_resources_and_unsafe_numbers(changes):
    with pytest.raises(ValueError):
        QgisRunInput.model_validate(request_payload(**changes))


def test_all_declared_resources_must_be_bound_without_silently_unused_sources():
    payload = request_payload(sources=[{"kind": "dataset", "id": "first"}, {"kind": "dataset", "id": "second"}])
    with pytest.raises(ValueError, match="every supplied"):
        QgisRunInput.model_validate(payload)
    valid = QgisRunInput.model_validate({**payload, "bindings": {"INPUT": ["vector:0", "vector:1"]}})
    assert valid.bindings["INPUT"] == ["vector:0", "vector:1"]


@pytest.mark.parametrize("value", [True, "10", float("inf"), -1, 101])
def test_numeric_parameters_are_strict_and_honor_vendor_bounds(value):
    node = compile_contract(algorithm_help(extra={"COUNT": parameter("number", data_type=0, min=0, max=100)}))["parameters"]["COUNT"]
    with pytest.raises(ToolError):
        scalar(node, value)
    assert scalar(node, 10) == 10


@pytest.mark.parametrize("value", [True, 1.0, "1", -1, 2])
def test_enum_indices_are_integers_and_must_select_declared_options(value):
    node = compile_contract(algorithm_help(extra={"MODE": parameter("enum", options=["A", "B"])}))["parameters"]["MODE"]
    with pytest.raises(ToolError):
        scalar(node, value)


def test_field_and_band_selection_are_validated_against_the_bound_parent():
    contract = compile_contract(algorithm_help(extra={
        "FIELD": parameter("field", parent_layer="INPUT"),
        "BAND": parameter("band", parent_layer="RASTER"),
    }))
    assert scalar(contract["parameters"]["FIELD"], "population", fields=["name", "population"]) == "population"
    with pytest.raises(ToolError, match="parent"):
        scalar(contract["parameters"]["FIELD"], "absent", fields=["name", "population"])
    with pytest.raises(ToolError, match="unavailable"):
        scalar(contract["parameters"]["BAND"], 2, band_count=1)


@pytest.mark.parametrize("value", ["EPSG:4978", "EPSG:999999", "/tmp/crs", "https://example.invalid/crs"])
def test_crs_contract_rejects_external_specs_geocentric_and_unknown_codes(value):
    with pytest.raises(ToolError):
        safe_crs(value)


@pytest.mark.parametrize("value", ["field:population", "expression:1+1"])
def test_string_parameters_cannot_switch_to_dynamic_qgis_properties(value):
    node = compile_contract(algorithm_help(extra={"LABEL": parameter("string")}))["parameters"]["LABEL"]
    with pytest.raises(ToolError, match="dynamic"):
        scalar(node, value)


@pytest.fixture
def executable_adapter(monkeypatch):
    monkeypatch.setattr(qgis,'executable',lambda:Path('/private/qgis_process'))
    monkeypatch.setattr(qgis,'algorithm_help',lambda id:algorithm_help(id))
    def invoke(action,id,inputs,**kwargs):
        import pyogrio
        from shapely import to_wkb
        from shapely.geometry import Point
        assert action=='run' and inputs['OUTPUT'].endswith('.fgb')
        assert Path(inputs['INPUT']).is_file()
        body=json.loads(Path(inputs['INPUT']).read_text())
        crs=body['crs']['properties']['name']
        xy=body['features'][0]['geometry']['coordinates']
        pyogrio.raw.write(inputs['OUTPUT'],np.array([to_wkb(Point(xy))],dtype=object),[np.array(['学校 A'],dtype=object)],fields=['label'],driver='FlatGeobuf',geometry_type='Point',crs=crs)
        return {'results':{'OUTPUT':inputs['OUTPUT']}}
    monkeypatch.setattr(qgis,'invoke',invoke)
    return invoke


def test_real_flatgeobuf_output_returns_wgs84_chinese_fields_and_qgis_provenance(api,isolated_store,executable_adapter):
    source,descriptor,body=save_vector(isolated_store)
    response=api.post('/v1/runs',json={'tool_id':'qgis.run','input':{'algorithm_id':'native:synthetic','sources':[source],'bindings':{'INPUT':'vector:0'}}})
    assert response.status_code==201,response.text
    run=response.json();assert run['implementation_id']=='qgis' and run['sources'][0]['version']==descriptor.version
    artifact=api.get('/v1/artifacts/'+run['artifact_id']).json()
    assert artifact['features'][0]['properties']['label']=='学校 A'
    assert artifact['features'][0]['geometry']['coordinates']==pytest.approx(body['features'][0]['geometry']['coordinates'],abs=1e-8)
    assert artifact['metadata']['calculation_crs']=='EPSG:32650' and artifact['metadata']['resource_crs']=='EPSG:4326'


@pytest.mark.parametrize('changes',[{'parameters':{'INPUT':'/private/file.geojson'}},{'parameters':{'OUTPUT':'/private/destination'}},{'bindings':{'INPUT':['vector:0']}},{'parameters':{'UNKNOWN':1}},{'calculation_crs':'EPSG:4326'}])
def test_runtime_rejects_path_override_wrong_binding_unknown_param_or_degree_calculation(api,isolated_store,executable_adapter,changes):
    source,_,_=save_vector(isolated_store)
    payload={'algorithm_id':'native:synthetic','sources':[source],'bindings':{'INPUT':'vector:0'},**changes}
    response=api.post('/v1/runs',json={'tool_id':'qgis.run','input':payload})
    assert response.status_code==422,response.text
    assert_no_processing_writes(isolated_store)


def test_raster_preparation_applies_calibration_once_and_preserves_grid_nodata_and_unit(api,isolated_store,monkeypatch):
    from app.registry import dispatch
    from app.schemas import GeoContext
    source,_,blob=save_raster(isolated_store)
    with MemoryFile(blob) as original:
        with original.open() as ds:raw=ds.read(1);transform=ds.transform
    # Rebuild a true scaled raster rather than patching its descriptor.
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=3,height=3,count=1,dtype='int16',crs='EPSG:32650',transform=transform,nodata=-9999) as ds:
            ds.write(raw,1);ds.scales=(2,);ds.offsets=(10,);ds.set_band_unit(1,'m')
        calibrated_blob=mem.read()
    descriptor=describe_raster(calibrated_blob,'Calibrated test');isolated_store.save_raster(descriptor,calibrated_blob)
    help={'algorithm_details':{'id':'native:synthetic','name':'Synthetic raster'},'parameters':{'INPUT':parameter('raster'),'OUTPUT':parameter('rasterDestination',destination=True)}}
    monkeypatch.setattr(qgis,'executable',lambda:Path('/private/qgis_process'));monkeypatch.setattr(qgis,'algorithm_help',lambda id:help)
    def invoke(action,id,inputs,**kw):
        import shutil,rasterio
        with rasterio.open(inputs['INPUT']) as ds:
            assert ds.scales==(1,) and ds.offsets==(0,) and ds.units==('m',)
            actual=ds.read(1,masked=True);assert actual.count()==8
            assert actual[0,0]==12 and actual[2,2]==28 and ds.transform==transform
        shutil.copyfile(inputs['INPUT'],inputs['OUTPUT']);return {}
    monkeypatch.setattr(qgis,'invoke',invoke)
    run=dispatch('qgis.run',{'algorithm_id':'native:synthetic','rasters':[{'kind':'raster','id':descriptor.id}],'bindings':{'INPUT':'raster:0'}},isolated_store,GeoContext())
    artifact=isolated_store.get_artifact(run.artifact_id)[0]
    assert artifact['type']=='RasterResult' and artifact['raster']['bands'][0]['valid_count']==8
    assert artifact['raster']['bands'][0]['mean']==20 and artifact['raster']['bands'][0]['unit']=='m'


def test_project_membership_checks_all_resource_lists_and_success_publishes_layer_atomically(isolated_store,executable_adapter,monkeypatch):
    from app.workspace_store import WorkspaceStore,TaskOutputStore
    from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef,TaskCreate
    from app.registry import dispatch
    from app.schemas import GeoContext
    source,descriptor,_=save_vector(isolated_store)
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='QGIS project'));other=repo.create_project(ProjectCreate(name='Other'))
    raw={'algorithm_id':'native:synthetic','sources':[source],'bindings':{'INPUT':'vector:0'}}
    request=TaskCreate(request_key='membership',tool_id='qgis.run',input=raw)
    with pytest.raises(ToolError,match='belong'):repo.create_task(project.id,request)
    assert repo.list_tasks(project.id)==[]
    repo.add_layer(project.id,LayerCreate(name='Source',resource=ResourceRef(**source,version=descriptor.version)))
    task=repo.create_task(project.id,request);running,token=repo.claim_task();output=TaskOutputStore(repo,project.id,task.id,token)
    old=output._save_run_in
    def fail(*args,**kwargs):old(*args,**kwargs);raise RuntimeError('fault boundary')
    monkeypatch.setattr(output,'_save_run_in',fail)
    with pytest.raises(RuntimeError):dispatch('qgis.run',raw,output,GeoContext())
    assert_no_processing_writes(isolated_store);assert len(repo.get_project(project.id).layers)==1
    monkeypatch.setattr(output,'_save_run_in',old)
    dispatch('qgis.run',raw,output,GeoContext())
    settled=repo.get_task(project.id,task.id)
    assert settled.status=='succeeded' and settled.output_layer_id and len(repo.get_project(project.id).layers)==2


def test_unavailable_qgis_has_no_fake_python_implementation(api,isolated_store):
    source,_,_=save_vector(isolated_store)
    response=api.post('/v1/runs',json={'tool_id':'qgis.run','input':{'algorithm_id':'native:synthetic','sources':[source],'bindings':{'INPUT':'vector:0'}}})
    assert response.status_code==503 and not isolated_store.list_runs()
    entries=[item for item in api.get('/v1/implementations').json()['implementations'] if item['tool_id']=='qgis.run']
    assert len(entries)==1 and entries[0]['id']=='qgis' and entries[0]['available'] is False


def test_model_draft_and_selected_socket(monkeypatch):
    from app.model_builder.processing import describe, model_node
    help = algorithm_help(extra={'RASTER':parameter('raster'), 'SECOND':parameter('rasterDestination',destination=True)})
    monkeypatch.setattr(qgis, 'algorithm_help', lambda _:help)
    c, kind = describe(request_payload())
    assert kind == 'FeatureCollection'
    node = model_node('native:synthetic', c)
    assert node['parameters']['bindings'] == {'INPUT':'vector:0','RASTER':'raster:0'}
    assert describe(request_payload(output_parameter='SECOND'))[1] == 'RasterResult'
    with pytest.raises(ToolError):
        describe(request_payload(output_parameter='BAD'))
    with pytest.raises(ToolError):
        describe(request_payload(algorithm_id='pdal:clip'))


def test_ganzhou_model3_roundtrip():
    from app.model_builder.models import ModelGraph
    from app.model_builder.desktop_interop import export_qgis_model3,parse_qgis_model3
    source = Path(__file__).resolve().parents[2]/'docs/evidence/ganzhou-processing/ganzhou.json'
    graph = ModelGraph.model_validate_json(source.read_text())
    result = parse_qgis_model3(export_qgis_model3(graph)['content_text'])
    assert result['summary']['mapped_tools'] == 10
    assert len(result['graph']['edges']) == len(graph.edges) == 22
    assert [n['parameters'] for n in result['graph']['nodes'] if n.get('tool_id')=='qgis.run'] == [
        n.parameters for n in graph.nodes if getattr(n,'tool_id',None)=='qgis.run']
