"""Dimensions, clipping, fractions and model contracts for spatial statistics."""
import copy
import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from pyproj import Transformer
from shapely.geometry import Point, MultiPoint, LineString, Polygon, box, mapping, shape
from app.coordinates import transform

from app.builtin_modules import analysis_extensions as tables, basic_analysis as basic, spatial_summary as summary
from app.data import describe_collection
from app.registry import SourceState, get_registration, dispatch, ToolError
from app.schemas import GeoContext
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.model_builder.compiler import compile_model, GraphError
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.runtime import advance_models
from app.model_builder.store import ModelRepository

BACK = Transformer.from_crs(32648, 4326, always_xy=True).transform
FORWARD = Transformer.from_crs(4326, 32648, always_xy=True).transform
EMPTY = {'type':'FeatureCollection','features':[]}
REF = {'kind':'dataset','id':'a'}
OTHER = {'kind':'dataset','id':'b'}


def collection(*items, properties=None, metric=False):
    return {'type':'FeatureCollection','features':[
        {'type':'Feature','id':str(i),'properties':properties[i] if properties is not None else {},
         'geometry':json.loads(json.dumps(mapping(transform(BACK,g) if metric else g)))} for i,g in enumerate(items)]}


def tabulate(source, overlay, **parameters):
    data = tables.TabulateIntersection(source=REF,overlay=OTHER,**parameters)
    return tables.calculate('tabulate_intersection',data,source,overlay)


def summarize(source, overlay, nearby=False, **parameters):
    model = summary.SummarizeNearby if nearby else basic.SummarizeWithin
    data = model(source=REF,overlay=OTHER,**parameters)
    return basic.calculate('summarize_nearby' if nearby else 'summarize_within',data,source,overlay)


def statistic(result, key, index=0):
    return result['features'][index]['properties'][result['metadata']['statistics_fields'][key]]


def test_point_table_counts_multipart_and_boundary_and_uses_class_denominator():
    zone = collection(box(105,30,105.01,30.01))
    points = collection(MultiPoint([(105.005,30.005),(105.02,30.005)]),Point(105,30),
        properties=[{'class':'A','v':80},{'class':'A','v':20}])
    result = tabulate(zone,points,class_field='class',sum_field='v')
    assert result['columns'] == ['zone_value','class_value','point_count','percentage','feature_count','apportioned_sum']
    row = result['rows'][0]
    assert (row['point_count'],row['feature_count'],row['apportioned_sum']) == (2,2,60)
    assert row['percentage'] == pytest.approx(200/3)
    assert result['metadata']['percentage_basis']=='class' and result['metadata']['measure_unit']=='count'
    assert '类别总量' in result['metadata']['notes']


def test_line_table_clips_and_groups_lengths_with_the_total_class_denominator():
    zone = collection(box(500000,3300000,500100,3300100),metric=True)
    lines = collection(LineString([(500000,3300050),(500200,3300050)]),
        LineString([(500300,3300050),(500400,3300050)]),metric=True,properties=[{'c':1,'v':80},{'c':1,'v':100}])
    result=tabulate(zone,lines,class_field='c',sum_field='v');row=result['rows'][0]
    assert row['length_m']==pytest.approx(100,abs=.01)
    assert row['percentage']==pytest.approx(100/3,abs=.001)
    assert row['apportioned_sum']==pytest.approx(40,abs=.001)
    assert row['feature_count']==1 and 'area_m2' not in row


@pytest.mark.parametrize('zone,classes,field,expected,percentage',[
    (LineString([(105,30),(105.02,30)]),LineString([(105.005,30),(105.015,30)]),'length_m',None,50),
    (LineString([(105,30),(105.02,30)]),MultiPoint([(105.01,30),(105.03,30)]),'point_count',1,50),
    (MultiPoint([(105,30),(105.01,30)]),Point(105,30),'point_count',1,50),
])
def test_line_and_point_zones_follow_dimension_and_percentage_rules(zone,classes,field,expected,percentage):
    result=tabulate(collection(zone),collection(classes));row=result['rows'][0]
    if expected is not None:assert row[field]==expected
    else:assert 960<row[field]<970
    assert row['percentage']==pytest.approx(percentage,abs=.001)


