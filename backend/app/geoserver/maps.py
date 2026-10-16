"""Authenticated GeoServer maps reuse the WMS tile contract, never expose passwords."""
from urllib.parse import urlsplit,parse_qsl
from uuid import uuid4
from ..registry import ToolError
from ..wms import WmsConnection,WmsSelect,WmsConnector,parse_capabilities,init_wms
from ..workspace_store import now
from .manager import manager_for


def directory(client):
    from ..source_support import SourceError
    try:return parse_capabilities(client.capabilities(),'1.3.0')
    except SourceError as error:raise ToolError(str(error),error.status_code) from None


def refresh(repo,pid,linked):
    if not linked.management_connection_id:raise ToolError('请在GeoServer发布管理中连接工程包内的同一服务',409)
    client=manager_for(repo.store).client(repo.store,pid,linked.management_connection_id)
    if linked.endpoint!=client.base+'/wms':raise ToolError('GeoServer地图引用与服务不一致',409)
    layers=directory(client)
    with repo.store._connect() as c:
        from ..wms import get_connection
        latest=get_connection(repo,pid,linked.id,c);latest.layers=layers;latest.active=True;latest.revision+=1
        c.execute('UPDATE gis_wms_connections SET record=? WHERE id=? AND project_id=?',(latest.model_dump_json(),linked.id,pid))
    return latest


def add(repo,pid,cid,data):
    from ..wms_api import select_layer
    repo.get_project(pid);manager=manager_for(repo.store);client=manager.client(repo.store,pid,cid)
    qualified=data.workspace+':'+data.layer_name
    layers=directory(client)
    if qualified not in [item.name for item in layers]:raise ToolError('该图层尚未出现在GeoServer WMS目录，请检查发布状态',409)
    init_wms(repo)
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        existing=[WmsConnection.model_validate_json(row[0]) for row in c.execute('SELECT record FROM gis_wms_connections WHERE project_id=?',(pid,))]
        linked=next((item for item in existing if item.managed and item.management_connection_id==cid),None)
        if linked is None:
            if len(existing)>=20:raise ToolError('工程地图服务连接超过20个',413)
            linked=WmsConnection(id=str(uuid4()),project_id=pid,name='GeoServer发布地图',endpoint=client.base+'/wms',version='1.3.0',created_at=now(),layers=layers,managed=True,management_connection_id=cid)
            c.execute('INSERT INTO gis_wms_connections VALUES (?,?,?)',(linked.id,pid,linked.model_dump_json()))
        else:
            linked.layers=layers;linked.active=True;linked.revision+=1
            c.execute('UPDATE gis_wms_connections SET record=? WHERE id=?',(linked.model_dump_json(),linked.id))
    result=select_layer(repo,pid,linked.id,WmsSelect(request_key=data.request_key,name=data.name,layer_name=qualified))
    # The marker allows packages to retain an unauthenticated administration
    # reference. It carries no connection ID/password into another deployment.
    with repo.store._connect() as c:
        from ..wms import WmsResource
        row=c.execute('SELECT record FROM gis_wms_resources WHERE id=?',(result['resource']['id'],)).fetchone();resource=WmsResource.model_validate_json(row[0]);resource.provenance['managed_geoserver']=True
        c.execute('UPDATE gis_wms_resources SET record=? WHERE id=?',(resource.model_dump_json(),resource.id))
        result['descriptor']=resource.model_dump(mode='json')
    return result


def tile(repo,pid,connection,resource,data):
    if not connection.management_connection_id:raise ToolError('GeoServer地图需在发布管理中重新连接',409)
    client=manager_for(repo.store).client(repo.store,pid,connection.management_connection_id)
    if resource.endpoint!=client.base+'/wms':raise ToolError('GeoServer地图地址与管理连接不匹配',409)
    class Images:
        import time
        clock=staticmethod(time.monotonic)
        def get_binary(self,url,*args,**kwargs):
            parsed=urlsplit(url)
            if urlsplit(client.base)._replace(path=urlsplit(client.base).path+'/wms').geturl()!=parsed._replace(query='').geturl():raise ToolError('GeoServer地图地址无效',409)
            return client.request('GET','/wms',params=dict(parse_qsl(parsed.query)),png=True)
    return WmsConnector(http=Images()).tile(resource,data,endpoint=client.base+'/wms')
