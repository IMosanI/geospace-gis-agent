"""Numerical grid/algebra regressions; no coursework files or QGIS required."""
import json

import numpy as np
import pytest
from affine import Affine
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from app.raster_core import describe, opened, band_values
from app.raster_grid import RasterGrid, target_grid
from app.raster_algebra import Align, Calculator
from app.registry import dispatch, ToolError
from app.schemas import GeoContext, WorkflowRequest
from app.workflows import compile_workflow
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, TaskCreate
from app.model_builder.compiler import compile_model, GraphError
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models


def save(store, values, *, crs='EPSG:32650', transform=None, scale=1, offset=0, names=None, dtype='float32'):
    values = np.asarray(values, dtype=dtype)
    if values.ndim == 2: values = values[None]
    with MemoryFile() as memory:
        with memory.open(driver='GTiff', width=values.shape[2], height=values.shape[1], count=values.shape[0],
                         dtype=dtype, crs=crs, transform=transform or from_origin(269000, 2870500, 100, 100),
                         nodata=None if values.dtype.kind == 'u' else -9999) as ds:
            ds.write(values); ds.scales=(scale,)*len(values); ds.offsets=(offset,)*len(values)
            if names: ds.descriptions = names
        blob = memory.read()
    descriptor=describe(blob, 'Synthetic grid source'); store.save_raster(descriptor, blob)
    return {'kind':'raster','id':descriptor.id}


def run(store, tool, params):
    record=dispatch('raster.'+tool, params, store, GeoContext())
    artifact=store.get_artifact(record.artifact_id)[0]
    with opened(store.get_raster(artifact['raster']['id'])[1]) as ds:
        values,valid=band_values(ds,1)
        return artifact,values,valid,ds.transform


GRID={'crs':'EPSG:32650','bounds':[269000.,2870100.,269400.,2870500.],'cell_size':200.}


@pytest.mark.parametrize('changes',[
    {'cell_size':True},{'cell_size':0.},{'cell_size':float('inf')},
    {'cell_size':1e-7},  # 4 billion columns exceed GDAL's signed dimension.
    {'cell_size':150.},{'bounds':[269400.,2870100.,269000.,2870500.]},
    {'bounds':[0.,0.,1e300,1e300]},{'bounds':[float('nan'),0.,1.,1.]},
    {'crs':'EPSG:0'},{'crs':'EPSG:4978'},{'crs':'EPSG:4326'},
])
def test_invalid_grid_cannot_silently_snap_or_relabel(changes):
    with pytest.raises(ValueError):RasterGrid.model_validate({**GRID,**changes})


def test_fine_resolution_and_storage_are_separate(isolated_store):
    from app.windowed_rasters import check_space
    grid = target_grid(RasterGrid.model_validate({**GRID, 'cell_size': 1e-6}))
    assert (grid.width, grid.height) == (400_000_000, 400_000_000)
    with pytest.raises(ValueError, match='磁盘空间'):
        check_space(isolated_store, grid.width, grid.height)


def test_exact_grid_origin_and_dimensions():
    grid=target_grid(RasterGrid.model_validate({'crs':'EPSG:32650','bounds':[269000.,2836500.,308000.,2870500.],'cell_size':500.}))
    assert (grid.height,grid.width)==(68,78)
    assert grid.transform==Affine(500,0,269000,0,-500,2870500)


