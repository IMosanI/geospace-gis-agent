import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError

class DesktopError(RuntimeError):pass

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
    def download_layer(self,project_id,layer,directory):
        root=Path(directory);root.mkdir(parents=True,exist_ok=True)
        filename=layer['id']+'_'+hashlib.sha256(str(layer['resource'].get('version','')).encode()).hexdigest()[:12]
        content=self.api('GET','/v1/projects/'+project_id+'/layers/'+layer['id']+'/content')
        if content['kind']=='vector':
            path=root/(filename+'.geojson');path.write_text(json.dumps(content['geojson'],ensure_ascii=False,allow_nan=False),encoding='utf-8');return path
        if content['kind']!='raster':raise DesktopError('当前仅回载真实矢量/栅格成果，不把WMS预览当像元')
        path=root/(filename+'.tif');part=path.with_suffix('.tif.part')
        try:
            request=Request(self.origin+'/api/geospace/download?'+urlencode({'project_id':project_id,'layer_id':layer['id']}))
            with self.opener.open(request,timeout=self.timeout) as response,part.open('wb') as stream:
                while True:
                    chunk=response.read(1024*1024)
                    if not chunk:break
                    stream.write(chunk)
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
