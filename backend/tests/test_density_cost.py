"""Independent numerical checks for point kernels and raster graph costs."""
import math
import heapq
import numpy as np
import pytest
from affine import Affine
from pyproj import Transformer
from app.data import describe_collection
from app.raster_grid import Grid
from app.density_cost import kernel_values,accumulated,KernelDensity,RoadCost,CostDistance
from app.registry import dispatch,ToolError
from app.schemas import GeoContext
from app.raster_core import opened,band_values
from app.workspace_store import WorkspaceStore,TaskOutputStore
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef,TaskCreate
from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
from app.model_builder.compiler import compile_model
from app.model_builder.store import ModelRepository
from app.model_builder.runtime import advance_models
from test_raster_grid import save

GRID={'crs':'EPSG:32650','bounds':[269000.,2870100.,269400.,2870500.],'cell_size':100.}
TO_WGS=Transformer.from_crs(32650,4326,always_xy=True)

def vector(store,items,kind='Point'):
    features=[]
    for coords,props in items:
        if kind=='Point':geometry={'type':'Point','coordinates':list(TO_WGS.transform(*coords))}
        elif kind=='MultiPoint':geometry={'type':kind,'coordinates':[list(TO_WGS.transform(*p)) for p in coords]}
        else:geometry={'type':kind,'coordinates':[list(TO_WGS.transform(*p)) for p in coords]}
        features.append({'type':'Feature','properties':props,'geometry':geometry})
    collection={'type':'FeatureCollection','features':features};descriptor=describe_collection('Synthetic',collection)
    store.save_dataset(descriptor,collection)
    return {'kind':'dataset','id':descriptor.id}

def run(store,id,params):
    record=dispatch('raster.'+id,params,store,GeoContext())
    artifact=store.get_artifact(record.artifact_id)[0]
    with opened(store.get_raster(artifact['raster']['id'])[1]) as ds:
        values,valid=band_values(ds,1)
        return artifact,values,valid,ds.units[0]


def test_exact_quartic_center_radius_support_and_coincident_weights():
    grid=Grid('EPSG:32650',Affine(1,0,0,0,-1,3),5,3)
    locations=[(.5,1.5,0),(.5,1.5,1)]
    values,used,_=kernel_values(locations,[1,2],grid,2)
    assert used==2
    assert values[1,0]==pytest.approx(9/(4*math.pi))
    assert values[1,1]==pytest.approx(9/(4*math.pi)*(1-.25)**2)
    assert values[1,2]==0 and values[1,3]==0
    assert values[0,0]==pytest.approx(values[2,0])


def test_kde_includes_points_outside_output_and_integrates_to_weight():
    grid=Grid('EPSG:32650',Affine(.02,0,-3,0,-.02,3),300,300)
    values,used,_=kernel_values([(0,0,0)],[7],grid,2)
    assert float(values.sum())*.02**2==pytest.approx(7,rel=2e-5)
    small=Grid('EPSG:32650',Affine(1,0,0,0,-1,2),2,2)
    output,used,_=kernel_values([(-.1,1.5,0)],[1],small,1)
    assert used==1 and output[0,0]>0


def test_weighted_numeric_csv_points_units_reference_and_multipoints(isolated_store):
    source=vector(isolated_store,[([(269050,2870450),(269150,2870450)],{'w':'2'})],kind='MultiPoint')
    reference=save(isolated_store,np.ones((4,4)))
    art,m2,valid,unit=run(isolated_store,'kernel_density',{'source':source,'reference':reference,'radius':150.,'weight_field':'w','area_unit':'m2'})
    _,km2,_,unit2=run(isolated_store,'kernel_density',{'source':source,'grid':GRID,'radius':150.,'weight_field':'w'})
    np.testing.assert_allclose(km2,m2*1e6,rtol=1e-7)
    assert valid.all() and unit=='points/m2' and unit2=='points/km2'
    assert art['metadata']['point_count']==2 and art['metadata']['weight_sum']==4 and len(art['raster']['provenance']['parents'])==2


@pytest.mark.parametrize('weight',[None,-1,True,'bad','nan'])
def test_bad_weights_do_not_publish(isolated_store,weight):
    source=vector(isolated_store,[((269050,2870450),{'w':weight})])
    with pytest.raises(ToolError):run(isolated_store,'kernel_density',{'source':source,'grid':GRID,'weight_field':'w'})
    assert isolated_store.list_runs()==[]


