import copy
from io import BytesIO
import json
from zipfile import ZipFile
import pytest
from app.main import app
from app.store import Store
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef, LayerUpdate
from app.data import describe_collection
from app.registry import ToolError
from app.project_packages import export_package, import_package
from app.wms import WmsConnect, WmsSelect
from app.wms_api import connect, select_layer, disconnect
from test_workspace_api import api, repo
from test_wms import Connector, ENDPOINT


def classified(repo,pid):
    fc={'type':'FeatureCollection','features':[{'type':'Feature','properties':{'value':value},'geometry':{'type':'Point','coordinates':[110+index*.01,30]}} for index,value in enumerate([-10,0,5,5,100,None,'7',True])]}
    descriptor=describe_collection('Numbers',fc);repo.store.save_dataset(descriptor,fc)
    project=repo.add_layer(pid,LayerCreate(name='Numbers',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    return project,fc


def test_graduated_fields_validate_and_serialize_without_touching_data(api,repo):
    p=repo.create_project(ProjectCreate(name='Graduated'))
    p,fc=classified(repo,p.id);layer=p.layers[0]
    style={**layer.style.model_dump(mode='json'),'classification':{'field':'value','method':'quantile','classes':4,'palette':'viridis'}}
    reply=api.patch('/v1/projects/'+p.id+'/layers/'+layer.id,json={'revision':p.revision,'style':style})
    assert reply.status_code==200,reply.text
    saved=reply.json();assert saved['layers'][0]['style']['classification']['classes']==4
    assert api.get('/v1/projects/'+p.id+'/layers/'+layer.id+'/content').json()['geojson']==fc
    for bad in [{'field':'absent'},{'classes':True},{'classes':10},{'method':'invented'}]:
        invalid=copy.deepcopy(style);invalid['classification'].update(bad)
        assert api.patch('/v1/projects/'+p.id+'/layers/'+layer.id,json={'revision':saved['revision'],'style':invalid}).status_code==422
    assert repo.get_project(p.id).revision==saved['revision']


def test_mixed_package_preserves_graduation_and_restores_wms_inactive_without_network(repo,tmp_path,monkeypatch):
    p=repo.create_project(ProjectCreate(name='Mixed'))
    p,fc=classified(repo,p.id)
    p=repo.update_layer(p.id,p.layers[0].id,LayerUpdate(revision=p.revision,style={**p.layers[0].style.model_dump(),'classification':{'field':'value','method':'equal_interval','classes':3,'palette':'blues'}}))
    connection=connect(repo,p.id,WmsConnect(name='Service',endpoint=ENDPOINT),Connector())
    receipt=select_layer(repo,p.id,connection.id,WmsSelect(request_key='wms',name='WMS',layer_name='demo:states'))
    p=repo.get_project(p.id)
    p=repo.update_layer(p.id,receipt['layer_id'],LayerUpdate(revision=p.revision,style={**p.layers[-1].style.model_dump(),'wms':{'style':'blue'}}))
    package=export_package(repo,p.id);blob=package.stream.read();package.stream.close()
    with ZipFile(BytesIO(blob)) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        assert manifest['version']=='1.3.0' and manifest['map_history']['past']
        assert manifest['resources'][1]['path'].endswith('.wms.json')
    destination=WorkspaceStore(Store(tmp_path/'destination'/'gis.sqlite'))
    def no_network(*args,**kwargs):raise AssertionError('package import must not access network')
    monkeypatch.setattr('app.wms.WmsConnector.discover',no_network)
    result=import_package(destination,BytesIO(blob),'hash','retry')
    restored=result['project'];assert result['summary']['external_resources']==1
    assert restored['layers'][0]['style']['classification']==p.layers[0].style.classification.model_dump()
    assert restored['layers'][1]['style']['wms']=={'style':'blue'}
    assert destination.layer_content(restored['id'],restored['layers'][0]['id'])['geojson']==fc
    from app.layer_resources import project_availability
    assert [item['status'] for item in project_availability(destination,restored['id'])['layers']]==['ready','disconnected']
    assert import_package(destination,BytesIO(blob),'hash','retry')['reused']


def test_wms_membership_display_only_and_disconnect_do_not_hide_vectors(api,repo):
    p=repo.create_project(ProjectCreate(name='WMS'))
    p,_=classified(repo,p.id);other=repo.create_project(ProjectCreate(name='Foreign'))
    connection=connect(repo,p.id,WmsConnect(name='Service',endpoint=ENDPOINT),Connector())
    receipt=select_layer(repo,p.id,connection.id,WmsSelect(request_key='layer',name='WMS',layer_name='demo:states'))
    reference=ResourceRef.model_validate(receipt['resource'])
    with pytest.raises(ToolError):repo.add_layer(other.id,LayerCreate(name='Foreign',resource=reference))
    root='/v1/projects/'+p.id
    content=api.get(root+'/layers/'+receipt['layer_id']+'/content').json()
    assert content['kind']=='wms' and content['display_only'] is True and 'geojson' not in content
    project=repo.get_project(p.id)
    invalid={**project.layers[-1].style.model_dump(),'wms':None,'classification':{'field':'value'}}
    assert api.patch(root+'/layers/'+receipt['layer_id'],json={'revision':project.revision,'style':invalid}).status_code==422
    assert api.post(root+'/tasks',json={'request_key':'wrong','tool_id':'vector.buffer','input':{'source':{'kind':'wms','id':reference.id},'distance':10,'unit':'m'}}).status_code==422
    disconnect(repo,p.id,connection.id)
    assert [entry['status'] for entry in api.get(root+'/resource-status').json()['layers']]==['ready','disconnected']
    context=api.get(root+'/context');assert context.status_code==200
    assert context.json()['layers'][0]['descriptor']['feature_count']==8
    refs=api.get(root+'/references').json();assert len(refs['references'])==1 and refs['unavailable'][0]['kind']=='wms'
