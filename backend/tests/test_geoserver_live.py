"""Opt-in real GeoServer; all mutations stay in a freshly created e3_* workspace."""
import base64
from io import BytesIO
import json
import math
import os
from pathlib import Path
from uuid import uuid4
import pytest
from app.geoserver.manager import manager_for,layer_path,store_path,feature_path
from app.geoserver.models import Connect,WorkspaceCreate,ShapefilePublish,PostgisPublish,RemoveLayer,MapLayer
from app.geoserver import maps
from app.geoserver.storage import operation
from app.wms import WmsTile,get_connection,get_wms_resource,wms_availability
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate
from app.registry import ToolError
from app.project_packages import export_package,import_package
from test_file_resources import write_points,zip_components
from test_database_live import live as database_live


@pytest.fixture
def geoserver(isolated_store):
    url=os.environ.get('GEOSPACE_TEST_GEOSERVER_URL')
    if not url:pytest.skip('isolated GeoServer endpoint not supplied')
    if not url.startswith('http://127.0.0.1:18080/'):pytest.fail('real GeoServer test requires dedicated loopback18080')
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='GeoServer isolated test'))
    manager=manager_for(isolated_store)
    record=manager.connect(repo,project.id,Connect(name='Disposable GeoServer',endpoint=url,user=os.environ.get('GEOSPACE_TEST_GEOSERVER_USER','admin'),password=os.environ.get('GEOSPACE_TEST_GEOSERVER_PASSWORD','geoserver')))
    ws='e3_'+uuid4().hex[:12]
    result=manager.create_workspace(repo,project.id,record['id'],WorkspaceCreate(name=ws,request_key='workspace'))
    assert result['status']=='complete' and result['result']['created']
    assert manager.create_workspace(repo,project.id,record['id'],WorkspaceCreate(name=ws,request_key='workspace'))['reused']
    try:yield repo,project.id,manager,record['id'],ws
    finally:
        # Only this fixture's unique, disposable workspace is recursively removed.
        manager.client(repo.store,project.id,record['id']).request('DELETE','/rest/workspaces/'+ws,params={'recurse':'true'},missing=True)


def shape_request(tmp_path,ws,store='shapes'):
    path=tmp_path/'schools.shp';write_points(path,driver='ESRI Shapefile',crs='EPSG:3857')
    return ShapefilePublish(request_key=store,workspace=ws,store_name=store,filename='schools.zip',content_base64=base64.b64encode(zip_components(path)).decode())


