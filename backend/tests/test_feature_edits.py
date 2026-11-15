import copy
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from app.data import describe_collection
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef
from app.feature_edits import FeatureEdit,save_edits
from app.registry import ToolError
from app.main import app
from app import workspace_api


@pytest.fixture
def setup(isolated_store):
    repo=WorkspaceStore(isolated_store);p=repo.create_project(ProjectCreate(name='Feature editing'))
    body={'type':'FeatureCollection','features':[{'type':'Feature','id':'same-id','properties':{'name':'A','value':1},'geometry':{'type':'Point','coordinates':[114.,26.]}},{'type':'Feature','id':'same-id','properties':{'name':'B','value':2},'geometry':{'type':'Point','coordinates':[114.1,26.1]}}]}
    descriptor=describe_collection('editable',body);isolated_store.save_dataset(descriptor,body)
    p=repo.add_layer(p.id,LayerCreate(name='Editable',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    layer=p.layers[0];feature=copy.deepcopy(body['features'][1]);feature['properties']['value']=15;feature['geometry']['coordinates']=[114.2,26.2]
    request=FeatureEdit(request_key='edit-1',expected_resource=layer.resource,changes=[{'index':1,'feature':feature}])
    return repo,p,layer,body,request


def test_edits_copy_on_write_use_index_with_duplicate_ids_and_retry(setup):
    repo,p,layer,body,request=setup
    original=repo.store.get_dataset(layer.resource.id)[1]
    receipt=save_edits(repo,p.id,layer.id,request)
    assert receipt==save_edits(repo,p.id,layer.id,request)
    current=repo.layer_content(p.id,layer.id)['geojson']
    assert current['features'][0]==body['features'][0]
    assert current['features'][1]['properties']['value']==15
    assert current['features'][1]['geometry']['coordinates']==[114.2,26.2]
    assert repo.store.get_dataset(layer.resource.id)[1]==original==body
    assert repo.get_project(p.id).layers[0].source_revision==layer.source_revision+1
    assert current['metadata']['origin']['parent']['version']==layer.resource.version


def test_edit_atomic_concurrent_retry(setup):
    repo,p,layer,body,request=setup
    with ThreadPoolExecutor(3) as pool:receipts=list(pool.map(lambda _:save_edits(repo,p.id,layer.id,request),range(3)))
    assert all(r==receipts[0] for r in receipts)
    assert repo.get_project(p.id).layers[0].source_revision==layer.source_revision+1


def test_conflicts_foreign_project_and_reused_key(setup):
    repo,p,layer,body,request=setup
    save_edits(repo,p.id,layer.id,request)
    with pytest.raises(ToolError,match='变化'):save_edits(repo,p.id,layer.id,request.model_copy(update={'request_key':'another'}))
    with pytest.raises(ToolError,match='其他内容'):save_edits(repo,p.id,layer.id,request.model_copy(update={'changes':[]}))
    foreign=repo.create_project(ProjectCreate(name='Other'))
    with pytest.raises(ToolError,match='not found'):save_edits(repo,foreign.id,layer.id,request)


@pytest.mark.parametrize('mutation',['index','id','invalid_geometry','nonfinite','properties'])
def test_invalid_edits_leave_project_and_original_unchanged(setup,mutation):
    repo,p,layer,body,request=setup;raw=request.model_dump();change=raw['changes'][0]
    if mutation=='index':change['index']=2
    elif mutation=='id':change['feature']['id']='different'
    elif mutation=='invalid_geometry':change['feature']['geometry']={'type':'Polygon','coordinates':[[[114,26],[114.1,26.1],[114.1,26],[114,26.1],[114,26]]]}
    elif mutation=='nonfinite':change['feature']['geometry']['coordinates'][0]=float('nan')
    else:change['feature']['properties']=['bad']
    with pytest.raises((ValueError,ToolError)):save_edits(repo,p.id,layer.id,FeatureEdit.model_validate(raw))
    assert repo.get_project(p.id).revision==p.revision
    assert repo.layer_content(p.id,layer.id)['geojson']==body


def test_delete_selected_feature_and_api_validation(setup):
    repo,p,layer,body,request=setup
    app.dependency_overrides[workspace_api.repository]=lambda:repo
    try:
        with TestClient(app) as client:
            path=f'/v1/projects/{p.id}/layers/{layer.id}/features'
            payload=request.model_dump(mode='json');payload['changes']=[{'index':0,'feature':None}]
            result=client.post(path,json=payload);assert result.status_code==200,result.text
            assert len(repo.layer_content(p.id,layer.id)['geojson']['features'])==1
            assert client.post(path,json=payload).json()==result.json()
            assert client.post(path,json={**payload,'changes':[{'index':1,'feature':None}]*2}).status_code==422
            assert client.post(path,content=b'x'*(2*1024*1024+1)).status_code==413
    finally:app.dependency_overrides.clear()
