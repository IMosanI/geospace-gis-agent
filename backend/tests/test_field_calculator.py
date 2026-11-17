from concurrent.futures import ThreadPoolExecutor
import copy
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import workspace_api
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.data import describe_collection
from app.field_calculator import Expression, FieldCalculation, calculate_field
from app.registry import ToolError


@pytest.fixture
def calculation(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project = repo.create_project(ProjectCreate(name='Field calculator'))
    body = {'type':'FeatureCollection','features':[{'type':'Feature','id':'same','geometry':{'type':'Point','coordinates':[115+i*.001,26]},'properties':{'score':i+1,'name':'点'+str(i),'missing':None}} for i in range(4)]}
    descriptor = describe_collection('Source', body); isolated_store.save_dataset(descriptor, body)
    project = repo.add_layer(project.id, LayerCreate(name='Source', resource=ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)))
    layer = project.layers[0]
    request = FieldCalculation(request_key='calculate-1', expected_resource=layer.resource, field='double', field_type='number', new_field=True, indices=[2,0], expression='field("score") * 2')
    return repo, project, layer, body, request


def test_preview_is_read_only_and_selected_new_field_has_null_elsewhere(calculation):
    repo,p,layer,body,request = calculation
    preview = calculate_field(repo,p.id,layer.id,request)
    assert preview['changed_count']==2 and preview['rows']==[{'index':0,'before':None,'after':2},{'index':2,'before':None,'after':6}]
    assert repo.layer_content(p.id,layer.id)['geojson']==body
    request.preview=False; receipt=calculate_field(repo,p.id,layer.id,request)
    content=repo.layer_content(p.id,layer.id)['geojson']
    assert [f['properties']['double'] for f in content['features']]==[2,None,6,None]
    assert [f['id'] for f in content['features']]==['same']*4
    assert [f['geometry'] for f in content['features']]==[f['geometry'] for f in body['features']]
    assert repo.store.get_dataset(layer.resource.id)[1]==body
    assert content['metadata']['origin']['parent']==layer.resource.model_dump()
    assert content['metadata']['origin']['source_indices']==[0,2]
    assert receipt['resource']!=layer.resource.model_dump()


def test_all_rows_calculate_from_original_values_and_batch_constant(calculation):
    repo,p,layer,body,request=calculation
    request=request.model_copy(update={'preview':False,'new_field':False,'field':'score','indices':None,'expression':'round(field("score") * 1.5, 2)'})
    calculate_field(repo,p.id,layer.id,request)
    current=repo.get_project(p.id).layers[0]
    request=request.model_copy(update={'request_key':'text','expected_resource':current.resource,'indices':[1,3],'field':'name','field_type':'string','expression':'"统一修改"'})
    calculate_field(repo,p.id,layer.id,request)
    props=[f['properties'] for f in repo.layer_content(p.id,layer.id)['geojson']['features']]
    assert [f['score'] for f in props]==[1.5,3,4.5,6]
    assert [f['name'] for f in props]==['点0','统一修改','点2','统一修改']


def test_error_in_later_row_leaves_entire_layer_unchanged(calculation):
    repo,p,layer,body,request=calculation
    with pytest.raises(ToolError,match='原始序号 3'):
        calculate_field(repo,p.id,layer.id,request.model_copy(update={'preview':False,'indices':None,'expression':'1 / (field("score") - 3)'}))
    assert repo.layer_content(p.id,layer.id)['geojson']==body
    assert repo.get_project(p.id).layers[0].resource==layer.resource


def test_concurrent_idempotency_conflicting_key_and_stale_version(calculation):
    repo,p,layer,body,request=calculation;request.preview=False
    with ThreadPoolExecutor(3) as pool:
        receipts=list(pool.map(lambda _:calculate_field(repo,p.id,layer.id,request),range(3)))
    assert receipts[0]==receipts[1]==receipts[2]
    assert repo.get_project(p.id).layers[0].source_revision==layer.source_revision+1
    with pytest.raises(ToolError,match='其他内容'):
        calculate_field(repo,p.id,layer.id,request.model_copy(update={'expression':'4'}))
    with pytest.raises(ToolError,match='数据已变化'):
        calculate_field(repo,p.id,layer.id,request.model_copy(update={'request_key':'other'}))
    with pytest.raises(ToolError,match='数据已变化'):
        calculate_field(repo,p.id,layer.id,request.model_copy(update={'preview':True}))


