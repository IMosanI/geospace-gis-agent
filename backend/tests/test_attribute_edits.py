from concurrent.futures import ThreadPoolExecutor
import copy
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import workspace_api
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, LayerStyle, VectorClassification
from app.data import describe_collection
from app.attribute_edits import Request, edit_attributes
from app.attribute_history import history
from app.field_calculator import FieldCalculation, calculate_field
from app.feature_edits import FeatureEdit, save_edits
from app.registry import ToolError


@pytest.fixture
def table(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Attributes'))
    body={'type':'FeatureCollection','features':[{'type':'Feature','id':'duplicate','geometry':{'type':'Point','coordinates':[115+i*.001,26]},'properties':{'score':i+1,'name':'点'+str(i),'tags':['a',i]}} for i in range(4)]}
    descriptor=describe_collection('Source',body);isolated_store.save_dataset(descriptor,body)
    p=repo.add_layer(p.id,LayerCreate(name='Source',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    return repo,p,p.layers[0],body


def apply(table,**operation):
    repo,p,layer,_=table;current=repo.get_project(p.id).layers[0]
    request=Request.validate_python({'request_key':str(uuid4()),'expected_resource':current.resource.model_dump(),**operation})
    return edit_attributes(repo,p.id,layer.id,request)


def content(table):return table[0].layer_content(table[1].id,table[2].id)['geojson']


@pytest.mark.parametrize('value',[12.5,'',False,None,{'nested':[1,True,None]}])
def test_cell_edit_original_index_types_and_source_immutability(table,value):
    repo,p,layer,body=table;receipt=apply(table,operation='cell',index=2,field='score',value=value)
    expected=copy.deepcopy(body['features']);expected[2]['properties']['score']=value
    assert content(table)['features']==expected
    assert repo.store.get_dataset(layer.resource.id)[1]==body
    assert receipt['preserve_selection'] and receipt['previous_resource']==layer.resource.model_dump()
    assert receipt['history']['can_undo'] and not receipt['history']['can_redo']
    apply(table,operation='undo');assert content(table)['features']==body['features']
    apply(table,operation='redo');assert content(table)['features']==expected


def test_rename_delete_roundtrip_retains_null_missing_json_and_geometry(table):
    repo,p,layer,body=table
    apply(table,operation='rename',field='tags',name='标签')
    assert all('tags' not in f['properties'] and f['properties']['标签']==body['features'][i]['properties']['tags'] for i,f in enumerate(content(table)['features']))
    apply(table,operation='delete',field='标签');assert all('标签' not in f['properties'] for f in content(table)['features'])
    apply(table,operation='undo');assert content(table)['features'][2]['properties']['标签']==['a',2]
    apply(table,operation='undo');assert content(table)['features']==body['features']
    apply(table,operation='redo');apply(table,operation='redo')
    assert all('tags' not in f['properties'] and '标签' not in f['properties'] for f in content(table)['features'])
    assert [f['geometry'] for f in content(table)['features']]==[f['geometry'] for f in body['features']]


def test_calculation_participates_in_history_and_restart_and_new_edit_discards_redo(table):
    repo,p,layer,body=table
    result=calculate_field(repo,p.id,layer.id,FieldCalculation(request_key='calc',expected_resource=layer.resource,field='computed',field_type='number',new_field=True,indices=[0,2],expression='field("score") * 2',preview=False))
    assert result['history']['can_undo'] and result['preserve_selection']
    table=(WorkspaceStore(repo.store),p,layer,body)
    assert history(table[0],p.id,layer.id)['can_undo']
    apply(table,operation='undo');assert content(table)['features']==body['features']
    assert history(table[0],p.id,layer.id)['can_redo']
    apply(table,operation='cell',index=1,field='score',value=100)
    assert not history(table[0],p.id,layer.id)['can_redo']
    with pytest.raises(ToolError,match='没有可重做'):apply(table,operation='redo')


def test_preview_does_not_record_history(table):
    repo,p,layer,body=table
    calculate_field(repo,p.id,layer.id,FieldCalculation(request_key='preview',expected_resource=layer.resource,field='score',field_type='number',expression='1'))
    assert not history(repo,p.id,layer.id)['can_undo']


def test_concurrent_idempotency_and_conflicts(table):
    repo,p,layer,body=table
    request=Request.validate_python({'operation':'cell','request_key':'once','expected_resource':layer.resource.model_dump(),'field':'score','index':1,'value':50})
    with ThreadPoolExecutor(3) as pool:receipts=list(pool.map(lambda _:edit_attributes(repo,p.id,layer.id,request),range(3)))
    assert receipts[0]==receipts[1]==receipts[2]
    assert repo.get_project(p.id).layers[0].source_revision==layer.source_revision+1
    with pytest.raises(ToolError,match='其他内容'):edit_attributes(repo,p.id,layer.id,request.model_copy(update={'value':51}))
    with pytest.raises(ToolError,match='数据已变化'):edit_attributes(repo,p.id,layer.id,request.model_copy(update={'request_key':'stale'}))
    # An undo retry also remains idempotent despite changing the current resource.
    current=repo.get_project(p.id).layers[0]
    undo=Request.validate_python({'operation':'undo','request_key':'undo-once','expected_resource':current.resource.model_dump()})
    assert edit_attributes(repo,p.id,layer.id,undo)==edit_attributes(repo,p.id,layer.id,undo)
    assert not history(repo,p.id,layer.id)['can_undo']


def test_unrelated_feature_edits_invalidate_attribute_history(table):
    repo,p,layer,body=table;apply(table,operation='cell',index=0,field='score',value=10)
    current=repo.get_project(p.id).layers[0];changed=copy.deepcopy(content(table)['features'][0]);changed['geometry']['coordinates']=[116,27]
    save_edits(repo,p.id,layer.id,FeatureEdit(request_key='geometry',expected_resource=current.resource,changes=[{'index':0,'feature':changed}]))
    assert not history(repo,p.id,layer.id)['can_undo']
    with pytest.raises(ToolError,match='没有可撤销'):apply(table,operation='undo')
    assert content(table)['features'][0]['geometry']['coordinates']==[116,27]


def test_classification_rename_delete_and_restore_preserves_other_style(table):
    repo,p,layer,body=table
    with repo.store._connect() as c:
        project=repo._project(c,p.id);project.layers[0].style=LayerStyle(classification=VectorClassification(field='score'));repo._save_project(c,project)
    apply(table,operation='rename',field='score',name='分值')
    assert repo.get_project(p.id).layers[0].style.classification.field=='分值'
    apply(table,operation='delete',field='分值');assert repo.get_project(p.id).layers[0].style.classification is None
    with repo.store._connect() as c:
        project=repo._project(c,p.id);project.layers[0].style.opacity=.3;repo._save_project(c,project)
    apply(table,operation='undo');style=repo.get_project(p.id).layers[0].style
    assert style.classification.field=='分值' and style.opacity==.3
    apply(table,operation='undo');assert repo.get_project(p.id).layers[0].style.classification.field=='score'
    assert content(table)['features']==body['features']


def test_style_conflict_is_atomic_and_missing_classification_values_can_be_undone(table):
    repo,p,layer,body=table
    with repo.store._connect() as c:
        project=repo._project(c,p.id);project.layers[0].style=LayerStyle(classification=VectorClassification(field='score'));repo._save_project(c,project)
    apply(table,operation='cell',index=0,field='score',value='text')
    apply(table,operation='undo')
    assert content(table)['features']==body['features']
    apply(table,operation='rename',field='score',name='分值')
    with repo.store._connect() as c:
        project=repo._project(c,p.id);project.layers[0].style.classification=None;repo._save_project(c,project)
    before=content(table)
    with pytest.raises(ToolError,match='专题样式已变化'):apply(table,operation='undo')
    assert content(table)==before


@pytest.mark.parametrize('operation',[
    {'operation':'cell','index':9,'field':'score','value':1},
    {'operation':'cell','index':0,'field':'absent','value':1},
    {'operation':'rename','field':'score','name':'name'},
    {'operation':'delete','field':'absent'},
    {'operation':'undo'}, {'operation':'redo'},
])
def test_invalid_operations_leave_data_and_history_unchanged(table,operation):
    with pytest.raises(ToolError):apply(table,**operation)
    assert content(table)['features']==table[-1]['features']
    assert not history(table[0],table[1].id,table[2].id)['can_undo']


@pytest.mark.parametrize('operation',[
    {'operation':'cell','index':True,'field':'score','value':1},
    {'operation':'cell','index':0,'field':'score','value':float('inf')},
    {'operation':'rename','field':'score','name':' bad '},
    {'operation':'rename','field':'score','name':'a\nb'},
    {'operation':'delete','field':''},
    {'operation':'undo','field':'score'},
])
def test_request_validation(table,operation):
    with pytest.raises(ValueError):Request.validate_python({'request_key':'bad','expected_resource':table[2].resource.model_dump(),**operation})


def test_history_limit_keeps_fifty_and_layer_isolation(table):
    repo,p,layer,body=table
    for number in range(52):apply(table,operation='cell',index=0,field='score',value=number)
    for _ in range(50):apply(table,operation='undo')
    assert content(table)['features'][0]['properties']['score']==1
    assert not history(repo,p.id,layer.id)['can_undo']
    other=repo.add_layer(p.id,LayerCreate(name='Other',resource=layer.resource)).layers[-1]
    assert not history(repo,p.id,other.id)['can_redo']


def test_api_payload_membership_history_and_retries(table):
    repo,p,layer,body=table;app.dependency_overrides[workspace_api.repository]=lambda:repo
    try:
        with TestClient(app) as client:
            base=f'/v1/projects/{p.id}/layers/{layer.id}'
            assert not client.get(base+'/attribute-history').json()['can_undo']
            payload={'request_key':'api','expected_resource':layer.resource.model_dump(),'operation':'rename','field':'name','name':'名称'}
            response=client.post(base+'/attributes',json=payload);assert response.status_code==200,response.text
            assert client.post(base+'/attributes',json=payload).json()==response.json()
            assert client.get(base+'/attribute-history').json()['can_undo']
            assert client.post(base+'/attributes',json={**payload,'name':'x','request_key':'stale'}).status_code==409
            assert client.post(base+'/attributes',content=b'x'*(256*1024+1)).status_code==413
            other=repo.create_project(ProjectCreate(name='Foreign'))
            assert client.get(f'/v1/projects/{other.id}/layers/{layer.id}/attribute-history').status_code==404
    finally:app.dependency_overrides.clear()
