"""Numerical and registered-task regressions for the basic Analysis toolbox gaps."""
import copy
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.ops import unary_union
from app.coordinates import transform

from app.builtin_modules import analysis_extensions as analysis
from app.data import describe_collection
from app.main import app
from app.registry import dispatch, SourceState, get_registration
from app.schemas import GeoContext
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef, TaskCreate
from app.workspace_store import WorkspaceStore, TaskOutputStore
from app.model_builder.compiler import compile_model, GraphError, model_catalog
from app.model_builder.models import ModelGraph, ModelSave, ModelRunCreate
from app.model_builder.runtime import advance_models
from app.model_builder.store import ModelRepository

BACK = Transformer.from_crs(32648, 4326, always_xy=True).transform
FORWARD = Transformer.from_crs(4326, 32648, always_xy=True).transform
MODELS = {name: model for name, _, _, model, _ in analysis.TOOLS}
EMPTY = {'type': 'FeatureCollection', 'features': []}


def collection(*geometries, properties=None, projected=False):
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'id': 'f'+str(i), 'geometry': json.loads(json.dumps(mapping(
            geometry if projected else transform(BACK, geometry)))),
         'properties': properties[i] if properties is not None else {}}
        for i, geometry in enumerate(geometries)]}


def run(name, source, overlay=None, same=False, **parameters):
    data = MODELS[name](source={'kind': 'dataset', 'id': 'a'},
        **({'overlay': {'kind': 'dataset', 'id': 'a' if same else 'b'}} if overlay is not None else {}),
        **parameters)
    return analysis.calculate(name, data, source, overlay)


def geometry(result):
    return unary_union([shape(f['geometry']) for f in result['features']])


def test_near_table_ranks_radius_locations_angle_and_stable_ties():
    source = collection(Point(500000, 3300000))
    nearby = collection(Point(500030, 3300040), Point(500000, 3300100), Point(500030, 3300040))
    result = run('generate_near_table', source, nearby, closest_count=0, include_locations=True, include_angle=True)
    assert [row['near_index'] for row in result['rows']] == [0, 2, 1]
    assert [row['near_rank'] for row in result['rows']] == [1, 2, 3]
    assert [row['distance_m'] for row in result['rows']] == pytest.approx([50, 50, 100], abs=1e-5)
    assert result['rows'][0]['near_angle'] == pytest.approx(53.130102, abs=1e-5)
    assert result['rows'][0]['from_x'] == pytest.approx(source['features'][0]['geometry']['coordinates'][0])
    assert result['metadata']['distance_unit'] == 'm'
    assert len(run('generate_near_table', source, nearby, closest_count=2)['rows']) == 2
    assert len(run('generate_near_table', source, nearby, search_radius=75., closest_count=0)['rows']) == 2
    assert run('generate_near_table', source, nearby, search_radius=1.)['rows'] == []


def test_near_self_exclusion_preserves_distinct_coincident_records_and_other_resources():
    source = collection(Point(500000, 3300000), Point(500000, 3300000), Point(500000, 3300100))
    same = run('generate_near_table', source, source, same=True)
    assert [row['near_index'] for row in same['rows']] == [1, 0, 0]
    assert same['rows'][0]['distance_m'] == 0
    assert same['metadata']['self_records_excluded']
    assert len(run('generate_near_table', source, source, same=True, search_radius=0.)['rows']) == 2
    assert len(run('generate_near_table', source, source, search_radius=0., closest_count=0)['rows']) == 5
    single = collection(Point(500000, 3300000))
    assert run('generate_near_table', single, single, same=True)['rows'] == []
    assert run('generate_near_table', single, single)['rows'][0]['near_index'] == 0


def test_near_self_exclusion_finds_next_nonidentical_geometry():
    source = collection(Point(500000, 3300000), Point(500030, 3300040))
    assert [row['distance_m'] for row in run('generate_near_table', source, source, same=True)['rows']] == pytest.approx([50, 50], abs=1e-5)
    assert run('generate_near_table', source, source, same=True, search_radius=1.)['rows'] == []


