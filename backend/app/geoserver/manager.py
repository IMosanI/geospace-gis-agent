"""Human-reviewed publication with stage receipts; secrets never enter GIS tasks."""
import base64
import hashlib
import json
from pathlib import Path
import threading
from urllib.parse import urlsplit, unquote, parse_qsl
from uuid import uuid4
import weakref

from ..registry import ToolError
from ..workspace_store import canonical, now, version
from . import storage
from .models import endpoint, checked_name
from .transport import Transport, segment


def entries(reply,root,key):
    block=reply.get(root,{})
    result=block.get(key,[]) if isinstance(block,dict) else []
    if isinstance(result,dict):result=[result]
    if not isinstance(result,list) or len(result)>1000:raise ToolError('GeoServer目录无效或超过1000项',413)
    return result


def workspace_path(workspace):return '/rest/workspaces/'+segment(workspace)
def store_path(workspace,store):return workspace_path(workspace)+'/datastores/'+segment(store)
def feature_path(workspace,store,layer):return store_path(workspace,store)+'/featuretypes/'+segment(layer)
def layer_path(workspace,layer):return workspace_path(workspace)+'/layers/'+segment(layer)


def store_identity(actual):
    parameters=actual.get('connectionParameters',{}).get('entry',[])
    public={item.get('@key'):item.get('$') for item in parameters if item.get('@key','').lower() not in ('passwd','password')}
    return version({'name':actual.get('name'),'type':actual.get('type'),'parameters':public})


def shape_source(data):
    from ..file_resources import vector_path, spatial_layers
    from pyproj import CRS
    import pyogrio
    if Path(data.filename).name!=data.filename or not data.filename.lower().endswith('.zip'):raise ToolError('请选择单Shapefile ZIP文件',422)
    try:blob=base64.b64decode(data.content_base64,validate=True)
    except ValueError:raise ToolError('Shapefile ZIP编码无效',422) from None
    if not blob or len(blob)>16*1024*1024:raise ToolError('Shapefile ZIP最大16MiB',413)
    try:
        with vector_path('.zip',blob) as path:
            layers=spatial_layers(path)
            if len(layers)!=1:raise ToolError('ZIP必须仅含一个Shapefile图层及配套文件',422)
            info=pyogrio.read_info(path)
            if not info['crs']:raise ToolError('Shapefile缺少坐标系，请补齐正确PRJ后发布',422)
            epsg=CRS.from_user_input(info['crs']).to_epsg()
            if not epsg:raise ToolError('当前发布需要可识别的EPSG坐标系',422)
            name=checked_name(path.stem)
    except ToolError:raise
    except Exception:raise ToolError('Shapefile内容或坐标系无效，请先在GIS中检查',422) from None
    return blob,{'layer_name':name,'srs':'EPSG:'+str(epsg),'sha256':hashlib.sha256(blob).hexdigest()}