def test_touching_lines_have_no_length_and_holes_exclude_points_and_lines():
    zone=collection(LineString([(105,30),(105.02,30)]))
    assert tabulate(zone,collection(LineString([(105.01,29.99),(105.01,30.01)])))['rows']==[]
    polygon=Polygon(box(105,30,105.03,30.03).exterior.coords,holes=[box(105.01,30.01,105.02,30.02).exterior.coords])
    assert tabulate(collection(polygon),collection(Point(105.015,30.015)))['rows']==[]
    assert tabulate(collection(polygon),collection(LineString([(105.012,30.015),(105.018,30.015)])))['rows']==[]


def test_table_typed_groups_repeated_zones_and_null_values():
    zones=collection(box(105,30,105.01,30.01),box(105,30,105.01,30.01),properties=[{'z':1},{'z':'1'}])
    points=collection(Point(105.005,30.005),Point(105.005,30.005),properties=[{'c':True,'v':None},{'c':1,'v':None}])
    result=tabulate(zones,points,zone_field='z',class_field='c',sum_field='v')
    assert len(result['rows'])==4
    assert all(row['point_count']==1 and row['percentage']==100 and row['apportioned_sum'] is None for row in result['rows'])
    assert tabulate(EMPTY,points)['rows']==[] and 'point_count' in tabulate(EMPTY,points)['columns']


@pytest.mark.parametrize('source,overlay',[
    (collection(Point(105,30)),collection(box(105,30,105.01,30.01))),
    (collection(LineString([(105,30),(105.01,30)])),collection(box(105,30,105.01,30.01))),
    (collection(Point(105,30),LineString([(105,30),(105.01,30)])),collection(Point(105,30))),
    (collection(box(105,30,105.01,30.01)),collection(Point(105,30),LineString([(105,30),(105.01,30)]))),
])
def test_invalid_dimensions_fail_execution_preflight_and_eligibility(source,overlay):
    data=tables.TabulateIntersection(source=REF,overlay=OTHER)
    states={'source':SourceState(describe_collection('zone',source),source),'overlay':SourceState(describe_collection('class',overlay),overlay)}
    with pytest.raises(ValueError,match='维度'):tables.calculate('tabulate_intersection',data,source,overlay)
    with pytest.raises(ValueError,match='维度'):tables.preflight('tabulate_intersection',data,states)
    assert not tables.eligible('tabulate_intersection',states['source'].descriptor,states['overlay'].descriptor)


def test_within_lines_clipped_measures_proportional_statistics_keep_empty_and_preserve_inputs():
    zones=collection(box(500000,3300000,500100,3300100),box(500500,3300000,500600,3300100),metric=True,
        properties=[{'_gs_count':99,'label':'A'},{'label':'B'}])
    lines=collection(LineString([(500000,3300050),(500200,3300050)]),LineString([(500000,3300070),(500100,3300070)]),
        metric=True,properties=[{'value':20},{'value':30}])
    original=copy.deepcopy((zones,lines))
    result=summarize(zones,lines,field='value')
    assert len(result['features'])==2 and result['features'][0]['properties']['_gs_count']==99
    assert statistic(result,'count')==2 and statistic(result,'valid_count')==2
    assert statistic(result,'length_m')==pytest.approx(200,abs=.02)
    for key,expected in [('sum',40),('mean',20),('min',10),('max',30),('std',10)]:
        assert statistic(result,key)==pytest.approx(expected,abs=.003)
    assert statistic(result,'count',1)==0 and statistic(result,'length_m',1)==0
    assert statistic(result,'sum',1) is None
    assert (zones,lines)==original
    assert len(summarize(zones,lines,keep_all=False)['features'])==1
    whole=summarize(zones,lines,field='value',proportional=False)
    assert statistic(whole,'sum')==50 and statistic(whole,'mean')==25
    assert whole['metadata']['statistic_basis']=='whole_features'


def test_within_points_legacy_semantics_multipoint_fraction_empty_field_and_nulls():
    zones=collection(box(105,30,105.01,30.01))
    points=collection(Point(105,30),MultiPoint([(105.005,30.005),(105.02,30.005)]),Point(105.004,30.004),
        properties=[{'':10},{'':40},{'':None}])
    result=summarize(zones,points,field='')
    assert statistic(result,'count')==3 and statistic(result,'point_count')==3
    assert statistic(result,'sum')==30 and statistic(result,'valid_count')==2
    assert statistic(result,'mean')==15
    old=summarize(zones,collection(Point(105.005,30.005),Point(105,30),properties=[{'v':2},{'v':4}]),field='v')
    assert statistic(old,'count')==2 and statistic(old,'sum')==6 and statistic(old,'mean')==3