def test_kernel_across_window_boundaries():
    grid=Grid('EPSG:32650',Affine(1,0,0,0,-1,1025),1025,1025)
    values,used,evaluations=kernel_values([(512.5,512.5,0)],[1],grid,1000)
    assert (used,evaluations)==(1,1025**2)
    assert values[512,512]==pytest.approx(3/(np.pi*1000**2))
    assert values[511,511]==values[513,513]


def test_road_numeric_costs_overlap_minimum_and_background(isolated_store):
    horizontal=[(269000,2870450),(269400,2870450)]
    vertical=[(269250,2870500),(269250,2870100)]
    source=vector(isolated_store,[(horizontal,{'rate':.12}),(vertical,{'rate':.06})],kind='LineString')
    art,values,valid,unit=run(isolated_store,'road_cost',{'source':source,'grid':GRID,'cost_field':'rate'})
    np.testing.assert_allclose(values[0],[.12,.12,.06,.12],atol=1e-7)
    assert values[2,0]==pytest.approx(.6) and valid.all() and unit=='s/m'
    assert art['metadata']['road_count']==2
    reversed_source=vector(isolated_store,[(vertical,{'rate':.06}),(horizontal,{'rate':.12})],kind='LineString')
    _,other,_,_=run(isolated_store,'road_cost',{'source':reversed_source,'grid':GRID,'cost_field':'rate'})
    np.testing.assert_array_equal(values,other)


def test_road_class_mapping_and_unknown_classes_use_explicit_default(isolated_store):
    source=vector(isolated_store,[([(269000,2870450),(269400,2870450)],{'fclass':'motorway'}),
        ([(269000,2870250),(269400,2870250)],{'fclass':'residential'})],kind='LineString')
    art,values,_,_=run(isolated_store,'road_cost',{'source':source,'grid':GRID,'class_field':'fclass'})
    assert values[0,0]==pytest.approx(.06) and values[2,0]==pytest.approx(.12)
    assert art['metadata']['default_class_count']==1


def test_multiple_road_batches_preserve_units_minimum_and_all_parents(isolated_store):
    a=vector(isolated_store,[([(269000,2870450),(269400,2870450)],{'fclass':'motorway'})],kind='LineString')
    b=vector(isolated_store,[([(269250,2870500),(269250,2870100)],{'fclass':'residential'})],kind='LineString')
    artifact,values,_,unit=run(isolated_store,'road_cost',{'source':a,'overlays':[b],'grid':GRID,'class_field':'fclass'})
    assert artifact['metadata']['source_batches']==2 and len(artifact['raster']['provenance']['parents'])==2 and unit=='s/m'
    assert values[0,2]==pytest.approx(.06) and values[2,2]==pytest.approx(.12)
    with pytest.raises(ValueError,match='重复'):RoadCost.model_validate({'source':a,'overlays':[a],'grid':GRID})


def heap_distance(values,valid,seeds,grid,connectivity=8,corner=False):
    out=np.full(values.shape,np.inf);queue=[]
    for row,col in seeds:out[row,col]=0;heapq.heappush(queue,(0,row,col))
    steps=[(0,1),(0,-1),(1,0),(-1,0)]+([(1,1),(1,-1),(-1,1),(-1,-1)] if connectivity==8 else [])
    while queue:
        d,r,c=heapq.heappop(queue)
        if d!=out[r,c]:continue
        for dr,dc in steps:
            rr,cc=r+dr,c+dc
            if not(0<=rr<values.shape[0] and 0<=cc<values.shape[1]) or not valid[rr,cc]:continue
            if dr and dc and not corner and not (valid[r,cc] and valid[rr,c]):continue
            candidate=d+(values[r,c]+values[rr,cc])/2*math.hypot(dr*grid.transform.e,dc*grid.transform.a)
            if candidate<out[rr,cc]:out[rr,cc]=candidate;heapq.heappush(queue,(candidate,rr,cc))
    return out


@pytest.mark.parametrize('connectivity',[4,8])
@pytest.mark.parametrize('corner',[False,True])
def test_sparse_multisource_cost_matches_independent_heap_with_barriers(connectivity,corner):
    rng=np.random.default_rng(123)
    values=rng.uniform(.05,.6,(11,9));valid=rng.random((11,9))>.2;valid[0,0]=valid[10,8]=True
    grid=Grid('EPSG:32650',Affine(20,0,0,0,-30,330),9,11)
    expected=heap_distance(values,valid,[(0,0),(10,8)],grid,connectivity,corner)
    actual=accumulated(values,valid,[0,98],grid,connectivity,corner)
    np.testing.assert_allclose(actual,expected,atol=1e-10)