def test_near_empty_metric_restrictions_and_budgets():
    source = collection(Point(500000, 3300000))
    assert run('generate_near_table', source, EMPTY)['rows'] == []
    assert run('generate_near_table', EMPTY, source)['rows'] == []
    with pytest.raises(ValueError, match='UTM'):
        run('generate_near_table', source, collection(Point(120, 30), projected=True))
    with patch.object(analysis, 'MAX_PAIR_CHECKS', 1), pytest.raises(ValueError, match='候选'):
        run('generate_near_table', source, collection(Point(500010, 3300000), Point(500020, 3300000)), closest_count=0)
    with patch.object(analysis, 'MAX_FEATURES', 1), pytest.raises(ValueError, match='结果表'):
        run('generate_near_table', source, collection(Point(500010, 3300000), Point(500020, 3300000)), closest_count=0)


@pytest.mark.parametrize('parameters', [{'search_radius': -1.}, {'closest_count': -1}, {'closest_count': 101}, {'closest_count': True}, {'search_radius': float('inf')}])
def test_invalid_near_parameters(parameters):
    with pytest.raises(ValidationError):
        MODELS['generate_near_table'](source={'kind': 'dataset', 'id': 'a'}, overlay={'kind': 'dataset', 'id': 'b'}, **parameters)


def test_neighbors_edges_nodes_reciprocal_and_unequal_vertex_segmentation():
    # The common edge has an extra vertex on just one side; projecting each
    # polygon before computing topology would lose their exact shared edge.
    source = collection(box(105,30,105.01,30.01), Polygon([(105.01,30),(105.02,30),(105.02,30.01),(105.01,30.01),(105.01,30.005)]),
                        box(104.99,29.99,105,30), projected=True)
    rows = run('polygon_neighbors', source)['rows']
    assert {(r['source_index'], r['neighbor_index']) for r in rows} == {(0,1),(1,0),(0,2),(2,0)}
    assert next(r for r in rows if r['neighbor_index']==1)['length_m'] > 1100
    assert next(r for r in rows if r['neighbor_index']==2)['node_count'] == 1
    assert len(run('polygon_neighbors', source, both_sides=False)['rows']) == 2
    assert run('polygon_neighbors', EMPTY)['rows'] == []


def test_neighbors_containment_overlap_and_holes():
    outer = box(105,30,105.02,30.02)
    inner = box(105.005,30.005,105.015,30.015)
    source = collection(outer, inner, projected=True)
    assert run('polygon_neighbors', source)['rows'] == []
    rows = run('polygon_neighbors', source, include_area_overlaps=True)['rows']
    assert len(rows) == 2 and rows[0]['area_m2'] > 1_000_000 and rows[0]['length_m'] == 0
    hole = Polygon(outer.exterior.coords, holes=[inner.exterior.coords])
    rows = run('polygon_neighbors', collection(hole, inner, projected=True), include_area_overlaps=True)['rows']
    assert rows[0]['length_m'] > 4000 and rows[0]['area_m2'] == 0


def test_tabulate_grouping_percentage_apportioned_sum_and_touch_only():
    source = collection(box(500000,3300000,500100,3300100), properties=[{'zone':'A'}])
    classes = collection(box(500000,3300000,500050,3300100), box(500050,3300000,500150,3300100),
                         properties=[{'class':'B','population':40}, {'class':'B','population':60}])
    result = run('tabulate_intersection', source, classes, zone_field='zone', class_field='class', sum_field='population')
    row = result['rows'][0]
    assert (row['zone_value'], row['class_value'], row['feature_count']) == ('A','B',2)
    assert row['area_m2'] == pytest.approx(10000, abs=.03)
    assert row['percentage'] == pytest.approx(100, abs=.001)
    assert row['apportioned_sum'] == pytest.approx(70, abs=.001)
    adjacent = collection(box(105.02,30,105.03,30.01), projected=True)
    assert run('tabulate_intersection', collection(box(105,30,105.02,30.01), projected=True), adjacent)['rows'] == []


