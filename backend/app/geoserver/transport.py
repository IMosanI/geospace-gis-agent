"""Fixed REST paths on an explicitly allowed administration endpoint. Never follow hrefs."""
import json
from urllib.parse import quote
import httpx
from ..registry import ToolError
from .models import endpoint

MAX_RESPONSE=2*1024*1024


def segment(value):
    return quote(value,safe='')


class Transport:
    def __init__(self,record,password):
        self.base=endpoint(record['endpoint']);self.user=record['user'];self.password=password

    def request(self,method,path,*,body=None,content=None,params=None,missing=False,png=False):
        if not path.startswith(('/rest/','/wms')) or '..' in path or '?' in path or '#' in path:
            raise ToolError('GeoServer请求路径无效',422)
        headers={'Accept':'image/png' if png else 'application/json'}
        if content is not None:headers['Content-Type']='application/zip'
        try:
            with httpx.Client(auth=(self.user,self.password),follow_redirects=False,trust_env=False,timeout=httpx.Timeout(60 if content is not None else 15,connect=5)) as client:
                with client.stream(method,self.base+path,json=body,content=content,params=params,headers=headers) as response:
                    if missing and response.status_code==404:return None
                    if not 200<=response.status_code<300:
                        status=response.status_code
                        reason='认证失败，请重新连接' if status in (401,403) else '对象不存在' if status==404 else '对象冲突或被引用，请刷新目录核对' if status in (409,400,500) else '服务请求失败'
                        raise ToolError(f'GeoServer {status}：{reason}',409 if status==409 else 502)
                    limit=4*1024*1024 if png else MAX_RESPONSE;parts=[];size=0
                    for part in response.iter_bytes():
                        size+=len(part)
                        if size>limit:raise ToolError('GeoServer响应超过大小限制',413)
                        parts.append(part)
                    data=b''.join(parts)
                    if png:
                        if response.headers.get('content-type','').split(';')[0]!='image/png':raise ToolError('GeoServer WMS未返回地图图片',502)
                        return data
                    if method!='GET':return {}
                    if not data.strip():return {}
                    if 'json' not in response.headers.get('content-type',''):raise ToolError('GeoServer未返回预期JSON',502)
                    try:return json.loads(data)
                    except (ValueError,UnicodeDecodeError):raise ToolError('GeoServer返回无效JSON',502) from None
        except httpx.HTTPError:
            raise ToolError('GeoServer连接或响应超时；写操作可能部分完成，请使用同一请求重试并核对目录',502) from None

    def capabilities(self):
        # XML remains bounded and is parsed by the existing hardened WMS parser.
        try:
            with httpx.Client(auth=(self.user,self.password),follow_redirects=False,trust_env=False,timeout=15) as client:
                with client.stream('GET',self.base+'/wms',params={'SERVICE':'WMS','REQUEST':'GetCapabilities','VERSION':'1.3.0'}) as r:
                    if r.status_code!=200:raise ToolError('GeoServer WMS目录读取失败，请检查权限和服务状态',502)
                    parts=[];size=0
                    for part in r.iter_bytes():
                        size+=len(part)
                        if size>MAX_RESPONSE:raise ToolError('GeoServer WMS目录超过2MiB',413)
                        parts.append(part)
                    return b''.join(parts)
        except httpx.HTTPError:raise ToolError('GeoServer WMS目录连接失败',502) from None