@pytest.mark.parametrize('tool,options', [('align', {'grid': GRID}), ('resample', {'cell_size': 200})])
def test_grid_tools_keep_mask_classes_and_refuse_interpolation(isolated_store, tool, options):
    src = save(isolated_store, np.indices((4, 4)).sum(axis=0) % 2)
    otsu, *_ = run(isolated_store, 'otsu', {'source': src})
    source = {'kind': 'raster', 'id': otsu['raster']['id']}
    assert otsu['raster']['role'] == 'mask'
    params = {'source': source, **options}
    art, expected, valid, _ = run(isolated_store, tool, {**params, 'resampling': 'nearest'})
    default, actual, valid_default, _ = run(isolated_store, tool, params)
    assert art['raster']['role'] == default['raster']['role'] == 'mask'
    assert art['metadata']['resampling'] == default['metadata']['resampling'] == 'nearest'
    assert valid.all() and valid_default.all() and set(np.unique(actual)).issubset({0., 1.})
    np.testing.assert_array_equal(actual, expected)
    for method in ('bilinear', 'cubic', 'average'):
        with pytest.raises(ToolError, match='nearest'):
            run(isolated_store, tool, {**params, 'resampling': method})
    from app.preflight import preflight_task
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Checks'))
    repo.add_layer(project.id, LayerCreate(name='Classes', resource=ResourceRef(**source, version=otsu['raster']['version'])))
    rejected = preflight_task(repo, project.id, tool_id='raster.'+tool, raw_input={**params, 'resampling': 'bilinear'})
    assert not rejected['valid'] and rejected['issues'][0]['code'] == 'categorical_resampling'
    assert rejected['issues'][0]['field'] == 'resampling' and 'nearest' in rejected['issues'][0]['hint']
    # A second step must still recognize the first output as a mask, even
    # when the original resource was not a file named e.g. "mask.tif".
    coarser = {'cell_size': 400} if tool == 'resample' else {'grid': {**GRID, 'cell_size': 400}}
    with pytest.raises(ToolError, match='nearest'):
        run(isolated_store, tool, {'source': {'kind': 'raster', 'id': art['raster']['id']},
                                   'resampling': 'cubic', **coarser})


@pytest.mark.parametrize('tool,options', [('align', {'grid': GRID}), ('resample', {'cell_size': 200})])
def test_only_the_selected_qa_band_is_discrete_in_a_mixed_stack(isolated_store, tool, options):
    rows = np.indices((4, 4)).sum(axis=0)
    src = save(isolated_store, np.stack([rows, rows % 2]), names=('Reflectance', 'QA_PIXEL'))
    params = {'source': src, **options}
    _, continuous, valid, _ = run(isolated_store, tool, {**params, 'band': 1, 'resampling': 'bilinear'})
    assert valid.all() and np.any(continuous != np.rint(continuous))
    art, codes, valid, _ = run(isolated_store, tool, {**params, 'band': 2})
    assert valid.all() and set(np.unique(codes)).issubset({0., 1.})
    assert art['raster']['role'] == 'classification'
    with pytest.raises(ToolError, match='nearest'):
        run(isolated_store, tool, {**params, 'band': 2, 'resampling': 'average'})


@pytest.mark.parametrize('tool,options', [('align', {'grid': GRID}), ('resample', {'cell_size': 200})])
def test_nearest_cannot_silently_round_large_qa_codes(isolated_store, tool, options):
    source = save(isolated_store, np.full((4, 4), 16777217), names=('QA_PIXEL',), dtype='uint32')
    with pytest.raises(ToolError, match='Float32'):
        run(isolated_store, tool, {'source': source, 'resampling': 'nearest', **options})


def test_average_ignores_nodata_and_coverage_includes_invalid_source_cells(isolated_store):
    source=save(isolated_store,[[10,-9999,20,20],[-9999,-9999,20,20],[30,30,40,40],[30,30,40,40]],scale=2,offset=1)
    params={'source':source,'grid':GRID,'resampling':'average'}
    artifact,values,valid,transform=run(isolated_store,'align',params)
    np.testing.assert_array_equal(values,[[21,41],[61,81]])
    assert valid.all() and transform==from_origin(269000,2870500,200,200)
    assert artifact['metadata']['grid']['width']==2
    assert artifact['metadata']['calibrated_once'] and artifact['raster']['bands'][0]['scale']==1
    _,_,valid,_=run(isolated_store,'align',{**params,'minimum_valid_coverage':.5})
    np.testing.assert_array_equal(valid,[[False,True],[True,True]])