def test_tabulate_typed_groups_overlapping_classes_holes_and_nulls():
    polygon = box(105,30,105.02,30.02)
    source = collection(polygon, polygon, polygon, projected=True, properties=[{'z':v} for v in [1, '1', True]])
    classes = collection(polygon, polygon, projected=True, properties=[{'c':None,'v':None},{'c':None,'v':None}])
    rows = run('tabulate_intersection', source, classes, zone_field='z', class_field='c', sum_field='v')['rows']
    assert len(rows) == 3 and all(r['percentage']==pytest.approx(200) and r['apportioned_sum'] is None for r in rows)
    hole = box(105.005,30.005,105.015,30.015)
    holed = Polygon(polygon.exterior.coords, holes=[hole.exterior.coords])
    assert run('tabulate_intersection', collection(holed, projected=True), collection(hole, projected=True))['rows'] == []
    assert run('tabulate_intersection', EMPTY, classes)['rows'] == []


def test_tabulate_invalid_fields_and_numeric_values_rejected():
    source = collection(box(105,30,105.01,30.01), projected=True)
    with pytest.raises(ValueError, match='字段不存在'):
        run('tabulate_intersection', source, source, zone_field='missing')
    for value in ['7', True]:
        classes = collection(box(105.02,30,105.03,30.01), projected=True, properties=[{'v':value}])
        with pytest.raises(ValueError, match='有限数值'):
            run('tabulate_intersection', source, classes, sum_field='v')
    with pytest.raises(ValueError):
        run('tabulate_intersection', source, collection(box(105,30,105.01,30.01), projected=True, properties=[{'v':float('inf')}]), sum_field='v')


def test_count_overlaps_planar_cells_threshold_and_holes():
    a, b = box(105,30,105.02,30.02), box(105.01,30,105.03,30.02)
    source = collection(a, b, projected=True, properties=[{'old':1},{'old':2}])
    result = run('count_overlaps', source)
    assert len(result['features']) == 3
    assert geometry(result).symmetric_difference(a.union(b)).area < 1e-12
    assert sorted(f['properties']['overlap_count'] for f in result['features']) == [1,1,2]
    assert all(set(f['properties']) == {'overlap_count'} for f in result['features'])
    double = run('count_overlaps', source, minimum_count=2)
    assert geometry(double).symmetric_difference(a.intersection(b)).area < 1e-12
    assert double['features'][0]['provenance']['source_indices'] == [0,1]
    assert run('count_overlaps', source, minimum_count=3)['features'] == []
    hole = box(105.005,30.005,105.015,30.015)
    holed = Polygon(a.exterior.coords, holes=[hole.exterior.coords])
    assert geometry(run('count_overlaps', collection(holed, projected=True))).symmetric_difference(holed).area < 1e-12
    assert run('count_overlaps', EMPTY)['features'] == []


def test_update_replaces_area_extends_extent_keeps_input_fields_and_does_not_mutate():
    a, b = box(105,30,105.02,30.02), box(105.01,30,105.03,30.02)
    source = collection(a, projected=True, properties=[{'name':'old','value':7}])
    update = collection(b, projected=True, properties=[{'name':'new','ignored':9}])
    original = copy.deepcopy((source,update))
    result = run('update', source, update)
    assert len(result['features']) == 2
    assert geometry(result).symmetric_difference(a.union(b)).area < 1e-12
    assert shape(result['features'][0]['geometry']).intersection(b).area < 1e-12
    assert result['features'][1]['properties'] == {'name':'new','value':None}
    assert [f['provenance']['source_slot'] for f in result['features']] == ['source','overlay']
    assert (source,update) == original
    assert geometry(run('update', source, EMPTY)).symmetric_difference(a).area < 1e-12
    assert run('update', EMPTY, update)['features'][0]['properties'] == {}


@pytest.mark.parametrize('name', ['polygon_neighbors','count_overlaps','update'])
def test_polygon_operations_reject_points_in_calculation_and_model_preflight(name):
    source = collection(Point(500000,3300000))
    registration = get_registration('vector.'+name)
    parameters = {'source':{'kind':'dataset','id':'a'}}
    if 'overlay' in registration.model.model_fields:
        parameters['overlay'] = {'kind':'dataset','id':'b'}
    model = registration.model(**parameters)
    with pytest.raises(ValueError, match='几何类型'):
        analysis.calculate(name, model, source, source if 'overlay' in parameters else None)
    descriptor = describe_collection('points',source)
    with pytest.raises(ValueError, match='几何类型'):
        registration.preflight(model, {key:SourceState(descriptor,source) for key in parameters})


