from concurrent.futures import ThreadPoolExecutor
import copy
import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import workspace_api
from app.workspace_store import WorkspaceStore,version
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef,TaskCreate
from app.selection_snapshots import SelectionSnapshot,create_snapshot
from app.data import describe_collection
from app.registry import ToolError

@pytest.fixture
def selected(isolated_store):
 repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='selection'))
 body={'type':'FeatureCollection','features':[{'type':'Feature','id':'duplicate','properties':{'name':str(i),'value':i,'nullable':None,'tags':['a',i]},'geometry':{'type':'Point','coordinates':[115+i*.001,26]}} for i in range(4)]}
 descriptor=describe_collection('source',body);isolated_store.save_dataset(descriptor,body)
 project=repo.add_layer(project.id,LayerCreate(name='Source',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
 layer=project.layers[0];request=SelectionSnapshot(request_key='selection-1',expected_resource=layer.resource,indices=[2,0],name='Selected')
 return repo,project,layer,body,request

def test_export_exact_indices_preserves_attributes_geometry_ids_and_source(selected):
 repo,p,layer,body,request=selected;receipt=create_snapshot(repo,p.id,layer.id,request)
 content=repo.layer_content(p.id,receipt['layer_id'])['geojson'];assert content['features']==[body['features'][0],body['features'][2]]
 assert repo.layer_content(p.id,layer.id)['geojson']==body
 origin=content['metadata']['origin'];assert origin['parent']==layer.resource.model_dump();assert origin['source_indices']==[0,2];assert origin['selected_count']==2
 project=repo.get_project(p.id);assert project.layers[-1].visible;assert project.layers[-1].style.color!=layer.style.color
 assert receipt==create_snapshot(repo,p.id,layer.id,request)
 assert len(repo.get_project(p.id).layers)==2

def test_concurrent_retry_is_atomic_and_key_reuse_is_rejected(selected):
 repo,p,layer,body,request=selected
 with ThreadPoolExecutor(3) as pool:receipts=list(pool.map(lambda _:create_snapshot(repo,p.id,layer.id,request),range(3)))
 assert receipts[0]==receipts[1]==receipts[2];assert len(repo.get_project(p.id).layers)==2
 with pytest.raises(ToolError,match='其他选择'):create_snapshot(repo,p.id,layer.id,request.model_copy(update={'name':'Other'}))

@pytest.mark.parametrize('indices',[[],[True],[1.2],[-1],[10000],[0,0]])
def test_invalid_indices_rejected(indices,selected):
 request=selected[-1].model_dump();request['indices']=indices
 with pytest.raises(ValueError):SelectionSnapshot.model_validate(request)

def test_stale_version_foreign_membership_bounds_leave_store_unchanged(selected):
 repo,p,layer,body,request=selected
 for mutation in [{'indices':[8]},{'expected_resource':layer.resource.model_copy(update={'version':'stale'})}]:
  with pytest.raises(ToolError):create_snapshot(repo,p.id,layer.id,request.model_copy(update=mutation))
 foreign=repo.create_project(ProjectCreate(name='foreign'))
 with pytest.raises(ToolError,match='not found'):create_snapshot(repo,foreign.id,layer.id,request)
 assert len(repo.get_project(p.id).layers)==1;assert repo.layer_content(p.id,layer.id)['geojson']==body

def test_hidden_snapshot_is_frozen_project_input_for_analysis_and_survives_later_selection(selected):
 repo,p,layer,body,request=selected;request=request.model_copy(update={'visible':False})
 receipt=create_snapshot(repo,p.id,layer.id,request);snapshot=repo.get_project(p.id).layers[-1]
 assert not snapshot.visible
 task=repo.create_task(p.id,TaskCreate(request_key='centroid',tool_id='vector.centroid',implementation_id='python',input={'source':{'kind':'dataset','id':receipt['resource']['id']}},output_name='centroids'))
 assert task.request.input['source']['id']==receipt['resource']['id'];assert len(repo.layer_content(p.id,receipt['layer_id'])['geojson']['features'])==2
 from app.registry import dispatch
 from app.schemas import GeoContext
 run=dispatch('vector.summary',{'source':{'kind':'dataset','id':receipt['resource']['id']},'field':'value'},repo.store,GeoContext())
 result=repo.store.get_artifact(run.artifact_id)[0]
 assert result['rows'][0]['sum']==2 and result['rows'][0]['count']==2
 assert repo.layer_content(p.id,layer.id)['geojson']==body

def test_multipart_and_vector_artifact_sources(selected):
 repo,p,layer,body,request=selected
 multipart=copy.deepcopy(body);multipart['features'][2]['geometry']={'type':'MultiPoint','coordinates':[[115,26],[115.001,26]]}
 artifact=str(uuid4())
 with repo.store._connect() as connection:connection.execute('INSERT INTO artifacts VALUES (?,?,?)',(artifact,json.dumps(multipart),'application/geo+json'))
 p=repo.add_layer(p.id,LayerCreate(name='Artifact',resource=ResourceRef(kind='artifact',id=artifact,version=version(multipart))))
 layer=p.layers[-1];receipt=create_snapshot(repo,p.id,layer.id,request.model_copy(update={'expected_resource':layer.resource}))
 assert repo.layer_content(p.id,receipt['layer_id'])['geojson']['features']==[multipart['features'][0],multipart['features'][2]]

def test_endpoint_payload_cap_and_idempotency(selected):
 repo,p,layer,body,request=selected;app.dependency_overrides[workspace_api.repository]=lambda:repo
 try:
  with TestClient(app) as client:
   path=f'/v1/projects/{p.id}/layers/{layer.id}/selection';payload=request.model_dump(mode='json')
   response=client.post(path,json=payload);assert response.status_code==201,response.text
   assert client.post(path,json=payload).json()==response.json()
   assert client.post(path,json={**payload,'indices':[]}).status_code==422
   assert client.post(path,content=b'x'*(1024*1024+1)).status_code==413
 finally:app.dependency_overrides.clear()
