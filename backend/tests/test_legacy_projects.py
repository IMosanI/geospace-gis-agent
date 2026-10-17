"""Real CCB v1 shapes, no automatic host-path reads; restoration uses existing rebind."""
import copy
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import workspace_api
from app.main import app
from app.legacy_projects import LegacyImport,import_legacy
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore
from app.layer_resources import project_availability
from app.registry import ToolError
from test_workspace_api import dataset_layer


def legacy():
    return {'version':1,'view':{'center':[474.1,22.3],'zoom':8},'layers':[
        {'id':'lyr_a','name':'学校','kind':'vector','path':'E:/旧数据/学校.shp','visible':False,'fillColor':'#123456','lineColor':'#abcdef','circleColor':'#ff6600','circleRadius':7,'lineWidth':2,'fillOpacity':.6},
        {'id':'lyr_b','name':'影像','kind':'raster','path':'E:/旧数据/scene.tif','band':2,'colormap':'terrain'},
        {'id':'lyr_c','name':'地图','kind':'wms','path':'old','wmsUrl':'https://example.com/wms?service=WMS&version=1.1.1&request=GetMap&layers=test:roads&styles=&srs=EPSG:3857&bbox={bbox-epsg-3857}&width=256&height=256&format=image/png'}]}


def test_import_structure_missing_and_wms(isolated_store):
    repo=WorkspaceStore(isolated_store)
    result=import_legacy(repo,LegacyImport(request_key='legacy-1',document=legacy(),name='迁移'))
    project=repo.get_project(result['project']['id'])
    assert project.view.center==pytest.approx((114.1,22.3)) and project.view.zoom==9
    assert [x.name for x in project.layers]==['学校','影像','地图']
    assert project.layers[0].visible is False
    assert project.layers[0].style.point_radius==7 and project.layers[0].style.point_color=='#ff6600'
    assert project.layers[1].style.raster.band==2
    assert result['summary']=={'layers':3,'resources':1,'missing_resources':2,'external_resources':1}
    assert [s['status'] for s in project_availability(repo,project.id)['layers']]==['missing','missing','disconnected']
    assert '学校.shp' in project_availability(repo,project.id)['layers'][0]['reason']
    assert import_legacy(repo,LegacyImport(request_key='legacy-1',document=legacy(),name='迁移'))['reused']
    assert len(repo.list_projects())==1
    with pytest.raises(ToolError,match='重试标识'):
        import_legacy(repo,LegacyImport(request_key='legacy-1',document=legacy(),name='changed'))


@pytest.mark.parametrize('mutation',[
    lambda x:x.update(version=2),lambda x:x.update(version=True),lambda x:x.update(layers=[{}]),
    lambda x:x['layers'][0].update(visible='false'),lambda x:x['view'].update(center=[0,100]),
    lambda x:x['layers'][0].update(fillColor='red'),lambda x:x['layers'][1].update(band=1.5),
    lambda x:x['layers'][2].update(wmsUrl='https://user:password@example.com/wms?layers=x'),
    lambda x:x['layers'][2].update(wmsUrl='https://example.com/wms?layers=x&token=secret'),
    lambda x:x['layers'][1].update(id='lyr_a'),
])
def test_rejects_invalid_without_partial_project(isolated_store,mutation):
    repo=WorkspaceStore(isolated_store);document=legacy();mutation(document)
    with pytest.raises((ValueError,ToolError)):
        import_legacy(repo,LegacyImport(request_key='bad',document=document))
    assert repo.list_projects()==[]


def test_http_import_and_rebind(isolated_store,monkeypatch):
    repo=WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        response=client.post('/v1/project-packages/legacy',json={'request_key':'restore','document':legacy(),'name':'旧工程'})
        assert response.status_code==201,response.text
        project=response.json()['project'];old=project['layers'][0]
        other=repo.create_project(ProjectCreate(name='source'))
        source,_,_=dataset_layer(repo,other.id)
        response=client.post('/v1/projects/'+project['id']+'/layers/'+old['id']+'/rebind',json={'revision':project['revision'],'expected_resource':old['resource'],'resource':source.resource.model_dump(mode='json')})
        assert response.status_code==200,response.text
        saved=response.json()['layers'][0]
        assert saved['id']==old['id'] and saved['style']==old['style'] and saved['visible']==old['visible']
        assert project_availability(repo,project['id'])['layers'][0]['status']=='ready'
        assert client.post('/v1/project-packages/legacy',content=b'{}').status_code==422
        assert client.post('/v1/project-packages/legacy',content=b'x'*(2*1024*1024+1)).status_code==413