@pytest.mark.parametrize('name', sorted(MODELS))
def test_registered_dispatch_and_table_download(isolated_store, name):
    source = collection(box(105,30,105.02,30.02),box(105.02,30,105.03,30.02),projected=True)
    descriptor = describe_collection('polygons',source)
    isolated_store.save_dataset(descriptor,source)
    reference = {'kind':'dataset','id':descriptor.id}
    parameters = {'source':reference}
    if 'overlay' in MODELS[name].model_fields:
        parameters['overlay'] = reference
    record = dispatch('vector.'+name,parameters,isolated_store,GeoContext())
    assert record.status == 'succeeded'
    artifact, _ = isolated_store.get_artifact(record.artifact_id)
    assert artifact['type'] == ('DatasetSummary' if name in analysis.TABLES else 'FeatureCollection')
    with TestClient(app) as client:
        response = client.get('/v1/artifacts/'+record.artifact_id)
        assert response.status_code == 200 and response.json()['type'] == artifact['type']


def test_new_table_model_output_is_document_and_cannot_feed_geometry(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Near table model'))
    source = collection(Point(500000,3300000),Point(500030,3300040))
    descriptor = describe_collection('Points',source)
    isolated_store.save_dataset(descriptor,source)
    project = repo.add_layer(project.id,LayerCreate(name='Points',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    raw = {'version':1,'name':'Nearest report','nodes':[
        {'id':'input','kind':'input','layer_id':project.layers[0].id},
        {'id':'near','kind':'tool','tool_id':'vector.generate_near_table','parameters':{}},
        {'id':'output','kind':'output','label':'Distances'}], 'edges':[
        {'id':'e1','source':'input','target':'near','target_port':'source'},
        {'id':'e2','source':'input','target':'near','target_port':'overlay'},
        {'id':'e3','source':'near','target':'output','target_port':'source'}]}
    models = ModelRepository(repo)
    saved = models.save_model(project.id,ModelSave(graph=ModelGraph.model_validate(raw)))
    run_ = models.create_run(project.id,ModelRunCreate(model_id=saved.id,revision=1,request_key='near-report'))
    for _ in range(15):
        advance_models(models)
        claimed = repo.claim_task()
        if claimed:
            task, token = claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,project.id,task.id,token),task.request.context,persist_failure=True)
        result = models.get_run(project.id,run_.id)
        if result.status == 'succeeded':break
    assert result.status == 'succeeded' and result.outputs[0]['kind'] == 'document'
    assert len(repo.get_project(project.id).layers) == 1
    artifact,_ = isolated_store.get_artifact(result.outputs[0]['artifact_id'])
    assert len(artifact['rows']) == 2 and artifact['rows'][0]['distance_m'] == pytest.approx(50, abs=1e-5)
    raw['nodes'].insert(2,{'id':'buffer','kind':'tool','tool_id':'vector.buffer','parameters':{'distance':10,'unit':'m'}})
    raw['edges'].insert(2,{'id':'bad','source':'near','target':'buffer','target_port':'source'})
    with pytest.raises(GraphError,match='类型'):
        compile_model(repo,project.id,ModelGraph.model_validate(raw))
    assert {tool['id'] for tool in model_catalog()['tools']} >= {'vector.'+name for name in MODELS}


def test_new_task_rejects_resources_outside_project(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Membership check'))
    source = collection(Point(500000,3300000))
    descriptor = describe_collection('Foreign points',source)
    isolated_store.save_dataset(descriptor,source)
    request = TaskCreate.model_validate({'request_key':'foreign','tool_id':'vector.generate_near_table',
        'input':{'source':{'kind':'dataset','id':descriptor.id},'overlay':{'kind':'dataset','id':descriptor.id}}})
    with pytest.raises(ValueError,match='工程|project'):
        repo.create_task(project.id,request)
