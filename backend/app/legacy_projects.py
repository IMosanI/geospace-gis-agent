"""CCB v1 stores references, never bytes. Import structure without reading host paths."""
import hashlib
import json
import math
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import uuid4

from pydantic import Field
from .schemas import StrictModel
from .registry import ToolError
from .workspace_models import DEFAULT_CAMERA, LayerRecord, LayerStyle, LegacySource, MapView, ProjectCreate, ProjectRecord, RasterDisplay, ResourceRef, VectorClassification, WmsDisplay
from .workspace_store import canonical, now, version
from .project_packages import _receipt


class LegacyImport(StrictModel):
    request_key: str = Field(pattern=r"^[A-Za-z0-9-]{1,128}$")
    document: dict
    name: str = Field(default="旧CCB工程", min_length=1, max_length=200)


def number(value, low, high, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ToolError("旧工程" + label + "无效")
    return value


def color(value):
    import re
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ToolError("旧工程颜色必须为六位十六进制")
    return value


def style_for(layer):
    kind = layer['kind']
    style = LayerStyle(color=color(layer.get('fillColor', '#4a90d9')), outline=color(layer.get('lineColor', '#4a90d9')),
        line_color=color(layer.get('lineColor', '#4a90d9')), point_color=color(layer.get('circleColor', '#4a90d9')),
        point_radius=number(layer.get('circleRadius',4),1,30,'点半径'),
        width=number(layer.get('lineWidth',1.2),0,20,'线宽'),
        opacity=number(layer.get('fillOpacity',.55) if kind=='vector' else layer.get('rasterOpacity',.9),0,1,'透明度'))
    if kind == 'vector' and layer.get('themeField'):
        if layer.get('themeMethod','quantile') not in ('quantile','equal'):
            raise ToolError('旧工程分级方法不支持')
        style.classification = VectorClassification(field=layer['themeField'],method='quantile' if layer.get('themeMethod','quantile')=='quantile' else 'equal_interval',classes=5,palette='blues')
    if kind == 'raster':
        band = number(layer.get('band',0),0,16,'波段')
        if type(band) is not int:
            raise ToolError('旧工程波段必须为整数')
        if band:
            palettes = {'gray':'gray','grey':'gray','viridis':'viridis','terrain':'terrain','RdBu':'blue-red','coolwarm':'blue-red','heat':'heat'}
            if layer.get('colormap','viridis') not in palettes:
                raise ToolError('旧栅格色带不支持，请先改为gray、viridis或terrain后保存')
            style.raster = RasterDisplay(band=band,palette=palettes[layer.get('colormap','viridis')])
    if kind == 'wms':
        style.wms = WmsDisplay()
    return style


def import_legacy(repo, request):
    document = request.document
    if type(document.get('version')) is not int or document['version'] != 1:
        raise ToolError('仅支持旧CCB version=1工程JSON')
    layers = document.get('layers')
    if not isinstance(layers,list) or len(layers)>100:
        raise ToolError('旧工程需要图层列表，最多100层')
    view = document.get('view',{})
    if not isinstance(view,dict):
        raise ToolError('旧工程视图无效')
    center = view.get('center',list(DEFAULT_CAMERA[0]))
    if not isinstance(center,list) or len(center)!=2:
        raise ToolError('旧工程中心必须为经纬度二元组')
    lng = number(center[0],-1e9,1e9,'经度')
    lat = number(center[1],-85,85,'纬度')
    # Old MapLibre used 512px tiles. Common project view uses 256px tiles.
    project = ProjectRecord(id=str(uuid4()),name=ProjectCreate(name=request.name).name,created_at=now(),updated_at=now(),
        view=MapView(center=(((lng+180)%360)-180,lat),zoom=min(24,number(view.get('zoom',DEFAULT_CAMERA[1]-1),0,24,'缩放')+1)))
    fingerprint = version({'legacy':document,'name':project.name})
    connections, resources, warnings = [], [], []
    identities=set()
    for index, raw in enumerate(layers):
        if not isinstance(raw,dict) or raw.get('kind') not in ('vector','raster','wms'):
            raise ToolError('旧工程第'+str(index+1)+'层类型无效')
        old_id=raw.get('id',str(index))
        if not isinstance(old_id,str) or old_id in identities:
            raise ToolError('旧工程图层标识重复或无效')
        identities.add(old_id)
        path=raw.get('path','')
        if not isinstance(path,str) or len(path)>4096 or any(ord(ch)<32 for ch in path):
            raise ToolError('旧工程源路径无效')
        if type(raw.get('visible',True)) is not bool:
            raise ToolError('旧工程可见性必须为布尔值')
        layer_style=style_for(raw)
        ref=ResourceRef(kind='dataset' if raw['kind']=='vector' else raw['kind'],id=str(uuid4()),version=hashlib.sha256(canonical(raw).encode()).hexdigest())
        if raw['kind']=='wms':
            from .wms import WmsConnection,WmsLayer,WmsResource
            url=raw.get('wmsUrl') or path
            if not isinstance(url,str) or len(url)>4096:
                raise ToolError('旧WMS URL无效')
            parsed=urlsplit(url)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise ToolError('旧WMS需要无凭据的HTTP服务地址')
            params={k.lower():v for k,v in parse_qsl(parsed.query)}
            # Never carry tokens or unknown URL parameters into the new project.
            if set(params)-{'service','version','request','layers','styles','format','transparent','srs','crs','bbox','width','height'}:
                raise ToolError('旧WMS含额外参数，请移除密钥或在WMS窗口重新配置')
            layer_name=params.get('layers','')
            if not layer_name or ',' in layer_name or len(layer_name)>500:
                raise ToolError('旧WMS需要单一图层名称')
            wms_version=params.get('version','1.1.1')
            if wms_version not in ('1.1.1','1.3.0'):
                raise ToolError('旧WMS版本不支持')
            styles=[params['styles']] if params.get('styles') else []
            selected=WmsLayer(name=layer_name,title=raw.get('name',layer_name),crs=['EPSG:3857'],styles=styles)
            endpoint=urlunsplit((parsed.scheme,parsed.netloc,parsed.path,'',''))
            connection=WmsConnection(id=str(uuid4()),project_id=project.id,name='旧CCB WMS '+str(index+1),endpoint=endpoint,version=wms_version,created_at=now(),active=False,layers=[selected])
            descriptor=WmsResource(id=ref.id,name=selected.title,connection_id=connection.id,version=ref.version,created_at=now(),endpoint=endpoint,wms_version=wms_version,
                layer_name=layer_name,title=selected.title,crs=selected.crs,styles=styles,provenance={'legacy_ccb':True})
            descriptor.version='sha256:'+version(descriptor.model_dump(mode='json',exclude={'id','name','version','created_at','connection_id','provenance'}))
            ref.version=descriptor.version
            layer_style.wms=WmsDisplay(style=params.get('styles',''))
            connections.append(connection);resources.append(descriptor)
            path=endpoint
        if raw.get('themeField'):
            warnings.append('第'+str(index+1)+'层保留五级分类方法/字段，色带映射为当前蓝色色带。')
        project.layers.append(LayerRecord(id=str(uuid4()),project_id=project.id,created_at=now(),name=ProjectCreate(name=raw.get('name') or path.replace(chr(92),'/').split('/')[-1] or '旧图层').name,
            resource=ref,visible=raw.get('visible',True),style=layer_style,legacy_source=LegacySource(path=path,kind=raw['kind'])))
    result={'project':project.model_dump(mode='json'),'summary':{'layers':len(project.layers),'resources':len(resources),'missing_resources':len(layers)-len(resources),'external_resources':len(resources)},
        'format':'ccb-v1','warnings':warnings,'reused':False}
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        previous=_receipt(c,request.request_key,fingerprint)
        if previous:return previous
        for item in connections:c.execute('INSERT INTO gis_wms_connections VALUES (?,?,?)',(item.id,project.id,item.model_dump_json()))
        for item in resources:c.execute('INSERT INTO gis_wms_resources VALUES (?,?,?,?)',(item.id,project.id,item.connection_id,item.model_dump_json()))
        c.execute('INSERT INTO gis_projects VALUES (?,?)',(project.id,project.model_dump_json()))
        c.execute('INSERT INTO gis_package_imports VALUES (?,?,?)',(request.request_key,fingerprint,canonical(result)))
    return result
