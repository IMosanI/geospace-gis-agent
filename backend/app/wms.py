"""Anonymous, bounded WMS display references; upstream URLs never leave this module."""
from datetime import datetime
from io import BytesIO
import math
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from PIL import Image
from pydantic import Field, field_validator

from .schemas import StrictModel
from .sources import SafeHTTP, Budget, checked_url
from .source_support import SourceError, _bbox
from .registry import ToolError

CAP_BYTES = 2 * 1024 * 1024
TILE_BYTES = 4 * 1024 * 1024
XML_MIME = ('application/xml', 'text/xml', 'application/vnd.ogc.wms_xml', 'application/vnd.ogc.se_xml')


class WmsLayer(StrictModel):
    name: str = Field(min_length=1, max_length=500)
    title: str = Field(max_length=500)
    crs: list[str] = Field(max_length=1000)
    styles: list[str] = Field(max_length=500)
    bounds: tuple[float, float, float, float] | None = None


class WmsConnection(StrictModel):
    id: str
    project_id: str
    name: str
    endpoint: str
    version: Literal['1.3.0', '1.1.1']
    created_at: datetime
    active: bool = True
    revision: int = Field(default=1, ge=1, strict=True)
    layers: list[WmsLayer] = Field(max_length=500)
    managed: bool = False
    management_connection_id: str | None = None


class WmsResource(StrictModel):
    id: str
    name: str
    version: str
    created_at: datetime
    connection_id: str
    endpoint: str
    wms_version: Literal['1.3.0', '1.1.1']
    layer_name: str
    title: str
    bounds: tuple[float, float, float, float] | None = None
    crs: list[str]
    styles: list[str]
    kind: Literal['wms'] = 'wms'
    provenance: dict


class WmsConnect(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    endpoint: str = Field(min_length=1, max_length=4096)
    version: Literal['1.3.0', '1.1.1'] = '1.3.0'

    @field_validator('name')
    @classmethod
    def name_nonblank(cls, value):
        if not value.strip():
            raise ValueError('name must not be blank')
        return value.strip()


class WmsSelect(StrictModel):
    request_key: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9-]+$')
    name: str = Field(min_length=1, max_length=200)
    layer_name: str = Field(min_length=1, max_length=500)

    @field_validator('name')
    @classmethod
    def name_nonblank(cls, value):
        return WmsConnect.name_nonblank(value)


class WmsTile(StrictModel):
    z: int = Field(ge=0, le=22, strict=True)
    x: int = Field(ge=0, strict=True)
    y: int = Field(ge=0, strict=True)
    style: str = Field(default='', max_length=500)
    version: str = Field(min_length=1, max_length=128)


def normalize_endpoint(value):
    # A copied GetCapabilities URL is accepted, but no auth, filters or vendor parameters.
    parts = checked_url(value)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    expected = {'SERVICE': {'WMS'}, 'REQUEST': {'GETCAPABILITIES'}, 'VERSION': {'1.3.0', '1.1.1'}}
    keys = [key.upper() for key, _ in pairs]
    if len(set(keys)) != len(keys) or any(key.upper() not in expected or val.upper() not in expected[key.upper()] for key, val in pairs):
        raise SourceError('WMS endpoint query may contain only GetCapabilities service, request and version', 422)
    path = parts.path.rstrip('/')
    if path.endswith('/geoserver'):
        path += '/wms'
    result = urlunsplit(('https', parts.hostname, path, '', ''))
    checked_url(result, endpoint=True)
    return result


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _children(node, name):
    return [child for child in node if _local(child.tag) == name]


def _text(node, name, default=''):
    children = _children(node, name)
    return (children[0].text or '').strip() if children else default


