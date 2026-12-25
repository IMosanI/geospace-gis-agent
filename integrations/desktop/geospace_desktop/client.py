import base64
import hashlib
import json
import os
import re
import tempfile
import time
from uuid import uuid4
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError

class DesktopError(RuntimeError):pass

# Desktop native runners intentionally accept only reviewed, bound local
# models. Other workflows remain available in the Web model builder.
LOCAL_MODEL_TOOLS = frozenset({
    'vector.buffer', 'vector.query', 'vector.intersection',
    'raster.index', 'raster.otsu', 'raster.align', 'raster.resample',
    'raster.reclassify', 'raster.calculator', 'raster.clip_mask',
    'vector.rasterize', 'raster.polygonize',
})
# Only the registered fixed QGIS buffer adapter is enabled here. It is
# not a generic qgis.run, and actual availability is checked by the service
# compiler. Keep ArcPy outside this native wrapper until licensed-host QA.
LOCAL_ALTERNATE_IMPLEMENTATIONS = frozenset({('vector.buffer','qgis')})

def local_model_tool(node):
    tool=node.get('tool_id');impl=node.get('implementation_id')
    return tool in LOCAL_MODEL_TOOLS and (impl in (None,'python') or (tool,impl) in LOCAL_ALTERNATE_IMPLEMENTATIONS)

_IDENTIFIER = re.compile(r'^[A-Za-z0-9-]{1,128}$')
_RESOURCE_KINDS = frozenset({'dataset','raster','artifact'})

def identifier(value):
    if not isinstance(value,str) or not _IDENTIFIER.fullmatch(value):
        raise DesktopError('无效的工程、图层或模型标识')
    return value

def resource_ref(value):
    if not isinstance(value,dict) or set(value)!={'kind','id','version'} or value['kind'] not in _RESOURCE_KINDS:
        raise DesktopError('仅支持已绑定的本地矢量/栅格资源')
    identifier(value['id'])
    if not isinstance(value['version'],str) or not re.fullmatch(r'(?:sha256:)?[0-9a-fA-F]{64}',value['version']):
        raise DesktopError('资源版本不是明确的 SHA-256')
    return dict(value)

def model_bindings(value):
    if not isinstance(value,dict) or not value or len(value)>64:
        raise DesktopError('缺少已审查的输入版本；请先运行审查工具')
    result={}
    for node,ref in value.items():
        if not isinstance(node,str) or not re.fullmatch(r'[A-Za-z0-9-]{1,48}',node):
            raise DesktopError('原生模型仅支持画板连线输入，不支持固定外部资源')
        result[node]=resource_ref(ref)
    return result


def reviewed_compiled_inputs(graph, resolved):
    """Remove compiler bookkeeping aliases only for actual wired input edges.

    The model compiler freezes wiring to concrete resource refs; those appear
    both under their input node and fixed:<node>:<port>:<resource_id>. A genuine
    fixed input has no matching edge and cannot be covered by a desktop receipt.
    """
    if not isinstance(graph,dict) or not isinstance(resolved,dict):
        raise DesktopError('模型缺少编译后的输入版本')
    nodes={n['id'] for n in graph.get('nodes',[]) if n.get('kind')=='input'}
    refs=model_bindings({n:resolved[n] for n in nodes if n in resolved})
    if set(refs)!=nodes:
        raise DesktopError('原生模型缺少完整的画板输入')
    tools={n['id'] for n in graph.get('nodes',[]) if n.get('kind')=='tool'}
    edges={(e['target'],e['target_port']):e['source'] for e in graph.get('edges',[]) if e['target'] in tools}
    for alias,ref in resolved.items():
        if alias in nodes:continue
        if not isinstance(alias,str) or not alias.startswith('fixed:'):
            raise DesktopError('原生模型不支持固定外部资源')
        target,separator,tail=alias[6:].partition(':')
        port,separator2,rid=tail.rpartition(':')
        source=edges.get((target,port))
        if not separator or not separator2 or source not in refs or ref!=refs[source] or ref.get('id')!=rid:
            raise DesktopError('原生模型不支持未通过画板连接的固定资源')
    return refs


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise DesktopError('GeoSpace endpoint must not redirect')

