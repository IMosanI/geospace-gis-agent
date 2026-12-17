"""Real regional geometry and persisted DAG regression tests."""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pyproj import Geod
from shapely.geometry import shape

from app.main import app
from app.schemas import GeoContext, RunRecord, StepRecord, WorkflowRecord
from app.store import Store

client = TestClient(app)


def collection(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def feature(kind="Point", coordinates=None, props=None, id="original"):
    return {"type": "Feature", "id": id, "geometry": {"type": kind, "coordinates": coordinates or [114.17, 22.32]}, "properties": props or {"name": "source"}}


def upload(body):
    response = client.post('/v1/datasets', json={"name": "Synthetic W2 test", "geojson": body})
    assert response.status_code == 201, response.text
    return {"kind": "dataset", "id": response.json()['id']}


def run(tool, input):
    response = client.post('/v1/runs', json={"tool_id": tool, "input": input})
    assert response.status_code == 201, response.text
    record = response.json()
    return record, client.get('/v1/artifacts/' + record['artifact_id']).json()


def template(source):
    return {"schema_version": "1.0.0", "name": "schools within 3 km", "nodes": [
        {"id": "source_filter", "tool_id": "vector.query", "input": {"source": source, "field": "category", "operator": "eq", "value": "school"}},
        {"id": "target_filter", "tool_id": "vector.query", "input": {"source": source, "field": "category", "operator": "eq", "value": "hospital"}},
        {"id": "buffer", "tool_id": "vector.buffer", "input": {"source": {"node_id": "source_filter"}, "distance": 3, "unit": "km", "dissolve": True}},
        {"id": "overlay", "tool_id": "vector.intersection", "input": {"left": {"node_id": "target_filter"}, "right": {"node_id": "buffer"}}}], "output_node_id": "overlay"}


def demo():
    return upload(json.loads((Path(__file__).resolve().parents[2] / 'examples/demo-facilities.geojson').read_text()))


def test_four_steps_true_results_and_restart(isolated_store):
    request = template(demo())
    response = client.post('/v1/workflows', json=request)
    assert response.status_code == 201, response.text
    graph = response.json()
    assert graph['status'] == 'succeeded'
    assert graph['execution_order'] == ['source_filter', 'target_filter', 'buffer', 'overlay']
    assert [step['status'] for step in graph['nodes']] == ['succeeded'] * 4
    outputs = [client.get('/v1/artifacts/' + step['artifact_id']).json() for step in graph['nodes']]
    assert [len(body['features']) for body in outputs] == [2, 3, 1, 2]
    assert [f['id'] for f in outputs[-1]['features']] == ['demo-001', 'demo-002']
    assert outputs[2]['metadata']['calculation_crs'] == 'EPSG:32650'
    for step in graph['nodes']:
        record = client.get('/v1/runs/' + step['run_id']).json()
        assert record['tool_version'] == ('2.1.0' if record['tool_id']=='vector.query' else '2.0.0')
        assert record['sources']
        assert record['artifact_id'] == step['artifact_id']
    actual = client.get('/v1/runs/' + graph['nodes'][2]['run_id']).json()['input']
    assert actual['source'] == {'kind': 'artifact', 'id': graph['nodes'][0]['artifact_id']}
    assert graph['graph'] == {**request, 'context': {'client': 'web', 'crs': 'EPSG:4326', 'extent': None, 'selected_layer_id': None}, 'nodes': [{**node, 'depends_on': []} for node in request['nodes']]}
    restarted = Store(isolated_store.path)
    assert restarted.get_workflow(graph['id']).model_dump(mode='json') == graph
    assert restarted.get_artifact(graph['final_artifact_id'])[0] == outputs[-1]
    assert client.get('/v1/workflows/' + graph['id']).json() == graph
    assert client.get('/v1/workflows').json()['workflows'] == [graph]


@pytest.mark.parametrize('zero_side', ['source_filter', 'target_filter'])
def test_zero_results_success(zero_side):
    request = template(demo())
    next(node for node in request['nodes'] if node['id'] == zero_side)['input']['value'] = 'missing'
    response = client.post('/v1/workflows', json=request)
    assert response.status_code == 201, response.text
    graph = response.json()
    assert graph['status'] == 'succeeded'
    assert client.get('/v1/artifacts/' + graph['final_artifact_id']).json()['features'] == []


def test_runtime_failure_keeps_steps_and_failure_run(isolated_store, monkeypatch):
    request = template(demo())
    from app import registry
    original_query = registry.query_collection
    def fail_target(descriptor, collection, query):
        if query.value == "hospital":
            raise RuntimeError("synthetic runtime computation failure with private diagnostics")
        return original_query(descriptor, collection, query)
    monkeypatch.setattr(registry, "query_collection", fail_target)
    response = client.post('/v1/workflows', json=request)
    assert response.status_code == 201, response.text
    graph = response.json()
    assert graph['status'] == 'failed' and graph['final_artifact_id'] is None
    assert [n['status'] for n in graph['nodes']] == ['succeeded', 'failed', 'skipped', 'skipped']
    assert graph['execution_order'] == ['source_filter', 'target_filter']
    failed = client.get('/v1/runs/' + graph['nodes'][1]['run_id']).json()
    assert failed['status'] == 'failed' and failed['artifact_id'] is None
    assert failed['error'] == 'tool execution failed (RuntimeError)'
    assert failed['sources'] and failed['input']['value'] == 'hospital'
    assert len(isolated_store.list_runs()) == 2
    assert client.get('/v1/artifacts/' + graph['nodes'][0]['artifact_id']).status_code == 200


@pytest.mark.parametrize('bad', ['duplicate', 'missing', 'cycle', 'unknown-tool', 'unknown-param', 'summary-ref', 'bad-ref', 'too-many', 'missing-output', 'point-mask', 'both-sources', 'bad-context', 'duplicate-dep', 'unknown-field', 'bad-field-type', 'buffer-region'])
def test_invalid_graph_has_no_writes(bad, isolated_store):
    request = template(demo())
    if bad == 'duplicate': request['nodes'][1]['id'] = request['nodes'][0]['id']
    if bad == 'missing': request['nodes'][2]['input']['source']['node_id'] = 'missing'
    if bad == 'cycle': request['nodes'][0]['depends_on'] = ['overlay']
    if bad == 'unknown-tool': request['nodes'][0]['tool_id'] = 'execute.python'
    if bad == 'unknown-param': request['nodes'][2]['input']['script'] = 'bad'
    if bad == 'summary-ref': request['nodes'][0]['tool_id'] = 'data.describe'; request['nodes'][0]['input'] = {'source': request['nodes'][1]['input']['source']}
    if bad == 'bad-ref': request['nodes'][2]['input']['source']['extra'] = True
    if bad == 'too-many': request['nodes'] = [dict(request['nodes'][0], id=str(i)) for i in range(13)]
    if bad == 'missing-output': request['output_node_id'] = 'missing'
    if bad == 'point-mask': request['nodes'][3]['input']['right'] = {'node_id': 'target_filter'}
    if bad == 'both-sources': request['nodes'][0]['input']['dataset_id'] = request['nodes'][0]['input']['source']['id']
    if bad == 'bad-context': request['context'] = {'script': 'bad'}
    if bad == 'duplicate-dep': request['nodes'][2]['depends_on'] = ['source_filter', 'source_filter']
    if bad == 'unknown-field': request['nodes'][1]['input']['field'] = 'unknown-field'
    if bad == 'bad-field-type': request['nodes'][1]['input']['operator'] = 'gte'; request['nodes'][1]['input']['value'] = 1
    if bad == 'buffer-region': request['nodes'][2]['input']['source'] = upload(collection(feature(coordinates=[114,85])))
    response = client.post('/v1/workflows', json=request)
    assert response.status_code == 422, response.text
    assert isolated_store.list_runs() == []
    assert isolated_store.list_workflows() == []


def test_workflow_body_limit_and_empty_graph(isolated_store):
    response = client.post('/v1/workflows', content=b' ' * (128*1024 + 1))
    assert response.status_code == 413
    assert client.post('/v1/workflows', json={'schema_version': '1.0.0', 'name': 'empty', 'nodes': []}).status_code == 422
    assert isolated_store.list_runs() == []


def test_query_value_is_literal_not_node_expression():
    source = upload(collection(feature(props={'obj': {'node_id': 'missing'}})))
    request = {'schema_version': '1.0.0', 'name': 'literal object', 'nodes': [{'id': 'query', 'tool_id': 'vector.query', 'input': {'source': source, 'field': 'obj', 'operator': 'eq', 'value': {'node_id': 'missing'}}}]}
    graph = client.post('/v1/workflows', json=request).json()
    assert graph['status'] == 'succeeded'
    assert len(client.get('/v1/artifacts/' + graph['final_artifact_id']).json()['features']) == 1


@pytest.mark.parametrize('kind,coords', [('Point', [114.17,22.32]), ('LineString', [[114.17,22.32],[114.18,22.33]]), ('Polygon', [[[114.17,22.32],[114.18,22.32],[114.18,22.33],[114.17,22.32]]])])
@pytest.mark.parametrize('dissolve', [True, False])
def test_buffer_sources_meters_and_attributes(kind, coords, dissolve):
    source = upload(collection(feature(kind, coords), feature('Point', [114.175,22.325], id='second')))
    record, body = run('vector.buffer', {'source': source, 'distance': 1000, 'unit': 'm', 'dissolve': dissolve})
    assert body['metadata']['calculation_crs'] == 'EPSG:32650'
    assert len(body['features']) == (1 if dissolve else 2)
    assert all(shape(item['geometry']).is_valid for item in body['features'])
    assert record['sources'][0]['id'] == source['id']
    if not dissolve:
        assert body['features'][0]['properties'] == {'name': 'source'}
        assert body['features'][0]['id'] == 'original'
    if kind == 'Point':
        polygon = shape(body['features'][0]['geometry'])
        # UTM distances stay close to geodesic metres at this study location.
        distances = [Geod(ellps='WGS84').inv(114.17,22.32,*xy[:2])[2] for xy in polygon.exterior.coords] if polygon.geom_type == 'Polygon' else []
        if not dissolve:
            assert all(995 < value < 1005 for value in distances)


@pytest.mark.parametrize('points', [[[113.9,22],[114.1,22]], [[114,-0.1],[114,0.1]], [[114,85]], [[114,22],[114,28]], [[179.99,22]]])
def test_buffer_regional_restrictions(points, isolated_store):
    source = upload(collection(*(feature(coordinates=point) for point in points)))
    assert client.post('/v1/runs', json={'tool_id':'vector.buffer','input':{'source':source,'distance':10,'unit':'km'}}).status_code == 422
    assert isolated_store.list_runs() == []


def test_empty_buffer_and_source_feature_limit():
    _, empty = run('vector.buffer', {'source':upload(collection()), 'distance':1})
    assert empty['features'] == [] and empty['metadata']['calculation_crs'] is None
    source = upload(collection(*(feature() for _ in range(1001))))
    _, merged = run('vector.buffer', {'source':source, 'distance':1})
    assert len(merged['features']) == 1
    assert merged['features'][0]['provenance']['source_indices'] == list(range(1001))
    response = client.post('/v1/runs', json={'tool_id':'vector.buffer','input':{'source':source,'distance':1,'dissolve':False}})
    assert response.status_code == 422
    assert '1001' in response.text and '分批' in response.text


def square(x1,y1,x2,y2):
    return feature('Polygon', [[[x1,y1],[x2,y1],[x2,y2],[x1,y2],[x1,y1]]])


def test_intersection_boundary_hole_overlap_and_actual_clip():
    mask = square(0,0,2,2)
    mask['geometry']['coordinates'].append([[.5,.5],[.5,1.5],[1.5,1.5],[1.5,.5],[.5,.5]])
    right = upload(collection(mask, square(1.8,0,3,2)))
    left = upload(collection(feature(coordinates=[0,1], id='boundary'), feature(coordinates=[1,1], id='hole'), feature('LineString',[[-1,0.25],[4,0.25]],id='line'), square(-1,-1,1,1)))
    _, body = run('vector.intersection', {'left':left,'right':right})
    assert len(body['features']) == 3
    assert [item['id'] for item in body['features']] == ['boundary','line','original']
    assert shape(body['features'][1]['geometry']).length == 3
    assert shape(body['features'][2]['geometry']).area == .75
    assert body['features'][1]['properties'] == {'name':'source'}


def test_intersection_mixed_dimension_parts_preserved():
    # Polygon overlaps one disjoint mask, touches another along a line, and a
    # third at a point: GEOS returns all three dimensions in a collection.
    left = upload(collection(square(0,0,2,2)))
    right = upload(collection(square(1,1,1.5,1.5), square(2,.2,3,.8), square(2,2,3,3)))
    _, body = run('vector.intersection', {'left':left,'right':right})
    assert {f['geometry']['type'] for f in body['features']} == {'Point','LineString','Polygon'}
    assert [f['provenance']['split_index'] for f in body['features']] == [0,1,2]
    assert all(f['provenance']['split_count'] == 3 for f in body['features'])


def test_empty_mask_success_but_point_mask_rejected_even_empty_left():
    empty = upload(collection())
    _, body = run('vector.intersection', {'left':upload(collection(feature())), 'right':empty})
    assert body['features'] == []
    assert client.post('/v1/runs',json={'tool_id':'vector.intersection','input':{'left':empty,'right':upload(collection(feature()))}}).status_code == 422


def test_summary_artifact_is_not_geometry():
    record, _ = run('data.describe', {'source':demo()})
    ref = {'kind':'artifact','id':record['artifact_id']}
    assert client.post('/v1/runs',json={'tool_id':'vector.buffer','input':{'source':ref,'distance':1}}).status_code == 422


def test_artifact_description_has_real_source_not_fake_dataset():
    record, _ = run('vector.query', {'source':demo()})
    ref = {'kind':'artifact','id':record['artifact_id']}
    _, body = run('data.describe', {'source':ref})
    assert body['source'] == ref and 'dataset' not in body
    assert body['summary']['feature_count'] == 6
    assert 'id' not in body['summary']


def test_interrupted_workflow_is_not_still_running(isolated_store):
    from datetime import datetime, timezone
    record = WorkflowRecord(id='interrupted',name='interrupted',status='running',created_at=datetime.now(timezone.utc),context=GeoContext(),graph={},nodes=[StepRecord(id='done',tool_id='vector.query',status='succeeded'),StepRecord(id='active',tool_id='vector.buffer',status='running'),StepRecord(id='next',tool_id='vector.query')],execution_order=['done','active'])
    isolated_store.save_workflow(record)
    restored = Store(isolated_store.path).get_workflow(record.id)
    assert restored.status == 'failed' and 'interrupted' in restored.error
    assert [node.status for node in restored.nodes] == ['succeeded','failed','skipped']


def test_old_store_migration_preserves_ids(tmp_path):
    path=tmp_path/'legacy.sqlite3'
    from datetime import datetime, timezone
    old=RunRecord(id='old-run',tool_id='vector.buffer',status='succeeded',artifact_id='old-art',created_at=datetime.now(timezone.utc),context=GeoContext())
    with sqlite3.connect(path) as connection:
        connection.executescript('CREATE TABLE artifacts(id TEXT PRIMARY KEY, body TEXT NOT NULL, media_type TEXT NOT NULL); CREATE TABLE runs(id TEXT PRIMARY KEY, record TEXT NOT NULL, created_at TEXT NOT NULL, artifact_id TEXT NOT NULL REFERENCES artifacts(id));')
        connection.execute('INSERT INTO artifacts VALUES (?,?,?)',('old-art','{}','application/json'))
        connection.execute('INSERT INTO runs VALUES (?,?,?,?)',('old-run',old.model_dump_json(),old.created_at.isoformat(),'old-art'))
    store=Store(path)
    assert store.get_run('old-run').artifact_id == 'old-art'
    assert store.get_artifact('old-art') == ({},'application/json')
    failed=old.model_copy(update={'id':'new-failed','artifact_id':None,'status':'failed','error':'test'})
    store.save_run(failed,None,'application/json')
    assert store.get_run('new-failed').status == 'failed'


@pytest.mark.parametrize('input', [{'coordinate':[True,22],'distance':1}, {'coordinate':['114',22],'distance':1}, {'coordinate':[114,22],'distance':True}, {'coordinate':[114,22],'distance':'1'}, {'geometry':{'type':'Point','coordinates':[114,False]},'distance':1}, {'coordinate':[114,22],'distance':1,'dissolve':'false'}])
def test_no_numeric_or_boolean_coercion(input, isolated_store):
    assert client.post('/v1/runs',json={'input':input}).status_code == 422
    assert isolated_store.list_runs() == []


def test_filtered_mixed_dataset_is_valid_polygon_mask():
    source=upload(collection(feature(coordinates=[.2,.2],props={'kind':'point'}),dict(square(0,0,1,1),properties={'kind':'mask'})))
    graph={'schema_version':'1.0.0','name':'mixed mask query','nodes':[
        {'id':'mask','tool_id':'vector.query','input':{'source':source,'field':'kind','operator':'eq','value':'mask'}},
        {'id':'clip','tool_id':'vector.intersection','input':{'left':source,'right':{'node_id':'mask'}}}]}
    response=client.post('/v1/workflows',json=graph)
    assert response.status_code == 201, response.text
    assert response.json()['status'] == 'succeeded'


@pytest.mark.parametrize('distance', [1e-8, 1e-12, 1e-50])
def test_unrepresentable_point_buffer_is_rejected(distance, isolated_store):
    response=client.post('/v1/runs',json={'input':{'coordinate':[114.1,22.2],'distance':distance,'unit':'m'}})
    assert response.status_code == 422
    assert isolated_store.list_runs() == []


def test_point_buffer_can_feed_property_query():
    request={'schema_version':'1.0.0','name':'point contract query','nodes':[
        {'id':'buffer','tool_id':'vector.buffer','input':{'coordinate':[114.1,22.2],'distance':1,'unit':'km'}},
        {'id':'query','tool_id':'vector.query','input':{'source':{'node_id':'buffer'},'field':'distance_m','operator':'gte','value':1000}}]}
    response=client.post('/v1/workflows',json=request)
    assert response.status_code == 201, response.text
    assert len(client.get('/v1/artifacts/'+response.json()['final_artifact_id']).json()['features']) == 1


def test_developer_registered_extension_uses_same_dispatcher(monkeypatch):
    from app import registry
    from app.registry import Registration
    from app.schemas import GeoToolSpec, StrictModel
    class Input(StrictModel):
        title: str
    spec=GeoToolSpec(id='test.summary',name='Test summary',description='Controlled extension',input_schema=Input.model_json_schema(),version='1.0.0',output_kind='DatasetSummary',output_media_type='application/json')
    monkeypatch.setitem(registry._REGISTRY,spec.id,Registration(spec,Input,lambda data,store: ({'type':'DatasetSummary','title':data.title},[]),()))
    graph={'schema_version':'1.0.0','name':'extension','nodes':[{'id':'custom','tool_id':spec.id,'input':{'title':'test'}}]}
    response=client.post('/v1/workflows',json=graph)
    assert response.status_code == 201, response.text
    assert response.json()['status'] == 'succeeded'
    body=client.get('/v1/artifacts/'+response.json()['final_artifact_id']).json()
    assert body['title'] == 'test' and body['metadata']['tool_version'] == '1.0.0'


def test_full_output_size_limit_has_no_partial_artifact(monkeypatch, isolated_store):
    from app import data
    source=upload(collection(feature()))
    monkeypatch.setattr(data,'MAX_DATASET_BYTES',100)
    response=client.post('/v1/runs',json={'tool_id':'vector.buffer','input':{'source':source,'distance':1}})
    assert response.status_code == 422
    with isolated_store._connect() as connection:
        assert connection.execute('SELECT count(*) FROM artifacts').fetchone()[0] == 0
    assert isolated_store.list_runs() == []


@pytest.mark.parametrize('case', ['bytes', 'nan'])
def test_non_geometry_artifact_has_same_output_guard(monkeypatch, isolated_store, case):
    from app import registry, data
    from app.registry import Registration
    from app.schemas import GeoToolSpec, StrictModel
    class Input(StrictModel):
        pass
    body={'type':'DatasetSummary','text':'x'*1000} if case == 'bytes' else {'type':'DatasetSummary','value':float('nan')}
    if case == 'bytes': monkeypatch.setattr(data,'MAX_DATASET_BYTES',500)
    spec=GeoToolSpec(id='test.badsummary',name='Bad summary fixture',description='test',input_schema=Input.model_json_schema(),version='1.0.0',output_kind='DatasetSummary',output_media_type='application/json')
    monkeypatch.setitem(registry._REGISTRY,spec.id,Registration(spec,Input,lambda data,store: (body,[]),()))
    response=client.post('/v1/workflows',json={'schema_version':'1.0.0','name':'bad summary output','nodes':[{'id':'custom','tool_id':spec.id,'input':{}}]})
    assert response.status_code == 201
    assert response.json()['status'] == 'failed'
    assert response.json()['final_artifact_id'] is None
    with isolated_store._connect() as connection:
        assert connection.execute('SELECT count(*) FROM artifacts').fetchone()[0] == 0
    assert isolated_store.list_runs()[0].status == 'failed'