def parse_capabilities(data, requested_version):
    if len(data) > CAP_BYTES:
        raise SourceError('WMS capabilities exceed 2 MiB', 413)
    try:
        root = ElementTree.fromstring(data, forbid_entities=True, forbid_external=True)
    except (ElementTree.ParseError, DefusedXmlException):
        raise SourceError('WMS capabilities contain unsafe or invalid XML') from None
    if _local(root.tag) not in ('WMS_Capabilities', 'WMT_MS_Capabilities') or root.get('version') != requested_version:
        raise SourceError('WMS server did not return the requested capabilities version')
    capability = _children(root, 'Capability')
    if not capability:
        raise SourceError('WMS capabilities are missing map support')
    capability = capability[0]
    requests = _children(capability, 'Request')
    maps = _children(requests[0], 'GetMap') if requests else []
    if not maps or 'image/png' not in [_text_value.text for _text_value in _children(maps[0], 'Format')]:
        raise SourceError('WMS must support image/png GetMap responses')
    layers, names = [], set()

    def visit(node, inherited_crs, inherited_styles, inherited_bounds, depth):
        if depth > 40:
            raise SourceError('WMS layer hierarchy is too deep', 413)
        crs = set(inherited_crs)
        for child in list(node):
            if _local(child.tag) in ('CRS', 'SRS'):
                # GeoServer commonly advertises its entire EPSG database.
                # Persist only the map CRSs this adapter actually renders.
                crs.update(code for code in (child.text or '').upper().split() if code in ('EPSG:3857','EPSG:4326','CRS:84'))
        styles = set(inherited_styles)
        styles.update(_text(child, 'Name') for child in _children(node, 'Style'))
        styles.discard('')
        bounds = inherited_bounds
        geographic = _children(node, 'EX_GeographicBoundingBox')
        legacy = _children(node, 'LatLonBoundingBox')
        try:
            if geographic:
                bounds = _bbox([float(_text(geographic[0], key)) for key in ('westBoundLongitude', 'southBoundLatitude', 'eastBoundLongitude', 'northBoundLatitude')])
            elif legacy:
                bounds = _bbox([float(legacy[0].get(key)) for key in ('minx', 'miny', 'maxx', 'maxy')])
            else:
                for box in _children(node, 'BoundingBox'):
                    code = box.get('CRS', box.get('SRS', '')).upper()
                    if code in ('EPSG:4326', 'CRS:84'):
                        values = [float(box.get(key)) for key in ('minx', 'miny', 'maxx', 'maxy')]
                        if requested_version == '1.3.0' and code == 'EPSG:4326':
                            values = [values[1], values[0], values[3], values[2]]
                        bounds = _bbox(values)
                        break
        except (ValueError, TypeError):
            raise SourceError('WMS layer has invalid geographic bounds') from None
        name = _text(node, 'Name')
        if name:
            if name in names:
                raise SourceError('WMS capabilities contain duplicate layer names')
            names.add(name)
            if len(names) > 500 or len(crs) > 1000 or len(styles) > 500:
                raise SourceError('WMS capabilities exceed the layer metadata limit', 413)
            if crs.intersection({'EPSG:3857', 'EPSG:4326', 'CRS:84'}):
                if len(name) > 500 or any(len(s) > 500 for s in styles):
                    raise SourceError('WMS layer metadata exceeds string limits', 413)
                layers.append(WmsLayer(name=name, title=_text(node, 'Title', name)[:500], crs=sorted(crs), styles=sorted(styles), bounds=bounds))
        for child in _children(node, 'Layer'):
            visit(child, crs, styles, bounds, depth + 1)

    for node in _children(capability, 'Layer'):
        visit(node, set(), set(), None, 0)
    if not layers:
        raise SourceError('WMS has no named PNG layers supporting EPSG:3857, EPSG:4326 or CRS:84')
    return layers


class WmsConnector:
    def __init__(self, http=None):
        self.http = http or SafeHTTP()

    def discover(self, endpoint, wms_version):
        endpoint = normalize_endpoint(endpoint)
        url = endpoint + '?' + urlencode({'SERVICE': 'WMS', 'REQUEST': 'GetCapabilities', 'VERSION': wms_version})
        data = self.http.get_binary(url, Budget(self.http, CAP_BYTES), byte_limit=CAP_BYTES, allowed_mime=XML_MIME)
        return endpoint, parse_capabilities(data, wms_version)

    def tile(self, resource, request, *, endpoint=None):
        url = tile_url(resource, request, endpoint=endpoint)
        data = self.http.get_binary(url, Budget(self.http, TILE_BYTES), byte_limit=TILE_BYTES, allowed_mime=('image/png',) + XML_MIME)
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise SourceError('WMS GetMap returned a service exception or invalid PNG; check the advertised layer and style')
        try:
            with Image.open(BytesIO(data)) as image:
                if image.format != 'PNG' or image.size != (256, 256):
                    raise ValueError()
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise SourceError('WMS must return a valid 256 by 256 PNG tile') from None
        if 'EPSG:3857' not in resource.crs:
            # XYZ clients consume Web Mercator pixels. Reproject geographic WMS
            # images here rather than assigning a geographic image to a 3857 tile.
            import numpy as np
            from rasterio.transform import from_bounds
            from rasterio.warp import reproject, Resampling
            params = dict(parse_qsl(urlsplit(url).query))
            bounds = [float(v) for v in params['BBOX'].split(',')]
            if resource.wms_version == '1.3.0' and params.get('CRS') == 'EPSG:4326':
                bounds = [bounds[1], bounds[0], bounds[3], bounds[2]]
            source = np.asarray(Image.open(BytesIO(data)).convert('RGBA')).transpose(2, 0, 1)
            target = np.zeros_like(source)
            size = 20037508.342789244
            step = 2 * size / (2 ** request.z)
            projected = (-size + request.x * step, size - (request.y + 1) * step,
                         -size + (request.x + 1) * step, size - request.y * step)
            reproject(source, target, src_transform=from_bounds(*bounds, 256, 256), src_crs='EPSG:4326',
                      dst_transform=from_bounds(*projected, 256, 256), dst_crs='EPSG:3857',
                      resampling=Resampling.bilinear)
            output = BytesIO()
            Image.fromarray(target.transpose(1, 2, 0)).save(output, format='PNG')
            return output.getvalue()
        return data