def test_explicit_grid_keeps_uncovered_area_nodata(isolated_store):
    source=save(isolated_store,np.ones((4,4)))
    grid={**GRID,'bounds':[268800.,2870100.,269400.,2870500.]}
    _,_,valid,transform=run(isolated_store,'align',{'source':source,'grid':grid})
    assert transform.c==268800 and valid.shape==(2,3)
    assert not valid[:,0].any() and valid[:,1:].all()


def test_reference_preserves_exact_grid_including_rotation(isolated_store):
    source=save(isolated_store,np.full((4,4),7))
    affine=Affine(150,10,269000,10,-150,2870500)
    reference=save(isolated_store,np.ones((2,2)),transform=affine)
    artifact,_,valid,transform=run(isolated_store,'align',{'source':source,'reference':reference,'resampling':'average'})
    assert transform==affine and valid.shape==(2,2)
    assert len(artifact['metadata']['sources'])==2


def test_real_reprojection_changes_grid_and_retains_parent_crs(isolated_store):
    source=save(isolated_store,np.full((4,4),7),crs='EPSG:32649')
    west,south,east,north=transform_bounds(32649,32650,269000,2870100,269400,2870500)
    grid={'crs':'EPSG:32650','bounds':[west,north-400,west+400,north],'cell_size':100.}
    artifact,values,valid,_=run(isolated_store,'align',{'source':source,'grid':grid,'resampling':'average'})
    assert valid.any();np.testing.assert_allclose(values[valid],7)
    assert artifact['raster']['crs']=='EPSG:32650'
    assert isolated_store.get_raster(source['id'])[0].crs=='EPSG:32649'


def test_named_calculation_applies_each_calibration_once_and_intersects_masks(isolated_store):
    a=save(isolated_store,[[1,2],[3,-9999]],scale=2,offset=10)
    b=save(isolated_store,[[[9,9],[9,9]],[[4,-9999],[6,8]]],scale=3,offset=-1)
    artifact,values,valid,_=run(isolated_store,'calculator',{'rasters':[{**a,'alias':'P'},{**b,'alias':'L','band':2}],'expression':'(P+L)/2'})
    np.testing.assert_allclose(values[valid],[11.5,16.5]);np.testing.assert_array_equal(valid,[[True,False],[True,False]])
    assert artifact['metadata']['variables']==['P','L'] and len(artifact['metadata']['sources'])==2
    assert artifact['raster']['bands'][0]['scale']==1


def test_different_grids_require_explicit_alignment_and_can_reuse_reference(isolated_store):
    a=save(isolated_store,np.full((4,4),2))
    b=save(isolated_store,np.full((2,2),4),transform=from_origin(269000,2870500,200,200))
    params={'rasters':[{**a,'alias':'P'},{**b,'alias':'L'}],'expression':'(P+L)/2'}
    with pytest.raises(ToolError,match='网格不一致'):run(isolated_store,'calculator',params)
    _,values,valid,transform=run(isolated_store,'calculator',{**params,'reference':b,'resampling':'average'})
    assert values.shape==(2,2) and valid.all() and transform.a==200
    np.testing.assert_array_equal(values,3)


@pytest.mark.parametrize('payload',[
    {},{'source':{'kind':'raster','id':'a'},'rasters':[{'kind':'raster','id':'a','alias':'P'}]},
    {'rasters':[{'kind':'raster','id':'a','alias':'P'},{'kind':'raster','id':'b','alias':'P'}]},
    *[{'rasters':[{'kind':'raster','id':'a','alias':name}]} for name in ['B1','where','True','a.b','__import__','and']],
])
def test_named_input_contract_rejects_ambiguous_variables(payload):
    with pytest.raises(ValueError):Calculator.model_validate({'expression':'B1',**payload})


def test_unknown_unused_or_invalid_bands_fail_before_result_write(isolated_store):
    a=save(isolated_store,np.ones((2,2)))
    for expression,changes in [('P+unknown',{}),('1',{}),('P.__class__',{}),("__import__('os')",{}),('P',{'band':2})]:
        with pytest.raises(ToolError):run(isolated_store,'calculator',{'rasters':[{**a,'alias':'P',**changes}],'expression':expression})
    with pytest.raises(ToolError,match='未使用'):run(isolated_store,'calculator',{'rasters':[{**a,'alias':'P'},{**a,'alias':'Q'}],'expression':'P'})
    assert isolated_store.list_runs()==[]