def test_cost_calibration_sources_duplicates_limit_and_units(isolated_store):
    source=vector(isolated_store,[((269050,2870450),{}),((269050,2870450),{}),((280000,2900000),{})])
    cost=save(isolated_store,np.full((4,4),2.),scale=.3)
    art,values,valid,unit=run(isolated_store,'cost_distance',{'source':source,'cost':cost,'maximum_cost':100.})
    assert unit=='s' and values[0,0]==0 and values[0,1]==pytest.approx(60)
    assert values[1,1]==pytest.approx(60*math.sqrt(2)) and not valid[0,2]
    assert art['metadata']['outside_point_count']==1 and art['metadata']['source_cells']==1


def test_barrier_corner_policy_unreachable_and_seed_validation(isolated_store):
    source=vector(isolated_store,[((269050,2870450),{})])
    cost=save(isolated_store,[[1,-9999],[-9999,1]])
    _,_,valid,_=run(isolated_store,'cost_distance',{'source':source,'cost':cost})
    assert valid.sum()==1
    _,values,valid,_=run(isolated_store,'cost_distance',{'source':source,'cost':cost,'allow_corner_cutting':True})
    assert valid.sum()==2 and values[1,1]==pytest.approx(100*math.sqrt(2))
    bad=vector(isolated_store,[((269150,2870450),{})])
    with pytest.raises(ToolError,match='没有落在'):run(isolated_store,'cost_distance',{'source':bad,'cost':cost})
    with pytest.raises(ToolError,match='正数'):run(isolated_store,'cost_distance',{'source':source,'cost':save(isolated_store,[[0]])})


@pytest.mark.parametrize('grid',[
    {'crs':'EPSG:4326','bounds':[114.,25.,115.,26.],'cell_size':.1},
    {'crs':'EPSG:2263','bounds':[900000.,100000.,900100.,100100.],'cell_size':10.},
])
def test_metric_input_rejects_degrees_and_feet(grid):
    with pytest.raises(ValueError,match='米'):KernelDensity(source={'kind':'dataset','id':'x'},grid=grid)


def test_model_road_cost_to_distance_and_project_membership(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Cost model'))
    source=vector(isolated_store,[((269050,2870450),{})])
    road=vector(isolated_store,[([(269000,2870450),(269400,2870450)],{})],kind='LineString')
    road2=vector(isolated_store,[([(269250,2870500),(269250,2870100)],{})],kind='LineString')
    foreign=save(isolated_store,np.ones((4,4)))
    for ref in [source,road,road2]:
        d=isolated_store.get_dataset(ref['id'])[0];repo.add_layer(p.id,LayerCreate(name=d.id,resource=ResourceRef(**ref,version=d.version)))
    with pytest.raises(ToolError,match='belong'):repo.create_task(p.id,TaskCreate(request_key='foreign',tool_id='raster.cost_distance',input={'source':source,'cost':foreign}))
    graph=ModelGraph.model_validate({'name':'Road accessibility','nodes':[
        {'id':'roads','kind':'tool','tool_id':'raster.road_cost','parameters':{'source':road,'overlays':[road2],'grid':GRID}},
        {'id':'travel','kind':'tool','tool_id':'raster.cost_distance','parameters':{'source':source}},
        {'id':'out','kind':'output','label':'Seconds'}],
        'edges':[{'id':'a','source':'roads','target':'travel','target_port':'cost'},{'id':'b','source':'travel','target':'out','target_port':'source'}]})
    compile_model(repo,p.id,graph)
    models=ModelRepository(repo);model=models.save_model(p.id,ModelSave(graph=graph));running=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='cost-model'))
    for _ in range(15):
        advance_models(models);claimed=repo.claim_task()
        if claimed:
            task,token=claimed;dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,p.id,task.id,token),GeoContext(),persist_failure=True)
        running=models.get_run(p.id,running.id)
        if running.status in ('succeeded','failed'):break
    assert running.status=='succeeded',running
    assert len(repo.get_project(p.id).layers)==4
    result=isolated_store.get_artifact(running.outputs[0]['artifact_id'])[0]
    assert result['metadata']['operation']=='cost_distance'