def test_within_polygon_areas_are_apportioned_and_zero_area_touches_are_excluded():
    source=collection(box(105,30,105.01,30.01))
    polygons=collection(box(105,30,105.02,30.01),box(105.01,30,105.02,30.01),properties=[{'v':100},{'v':1000}])
    result=summarize(source,polygons,field='v')
    assert statistic(result,'count')==1 and statistic(result,'area_m2')>1e6
    assert statistic(result,'sum')==pytest.approx(50,abs=.003)


def test_nearby_cumulative_buffers_count_all_points_and_retain_distance_provenance():
    anchors=collection(Point(500000,3300000),metric=True,properties=[{'_gs_distance_m':'keep'}])
    points=collection(Point(500030,3300040),Point(500080,3300000),metric=True,properties=[{'v':2},{'v':4}])
    result=summarize(anchors,points,nearby=True,distances=[60.,100.],field='v')
    assert len(result['features'])==2
    assert [statistic(result,'count',i) for i in range(2)]==[1,2]
    assert [statistic(result,'sum',i) for i in range(2)]==[2,6]
    assert [statistic(result,'distance_m',i) for i in range(2)]==[60,100]
    assert all(f['properties']['_gs_distance_m']=='keep' and f['geometry']['type']=='Polygon' for f in result['features'])
    assert result['features'][1]['provenance']['matched_indices']==[0,1]
    assert transform(FORWARD,shape(result['features'][0]['geometry'])).area==pytest.approx(3.141592653589793*3600,rel=.00011)


def test_nearby_includes_exact_distance_boundary_between_buffer_vertices():
    anchors=collection(Point(500000,3300000),metric=True)
    points=collection(Point(500030,3300040),metric=True)
    radius=transform(FORWARD,shape(anchors['features'][0]['geometry'])).distance(transform(FORWARD,shape(points['features'][0]['geometry'])))
    result=summarize(anchors,points,nearby=True,distances=[radius])
    assert statistic(result,'point_count')==1


@pytest.mark.parametrize('anchor',[
    Point(500000,3300000),LineString([(499990,3300000),(500010,3300000)]),box(499995,3299995,500005,3300005)])
def test_nearby_supports_point_line_and_polygon_centers(anchor):
    result=summarize(collection(anchor,metric=True),collection(Point(500000,3300000),metric=True),nearby=True,distances=[20.])
    assert statistic(result,'count')==1 and result['features'][0]['geometry']['type']=='Polygon'


def test_nearby_line_and_polygon_clipping_uses_same_summary_statistics():
    anchors=collection(Point(500000,3300000),metric=True)
    lines=collection(LineString([(499900,3300000),(500100,3300000)]),metric=True,properties=[{'v':20}])
    result=summarize(anchors,lines,nearby=True,distances=[50.],field='v')
    assert statistic(result,'length_m')==pytest.approx(100,abs=.0001)
    assert statistic(result,'sum')==pytest.approx(10,abs=.0001)
    polygon=collection(box(499990,3299990,500010,3300010),metric=True,properties=[{'v':40}])
    result=summarize(anchors,polygon,nearby=True,distances=[50.],field='v')
    assert statistic(result,'area_m2')==pytest.approx(400,abs=.001)
    assert statistic(result,'sum')==pytest.approx(40)


def test_nearby_same_resource_includes_self_and_empty_inputs_are_supported():
    source=collection(Point(500000,3300000),Point(500100,3300000),metric=True)
    result=basic.calculate('summarize_nearby',summary.SummarizeNearby(source=REF,overlay=REF,distances=[10.]),source,source)
    assert [statistic(result,'count',i) for i in range(2)]==[1,1]
    assert summarize(EMPTY,EMPTY,nearby=True,distances=[10.])['features']==[]
    assert statistic(summarize(source,EMPTY,nearby=True,distances=[10.]),'count')==0
    assert summarize(source,EMPTY,nearby=True,distances=[10.],keep_all=False)['features']==[]


@pytest.mark.parametrize('distances',[[0.],[-1.],[1.,1.],[10.,5.],[True],[float('inf')],[100001.],[]])
def test_invalid_nearby_distances(distances):
    with pytest.raises(ValidationError):summary.SummarizeNearby(source=REF,overlay=OTHER,distances=distances)