def test_average_only_coverage_and_exclusive_grid_contract():
    with pytest.raises(ValueError):Align(source={'kind':'raster','id':'a'})
    with pytest.raises(ValueError):Align(source={'kind':'raster','id':'a'},grid=GRID,reference={'kind':'raster','id':'b'})
    with pytest.raises(ValueError):Align(source={'kind':'raster','id':'a'},grid=GRID,resampling='nearest',minimum_valid_coverage=.5)


def test_project_membership_includes_all_named_and_reference_inputs(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Grid project'))
    a=save(isolated_store,np.ones((2,2)));b=save(isolated_store,np.ones((2,2)))
    descriptor=isolated_store.get_raster(a['id'])[0]
    repo.add_layer(p.id,LayerCreate(name='A',resource=ResourceRef(**a,version=descriptor.version)))
    params={'rasters':[{**a,'alias':'P'},{**b,'alias':'L'}],'expression':'P+L'}
    with pytest.raises(ToolError,match='belong'):repo.create_task(p.id,TaskCreate(request_key='foreign',tool_id='raster.calculator',input=params))
    with pytest.raises(ToolError,match='belong'):repo.create_task(p.id,TaskCreate(request_key='foreign-reference',tool_id='raster.align',input={'source':a,'reference':b}))
    assert repo.list_tasks(p.id)==[]


def test_model_preflight_propagates_grid_and_named_fixed_resources(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Grid model'))
    a=save(isolated_store,np.full((4,4),2));b=save(isolated_store,np.full((4,4),4))
    for ref in [a,b]:
        descriptor=isolated_store.get_raster(ref['id'])[0]
        p=repo.add_layer(p.id,LayerCreate(name=ref['id'],resource=ResourceRef(**ref,version=descriptor.version)))
    graph=ModelGraph.model_validate({'name':'Grid model','nodes':[
      {'id':'calculate','kind':'tool','tool_id':'raster.calculator','parameters':{'rasters':[{**a,'alias':'P'},{**b,'alias':'L'}],'expression':'(P+L)/2','grid':GRID,'resampling':'average'}},
      {'id':'align','kind':'tool','tool_id':'raster.align','parameters':{'grid':{**GRID,'cell_size':400.}}},
      {'id':'out','kind':'output','label':'Final grid'}],
      'edges':[{'id':'a','source':'calculate','target':'align','target_port':'source'},{'id':'b','source':'align','target':'out','target_port':'source'}]})
    compiled=compile_model(repo,p.id,graph)
    assert len(compiled['resolved_inputs'])==2
    models=ModelRepository(repo);model=models.save_model(p.id,ModelSave(graph=graph))
    running=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='grid'))
    for _ in range(15):
        advance_models(models)
        claimed=repo.claim_task()
        if claimed:
            task,token=claimed;dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),GeoContext(),persist_failure=True)
        running=models.get_run(p.id,running.id)
        if running.status=='succeeded':break
    assert running.status=='succeeded'
    output=isolated_store.get_artifact(running.outputs[0]['artifact_id'])[0]
    assert (output['raster']['width'],output['raster']['height'])==(1,1)
    assert len(repo.get_project(p.id).layers)==3


def test_workflow_preflight_rejects_unknown_named_variable_without_writes(isolated_store):
    ref=save(isolated_store,np.ones((2,2)))
    graph=WorkflowRequest(schema_version='1.0.0',name='Invalid variable',nodes=[{'id':'calc','tool_id':'raster.calculator','input':{'rasters':[{**ref,'alias':'P'}],'expression':'missing+P'}}])
    with pytest.raises(ValueError,match='未知图层变量'):compile_workflow(graph,isolated_store)
    assert isolated_store.list_runs()==[]