class Manager:
    def __init__(self,transport=Transport):
        self._credentials={};self._lock=threading.RLock();self._writes=threading.RLock();self.transport=transport

    def connected(self,id):
        with self._lock:return id in self._credentials

    def client(self,store,project_id,id):
        record=storage.get(store,id,project_id)
        with self._lock:secret=self._credentials.get(id)
        if secret is None:raise ToolError('GeoServer凭据已失效，请在发布管理中重新连接',409)
        return self.transport(record,secret)

    def connections(self,store,pid):return [{**r,'connected':self.connected(r['id'])} for r in storage.connections(store,pid)]

    def connect(self,repo,pid,data,id=None):
        repo.get_project(pid);url=endpoint(data.endpoint)
        previous=storage.get(repo.store,id,pid) if id else None
        if previous and (previous['endpoint']!=url or previous['user']!=data.user):raise ToolError('重连保持服务与用户身份；更换服务请新建连接',409)
        secret=data.password.get_secret_value()
        if any(ord(c)<32 for c in secret) or ':' in data.user:raise ToolError('GeoServer登录信息无效',422)
        record={'id':id or str(uuid4()),'project_id':pid,'name':data.name,'endpoint':url,'user':data.user,'created_at':previous['created_at'] if previous else now().isoformat()}
        self.transport(record,secret).request('GET','/rest/workspaces.json')
        storage.save_connection(repo.store,record,replace=previous is not None)
        with self._lock:self._credentials[record['id']]=secret
        # Restored management WMS definitions are deliberately unauthenticated
        # until a human explicitly connects to the same service in this project.
        from ..wms import WmsConnection
        with repo.store._connect() as c:
            for row in c.execute('SELECT id,record FROM gis_wms_connections WHERE project_id=?',(pid,)).fetchall():
                linked=WmsConnection.model_validate_json(row[1])
                if linked.managed and linked.endpoint==url+'/wms' and linked.management_connection_id in (None,record['id']):
                    linked.management_connection_id=record['id'];linked.active=True;linked.revision+=1
                    c.execute('UPDATE gis_wms_connections SET record=? WHERE id=?',(linked.model_dump_json(),linked.id))
        return {**record,'connected':True}

    def disconnect(self,repo,pid,id):
        storage.get(repo.store,id,pid)
        with self._lock:self._credentials.pop(id,None)
        from ..wms import WmsConnection
        with repo.store._connect() as c:
            for row in c.execute('SELECT id,record FROM gis_wms_connections WHERE project_id=?',(pid,)).fetchall():
                linked=WmsConnection.model_validate_json(row[1])
                if linked.management_connection_id==id:
                    linked.active=False;linked.revision+=1;c.execute('UPDATE gis_wms_connections SET record=? WHERE id=?',(linked.model_dump_json(),linked.id))
        return {'id':id,'connected':False}

    def workspaces(self,repo,pid,id):
        values=entries(self.client(repo.store,pid,id).request('GET','/rest/workspaces.json'),'workspaces','workspace')
        return {'workspaces':[{'name':str(v['name'])} for v in values]}

    def catalog(self,repo,pid,id,workspace):
        client=self.client(repo.store,pid,id)
        values=entries(client.request('GET',workspace_path(workspace)+'/layers.json'),'layers','layer')
        return {'workspace':workspace,'layers':[{'name':str(v['name']).removeprefix(workspace+':'),'workspace':workspace,'type':'published'} for v in values]}

    def _write(self,repo,pid,id,data,kind,source,fn):
        repo.get_project(pid);storage.get(repo.store,id,pid)
        fingerprint=self.fingerprint(id,data,kind)
        # Serialize this service's catalog mutations. A persisted intent is
        # written before each external side effect and reconciled on retry.
        with self._writes:
            record=storage.operation(repo.store,pid,data.request_key,fingerprint)
            if record and record['status']=='complete':return {**record,'reused':True}
            client=self.client(repo.store,pid,id)
            record=record or {'status':'pending','kind':kind,'source':source,'steps':{},'created_at':now().isoformat()}
            def save():storage.save_operation(repo.store,pid,data.request_key,fingerprint,record)
            save()
            try:
                result=fn(client,record,save)
                record.update(status='complete',result=result);record.pop('error',None);save()
                return {**record,'reused':False}
            except ToolError as error:
                record.update(status='incomplete',error=str(error));save()
                raise ToolError(str(error)+'；操作未确认完成，请刷新目录并使用同一请求重试',error.status_code) from None

    @staticmethod
    def fingerprint(id,data,kind):
        return version({'connection_id':id,'kind':kind,'input':data.model_dump(exclude={'request_key'})})

    def completed(self,repo,pid,id,data,kind):
        repo.get_project(pid);storage.get(repo.store,id,pid)
        record=storage.operation(repo.store,pid,data.request_key,self.fingerprint(id,data,kind))
        return {**record,'reused':True} if record and record['status']=='complete' else None

    def create_workspace(self,repo,pid,id,data):
        def perform(client,record,save):
            path=workspace_path(data.name)
            existing=client.request('GET',path+'.json',missing=True)
            if existing is not None:return {'workspace':data.name,'created':bool(record['steps'].get('create_started'))}
            record['steps']['create_started']=True;save()
            client.request('POST','/rest/workspaces',body={'workspace':{'name':data.name}})
            if client.request('GET',path+'.json',missing=True) is None:raise ToolError('工作区创建后未能确认',502)
            return {'workspace':data.name,'created':True}
        return self._write(repo,pid,id,data,'workspace',{'name':data.name},perform)

    def _publish(self,repo,pid,id,data,source,blob=None,params=None):
        workspace,store,name=data.workspace,data.store_name,source['layer_name']
        def perform(client,record,save):
            if client.request('GET',workspace_path(workspace)+'.json',missing=True) is None:raise ToolError('请先创建目标工作区',422)
            sp=store_path(workspace,store);fp=feature_path(workspace,store,name);lp=layer_path(workspace,name)
            existing=client.request('GET',sp+'.json',missing=True)
            if not record['steps'].get('store_started'):
                if existing is not None:raise ToolError('存储名称已存在，发布不会覆盖，请使用新存储名',409)
                if client.request('GET',lp+'.json',missing=True) is not None:raise ToolError('同名图层已存在，请更换目标或Shapefile文件名',409)
                record['steps']['store_started']=True;save()
            if existing is None:
                if blob is not None:client.request('PUT',sp+'/file.shp',content=blob,params={'configure':'none'})
                else:
                    values={**params,'dbtype':'postgis','schema':data.schema_name,'Expose primary keys':'true'}
                    client.request('POST',workspace_path(workspace)+'/datastores',body={'dataStore':{'name':store,'connectionParameters':{'entry':[{'@key':key,'$':str(value)} for key,value in values.items()]}}})
                existing=client.request('GET',sp+'.json',missing=True)
                if existing is not None:
                    record['steps']['store_identity']=store_identity(existing.get('dataStore',{}));save()
            elif record['steps'].get('store_identity')!=store_identity(existing.get('dataStore',{})):
                raise ToolError('未能确认已有存储属于本次发布；请人工核对或使用新存储名，未修改该存储',409)
            if existing is None:raise ToolError('发布存储未能回读确认',502)
            # Never PUT into an existing store on retry. Verify its public identity
            # instead; password-bearing store responses remain local variables.
            actual=existing.get('dataStore',{});expected_type='Shapefile' if blob is not None else 'PostGIS'
            if actual.get('type')!=expected_type:raise ToolError('目标存储类型与发布请求不符，请人工核对',409)
            if params is not None:
                actual_params={v.get('@key'):v.get('$') for v in actual.get('connectionParameters',{}).get('entry',[])}
                for key,value in {**params,'schema':data.schema_name}.items():
                    if key=='passwd':continue
                    if str(actual_params.get(key))!=str(value):raise ToolError('目标存储连接身份与请求不符，未修改已有存储',409)
            feature=client.request('GET',fp+'.json',missing=True)
            if feature is None:
                record['steps']['feature_started']=True;save()
                client.request('POST',sp+'/featuretypes',body={'featureType':{'name':name,'nativeName':name,'srs':source['srs'],'projectionPolicy':'NONE'}})
                feature=client.request('GET',fp+'.json',missing=True)
            layer=client.request('GET',lp+'.json',missing=True)
            if not feature or not layer or feature.get('featureType',{}).get('nativeName')!=name or feature['featureType'].get('enabled') is False or layer.get('layer',{}).get('enabled') is False:
                raise ToolError('发布对象尚未确认可用，请核对原始数据与服务日志',502)
            return {'workspace':workspace,'store_name':store,'layer_name':name,'qualified_name':workspace+':'+name,'wms_endpoint':client.base+'/wms'}
        return self._write(repo,pid,id,data,source['kind'],source,perform)

    def publish_shapefile(self,repo,pid,id,data):
        blob,source=shape_source(data)
        source.update(kind='shapefile',workspace=data.workspace,store_name=data.store_name)
        return self._publish(repo,pid,id,data,source,blob=blob)

    def publish_postgis(self,repo,pid,id,data):
        from ..database.manager import manager_for as db_manager
        from ..database.storage import get as db_get
        from ..database.sql_policy import identifier
        if not data.share_database_credentials:raise ToolError('需明确同意将数据库凭据交给此GeoServer保存',422)
        previous=self.completed(repo,pid,id,data,'postgis')
        if previous:return previous
        identifier(data.schema_name);identifier(data.table);checked_name(data.table)
        db=db_get(repo.store,data.database_connection_id,pid);manager=db_manager(repo.store);credentials=manager.credentials(db['id'])
        with manager.session(credentials) as session:info=manager.table(session,data.schema_name,data.table)
        if not info['srid'] or info['mixed_srid'] or info.get('observed_srid') not in (None,info['srid']) or not info['primary_keys'] or info['storage_type']!='geometry':raise ToolError('发布需要单几何列、已知且一致SRID和主键的空间表',422)
        params={'host':credentials['host'],'port':credentials['port'],'database':credentials['dbname'],'user':credentials['user'],'passwd':credentials['password'],'SSL mode':credentials['sslmode']}
        source={'kind':'postgis','database_connection_id':db['id'],'database_version':db['version'],'schema_name':data.schema_name,'layer_name':data.table,'srs':'EPSG:'+str(info['srid']),'workspace':data.workspace,'store_name':data.store_name}
        return self._publish(repo,pid,id,data,source,params=params)

    def remove_layer(self,repo,pid,id,data):
        if data.confirm_name!=data.workspace+':'+data.layer_name:raise ToolError('请输入完整工作区:图层名称确认下架',422)
        source={'workspace':data.workspace,'layer_name':data.layer_name}
        def perform(client,record,save):
            path=layer_path(data.workspace,data.layer_name);layer=client.request('GET',path+'.json',missing=True)
            if layer is not None:
                resource=layer.get('layer',{}).get('resource',{})
                if resource.get('@class')!='featureType':raise ToolError('当前仅支持矢量要素图层下架',422)
                # Read the advertised href as metadata, never as a request URL.
                actual=urlsplit(resource.get('href',''));base=urlsplit(client.base)
                prefix=base.path+'/rest/workspaces/'+segment(data.workspace)+'/datastores/'
                if actual.scheme!=base.scheme or actual.netloc!=base.netloc or actual.query or not actual.path.startswith(prefix):raise ToolError('图层资源不属于指定服务/工作区',409)
                tail=actual.path[len(prefix):].split('/')
                if len(tail)!=3 or tail[1]!='featuretypes' or not tail[2].endswith('.json'):raise ToolError('图层资源类型不支持下架',422)
                store,name=checked_name(unquote(tail[0])),checked_name(unquote(tail[2][:-5]))
                record['steps']['resource_path']=feature_path(data.workspace,store,name);save()
                # Non-recursive deletion lets GeoServer reject layer-group refs.
                client.request('DELETE',path,params={'recurse':'false'})
            resource_path=record['steps'].get('resource_path')
            if resource_path and client.request('GET',resource_path+'.json',missing=True) is not None:client.request('DELETE',resource_path,params={'recurse':'false'})
            if client.request('GET',path+'.json',missing=True) is not None:raise ToolError('图层下架未确认',502)
            return {**source,'removed':True,'source_data_deleted':False}
        result=self._write(repo,pid,id,data,'remove',source,perform)
        if not result['reused']:self.invalidate_maps(repo,pid,id,data.workspace+':'+data.layer_name)
        return result

    def invalidate_maps(self,repo,pid,id,removed_name=None):
        from ..wms import WmsConnection
        with repo.store._connect() as c:
            for row in c.execute('SELECT id,record FROM gis_wms_connections WHERE project_id=?',(pid,)).fetchall():
                link=WmsConnection.model_validate_json(row[1])
                if link.management_connection_id==id:
                    if removed_name:link.layers=[item for item in link.layers if item.name!=removed_name]
                    link.revision+=1;c.execute('UPDATE gis_wms_connections SET record=? WHERE id=?',(link.model_dump_json(),link.id))


_managers=weakref.WeakKeyDictionary();_manager_lock=threading.Lock()
def manager_for(store):
    with _manager_lock:
        if store not in _managers:_managers[store]=Manager()
        return _managers[store]