def map_tile(repo,pid,receipt):
    resource=get_wms_resource(repo,receipt['resource']['id'],pid)
    connection=get_connection(repo,pid,resource.connection_id)
    zoom=12;lon,lat=114.17,22.32
    x=int((lon+180)/360*2**zoom);y=int((1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*2**zoom)
    image=maps.tile(repo,pid,connection,resource,WmsTile(z=zoom,x=x,y=y,version=resource.version))
    from PIL import Image
    with Image.open(BytesIO(image)) as picture:
        assert picture.size==(256,256) and picture.mode=='RGBA'
        assert picture.getchannel('A').getextrema()[1]>0
    return resource,connection


def test_real_shapefile_publication_map_package_disconnect_and_remove(geoserver,tmp_path):
    repo,pid,manager,cid,ws=geoserver;data=shape_request(tmp_path,ws)
    result=manager.publish_shapefile(repo,pid,cid,data)
    assert result['status']=='complete' and result['result']['qualified_name']==ws+':schools'
    assert manager.publish_shapefile(repo,pid,cid,data)['reused']
    assert manager.catalog(repo,pid,cid,ws)['layers'][0]['name']=='schools'
    with pytest.raises(ToolError,match='存储名称已存在'):
        manager.publish_shapefile(repo,pid,cid,data.model_copy(update={'request_key':'other'}))
    receipt=maps.add(repo,pid,cid,MapLayer(request_key='map',workspace=ws,layer_name='schools',name='Published schools'))
    assert maps.add(repo,pid,cid,MapLayer(request_key='map',workspace=ws,layer_name='schools',name='Published schools'))['layer_id']==receipt['layer_id']
    resource,connection=map_tile(repo,pid,receipt)
    package=export_package(repo,pid);blob=package.stream.read();package.stream.close()
    restored=import_package(repo,BytesIO(blob),'test-hash','restore');other=restored['project']['id'];other_ref=restored['project']['layers'][0]['resource']
    assert wms_availability(repo,other_ref['id'],other)['status']=='disconnected'
    assert 'password' not in json.dumps(restored).lower()
    new=manager.connect(repo,other,Connect(name='Restored GeoServer',endpoint=os.environ['GEOSPACE_TEST_GEOSERVER_URL'],user='admin',password='geoserver'))
    assert wms_availability(repo,other_ref['id'],other)['available']
    manager.disconnect(repo,other,new['id'])
    manager.disconnect(repo,pid,cid)
    assert wms_availability(repo,resource.id,pid)['status']=='disconnected'
    manager.connect(repo,pid,Connect(name='Disposable GeoServer',endpoint=os.environ['GEOSPACE_TEST_GEOSERVER_URL'],user='admin',password='geoserver'),cid)
    assert wms_availability(repo,resource.id,pid)['available']
    remove=RemoveLayer(request_key='remove',workspace=ws,layer_name='schools',confirm_name=ws+':schools')
    deleted=manager.remove_layer(repo,pid,cid,remove);assert deleted['status']=='complete'
    assert manager.remove_layer(repo,pid,cid,remove)['reused']
    client=manager.client(repo.store,pid,cid)
    assert client.request('GET',store_path(ws,'shapes')+'.json')
    assert client.request('GET',feature_path(ws,'shapes','schools')+'.json',missing=True) is None
    assert wms_availability(repo,resource.id,pid)['status']=='missing'


def test_real_layer_group_reference_rejects_nonrecursive_removal(geoserver,tmp_path):
    repo,pid,manager,cid,ws=geoserver
    manager.publish_shapefile(repo,pid,cid,shape_request(tmp_path,ws))
    client=manager.client(repo.store,pid,cid)
    client.request('POST','/rest/workspaces/'+ws+'/layergroups',body={'layerGroup':{'name':'keep','mode':'SINGLE','publishables':{'published':[{'@type':'layer','name':ws+':schools'}]},'styles':{'style':['']}}})
    with pytest.raises(ToolError):manager.remove_layer(repo,pid,cid,RemoveLayer(request_key='remove',workspace=ws,layer_name='schools',confirm_name=ws+':schools'))
    assert client.request('GET',layer_path(ws,'schools')+'.json')
    assert client.request('GET','/rest/workspaces/'+ws+'/layergroups/keep.json')


def test_real_postgis_publication_preserves_readonly_source(geoserver,database_live):
    repo,pid,manager,cid,ws=geoserver
    from app.database.manager import manager_for as db_manager
    from app.database.models import DatabaseConnect
    db=database_live;config=json.loads(Path(os.environ['GEOSPACE_TEST_POSTGIS_CONFIG']).read_text())
    record=db_manager(repo.store).connect(repo.store,pid,DatabaseConnect(**{**config,'name':'Disposable reader'}))
    data=PostgisPublish(request_key='postgis',workspace=ws,store_name='database',database_connection_id=record['id'],schema_name=db['schema'],table='points',share_database_credentials=True)
    result=manager.publish_postgis(repo,pid,cid,data);assert result['status']=='complete'
    receipt=maps.add(repo,pid,cid,MapLayer(request_key='map',workspace=ws,layer_name='points',name='PostGIS published points'))
    map_tile(repo,pid,receipt)
    manager.remove_layer(repo,pid,cid,RemoveLayer(request_key='remove',workspace=ws,layer_name='points',confirm_name=ws+':points'))
    with db_manager(repo.store).session(db_manager(repo.store).credentials(record['id'])) as session:
        assert session.execute('SELECT COUNT(*) AS count FROM '+db['schema']+'.points').fetchone()['count']==3
    text=repo.store.path.read_bytes()
    assert config['password'].encode() not in text
    from app.database.manager import manager_for as db_manager
    db_manager(repo.store).disconnect(record['id']);manager.disconnect(repo,pid,cid)
    assert manager.publish_postgis(repo,pid,cid,data)['reused']
    manager.connect(repo,pid,Connect(name='Disposable GeoServer',endpoint=os.environ['GEOSPACE_TEST_GEOSERVER_URL'],user='admin',password='geoserver'),cid)