class Client:
    def __init__(self,origin='http://127.0.0.1:18780',timeout=120):
        url=urlsplit(origin)
        if url.scheme!='http' or url.hostname!='127.0.0.1' or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
            raise DesktopError('请输入本机独立 GeoSpace 地址：http://127.0.0.1:端口')
        self.origin=origin.rstrip('/');self.timeout=timeout
        self.opener=build_opener(ProxyHandler({}),NoRedirect())
    def request(self,path,body=None,method=None):
        request=Request(self.origin+path,data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode('utf-8') if body is not None else None,headers={'Content-Type':'application/json'},method=method or ('POST' if body is not None else 'GET'))
        try:
            with self.opener.open(request,timeout=self.timeout) as response:return json.load(response)
        except HTTPError as error:
            try:value=json.load(error);message=value.get('error') or value.get('detail')
            except (ValueError,AttributeError):message=None
            raise DesktopError(str(message or 'GeoSpace HTTP '+str(error.code))) from None
    def api(self,method,path,body=None):
        value=self.request('/api/geospace/request',{'method':method,'path':path,**({'body':body} if body is not None else {})})
        if value['status']>=400:raise DesktopError(str(value.get('data')))
        return value['data']
    def projects(self):return self.api('GET','/v1/projects')['projects']
    def create_project(self,name):return self.api('POST','/v1/projects',{'name':name})
    def project(self,id):return self.api('GET','/v1/projects/'+id)
    def publish_desktop_context(self,pid,sid,body):
        return self.api('POST','/v1/projects/'+identifier(pid)+'/desktop-sessions/'+identifier(sid),body)
    def close_desktop_session(self,pid,sid):
        return self.api('POST','/v1/projects/'+identifier(pid)+'/desktop-sessions/'+identifier(sid)+'/close',{})
    def desktop_sessions(self,pid):
        return self.api('GET','/v1/projects/'+identifier(pid)+'/desktop-sessions')['sessions']
    def publish_map_link(self,pid,sid,body):
        """Publish only a deliberate viewport/selection focus beacon."""
        return self.api('POST','/v1/projects/'+identifier(pid)+'/map-links/'+identifier(sid),body)
    def map_links(self,pid):
        """Return active map beacons, isolated from persisted project state."""
        return self.api('GET','/v1/projects/'+identifier(pid)+'/map-links')['links']
    def close_map_link(self,pid,sid):
        return self.api('POST','/v1/projects/'+identifier(pid)+'/map-links/'+identifier(sid)+'/close',{})
    def completed_outputs(self,pid):
        return self.api('GET','/v1/projects/'+identifier(pid)+'/desktop-completed-outputs')['layers']
    def models(self,pid):
        return self.api('GET','/v1/projects/'+identifier(pid)+'/models')['models']
    def model(self,pid,model_id):
        return self.api('GET','/v1/projects/'+identifier(pid)+'/models/'+identifier(model_id))
    def model_input_bindings(self,pid,model_id,revision):
        if type(revision) is not int or revision<1:raise DesktopError('请指定已审查的模型版本')
        saved=self.model(pid,model_id)
        if saved.get('id')!=model_id or saved.get('project_id')!=pid or saved.get('revision')!=revision:
            raise DesktopError('模型版本已经变化，请重新审查')
        graph=saved.get('graph') or {}
        tools=[n for n in graph.get('nodes',[]) if n.get('kind')=='tool']
        nodes={n['id'] for n in graph.get('nodes',[]) if n.get('kind')=='input'}
        if not tools or not nodes or any(not local_model_tool(n) for n in tools):
            raise DesktopError('原生工具箱只运行已审查的本地模型（含固定 QGIS 缓冲实现）；其他工作流请在 GeoSpace 审查运行')
        payload={'graph':graph,'probe_engines':True} if any(n.get('implementation_id')=='qgis' for n in tools) else graph
        checked=self.api('POST','/v1/projects/'+identifier(pid)+'/models/validate',payload)
        if not checked.get('valid'):
            details='；'.join(str(i.get('message','校验失败')) for i in checked.get('issues',[]))
            raise DesktopError('模型未通过校验：'+details)
        return reviewed_compiled_inputs(graph,checked.get('resolved_inputs'))
    def run_saved_model(self,pid,model_id,revision,*,cancelled=lambda:False,on_update=lambda run:None,timeout=300,expected_inputs=None,request_key=None):
        # Require a user-reviewed receipt. Do not silently replace it with
        # a new current snapshot; the server also checks inside its transaction.
        expected=model_bindings(expected_inputs)
        if cancelled():raise DesktopError('用户取消，未提交模型')
        if self.model_input_bindings(pid,model_id,revision)!=expected:
            raise DesktopError('模型数据已变化，请重新审查并生成输入回执')
        if cancelled():raise DesktopError('用户取消，未提交模型')
        root='/v1/projects/'+identifier(pid)+'/model-runs'
        key=identifier(request_key or str(uuid4()))
        try:run=self.api('POST',root,{'model_id':identifier(model_id),'revision':revision,'request_key':key,'expected_inputs':expected})
        except (TimeoutError,OSError) as error:
            raise DesktopError('模型受理状态未知，请先查看 GeoSpace 任务；请求标识 '+key) from error
        rid=identifier(run['id']);end=time.monotonic()+max(0,min(float(timeout),3600))
        while True:
            if (run.get('project_id')!=pid or run.get('model_id')!=model_id or run.get('revision')!=revision
                    or reviewed_compiled_inputs(run.get('graph'),run.get('resolved_inputs'))!=expected):
                raise DesktopError('服务返回了非本次审查的模型运行：'+rid)
            on_update(run)
            status=run.get('status')
            if status=='succeeded':return run
            if status in ('failed','cancelled'):
                raise DesktopError('模型'+str(status)+'：'+str(run.get('error') or rid))
            if status not in ('queued','running','cancelling'):
                raise DesktopError('不认识的模型运行状态：'+str(status))
            if cancelled():
                if status!='cancelling':self.api('POST',root+'/'+rid+'/cancel',{})
                raise DesktopError('已请求取消模型（请在任务列表确认终态）：'+rid)
            if time.monotonic()>=end:
                raise DesktopError('等待超时；模型可能仍在运行，请在 GeoSpace 查看或取消：'+rid)
            time.sleep(min(0.5,max(0,end-time.monotonic())))
            run=self.api('GET',root+'/'+rid)
    def result_layer(self,pid,run,output_node_id=None):
        if run.get('status')!='succeeded' or run.get('project_id')!=pid:
            raise DesktopError('只能取得本工程成功运行的最终成果')
        candidates=[o for o in run.get('outputs',[]) if o.get('kind') in ('vector','raster') and o.get('layer_id') and o.get('artifact_id') and (output_node_id is None or o.get('node_id')==output_node_id)]
        if len(candidates)!=1:raise DesktopError('请明确选择一个已完成的空间输出节点')
        output=candidates[0]
        layer=next((l for l in self.project(pid)['layers'] if l['id']==output['layer_id']),None)
        if not layer or layer['resource'].get('kind')!='artifact' or layer['resource'].get('id')!=output['artifact_id']:
            raise DesktopError('成果图层已移除或重绑定，不再是该模型输出')
        return layer
    def snapshot(self,id):return self.request('/api/agent/projects/'+id)
    def send(self,id,text):return self.request('/api/agent/projects/'+id+'/send',{'text':text})
    def stop(self,id):return self.request('/api/agent/projects/'+id+'/stop',{})
    def link(self,id,view=None):return self.origin+'/?'+urlencode({'project_id':id,**({'view':'assistant'} if view=='assistant' else {'panel':'model'} if view=='model' else {})})
    def import_file(self,id,file,name=None):
        file=Path(file);name=name or file.stem
        if file.suffix.lower() in ('.tif','.tiff'):
            upload=self.api('POST','/v1/files/uploads',{'filename':file.name,'size':file.stat().st_size})
            try:
                with file.open('rb') as stream:
                    offset=0
                    while True:
                        chunk=stream.read(upload['chunk_size'])
                        if not chunk:break
                        response=self.api('POST','/v1/files/uploads/'+upload['id']+'/chunks',{'offset':offset,'content_base64':base64.b64encode(chunk).decode('ascii')})
                        offset+=len(chunk)
                        if response['offset']!=offset:raise DesktopError('上传偏移不一致')
                result=self.api('POST','/v1/files/uploads/'+upload['id']+'/finalize',{'name':name})
            except Exception:
                try:self.api('DELETE','/v1/files/uploads/'+upload['id'])
                except Exception:pass
                raise
        else:
            if file.stat().st_size>16*1024*1024:raise DesktopError('矢量快照超过16MiB，请先筛选/裁剪；TIFF使用分片传输')
            result=self.api('POST','/v1/files/import',{'filename':file.name,'name':name,'content_base64':base64.b64encode(file.read_bytes()).decode('ascii')})
        return self.api('POST','/v1/projects/'+id+'/layers',{'name':name,'resource':result['resource']})
    def _check_layer_binding(self,project_id,layer_id,expected):
        current=next((l for l in self.project(project_id)['layers'] if l['id']==layer_id),None)
        if not current or current.get('resource')!=expected:
            raise DesktopError('图层版本已变化，请刷新成果后重试')
    def download_layer(self,project_id,layer,directory):
        # Verify layer binding before retrieval, in the actual content/stream
        # response, and before committing a file to the host cache. Old Web
        # services without the new ref contract fail closed, not silently fetch
        # a different layer version.
        pid=identifier(project_id);lid=identifier(layer['id']);expected=resource_ref(layer.get('resource'))
        self._check_layer_binding(pid,lid,expected)
        content=self.api('GET','/v1/projects/'+pid+'/layers/'+lid+'/content')
        if content.get('resource')!=expected:
            raise DesktopError('成果绑定已变化或服务版本不支持安全回载，请刷新/升级')
        kind=content.get('kind')
        if kind not in ('vector','raster'):raise DesktopError('当前仅回载真实矢量/栅格成果，不把WMS预览当像元')
        root=Path(directory);root.mkdir(parents=True,exist_ok=True)
        filename=lid+'_'+hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest()[:16]
        path=root/(filename+('.geojson' if kind=='vector' else '.tif'))
        fd,temporary=tempfile.mkstemp(prefix=filename+'-',suffix='.part',dir=root)
        part=Path(temporary)
        try:
            with os.fdopen(fd,'wb') as stream:
                if kind=='vector':
                    stream.write(json.dumps(content['geojson'],ensure_ascii=False,allow_nan=False).encode('utf-8'))
                else:
                    params={'project_id':pid,'layer_id':lid,'expected_kind':expected['kind'],'expected_id':expected['id'],'expected_version':expected['version']}
                    request=Request(self.origin+'/api/geospace/download?'+urlencode(params))
                    total=0
                    try:
                        with self.opener.open(request,timeout=self.timeout) as response:
                            if response.headers.get_content_type()!='image/tiff':
                                raise DesktopError('服务未返回 GeoTIFF')
                            length=response.headers.get('Content-Length')
                            while True:
                                chunk=response.read(1024*1024)
                                if not chunk:break
                                total+=len(chunk);stream.write(chunk)
                            if length is not None and int(length)!=total:raise DesktopError('成果下载不完整')
                            if total<4:raise DesktopError('成果下载为空或不完整')
                    except HTTPError as error:
                        raise DesktopError('成果回载请求失败，HTTP '+str(error.code)) from None
            self._check_layer_binding(pid,lid,expected)
            part.replace(path)
        finally:
            if part.exists():part.unlink()
        return path
    def wait(self,id,timeout=240,cancelled=lambda:False,on_update=lambda value:None):
        end=time.monotonic()+timeout
        while True:
            if cancelled():self.stop(id);raise DesktopError('已停止助手')
            state=self.snapshot(id);on_update(state)
            if state['status']!='running':return state
            if time.monotonic()>end:raise DesktopError('等待超时；任务仍可在工作台查看或停止')
            time.sleep(1)