def tile_url(resource, request, *, endpoint=None):
    if request.version != resource.version:
        raise ToolError('WMS resource version changed', 409)
    if request.style and request.style not in resource.styles:
        raise ToolError('WMS style is not advertised for this layer', 422)
    count = 2 ** request.z
    if request.x >= count or request.y >= count:
        raise ToolError('WMS tile coordinates are outside the zoom grid', 422)
    crs = next((code for code in ('EPSG:3857', 'CRS:84', 'EPSG:4326') if code in resource.crs), None)
    if crs is None:
        raise ToolError('WMS layer has no supported map CRS', 422)
    size = 20037508.342789244
    step = 2 * size / count
    bounds = [-size + request.x * step, size - (request.y + 1) * step, -size + (request.x + 1) * step, size - request.y * step]
    if crs != 'EPSG:3857':
        def latitude(y):
            return math.degrees(math.atan(math.sinh(y / 6378137)))
        bounds = [math.degrees(bounds[0] / 6378137), latitude(bounds[1]), math.degrees(bounds[2] / 6378137), latitude(bounds[3])]
        if crs == 'EPSG:4326' and resource.wms_version == '1.3.0':
            bounds = [bounds[1], bounds[0], bounds[3], bounds[2]]
    params = {'SERVICE': 'WMS', 'REQUEST': 'GetMap', 'VERSION': resource.wms_version, 'LAYERS': resource.layer_name,
              'STYLES': request.style, 'FORMAT': 'image/png', 'TRANSPARENT': 'TRUE', 'WIDTH': 256, 'HEIGHT': 256,
              'CRS' if resource.wms_version == '1.3.0' else 'SRS': crs, 'BBOX': ','.join(format(v, '.15g') for v in bounds)}
    # Always the connected endpoint, never an advertised OnlineResource URL.
    return (endpoint if endpoint is not None else normalize_endpoint(resource.endpoint)) + '?' + urlencode(params)


def init_wms(repo):
    with repo.store._connect() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS gis_wms_connections(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS gis_wms_resources(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,connection_id TEXT NOT NULL,record TEXT NOT NULL);''')


def get_connection(repo, project_id, connection_id, connection=None):
    def read(c):
        row = c.execute('SELECT record FROM gis_wms_connections WHERE id=? AND project_id=?', (connection_id, project_id)).fetchone()
        if not row:
            raise ToolError('WMS connection not found in this project', 404)
        return WmsConnection.model_validate_json(row[0])
    if connection is not None:
        return read(connection)
    with repo.store._connect() as c:
        return read(c)


def get_wms_resource(repo, resource_id, project_id=None):
    with repo.store._connect() as c:
        row = c.execute('SELECT project_id,connection_id,record FROM gis_wms_resources WHERE id=?', (resource_id,)).fetchone()
        if not row or (project_id is not None and row[0] != project_id):
            raise ToolError('WMS resource not found in this project', 404)
        get_connection(repo, row[0], row[1], c)
        resource = WmsResource.model_validate_json(row[2])
        connection = get_connection(repo, row[0], row[1], c)
        if resource.connection_id != connection.id or resource.endpoint != connection.endpoint or resource.wms_version != connection.version:
            raise ToolError('WMS resource connection metadata is inconsistent', 409)
        return resource


def wms_availability(repo, resource_id, project_id=None):
    resource = get_wms_resource(repo, resource_id, project_id)
    with repo.store._connect() as c:
        row = c.execute('SELECT project_id FROM gis_wms_resources WHERE id=?', (resource_id,)).fetchone()
        connection = get_connection(repo, row[0], resource.connection_id, c)
    active=connection.active
    if connection.managed:
        from .geoserver.manager import manager_for
        active=active and bool(connection.management_connection_id) and manager_for(repo.store).connected(connection.management_connection_id)
        if active and resource.layer_name not in {layer.name for layer in connection.layers}:
            return {'available':False,'connection_revision':connection.revision,'reason':'GeoServer图层已下架或不在服务目录','status':'missing','managed':True}
    return {'available': active, 'connection_revision': connection.revision,
            'managed':connection.managed,
            'reason': None if active else 'GeoServer管理连接需重新认证' if connection.managed else 'WMS connection is disconnected',
            'status': 'ready' if active else 'disconnected'}


def get_wms_connector():
    return WmsConnector()