def test_summary_numeric_fields_mixed_dimensions_and_metric_restrictions():
    zones=collection(box(105,30,105.01,30.01))
    for value in ['2',True,float('inf')]:
        with pytest.raises(ValueError):summarize(zones,collection(Point(106,30),properties=[{'v':value}]),field='v')
    with pytest.raises(ValueError,match='字段'):summarize(zones,collection(Point(105,30)),field='missing')
    with pytest.raises(ValueError,match='维度'):
        summarize(zones,collection(Point(105,30),LineString([(105,30),(105.01,30)])))
    with pytest.raises(ValueError,match='UTM'):
        summarize(zones,collection(LineString([(120,30),(120.01,30)])))
    with pytest.raises(ValueError,match='UTM'):
        summarize(collection(Point(105,30)),collection(Point(120,30)),nearby=True,distances=[100.])
    with patch.object(summary,'MAX_PAIR_CHECKS',1),pytest.raises(ValueError,match='候选'):
        summarize(zones,collection(Point(105,30),Point(105.001,30)))


def test_summary_eligibility_uses_required_inputs_and_dimensions():
    point=describe_collection('point',collection(Point(105,30)))
    polygon=describe_collection('polygon',collection(box(105,30,105.01,30.01)))
    mixed=describe_collection('mixed',collection(Point(105,30),LineString([(105,30),(105.01,30)])))
    within=get_registration('vector.summarize_within').eligibility
    nearby=get_registration('vector.summarize_nearby').eligibility
    assert within(polygon,point) and not within(point,polygon) and not within(polygon,None)
    assert nearby(point,polygon) and not nearby(point,None) and not nearby(point,mixed)


@pytest.mark.parametrize('tool,parameters',[
    ('vector.tabulate_intersection',{'sum_field':'v'}),
    ('vector.summarize_within',{'field':'v'}),
    ('vector.summarize_nearby',{'field':'v','distances':[100.]}),
])
def test_expanded_tools_dispatch_validate_secondary_fields_and_publish_model_outputs(isolated_store,tool,parameters):
    repo=WorkspaceStore(isolated_store);models=ModelRepository(repo)
    project=repo.create_project(ProjectCreate(name='Summary contracts'))
    for name,geo in [('zones',collection(box(105,30,105.01,30.01))),('lines',collection(LineString([(105,30.005),(105.02,30.005)]),properties=[{'v':20}]))]:
        descriptor=describe_collection(name,geo);isolated_store.save_dataset(descriptor,geo)
        project=repo.add_layer(project.id,LayerCreate(name=name,resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    refs=[{'kind':layer.resource.kind,'id':layer.resource.id} for layer in project.layers]
    record=dispatch(tool,{'source':refs[0],'overlay':refs[1],**parameters},isolated_store,GeoContext())
    assert record.status=='succeeded'
    reg=get_registration(tool)
    states={slot:SourceState(*isolated_store.get_dataset(refs[index]['id'])) for index,slot in enumerate(['source','overlay'])}
    bad={**parameters,('sum_field' if tool.endswith('tabulate_intersection') else 'field'):'missing'}
    with pytest.raises(ValueError,match='字段'):
        reg.preflight(reg.model(source=refs[0],overlay=refs[1],**bad),states)
    graph=ModelGraph.model_validate({'version':1,'name':'Spatial summary','nodes':[
        {'id':'zones','kind':'input','layer_id':project.layers[0].id},{'id':'lines','kind':'input','layer_id':project.layers[1].id},
        {'id':'summary','kind':'tool','tool_id':tool,'parameters':parameters},{'id':'out','kind':'output','label':'Spatial statistics'}],
        'edges':[{'id':'a','source':'zones','target':'summary','target_port':'source'},
                 {'id':'b','source':'lines','target':'summary','target_port':'overlay'},
                 {'id':'c','source':'summary','target':'out','target_port':'source'}]})
    saved=models.save_model(project.id,ModelSave(graph=graph))
    run=models.create_run(project.id,ModelRunCreate(model_id=saved.id,revision=1,request_key='summary'))
    for _ in range(15):
        advance_models(models)
        claimed=repo.claim_task()
        if claimed:
            task,token=claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,project.id,task.id,token),task.request.context,persist_failure=True)
        result=models.get_run(project.id,run.id)
        if result.status=='succeeded':break
    assert result.status=='succeeded' and len(result.outputs)==1
    assert result.outputs[0]['kind']==('document' if tool.endswith('tabulate_intersection') else 'vector')
