"""Numerical, project ownership and model regressions without user data/QGIS."""
import itertools
import numpy as np
import pytest
from affine import Affine
from shapely.geometry import shape
from app.coordinates import transform
from pyproj import Transformer
from app.raster_classification import natural_breaks
from app.registry import dispatch, ToolError
from app.schemas import GeoContext
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, TaskCreate
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.compiler import compile_model
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models
from test_raster_grid import save, run


def test_jenks_minimizes_global_squared_error_against_exhaustive_partitions():
    values=np.array([1,1,2,3,9,10,11,20,21],dtype=float)
    breaks,n=natural_breaks(values,3,1000)
    assert n==9 and breaks==[3.,11.,21.]
    def cost(parts):return sum(float(np.sum((p-p.mean())**2)) for p in parts)
    expected=min(cost(np.split(values,positions)) for positions in itertools.combinations(range(1,len(values)),2))
    labels=np.searchsorted(breaks,values,side='left')
    assert cost([values[labels==i] for i in range(3)])==pytest.approx(expected)


def test_deterministic_quantile_sampling_and_constant_or_few_values():
    values=np.r_[np.arange(10000),[1.,1.,1.]]
    assert natural_breaks(values,3,1000)==natural_breaks(values[::-1],3,1000)
    assert natural_breaks(np.ones(20)*7,3,1000)==([7.],20)
    assert natural_breaks([1,2,2],12,1000)[0]==[1.,2.]
    assert natural_breaks([1e150,1e150+1e140,1e150+2e140,1e150+1e145],2,1000)[0][-1]==1e150+1e145


def test_classification_uses_calibrated_values_common_mask_and_upper_inclusive_bounds(isolated_store):
    source=save(isolated_store,[[1,1,2,3],[9,10,11,20],[21,-9999,1000,1000]],scale=2,offset=1)
    mask=save(isolated_store,[[0,0,0,0],[0,0,0,0],[0,-9999,-9999,-9999]])
    artifact,values,valid,affine=run(isolated_store,'jenks',{'source':source,'mask':mask})
    assert artifact['metadata']['breaks']==[7.,23.,43.]
    assert artifact['metadata']['class_counts']==[4,3,2]
    np.testing.assert_array_equal(values[valid],[1,1,1,1,2,2,2,3,3])
    assert not valid[2,2] and len(artifact['metadata']['sources'])==2
    assert sum(row['area_km2'] for row in artifact['metadata']['report']['rows'])==pytest.approx(.09)
    assert affine==Affine(100,0,269000,0,-100,2870500)


def test_bad_masks_bands_and_empty_jenks_fail_before_output(isolated_store):
    source=save(isolated_store,[[1,2]])
    mask=save(isolated_store,[[1,2]],transform=Affine(200,0,269000,0,-100,2870500))
    for params in [{'source':source,'mask':mask},{'source':source,'band':2},{'source':save(isolated_store,[[-9999]])}]:
        with pytest.raises(ToolError):run(isolated_store,'jenks',params)
    assert isolated_store.list_runs()==[]


def test_governance_modes_exact_codes_before_bit_count_and_uses_valid_geometry(isolated_store):
    # First unit: codes 1 and 2 each occur twice; choose 1. Second: 3 wins.
    source=save(isolated_store,[[1,2,3,3,7],[2,1,1,-9999,-9999]],transform=Affine(500,0,269000,0,-500,2870500))
    record=dispatch('raster.governance_grid',{'source':source,'cell_size':1000.},isolated_store,GeoContext())
    output=isolated_store.get_artifact(record.artifact_id)[0];features=output['features']
    assert len(features)==3
    assert [f['properties']['dominant_code'] for f in features]==[1,3,7]
    assert [f['properties']['shortboard_count'] for f in features]==[1,2,3]
    assert [f['properties']['valid_km2'] for f in features]==[1.,.75,.25]
    project=Transformer.from_crs(4326,32650,always_xy=True).transform
    for feature in features:
        assert transform(project,shape(feature['geometry'])).area/1e6==pytest.approx(feature['properties']['valid_km2'],abs=1e-8)
    assert output['metadata']['valid_count']==8
    assert output['metadata']['report']['rows']==[{'shortboard_count':1,'grids':1,'valid_km2':1.},{'shortboard_count':2,'grids':1,'valid_km2':.75},{'shortboard_count':3,'grids':1,'valid_km2':.25}]


def test_governance_retains_holes_and_skips_empty_units(isolated_store):
    values=np.full((6,6),-9999.);values[:3,:3]=0;values[1,1]=-9999
    source=save(isolated_store,values)
    record=dispatch('raster.governance_grid',{'source':source,'cell_size':300.},isolated_store,GeoContext())
    artifact=isolated_store.get_artifact(record.artifact_id)[0]
    assert len(artifact['features'])==1 and artifact['features'][0]['properties']['shortboard_count']==0
    assert len(shape(artifact['features'][0]['geometry']).interiors)==1
    assert artifact['metadata']['valid_area_km2']==pytest.approx(.08)