@pytest.mark.parametrize('expression,expected',[
    ('coalesce(field("missing"), field("score"))',2),
    ('ifelse(field("missing") == null, 3, 1/0)',3),
    ('field("score") * 3 if field("score") > 1 else 0',6),
    ('upper(concat(field("name"), "_a"))','点_A'),
    ('lower("ABC")','abc'),('len("你好")',2),('str(2)', '2'),('float("2.5")',2.5),
    ('int(2.9)',2),('min(4, 2, 8)+max(1, 3)',5),('round(abs(-2.124), 2)',2.12),
    ('not false and field("score") >= 2',True),('coalesce(null, null)',None),
    ('false and 1/0',False),('true or 1/0',True),
])
def test_expression_scalar_semantics_and_lazy_branches(expression,expected):
    assert Expression(expression,{'missing','score','name'}).evaluate({'missing':None,'score':2,'name':'点'})==expected


@pytest.mark.parametrize('expression',[
    '__import__("os")', 'field("name").upper()', '[x for x in [1]]', '(lambda:1)()',
    '2**100000', 'field("absent")', 'field(str(2))', 'str(x=1)', 'open("x")',
    '[1,2]', 'field("score")[0]', '1e309', '"x" * 100000000', 'round(1,10000000)',
])
def test_unsupported_or_unbounded_expressions_do_not_execute(expression):
    with pytest.raises((ToolError,ValueError,TypeError)):
        Expression(expression,{'name','score'}).evaluate({'name':'A','score':2})


@pytest.mark.parametrize('update',[
    {'indices':[]},{'indices':[True]},{'indices':[1.0]},{'indices':[1,1]},
    {'indices':[-1]},{'indices':[10000]},{'field':' bad '},{'field':'a\nb'},
])
def test_strict_request_validation(calculation,update):
    data=calculation[-1].model_dump();data.update(update)
    with pytest.raises(ValueError):FieldCalculation.model_validate(data)


@pytest.mark.parametrize('update',[
    {'indices':[8]}, {'field':'score'}, {'new_field':False},
    {'field_type':'number','expression':'true'}, {'field_type':'string','expression':'12'},
    {'field_type':'boolean','expression':'1'}, {'expression':'field("missing") + 1'},
])
def test_invalid_target_type_scope_or_fields_is_atomic(calculation,update):
    repo,p,layer,body,request=calculation
    with pytest.raises(ToolError):calculate_field(repo,p.id,layer.id,request.model_copy(update={'preview':False,**update}))
    assert repo.layer_content(p.id,layer.id)['geojson']==body


def test_large_batch_and_null_properties(calculation):
    repo,p,layer,body,request=calculation
    source=copy.deepcopy(body);source['features']=[copy.deepcopy(body['features'][0]) for _ in range(1201)];source['features'][0]['properties']=None
    descriptor=describe_collection('Large',source);repo.store.save_dataset(descriptor,source)
    p=repo.add_layer(p.id,LayerCreate(name='Large',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    layer=p.layers[-1];request=request.model_copy(update={'expected_resource':layer.resource,'indices':None,'preview':False,'expression':'coalesce(field("score"), 0)'})
    receipt=calculate_field(repo,p.id,layer.id,request)
    assert receipt['changed_count']==1201 and len(receipt['rows'])==20
    assert repo.layer_content(p.id,layer.id)['geojson']['features'][0]['properties']['double']==0


def test_api_ownership_version_body_cap_and_apply(calculation):
    repo,p,layer,body,request=calculation
    app.dependency_overrides[workspace_api.repository]=lambda:repo
    try:
        with TestClient(app) as client:
            path=f'/v1/projects/{p.id}/layers/{layer.id}/calculate-field'
            payload=request.model_dump(mode='json')
            response=client.post(path,json=payload);assert response.status_code==200,response.text
            assert response.json()['preview']
            assert client.post(path,json={**payload,'preview':False}).status_code==200
            assert client.post(path,json=payload).status_code==409
            assert client.post(path,json={**payload,'indices':[]}).status_code==422
            assert client.post(path,content=b'x'*(256*1024+1)).status_code==413
            foreign=repo.create_project(ProjectCreate(name='Other'))
            assert client.post(f'/v1/projects/{foreign.id}/layers/{layer.id}/calculate-field',json=payload).status_code==404
    finally:app.dependency_overrides.clear()