@pytest.mark.parametrize('params,values',[
    ({'crs':'EPSG:4326','transform':Affine(.01,0,114,0,-.01,26)},[[1]]),({'transform':Affine(100,1,269000,0,-100,2870500)},[[1]]),
    ({},[[1.5]]),({},[[-1]]),({},[[65536]]),
])
def test_governance_rejects_wrong_units_rotation_and_non_bit_codes(isolated_store,params,values):
    source=save(isolated_store,values,**params)
    with pytest.raises(ToolError):dispatch('raster.governance_grid',{'source':source,'cell_size':200.},isolated_store,GeoContext())
    assert isolated_store.list_runs()==[]


def test_governance_rejects_noninteger_aggregation_factor(isolated_store):
    source=save(isolated_store,[[1]])
    with pytest.raises(ToolError,match='整数倍'):dispatch('raster.governance_grid',{'source':source,'cell_size':150.},isolated_store,GeoContext())


def test_model_and_project_mask_membership_and_final_publication(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Classification model'))
    source=save(isolated_store,[[1,1,2,2],[3,3,4,4]])
    foreign=save(isolated_store,[[1,1,1,1],[1,1,1,1]])
    descriptor=isolated_store.get_raster(source['id'])[0]
    repo.add_layer(p.id,LayerCreate(name='Source',resource=ResourceRef(**source,version=descriptor.version)))
    with pytest.raises(ToolError,match='belong'):
        repo.create_task(p.id,TaskCreate(request_key='foreign',tool_id='raster.jenks',input={'source':source,'mask':foreign}))
    graph=ModelGraph.model_validate({'name':'Formal classification','nodes':[
        {'id':'j','kind':'tool','tool_id':'raster.jenks','parameters':{'source':source,'classes':3}},
        {'id':'g','kind':'tool','tool_id':'raster.governance_grid','parameters':{'cell_size':200.}},
        {'id':'out','kind':'output','label':'治理单元'}],
        'edges':[{'id':'a','source':'j','target':'g','target_port':'source'},{'id':'b','source':'g','target':'out','target_port':'source'}]})
    compile_model(repo,p.id,graph)
    models=ModelRepository(repo);model=models.save_model(p.id,ModelSave(graph=graph))
    running=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='formal'))
    for _ in range(15):
        advance_models(models)
        claimed=repo.claim_task()
        if claimed:
            task,token=claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),GeoContext(),persist_failure=True)
        running=models.get_run(p.id,running.id)
        if running.status in ('succeeded','failed'):break
    assert running.status=='succeeded',running
    assert len(repo.get_project(p.id).layers)==2
    output=isolated_store.get_artifact(running.outputs[0]['artifact_id'])[0]
    assert output['metadata']['operation']=='governance_grid' and len(output['features'])==2


def test_otsu_bimodal_threshold_and_area_report(isolated_store):
    source = save(isolated_store, [
        [-0.5, -0.4, 0.3, 0.4],
        [-0.4, -0.3, 0.5, 0.6],
        [-0.5, -9999, 0.4, 0.5],
    ])
    artifact, values, valid, _ = run(isolated_store, 'otsu', {'source': source, 'bins': 64})
    meta = artifact['metadata']
    assert -0.25 < meta['otsu_threshold'] < 0.25
    assert meta['selected_count'] == 6 and meta['valid_count'] == 11
    assert meta['area_km2'] == pytest.approx(6 * 0.01)
    assert not valid[2, 1] and values[valid].sum() == 6.0
    assert len(meta['report']['rows']) == 2


def test_change_matrix_binary_water_conservation_and_mismatch_rejection(isolated_store):
    before = save(isolated_store, [[1, 1, 0, -9999], [1, 0, 0, 1]])
    after = save(isolated_store, [[1, 0, 1, 1], [1, 0, 1, -9999]])
    record = dispatch('raster.change_matrix', {'before': before, 'after': after}, isolated_store, GeoContext())
    meta = isolated_store.get_artifact(record.artifact_id)[0]['metadata']
    # Valid pairs (6 pixels): (1,1)=2 [code 3], (1,0)=1 [code 1], (0,1)=2 [code 2], (0,0)=1 [code 0].
    assert meta['valid_count'] == 6
    assert meta['common_area_km2'] == pytest.approx(0.06)
    assert meta['stable_water_km2'] == pytest.approx(0.02)
    assert meta['loss_km2'] == pytest.approx(0.01)
    assert meta['gain_km2'] == pytest.approx(0.02)
    assert meta['persistent_nonwater_km2'] == pytest.approx(0.01)
    assert meta['before_water_km2'] == pytest.approx(meta['stable_water_km2'] + meta['loss_km2'])
    assert meta['after_water_km2'] == pytest.approx(meta['stable_water_km2'] + meta['gain_km2'])
    assert meta['net_change_km2'] == pytest.approx(0.01)
    assert meta['change_rate_pct'] == pytest.approx(100.0 / 3.0)
    assert sum(row['area_km2'] for row in meta['report']['rows']) == pytest.approx(meta['common_area_km2'])

    other_grid = save(isolated_store, [[1, 0]], transform=Affine(200, 0, 269000, 0, -200, 2870500))
    with pytest.raises(ToolError, match='网格不一致'):
        dispatch('raster.change_matrix', {'before': before, 'after': other_grid}, isolated_store, GeoContext())
