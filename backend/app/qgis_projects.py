"""License-free QGIS (.qgs/.qgz) and portable bundle import without host filesystem reads."""

from __future__ import annotations

import base64
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import tempfile
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import uuid4
from xml.etree import ElementTree
import zipfile
import zlib

from pydantic import Field

from . import file_resources
from .file_api import FileUpload
from .large_rasters import MAX_UPLOAD_BYTES, describe_path as describe_large_tiff
from .projection_api import projection_info
from .project_packages import CHUNK_BYTES, _receipt
from .raster_display import validate_display
from .registry import ToolError
from .schemas import StrictModel
from .source_support import SourceError
from .sources import checked_url
from .vector_style import validate_classification
from .wms import WmsConnection, WmsLayer, WmsResource
from .workspace_models import (
    LayerRecord,
    LayerStyle,
    LegacySource,
    MapView,
    ProjectCreate,
    ProjectRecord,
    RasterDisplay,
    ResourceRef,
    VectorClassification,
    WmsDisplay,
)
from .workspace_store import canonical, now, version

MAX_QGS_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 2048
MAX_LAYERS = 100
MAX_WMS_CONNECTIONS = 20
MAX_BUNDLE_UNCOMPRESSED = 2 * 1024 * 1024 * 1024

SHAPEFILE_EXTS = {'.shp', '.shx', '.dbf', '.prj', '.cpg', '.qix', '.sbn', '.sbx', '.qpj'}
SINGLE_VECTOR_EXTS = {'.geojson', '.json', '.gpkg', '.fgb', '.kml', '.gml', '.gpx'}
RASTER_EXTS = {'.tif', '.tiff', '.img', '.jp2', '.dem', '.asc'}
ALLOWED_WMS_QUERY_KEYS = {
    'service', 'version', 'request', 'layers', 'styles',
    'format', 'transparent', 'srs', 'crs', 'bbox', 'width', 'height',
}
UNSUPPORTED_RENDERER_LABELS = {
    'categorizedSymbol': '分类符号',
    'RuleRenderer': '规则符号',
    'Heatmap': '热力图',
    'pointCluster': '点聚合',
    'pointDisplacement': '点位移',
    'mergedFeatureRenderer': '合并要素',
}
_SECRET_KV_RE = re.compile(r'(?i)\b(password|passwd|pwd|token|key|secret|authcfg)\s*=\s*([^\s|&;\'\"]+)')


class QgisImport(StrictModel):
    request_key: str = Field(pattern=r'^[A-Za-z0-9-]{1,128}$')
    xml: str = Field(min_length=1, max_length=MAX_QGS_BYTES)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    filename: str = Field(default='project.qgs', min_length=1, max_length=200)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _float_or(text: str | None, default: float) -> float:
    if text is None:
        return default
    try:
        value = float(text.strip())
        return value if math.isfinite(value) else default
    except (ValueError, TypeError):
        return default


def _int_or(text: str | None, default: int) -> int:
    if text is None:
        return default
    try:
        return int(float(text.strip()))
    except (ValueError, TypeError):
        return default


def _strip_qgis_suffix(filename: str) -> str:
    stem = Path(filename.replace('\\', '/')).name
    for ext in ('.qgs', '.qgz', '.zip'):
        if stem.lower().endswith(ext) and len(stem) > len(ext):
            stem = stem[:-len(ext)]
    return stem.strip()


def _project_name(root: ElementTree.Element, explicit_name: str | None, filename: str) -> str:
    candidates = [
        explicit_name,
        root.findtext('./title'),
        root.findtext('./projectMetadata/title'),
        root.attrib.get('projectname'),
        _strip_qgis_suffix(filename),
        'QGIS 工程',
    ]
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return ProjectCreate(name=candidate.strip()[:200]).name
    return 'QGIS 工程'


def _parse_qgs_xml(blob: bytes) -> ElementTree.Element:
    if len(blob) > MAX_QGS_BYTES:
        raise ToolError('QGIS 工程 XML 超过 8 MiB', 413)
    upper = blob.replace(b'\x00', b'').upper()
    if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ToolError('QGIS 工程 XML 不支持 DOCTYPE 或实体声明', 422)
    try:
        text = blob.decode('utf-8-sig')
        root = ElementTree.fromstring(text)
    except (UnicodeDecodeError, ElementTree.ParseError):
        raise ToolError('QGIS 工程 XML 解析失败，请确认是有效的 .qgs 文件', 422) from None
    local = root.tag.split('}')[-1]
    if local != 'qgis':
        raise ToolError('不是有效的 QGIS 工程文件（根节点必须为 <qgis>）', 422)
    return root


def _parse_crs(root: ElementTree.Element, warnings: list[str]) -> str:
    for query in ('./projectCrs/spatialrefsys/authid', './mapcanvas/destinationsrs/spatialrefsys/authid'):
        authid = (root.findtext(query) or '').strip()
        if not authid:
            continue
        try:
            return projection_info(authid)['code']
        except ValueError:
            warnings.append(f'QGIS 工程坐标系 {authid} 暂不支持显示，已回退为 EPSG:3857。')
            return 'EPSG:3857'
    return 'EPSG:3857'


def _canvas_srs(canvas: ElementTree.Element, fallback_crs: str) -> str:
    srs = canvas.find('./destinationsrs/spatialrefsys')
    if srs is not None:
        for tag in ('authid', 'wkt', 'proj4'):
            text = (srs.findtext(tag) or '').strip()
            if text:
                return text
    return fallback_crs or 'EPSG:4326'


def _parse_extent(root: ElementTree.Element, crs_code: str) -> tuple[tuple[float, float], float]:
    from pyproj import CRS
    from rasterio.warp import transform_bounds

    canvas = root.find('./mapcanvas[@name="theMapCanvas"]')
    if canvas is None:
        canvas = root.find('./mapcanvas')
    if canvas is None:
        return (104.07, 30.67), 9.0
    extent = canvas.find('./extent')
    if extent is None:
        return (104.07, 30.67), 9.0
    try:
        xmin = float((extent.findtext('xmin') or '').strip())
        ymin = float((extent.findtext('ymin') or '').strip())
        xmax = float((extent.findtext('xmax') or '').strip())
        ymax = float((extent.findtext('ymax') or '').strip())
        if not all(math.isfinite(v) for v in (xmin, ymin, xmax, ymax)) or xmin >= xmax or ymin >= ymax:
            return (104.07, 30.67), 9.0
        src = CRS.from_user_input(_canvas_srs(canvas, crs_code))
        west, south, east, north = transform_bounds(src, 'EPSG:4326', xmin, ymin, xmax, ymax, densify_pts=21)
        if not all(math.isfinite(v) for v in (west, south, east, north)):
            return (104.07, 30.67), 9.0
        west, east = _clamp(west, -180.0, 180.0), _clamp(east, -180.0, 180.0)
        south, north = _clamp(south, -85.0, 85.0), _clamp(north, -85.0, 85.0)
        if west >= east or south >= north:
            return (104.07, 30.67), 9.0
        lon = round((west + east) / 2.0, 6)
        lat = round((south + north) / 2.0, 6)
        span = max(east - west, (north - south) / max(math.cos(math.radians(lat)), 0.1), 1e-5)
        zoom = round(_clamp(math.log2(360.0 / span), 0.0, 20.0), 2)
        return (lon, lat), zoom
    except Exception:
        return (104.07, 30.67), 9.0


def _collect_tree_layers(root: ElementTree.Element, warnings: list[str]) -> list[tuple[ElementTree.Element, str, bool]]:
    by_id: dict[str, ElementTree.Element] = {}
    ordered_nodes: list[ElementTree.Element] = []
    for ml in root.findall('./projectlayers/maplayer'):
        lid = (ml.findtext('id') or '').strip()
        ordered_nodes.append(ml)
        if lid and lid not in by_id:
            by_id[lid] = ml

    tree_root = root.find('./layer-tree-group')
    if tree_root is None:
        return [
            (ml, (ml.findtext('layername') or 'QGIS 图层').strip()[:200] or 'QGIS 图层', True)
            for ml in ordered_nodes
        ]

    has_groups = False
    collected: list[tuple[str, str, bool]] = []
    seen: set[str] = set()

    def walk(group: ElementTree.Element, parent_visible: bool, depth: int) -> None:
        nonlocal has_groups
        if depth > 0:
            has_groups = True
        for child in group:
            if child.tag == 'layer-tree-group':
                group_visible = parent_visible and child.attrib.get('checked', 'Qt::Checked') != 'Qt::Unchecked'
                walk(child, group_visible, depth + 1)
            elif child.tag == 'layer-tree-layer':
                lid = (child.attrib.get('id') or '').strip()
                if not lid or lid in seen or lid not in by_id:
                    continue
                seen.add(lid)
                visible = parent_visible and child.attrib.get('checked', 'Qt::Checked') != 'Qt::Unchecked'
                name = (child.attrib.get('name') or by_id[lid].findtext('layername') or 'QGIS 图层').strip()[:200]
                collected.append((lid, name or 'QGIS 图层', visible))

    walk(tree_root, True, 0)

    custom_order = tree_root.find('./custom-order')
    if custom_order is not None and custom_order.attrib.get('enabled') == '1' and collected:
        order_ids = [(item.text or '').strip() for item in custom_order.findall('./item') if (item.text or '').strip()]
        rank = {lid: idx for idx, lid in enumerate(order_ids)}
        collected.sort(key=lambda item: (0, rank[item[0]]) if item[0] in rank else (1, 0))

    for lid, ml in by_id.items():
        if lid not in seen:
            name = (ml.findtext('layername') or 'QGIS 图层').strip()[:200] or 'QGIS 图层'
            collected.append((lid, name, True))

    if has_groups:
        warnings.append('QGIS 图层分组已按显示顺序展平，组可见性已合并到子图层。')

    return [(by_id[lid], name, visible) for lid, name, visible in collected]


def _parse_qgis_color(raw: str | None, default: str = '#c98a45') -> tuple[str, float]:
    if not raw or not isinstance(raw, str):
        return default, 1.0
    text = raw.strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', text):
        return text.lower(), 1.0
    if re.fullmatch(r'#[0-9a-fA-F]{8}', text):
        alpha = int(text[1:3], 16) / 255.0
        return '#' + text[3:].lower(), alpha
    parts = [part.strip() for part in text.split(',')]
    if len(parts) >= 3:
        try:
            r = max(0, min(255, int(float(parts[0]))))
            g = max(0, min(255, int(float(parts[1]))))
            b = max(0, min(255, int(float(parts[2]))))
            alpha = 1.0
            if len(parts) >= 4 and not parts[3].startswith('rgb:'):
                raw_a = float(parts[3])
                alpha = raw_a if raw_a <= 1.0 and '.' in parts[3] else raw_a / 255.0
                alpha = _clamp(alpha, 0.0, 1.0)
            return f'#{r:02x}{g:02x}{b:02x}', alpha
        except (ValueError, TypeError):
            pass
    return default, 1.0


def _symbol_props(symbol_elem: ElementTree.Element | None) -> tuple[dict[str, str], float, str]:
    if symbol_elem is None:
        return {}, 1.0, ''
    props: dict[str, str] = {}
    sym_alpha = _clamp(_float_or(symbol_elem.attrib.get('alpha'), 1.0), 0.0, 1.0)
    sym_type = (symbol_elem.attrib.get('type') or '').lower()
    layer = symbol_elem.find('./layer')
    if layer is not None:
        for prop in layer.findall('./prop'):
            key = (prop.attrib.get('k') or '').strip()
            if key:
                props[key] = prop.attrib.get('v', '')
        for option in layer.findall('.//Option'):
            key = (option.attrib.get('name') or '').strip()
            if key and 'value' in option.attrib:
                props[key] = option.attrib['value']
    return props, sym_alpha, sym_type


def _style_from_symbol(symbol_elem: ElementTree.Element | None, layer_opacity: float) -> LayerStyle:
    props, sym_alpha, sym_type = _symbol_props(symbol_elem)
    fill_raw = props.get('color') or props.get('line_color')
    color, col_alpha = _parse_qgis_color(fill_raw, '#4a90d9')
    outline, _ = _parse_qgis_color(props.get('outline_color') or props.get('color'), '#e2c8a8')
    line_color, _ = _parse_qgis_color(props.get('line_color') or props.get('color'), color)
    point_color = color
    size_val = _clamp(_float_or(props.get('size'), 5.0), 1.0, 30.0)
    width_raw = props.get('outline_width') or props.get('line_width') or '1.2'
    width_val = _clamp(_float_or(width_raw, 1.2), 0.0, 20.0)
    if sym_type == 'line':
        color = line_color
    opacity = round(_clamp(layer_opacity * sym_alpha * col_alpha, 0.0, 1.0), 3)
    return LayerStyle(
        color=color,
        outline=outline,
        line_color=line_color,
        point_color=point_color,
        point_radius=size_val,
        width=width_val,
        opacity=opacity,
    )


def _ramp_to_vector_palette(ramp_elem: ElementTree.Element | None) -> str:
    if ramp_elem is None:
        return 'blues'
    tokens = [ramp_elem.attrib.get('name', '')]
    for elem in ramp_elem.iter():
        tokens.extend(elem.attrib.values())
    joined = ' '.join(tokens).casefold()
    if any(word in joined for word in ('viridis', 'plasma', 'magma', 'inferno')):
        return 'viridis'
    if any(word in joined for word in ('red', 'orange', 'warm', 'ylor', 'heat', 'autumn', '215,25,28', '253,174,97')):
        return 'warm'
    return 'blues'


def _ramp_to_raster_palette(ramp_elem: ElementTree.Element | None) -> str:
    if ramp_elem is None:
        return 'viridis'
    tokens = [ramp_elem.attrib.get('name', '')]
    for elem in ramp_elem.iter():
        tokens.extend(elem.attrib.values())
    joined = ' '.join(tokens).casefold()
    if any(word in joined for word in ('terrain', 'topo', 'elevation', 'dem')):
        return 'terrain'
    if any(word in joined for word in ('rdbu', 'bluered', 'blue-red', 'coolwarm', 'bwr')):
        return 'blue-red'
    if any(word in joined for word in ('heat', 'reds', 'orrd', 'ylor', 'hot')):
        return 'heat'
    if any(word in joined for word in ('gray', 'grey', 'greys')):
        return 'gray'
    return 'viridis'


def _parse_vector_style(maplayer: ElementTree.Element, layer_name: str, warnings: list[str]) -> LayerStyle:
    layer_opacity = _clamp(_float_or(maplayer.findtext('./layerOpacity'), 1.0), 0.0, 1.0)
    renderer = maplayer.find('./renderer-v2')
    if renderer is None:
        return LayerStyle(opacity=round(layer_opacity, 3))
    rtype = (renderer.attrib.get('type') or 'singleSymbol').strip()
    symbols = {
        sym.attrib.get('name'): sym
        for sym in renderer.findall('./symbols/symbol')
        if sym.attrib.get('name') is not None
    }
    first_sym = next(iter(symbols.values()), None)
    base = _style_from_symbol(first_sym, layer_opacity)

    if rtype == 'singleSymbol':
        return base

    if rtype == 'graduatedSymbol':
        field = (renderer.attrib.get('attr') or '').strip()
        if not field or len(field) > 200:
            warnings.append(f'图层“{layer_name}”的分级符号缺少有效字段，已简化为单色样式。')
            return base
        ranges = renderer.findall('./ranges/range')
        classes = max(2, min(9, len(ranges) if len(ranges) >= 2 else 5))
        method_elem = renderer.find('./classificationMethod')
        method_id = (method_elem.attrib.get('id') if method_elem is not None else '') or ''
        grad_mode = (renderer.attrib.get('graduatedMethod') or '').strip()
        mode_elem = renderer.find('./mode')
        mode_val = (mode_elem.text or '').strip() if mode_elem is not None else ''
        method = 'quantile' if (
            'quantile' in method_id.casefold()
            or 'quantile' in grad_mode.casefold()
            or mode_val == '1'
        ) else 'equal_interval'
        if method_id and 'quantile' not in method_id.casefold() and 'equal' not in method_id.casefold():
            warnings.append(f'图层“{layer_name}”的分级方法“{method_id}”已近似映射为等间距分级。')
        ramp = renderer.find('./colorramp')
        palette = _ramp_to_vector_palette(ramp)
        range_sym = None
        if ranges and ranges[0].attrib.get('symbol') in symbols:
            range_sym = symbols[ranges[0].attrib.get('symbol')]
        if range_sym is not None:
            base = _style_from_symbol(range_sym, layer_opacity)
        base.classification = VectorClassification(field=field, method=method, classes=classes, palette=palette)
        return base

    label = UNSUPPORTED_RENDERER_LABELS.get(rtype, rtype)
    warnings.append(f'图层“{layer_name}”使用{label}样式，已简化为单色渲染。')
    return base


def _parse_raster_style(maplayer: ElementTree.Element, layer_name: str, warnings: list[str]) -> LayerStyle:
    layer_opacity = _clamp(_float_or(maplayer.findtext('./layerOpacity'), 1.0), 0.0, 1.0)
    rr = maplayer.find('./pipe/rasterrenderer')
    if rr is None:
        return LayerStyle(opacity=round(layer_opacity, 3), raster=RasterDisplay())
    rr_opacity = _clamp(_float_or(rr.attrib.get('opacity'), 1.0), 0.0, 1.0)
    opacity = round(_clamp(layer_opacity * rr_opacity, 0.0, 1.0), 3)
    rtype = (rr.attrib.get('type') or 'singlebandgray').strip()

    if rtype == 'multibandcolor':
        red = max(1, min(16, _int_or(rr.attrib.get('redBand'), 1)))
        green = max(1, min(16, _int_or(rr.attrib.get('greenBand'), 2)))
        blue = max(1, min(16, _int_or(rr.attrib.get('blueBand'), 3)))
        return LayerStyle(opacity=opacity, raster=RasterDisplay(mode='rgb', red=red, green=green, blue=blue))

    if rtype == 'singlebandpseudocolor':
        band = max(1, min(16, _int_or(rr.attrib.get('band'), 1)))
        cmin = _float_or(rr.attrib.get('classificationMin'), float('nan'))
        cmax = _float_or(rr.attrib.get('classificationMax'), float('nan'))
        shader = rr.find('./rastershader/colorrampshader')
        ramp = shader.find('./colorramp') if shader is not None else rr.find('./colorramp')
        if shader is not None and not math.isfinite(cmin):
            cmin = _float_or(shader.attrib.get('minimumValue'), float('nan'))
            cmax = _float_or(shader.attrib.get('maximumValue'), float('nan'))
        palette = _ramp_to_raster_palette(ramp if ramp is not None else shader)
        if math.isfinite(cmin) and math.isfinite(cmax) and cmin < cmax:
            raster_disp = RasterDisplay(mode='single', band=band, palette=palette, stretch='manual', minimum=cmin, maximum=cmax)
        else:
            raster_disp = RasterDisplay(mode='single', band=band, palette=palette, stretch='minmax')
        return LayerStyle(opacity=opacity, raster=raster_disp)

    if rtype == 'paletted':
        band = max(1, min(16, _int_or(rr.attrib.get('band'), 1)))
        warnings.append(f'栅格图层“{layer_name}”的离散调色板已近似映射为渐变色带。')
        return LayerStyle(opacity=opacity, raster=RasterDisplay(mode='single', band=band, palette='viridis'))

    band = max(1, min(16, _int_or(rr.attrib.get('grayBand') or rr.attrib.get('band'), 1)))
    ce = rr.find('./contrastEnhancement')
    cmin = _float_or(ce.findtext('./minValue') if ce is not None else None, float('nan'))
    cmax = _float_or(ce.findtext('./maxValue') if ce is not None else None, float('nan'))
    if math.isfinite(cmin) and math.isfinite(cmax) and cmin < cmax:
        raster_disp = RasterDisplay(mode='single', band=band, palette='gray', stretch='manual', minimum=cmin, maximum=cmax)
    else:
        raster_disp = RasterDisplay(mode='single', band=band, palette='gray', stretch='minmax')
    return LayerStyle(opacity=opacity, raster=raster_disp)


def _sanitize_source_text(text: str) -> str:
    cleaned = _SECRET_KV_RE.sub(lambda m: m.group(1) + '=***', text or '')
    cleaned = re.sub(r'([a-zA-Z][a-zA-Z0-9+.-]*://)([^/\s:@]+):([^/\s:@]+)@', r'\1***:***@', cleaned)
    return ''.join(ch for ch in cleaned if ord(ch) >= 32)[:4096]


def _split_ogr_datasource(raw: str) -> tuple[str, str | None, str | None]:
    parts = [part for part in (raw or '').split('|') if part]
    if not parts:
        return '', None, None
    path = parts[0].strip()
    if path.lower().startswith('file://'):
        path = path[7:]
    layer_name = None
    subset = None
    for part in parts[1:]:
        if part.startswith('layername='):
            layer_name = part[len('layername='):].strip() or None
        elif part.startswith('subset='):
            subset = part[len('subset='):].strip() or None
    return path, layer_name, subset


def _detect_xyz_basemap(url: str) -> str | None:
    lower = url.lower()
    if 'openstreetmap.org' in lower:
        return 'osm'
    if 'world_imagery' in lower or ('arcgisonline.com' in lower and 'imagery' in lower) or (
        'google.com' in lower and ('lyrs=s' in lower or 'lyrs=y' in lower)
    ):
        return 'satellite'
    return None


def _parse_wms_datasource(
    raw: str,
    layer_name: str,
    wms_connections: dict[tuple[str, str], WmsConnection],
    project_id: str,
    warnings: list[str],
) -> tuple[WmsConnection | None, WmsResource | None, str, str | None]:
    kv = dict(parse_qsl(raw, keep_blank_values=True))
    url = (kv.get('url') or '').strip()
    selected_layer = (kv.get('layers') or '').strip()
    selected_style = (kv.get('styles') or '').strip()
    version_val = (kv.get('version') or '1.3.0').strip()
    crs_val = (kv.get('crs') or 'EPSG:3857').strip() or 'EPSG:3857'

    if kv.get('username') or kv.get('password') or kv.get('authcfg'):
        warnings.append(f'WMS 图层“{layer_name}”含认证信息，未保留凭据；请在 WMS 面板中重新连接。')
        return None, None, _sanitize_source_text(url or raw) or 'wms', selected_layer or None

    if not url:
        warnings.append(f'WMS 图层“{layer_name}”缺少有效服务地址，需要重新配置。')
        return None, None, _sanitize_source_text(raw) or 'wms', selected_layer or None

    parsed = urlsplit(url)
    url_params = {k.lower(): v for k, v in parse_qsl(parsed.query, keep_blank_values=True)}
    if set(url_params) - ALLOWED_WMS_QUERY_KEYS or parsed.username or parsed.password:
        warnings.append(f'WMS 图层“{layer_name}”包含额外查询参数或凭据，出于安全原因未自动连接。')
        clean_ep = urlunsplit((parsed.scheme or 'https', parsed.hostname or '', parsed.path, '', ''))
        return None, None, _sanitize_source_text(clean_ep) or 'wms', selected_layer or None

    endpoint = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', ''))
    try:
        checked_url(endpoint, endpoint=True, hosts={parsed.hostname})
    except SourceError:
        warnings.append(f'WMS 图层“{layer_name}”地址不是无凭据公共 HTTPS 服务，需手动重新绑定。')
        return None, None, _sanitize_source_text(endpoint or url) or 'wms', selected_layer or None

    if not selected_layer:
        selected_layer = (url_params.get('layers') or '').strip()
    if not selected_layer or ',' in selected_layer or len(selected_layer) > 500:
        warnings.append(f'WMS 图层“{layer_name}”缺少单一图层名称，需在 WMS 面板选择图层。')
        return None, None, endpoint, selected_layer or None

    if version_val not in ('1.1.1', '1.3.0'):
        version_val = '1.3.0'

    identity = (endpoint, version_val)
    if identity not in wms_connections:
        if len(wms_connections) >= MAX_WMS_CONNECTIONS:
            raise ToolError('QGIS 工程包含超过 20 个 WMS 连接', 413)
        wms_connections[identity] = WmsConnection(
            id=str(uuid4()),
            project_id=project_id,
            name=f'QGIS WMS ({parsed.hostname})',
            endpoint=endpoint,
            version=version_val,
            created_at=now(),
            active=False,
            layers=[],
            managed=False,
        )
    conn = wms_connections[identity]
    layer_meta = WmsLayer(
        name=selected_layer,
        title=layer_name[:500],
        crs=[crs_val] if crs_val in ('EPSG:3857', 'CRS:84', 'EPSG:4326') else ['EPSG:3857'],
        styles=[selected_style] if selected_style else [],
    )
    if not any(item.name == layer_meta.name for item in conn.layers):
        conn.layers.append(layer_meta)

    descriptor = WmsResource(
        id=str(uuid4()),
        name=layer_name,
        version='pending',
        created_at=now(),
        connection_id=conn.id,
        endpoint=endpoint,
        wms_version=version_val,
        layer_name=selected_layer,
        title=layer_meta.title,
        crs=layer_meta.crs,
        styles=layer_meta.styles,
        provenance={'qgis_import': True},
    )
    descriptor.version = 'sha256:' + version(
        descriptor.model_dump(mode='json', exclude={'id', 'name', 'version', 'created_at', 'connection_id', 'provenance'})
    )
    return conn, descriptor, endpoint, selected_layer


def _layer_epsg(maplayer: ElementTree.Element) -> str | None:
    authid = (maplayer.findtext('./srs/spatialrefsys/authid') or '').strip()
    if re.fullmatch(r'EPSG:[0-9]{4,6}', authid):
        try:
            projection_info(authid)
            return authid
        except ValueError:
            return None
    return None


def _resolve_zip_relative(
    raw_path: str,
    project_dir: PurePosixPath,
    exact_map: dict[str, zipfile.ZipInfo],
    folded_map: dict[str, zipfile.ZipInfo],
    dir_prefixes: set[str],
) -> tuple[str | None, str | None]:
    """Return ('file'|'gdb_dir'|None, normalized_zip_key)."""
    text = (raw_path or '').strip()
    if not text or text.startswith(('/', '\\')) or text.startswith('/vsi') or re.match(r'^[A-Za-z]:', text) or '://' in text:
        return None, None
    posix_text = text.replace('\\', '/')
    base = posix_text if project_dir == PurePosixPath('.') else f'{project_dir.as_posix()}/{posix_text}'
    normalized = posixpath.normpath(base)
    if normalized in ('.', '') or normalized == '..' or normalized.startswith('../') or normalized.startswith('/'):
        return None, None
    if normalized in exact_map:
        return 'file', normalized
    if normalized.casefold() in folded_map:
        return 'file', folded_map[normalized.casefold()].filename
    lower_dir = normalized.rstrip('/').casefold()
    if lower_dir.endswith('.gdb') and lower_dir in dir_prefixes:
        return 'gdb_dir', normalized.rstrip('/')
    return None, None


def _pack_zip_dir(archive: zipfile.ZipFile, member_map: dict[str, zipfile.ZipInfo], prefix_folded: str) -> bytes | None:
    entries = [
        info for name, info in member_map.items()
        if not info.is_dir() and name.casefold().startswith(prefix_folded + '/') and '/' not in name[len(prefix_folded) + 1:]
    ]
    if not entries or len(entries) > 512:
        return None
    if sum(item.file_size for item in entries) > file_resources.MAX_FILE_BYTES:
        return None
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as out_zip:
        for item in sorted(entries, key=lambda info: PurePosixPath(info.filename).name.casefold()):
            leaf = PurePosixPath(item.filename).name
            out_zip.writestr(zipfile.ZipInfo(leaf, date_time=(1980, 1, 1, 0, 0, 0)), archive.read(item))
    blob = output.getvalue()
    return blob if len(blob) <= file_resources.MAX_FILE_BYTES else None


def _pack_shapefile_zip(
    archive: zipfile.ZipFile,
    member_map: dict[str, zipfile.ZipInfo],
    shp_info: zipfile.ZipInfo,
) -> bytes | None:
    shp_path = PurePosixPath(shp_info.filename)
    parent = shp_path.parent
    stem_folded = shp_path.stem.casefold()
    siblings = []
    for item in member_map.values():
        if item.is_dir():
            continue
        p = PurePosixPath(item.filename)
        if p.parent == parent and p.stem.casefold() == stem_folded and p.suffix.lower() in SHAPEFILE_EXTS:
            siblings.append(item)
    if not siblings or len(siblings) > 16 or sum(s.file_size for s in siblings) > file_resources.MAX_FILE_BYTES:
        return None
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as out_zip:
        for item in sorted(siblings, key=lambda info: PurePosixPath(info.filename).name.casefold()):
            leaf = PurePosixPath(item.filename).name
            out_zip.writestr(zipfile.ZipInfo(leaf, date_time=(1980, 1, 1, 0, 0, 0)), archive.read(item))
    blob = output.getvalue()
    return blob if len(blob) <= file_resources.MAX_FILE_BYTES else None


def _import_bundled_dataset_or_raster(
    *,
    kind: str,
    layer_name: str,
    sublayer: str | None,
    layer_epsg: str | None,
    target_type: str,
    zip_key: str,
    archive: zipfile.ZipFile,
    exact_map: dict[str, zipfile.ZipInfo],
    scratch_dir: Path,
    warnings: list[str],
):
    if kind == 'vector':
        if target_type == 'gdb_dir':
            blob = _pack_zip_dir(archive, exact_map, zip_key.casefold())
            if blob is None:
                warnings.append(f'矢量图层“{layer_name}”打包 FGDB 超过限制或无效，保留为待重新绑定图层。')
                return None
            filename = PurePosixPath(zip_key).name + '.zip'
            if not filename.lower().endswith('.gdb.zip'):
                filename = PurePosixPath(zip_key).stem + '.gdb.zip'
        else:
            info = exact_map[zip_key]
            ext = PurePosixPath(zip_key).suffix.lower()
            if ext == '.shp':
                blob = _pack_shapefile_zip(archive, exact_map, info)
                if blob is None:
                    warnings.append(f'Shapefile 图层“{layer_name}”缺少配套文件或超过 16 MiB，保留为待重新绑定图层。')
                    return None
                filename = PurePosixPath(zip_key).stem + '.zip'
            elif ext in SINGLE_VECTOR_EXTS:
                if info.file_size > file_resources.MAX_FILE_BYTES:
                    warnings.append(f'矢量图层“{layer_name}”超过 16 MiB 单次归一化限制，保留为待重新绑定图层。')
                    return None
                blob = archive.read(info)
                filename = PurePosixPath(zip_key).name
            else:
                warnings.append(f'矢量图层“{layer_name}”格式“{ext}”暂不支持包内自动导入，保留为待重新绑定图层。')
                return None

        def run_normalize(crs_override: str | None):
            req = FileUpload(
                filename=filename,
                content_base64=base64.b64encode(blob).decode('ascii'),
                name=layer_name[:200],
                layer=sublayer[:200] if sublayer and PurePosixPath(filename).suffix.lower() in {'.gpkg', '.zip', '.kml', '.gml', '.gpx'} else None,
                source_crs=crs_override,
            )
            return file_resources.normalize_upload(req)

        try:
            return run_normalize(None)
        except ToolError as error:
            if 'file has no CRS' in str(error) and layer_epsg:
                try:
                    res = run_normalize(layer_epsg)
                    warnings.append(f'矢量图层“{layer_name}”源文件未内嵌坐标系，已按 QGIS 工程声明赋予 {layer_epsg}。')
                    return res
                except ToolError as retry_error:
                    warnings.append(f'矢量图层“{layer_name}”自动导入失败（{retry_error}），保留为待重新绑定图层。')
                    return None
            warnings.append(f'矢量图层“{layer_name}”自动导入失败（{error}），保留为待重新绑定图层。')
            return None

    # Raster resource inside bundle ZIP.
    info = exact_map[zip_key]
    ext = PurePosixPath(zip_key).suffix.lower()
    if ext not in RASTER_EXTS:
        warnings.append(f'栅格图层“{layer_name}”格式“{ext}”暂不支持包内自动导入，保留为待重新绑定图层。')
        return None
    if info.file_size > MAX_UPLOAD_BYTES:
        warnings.append(f'栅格图层“{layer_name}”超过 1 GiB 限制，保留为待重新绑定图层。')
        return None

    if info.file_size <= file_resources.MAX_FILE_BYTES:
        blob = archive.read(info)
        filename = PurePosixPath(zip_key).name

        def run_small_raster(crs_override: str | None):
            req = FileUpload(
                filename=filename,
                content_base64=base64.b64encode(blob).decode('ascii'),
                name=layer_name[:200],
                source_crs=crs_override,
            )
            return file_resources.normalize_upload(req)

        try:
            return run_small_raster(None)
        except ToolError as error:
            if 'file has no CRS' in str(error) and layer_epsg:
                try:
                    res = run_small_raster(layer_epsg)
                    warnings.append(f'栅格图层“{layer_name}”源文件未内嵌坐标系，已按 QGIS 工程声明赋予 {layer_epsg}。')
                    return res
                except ToolError as retry_error:
                    if retry_error.status_code != 413 or ext not in {'.tif', '.tiff'}:
                        warnings.append(f'栅格图层“{layer_name}”自动导入失败（{retry_error}），保留为待重新绑定图层。')
                        return None
            elif error.status_code != 413 or ext not in {'.tif', '.tiff'}:
                warnings.append(f'栅格图层“{layer_name}”自动导入失败（{error}），保留为待重新绑定图层。')
                return None

    if ext not in {'.tif', '.tiff'}:
        warnings.append(f'栅格图层“{layer_name}”超过 16 MiB，保留为待重新绑定图层。')
        return None

    # Managed TIFF path (>16 MiB or large pixel count, <=1 GiB)
    staged_path = scratch_dir / f'{uuid4().hex}.tif'
    digest = hashlib.sha256()
    size = 0
    with archive.open(info) as source, staged_path.open('wb') as output:
        while chunk := source.read(CHUNK_BYTES):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise ToolError('包内 TIFF 文件超过 1 GiB 限制', 413)
            digest.update(chunk)
            output.write(chunk)
    source_hash = digest.hexdigest()
    leaf_name = PurePosixPath(zip_key).name

    def run_managed(crs_override: str | None):
        opts = SimpleNamespace(name=layer_name[:200], source_crs=crs_override, override_source_crs=False)
        descriptor = describe_large_tiff(staged_path, leaf_name, opts, source_hash)
        return {'kind': 'managed_raster', 'descriptor': descriptor, 'path': staged_path}

    try:
        return run_managed(None)
    except ToolError as error:
        if 'file has no CRS' in str(error) and layer_epsg:
            try:
                res = run_managed(layer_epsg)
                warnings.append(f'栅格图层“{layer_name}”未内嵌坐标系，已按 QGIS 工程声明赋予 {layer_epsg}。')
                return res
            except ToolError as retry_error:
                warnings.append(f'栅格图层“{layer_name}”自动导入失败（{retry_error}），保留为待重新绑定图层。')
                return None
        warnings.append(f'栅格图层“{layer_name}”自动导入失败（{error}），保留为待重新绑定图层。')
        return None


def _apply_qgis_plan(
    *,
    repo,
    root: ElementTree.Element,
    explicit_name: str | None,
    filename: str,
    fingerprint: str,
    request_key: str,
    format_tag: str,
    bundle_context: tuple[zipfile.ZipFile, PurePosixPath, dict[str, zipfile.ZipInfo], dict[str, zipfile.ZipInfo], set[str], Path] | None = None,
) -> dict:
    warnings: list[str] = []
    project_name = _project_name(root, explicit_name, filename)
    crs_code = _parse_crs(root, warnings)
    center, zoom = _parse_extent(root, crs_code)
    project = ProjectRecord(
        id=str(uuid4()),
        name=project_name,
        created_at=now(),
        updated_at=now(),
        view=MapView(center=center, zoom=zoom, basemap='blank', crs=crs_code),
    )

    tree_layers = _collect_tree_layers(root, warnings)
    wms_connections: dict[tuple[str, str], WmsConnection] = {}
    wms_resources: list[WmsResource] = []
    datasets_to_save: list[tuple] = []
    rasters_to_save: list[tuple] = []
    managed_to_save: list[tuple] = []
    bundled_cache: dict[tuple[str, str, str | None], tuple[ResourceRef, object, dict | None]] = {}
    missing_count = 0

    for maplayer, layer_name, visible in tree_layers:
        layer_type = (maplayer.attrib.get('type') or '').strip().lower()
        provider = (maplayer.findtext('./provider') or '').strip().lower()
        datasource = (maplayer.findtext('./datasource') or '').strip()

        if layer_type not in ('vector', 'raster'):
            warnings.append(f'图层“{layer_name}”类型为 {layer_type or "unknown"}，当前暂不支持导入，已跳过。')
            continue

        if len(project.layers) >= MAX_LAYERS:
            raise ToolError('QGIS 工程包含超过 100 个图层，请精简后导入', 413)

        if provider == 'wms':
            if 'type=xyz' in datasource.lower():
                kv = dict(parse_qsl(datasource, keep_blank_values=True))
                xyz_url = kv.get('url', '')
                detected = _detect_xyz_basemap(xyz_url)
                if detected and visible and project.view.basemap == 'blank':
                    project.view.basemap = detected
                    warnings.append(f'在线底图“{layer_name}”已切换为工程内置{"卫星影像" if detected == "satellite" else "OSM"}底图。')
                else:
                    warnings.append(f'在线 XYZ 瓦片图层“{layer_name}”暂不支持作为独立图层导入，已跳过。')
                continue

            style = LayerStyle(
                opacity=round(_clamp(_float_or(maplayer.findtext('./layerOpacity'), 1.0), 0.0, 1.0), 3),
                wms=WmsDisplay(),
            )
            conn, descriptor, endpoint_hint, wms_layer_hint = _parse_wms_datasource(
                datasource, layer_name, wms_connections, project.id, warnings
            )
            if descriptor is not None:
                style.wms = WmsDisplay(style=descriptor.styles[0] if descriptor.styles else '')
                wms_resources.append(descriptor)
                ref = ResourceRef(kind='wms', id=descriptor.id, version=descriptor.version)
                legacy_src = LegacySource(path=descriptor.endpoint, kind='wms', origin='qgis', layer=descriptor.layer_name)
            else:
                missing_count += 1
                placeholder_id = str(uuid4())
                ref = ResourceRef(kind='wms', id=placeholder_id, version='sha256:' + hashlib.sha256(placeholder_id.encode()).hexdigest())
                legacy_src = LegacySource(path=endpoint_hint or 'wms', kind='wms', origin='qgis', layer=wms_layer_hint)
            project.layers.append(
                LayerRecord(
                    id=str(uuid4()),
                    project_id=project.id,
                    created_at=now(),
                    name=layer_name,
                    resource=ref,
                    visible=visible,
                    style=style,
                    legacy_source=legacy_src,
                )
            )
            continue

        # Local or external vector/raster layers
        sublayer = None
        if layer_type == 'vector':
            style = _parse_vector_style(maplayer, layer_name, warnings)
            if provider == 'ogr':
                raw_path, sublayer, subset = _split_ogr_datasource(datasource)
                if subset:
                    warnings.append(f'矢量图层“{layer_name}”包含要素过滤表达式，暂不自动过滤。')
            else:
                raw_path = _sanitize_source_text(datasource)
                warnings.append(f'矢量图层“{layer_name}”使用 {provider or "external"} 数据源，请导入后使用“重新绑定”替换本地或兼容数据。')
        else:
            style = _parse_raster_style(maplayer, layer_name, warnings)
            raw_path = _sanitize_source_text(datasource) if provider != 'gdal' else datasource
            if provider != 'gdal':
                warnings.append(f'栅格图层“{layer_name}”使用 {provider or "external"} 数据源，请重新绑定。')

        imported_item = None
        if bundle_context is not None and (
            (layer_type == 'vector' and provider == 'ogr')
            or (layer_type == 'raster' and provider == 'gdal')
        ):
            archive, project_dir, exact_map, folded_map, dir_prefixes, scratch_dir = bundle_context
            target_type, zip_key = _resolve_zip_relative(raw_path, project_dir, exact_map, folded_map, dir_prefixes)
            if target_type and zip_key:
                cache_key = (layer_type, zip_key, sublayer)
                if cache_key in bundled_cache:
                    cached_ref, cached_desc, cached_collection = bundled_cache[cache_key]
                    imported_item = {'reused_cached': True, 'ref': cached_ref, 'descriptor': cached_desc, 'collection': cached_collection}
                else:
                    res = _import_bundled_dataset_or_raster(
                        kind=layer_type,
                        layer_name=layer_name,
                        sublayer=sublayer,
                        layer_epsg=_layer_epsg(maplayer),
                        target_type=target_type,
                        zip_key=zip_key,
                        archive=archive,
                        exact_map=exact_map,
                        scratch_dir=scratch_dir,
                        warnings=warnings,
                    )
                    if res is not None:
                        desc = res['descriptor']
                        if res['kind'] == 'dataset':
                            ref = ResourceRef(kind='dataset', id=desc.id, version=desc.version)
                            datasets_to_save.append((desc, res['collection']))
                            bundled_cache[cache_key] = (ref, desc, res['collection'])
                            imported_item = {'ref': ref, 'descriptor': desc, 'collection': res['collection']}
                        elif res['kind'] == 'raster':
                            ref = ResourceRef(kind='raster', id=desc.id, version=desc.version)
                            rasters_to_save.append((desc, res['blob']))
                            bundled_cache[cache_key] = (ref, desc, None)
                            imported_item = {'ref': ref, 'descriptor': desc, 'collection': None}
                        else:
                            ref = ResourceRef(kind='raster', id=desc.id, version=desc.version)
                            managed_to_save.append((desc, res['path']))
                            bundled_cache[cache_key] = (ref, desc, None)
                            imported_item = {'ref': ref, 'descriptor': desc, 'collection': None}
            else:
                warnings.append(f'图层“{layer_name}”引用的相对路径资源在压缩包内未找到，保留为待重新绑定图层。')

        if imported_item is not None:
            ref = imported_item['ref']
            desc = imported_item['descriptor']
            collection = imported_item['collection']
            if style.classification is not None and collection is not None:
                try:
                    validate_classification(collection, style.classification)
                except ToolError:
                    style.classification = None
                    warnings.append(f'图层“{layer_name}”分级字段缺少可用数值，已恢复单色样式。')
            if style.raster is not None and layer_type == 'raster':
                try:
                    validate_display(style.raster, desc.count)
                except ValueError:
                    style.raster = RasterDisplay()
                    warnings.append(f'图层“{layer_name}”波段索引超出实际波段数，已重置为单波段显示。')
            legacy_src = None
        else:
            missing_count += 1
            sanitized_path = _sanitize_source_text(raw_path) or layer_name
            placeholder_id = str(uuid4())
            ref = ResourceRef(
                kind='dataset' if layer_type == 'vector' else 'raster',
                id=placeholder_id,
                version='sha256:' + hashlib.sha256(
                    canonical({'path': sanitized_path, 'layer': sublayer, 'kind': layer_type, 'id': placeholder_id}).encode()
                ).hexdigest(),
            )
            legacy_src = LegacySource(
                path=sanitized_path,
                kind=layer_type,
                origin='qgis',
                layer=sublayer[:200] if sublayer else None,
            )

        project.layers.append(
            LayerRecord(
                id=str(uuid4()),
                project_id=project.id,
                created_at=now(),
                name=layer_name,
                resource=ref,
                visible=visible,
                style=style,
                legacy_source=legacy_src,
            )
        )

    resource_count = len(wms_resources) + len(datasets_to_save) + len(rasters_to_save) + len(managed_to_save)
    summary = {
        'layers': len(project.layers),
        'resources': resource_count,
        'missing_resources': missing_count,
    }
    if wms_resources:
        summary['external_resources'] = len(wms_resources)
    result = {
        'project': project.model_dump(mode='json'),
        'summary': summary,
        'format': format_tag,
        'warnings': warnings,
        'reused': False,
    }

    linked: list[Path] = []
    try:
        with repo.store._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            previous = _receipt(connection, request_key, fingerprint)
            if previous:
                return previous
            for item in wms_connections.values():
                connection.execute('INSERT INTO gis_wms_connections VALUES (?,?,?)', (item.id, project.id, item.model_dump_json()))
            for item in wms_resources:
                connection.execute('INSERT INTO gis_wms_resources VALUES (?,?,?,?)', (item.id, project.id, item.connection_id, item.model_dump_json()))
            for desc, coll in datasets_to_save:
                repo.store._save_dataset_in(connection, desc, coll)
            for desc, blob in rasters_to_save:
                connection.execute('INSERT INTO raster_datasets VALUES (?,?,?,?)', (desc.id, desc.model_dump_json(), blob, desc.created_at.isoformat()))
            if managed_to_save:
                rasters_root = repo.store.path.parent / 'rasters'
                rasters_root.mkdir(exist_ok=True)
                for desc, staged_path in managed_to_save:
                    target = rasters_root / (desc.id + '.tif')
                    os.link(staged_path, target)
                    linked.append(target)
                    connection.execute('INSERT INTO managed_rasters VALUES (?,?,?)', (desc.id, desc.model_dump_json(), desc.created_at.isoformat()))
            connection.execute('INSERT INTO gis_projects VALUES (?,?)', (project.id, project.model_dump_json()))
            connection.execute('INSERT INTO gis_package_imports VALUES (?,?,?)', (request_key, fingerprint, canonical(result)))
        return result
    except BaseException:
        for path in linked:
            path.unlink(missing_ok=True)
        raise


def import_qgis_xml(repo, request: QgisImport) -> dict:
    fingerprint = version({'qgis_xml': request.xml, 'name': request.name, 'filename': request.filename})
    with repo.store._connect() as connection:
        previous = _receipt(connection, request.request_key, fingerprint)
        if previous:
            return previous
    root = _parse_qgs_xml(request.xml.encode('utf-8'))
    return _apply_qgis_plan(
        repo=repo,
        root=root,
        explicit_name=request.name,
        filename=request.filename,
        fingerprint=fingerprint,
        request_key=request.request_key,
        format_tag='qgis-qgs',
    )


def _scan_safe_zip(archive: zipfile.ZipFile) -> tuple[dict[str, zipfile.ZipInfo], dict[str, zipfile.ZipInfo], set[str]]:
    members = archive.infolist()
    if not 1 <= len(members) <= MAX_ARCHIVE_MEMBERS:
        raise ToolError('QGIS 工程压缩包文件数超过限制', 413 if len(members) > MAX_ARCHIVE_MEMBERS else 422)
    if sum(m.file_size for m in members) > MAX_BUNDLE_UNCOMPRESSED:
        raise ToolError('QGIS 工程压缩包展开后超过 2 GiB', 413)
    exact_map: dict[str, zipfile.ZipInfo] = {}
    folded_map: dict[str, zipfile.ZipInfo] = {}
    dir_prefixes: set[str] = set()
    for member in members:
        name = member.filename
        if name.startswith('__MACOSX/'):
            continue
        mode = member.external_attr >> 16
        rel = PurePosixPath(name.rstrip('/'))
        if (
            member.flag_bits & 1
            or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or stat.S_ISLNK(mode)
            or rel.is_absolute()
            or any(c in name for c in ('\\', ':', '\x00'))
            or any(part in ('..', '.') for part in rel.parts)
            or len(name) > 400
            or any(ord(c) < 32 for c in name)
        ):
            raise ToolError('QGIS 工程压缩包包含不安全的路径、符号链接或加密成员', 422)
        if member.is_dir():
            if rel.parts:
                dir_prefixes.add(rel.as_posix().casefold())
            continue
        if name in exact_map:
            raise ToolError('QGIS 工程压缩包包含重复成员', 422)
        exact_map[name] = member
        folded_map[name.casefold()] = member
        for parent in rel.parents:
            if parent != PurePosixPath('.'):
                dir_prefixes.add(parent.as_posix().casefold())
    return exact_map, folded_map, dir_prefixes


def _read_member_capped(archive: zipfile.ZipFile, member: zipfile.ZipInfo, maximum: int, label: str) -> bytes:
    if member.file_size > maximum:
        raise ToolError(label, 413)
    out = bytearray()
    with archive.open(member) as source:
        while chunk := source.read(65536):
            if len(out) + len(chunk) > maximum:
                raise ToolError(label, 413)
            out.extend(chunk)
    return bytes(out)


def is_qgis_archive(archive: zipfile.ZipFile) -> bool:
    names = [m.filename for m in archive.infolist() if not m.is_dir() and not m.filename.startswith('__MACOSX/')]
    if 'manifest.json' in names:
        return False
    return any(name.lower().endswith(('.qgs', '.qgz')) for name in names)


def import_qgis_archive(repo, archive: zipfile.ZipFile, archive_sha256: str, request_key: str, name: str | None = None) -> dict:
    fingerprint = version({'archive_sha256': archive_sha256, 'name': name})
    with repo.store._connect() as connection:
        previous = _receipt(connection, request_key, fingerprint)
        if previous:
            return previous
    try:
        exact_map, folded_map, dir_prefixes = _scan_safe_zip(archive)
        qgs_members = [m for m in exact_map.values() if m.filename.lower().endswith('.qgs')]
        qgz_members = [m for m in exact_map.values() if m.filename.lower().endswith('.qgz')]

        if qgs_members:
            if len(qgs_members) != 1:
                raise ToolError('QGIS 压缩包必须只包含一个 .qgs 工程文件', 422)
            qgs_member = qgs_members[0]
            xml_bytes = _read_member_capped(archive, qgs_member, MAX_QGS_BYTES, 'QGIS 工程 XML 超过 8 MiB')
            project_dir = PurePosixPath(qgs_member.filename).parent
            filename = PurePosixPath(qgs_member.filename).name
            non_meta = [
                k for k in exact_map
                if not k.lower().endswith(('.qgs', '.qgd', '.aux'))
            ]
            format_tag = 'qgis-qgz' if not non_meta else 'qgis-bundle'
        else:
            if len(qgz_members) != 1:
                raise ToolError('QGIS 压缩包缺少唯一工程文件', 422)
            qgz_member = qgz_members[0]
            qgz_bytes = _read_member_capped(archive, qgz_member, MAX_QGS_BYTES * 2, '嵌套 .qgz 工程文件超过大小限制')
            with zipfile.ZipFile(BytesIO(qgz_bytes)) as inner:
                inner_exact, _, _ = _scan_safe_zip(inner)
                inner_qgs = [m for m in inner_exact.values() if m.filename.lower().endswith('.qgs')]
                if len(inner_qgs) != 1:
                    raise ToolError('嵌套的 .qgz 文件必须只包含一个 .qgs 工程文件', 422)
                xml_bytes = _read_member_capped(inner, inner_qgs[0], MAX_QGS_BYTES, 'QGIS 工程 XML 超过 8 MiB')
            project_dir = PurePosixPath(qgz_member.filename).parent
            filename = PurePosixPath(qgz_member.filename).name
            format_tag = 'qgis-bundle'

        root = _parse_qgs_xml(xml_bytes)
        with tempfile.TemporaryDirectory(prefix='.qgis-import-', dir=repo.store.path.parent) as scratch:
            return _apply_qgis_plan(
                repo=repo,
                root=root,
                explicit_name=name,
                filename=filename,
                fingerprint=fingerprint,
                request_key=request_key,
                format_tag=format_tag,
                bundle_context=(archive, project_dir, exact_map, folded_map, dir_prefixes, Path(scratch)),
            )
    except (zipfile.BadZipFile, zlib.error) as error:
        raise ToolError('QGIS 工程压缩包无效：' + str(error).splitlines()[0][:180], 422) from None


def _canvas_extent_for_view(view: MapView) -> tuple[float, float, float, float]:
    from rasterio.warp import transform_bounds

    lon, lat = view.center
    lon_span = _clamp(360.0 / (2.0 ** float(view.zoom)), 1e-4, 340.0)
    lat_span = _clamp(lon_span * max(math.cos(math.radians(lat)), 0.1) * 0.6, 1e-4, 160.0)
    west = _clamp(lon - lon_span / 2.0, -179.9, 179.8)
    east = _clamp(lon + lon_span / 2.0, west + 1e-4, 179.9)
    south = _clamp(lat - lat_span / 2.0, -84.9, 84.8)
    north = _clamp(lat + lat_span / 2.0, south + 1e-4, 84.9)
    try:
        if view.crs != 'EPSG:4326':
            tx = transform_bounds('EPSG:4326', view.crs, west, south, east, north, densify_pts=21)
            if all(math.isfinite(v) for v in tx) and tx[0] < tx[2] and tx[1] < tx[3]:
                return tx
    except Exception:
        pass
    return west, south, east, north


def export_qgis_package(repo, project_id: str):
    """Export project + local datasets/rasters + styles into a portable QGIS .zip bundle."""
    from .format_conversion import VectorExportRequest, export_vector
    from .project_packages import ExportedPackage, MAX_PACKAGE_BYTES, _raster
    from .schemas import DatasetDescriptor
    from .style_files import build_qgis_raster_pipe, build_qgis_vector_renderer
    from .wms import WmsResource

    output = tempfile.TemporaryFile(mode='w+b')
    try:
        total = 0
        with repo.store._connect() as connection:
            connection.execute('BEGIN')
            project = repo._project(connection, project_id)
            root = ElementTree.Element('qgis', version='3.36.0', projectname=project.name)
            ElementTree.SubElement(root, 'title').text = project.name

            proj_crs = ElementTree.SubElement(root, 'projectCrs')
            srs = ElementTree.SubElement(proj_crs, 'spatialrefsys')
            ElementTree.SubElement(srs, 'authid').text = project.view.crs

            canvas = ElementTree.SubElement(root, 'mapcanvas', name='theMapCanvas')
            dest_srs = ElementTree.SubElement(ElementTree.SubElement(canvas, 'destinationsrs'), 'spatialrefsys')
            ElementTree.SubElement(dest_srs, 'authid').text = project.view.crs
            xmin, ymin, xmax, ymax = _canvas_extent_for_view(project.view)
            ext_el = ElementTree.SubElement(canvas, 'extent')
            for tag, val in (('xmin', xmin), ('ymin', ymin), ('xmax', xmax), ('ymax', ymax)):
                ElementTree.SubElement(ext_el, tag).text = f'{val:.6f}'

            tree_root = ElementTree.SubElement(root, 'layer-tree-group', checked='Qt::Checked')
            custom_order = ElementTree.SubElement(tree_root, 'custom-order', enabled='1')
            project_layers = ElementTree.SubElement(root, 'projectlayers')

            written_keys: dict[tuple[str, str, str], tuple[str, str, Any, Any]] = {}
            counter = 0

            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                for layer in project.layers:
                    ref = layer.resource
                    lid = layer.id
                    identity = (ref.kind, ref.id, ref.version)

                    ElementTree.SubElement(custom_order, 'item').text = lid
                    ElementTree.SubElement(
                        tree_root,
                        'layer-tree-layer',
                        id=lid,
                        name=layer.name,
                        checked='Qt::Checked' if layer.visible else 'Qt::Unchecked',
                    )

                    if ref.kind == 'wms':
                        row = connection.execute('SELECT record FROM gis_wms_resources WHERE id=?', (ref.id,)).fetchone()
                        ml = ElementTree.SubElement(project_layers, 'maplayer', type='raster')
                        ElementTree.SubElement(ml, 'id').text = lid
                        ElementTree.SubElement(ml, 'layername').text = layer.name
                        ElementTree.SubElement(ml, 'provider').text = 'wms'
                        ElementTree.SubElement(ml, 'layerOpacity').text = str(round(_clamp(layer.style.opacity, 0.0, 1.0), 3))
                        if row is not None:
                            wms = WmsResource.model_validate_json(row[0])
                            style_param = layer.style.wms.style if layer.style.wms else ''
                            ElementTree.SubElement(ml, 'datasource').text = (
                                f'crs=EPSG:3857&format=image/png&layers={wms.layer_name}'
                                f'&styles={style_param}&url={wms.endpoint}&version={wms.wms_version}'
                            )
                        elif layer.legacy_source:
                            ElementTree.SubElement(ml, 'datasource').text = layer.legacy_source.path
                        else:
                            raise ToolError('工程WMS连接定义缺失，无法导出 QGIS 工程', 404)
                        continue

                    if identity in written_keys:
                        provider, datasource, meta_obj, body_obj = written_keys[identity]
                        kind = 'raster' if provider == 'gdal' else 'vector'
                    else:
                        kind = 'raster' if ref.kind == 'raster' else 'vector'
                        meta_obj = None
                        body_obj = None
                        source_stream = None

                        if ref.kind == 'dataset':
                            row = connection.execute('SELECT descriptor,geojson FROM datasets WHERE id=?', (ref.id,)).fetchone()
                            if row is not None:
                                meta_obj = DatasetDescriptor.model_validate_json(row[0])
                                body_obj = json.loads(row[1])
                        elif ref.kind == 'raster':
                            try:
                                meta_obj, source_stream = _raster(connection, repo.store, ref.id)
                            except ToolError:
                                meta_obj, source_stream = None, None
                        else:
                            row = connection.execute('SELECT body FROM artifacts WHERE id=?', (ref.id,)).fetchone()
                            if row is not None:
                                art_body = json.loads(row[0])
                                if art_body.get('type') == 'RasterResult' and isinstance(art_body.get('raster'), dict):
                                    kind = 'raster'
                                    meta_obj, source_stream = _raster(connection, repo.store, art_body['raster']['id'])
                                else:
                                    kind = 'vector'
                                    body_obj = art_body if art_body.get('type') == 'FeatureCollection' else {'type': 'FeatureCollection', 'features': [art_body]}

                        if kind == 'vector' and body_obj is not None:
                            gpkg_layer = f'layer_{counter:03d}'
                            converted = export_vector(
                                body_obj,
                                VectorExportRequest(format='gpkg', layer_name=gpkg_layer, target_crs='EPSG:4326'),
                                default_name=f'r{counter:03d}',
                            )
                            rel = f'data/r{counter:03d}.gpkg'
                            total += len(converted.data)
                            if total > MAX_PACKAGE_BYTES:
                                raise ToolError('QGIS 导出工程包超过 2 GiB 上限', 413)
                            archive.writestr(rel, converted.data)
                            provider = 'ogr'
                            datasource = f'./{rel}|layername={gpkg_layer}'
                            counter += 1
                            written_keys[identity] = (provider, datasource, meta_obj, body_obj)
                        elif kind == 'raster' and source_stream is not None:
                            rel = f'data/r{counter:03d}.tif'
                            size = 0
                            with source_stream, archive.open(rel, 'w', force_zip64=True) as target:
                                while chunk := source_stream.read(CHUNK_BYTES):
                                    size += len(chunk)
                                    total += len(chunk)
                                    if size > MAX_UPLOAD_BYTES or total > MAX_PACKAGE_BYTES:
                                        raise ToolError('QGIS 导出工程包超过大小上限', 413)
                                    target.write(chunk)
                            provider = 'gdal'
                            datasource = f'./{rel}'
                            counter += 1
                            written_keys[identity] = (provider, datasource, meta_obj, None)
                        elif layer.legacy_source is not None:
                            kind = 'raster' if layer.legacy_source.kind == 'raster' else 'vector'
                            provider = 'gdal' if kind == 'raster' else 'ogr'
                            datasource = layer.legacy_source.path + (
                                f'|layername={layer.legacy_source.layer}' if kind == 'vector' and layer.legacy_source.layer else ''
                            )
                        else:
                            raise ToolError(f'图层“{layer.name}”关联资源缺失，无法导出 QGIS 工程', 404)

                    ml = ElementTree.SubElement(project_layers, 'maplayer', type=kind)
                    ElementTree.SubElement(ml, 'id').text = lid
                    ElementTree.SubElement(ml, 'layername').text = layer.name
                    ElementTree.SubElement(ml, 'provider').text = provider
                    ElementTree.SubElement(ml, 'datasource').text = datasource
                    ElementTree.SubElement(ml, 'layerOpacity').text = str(round(_clamp(layer.style.opacity, 0.0, 1.0), 3))
                    if kind == 'vector':
                        gtypes = getattr(meta_obj, 'geometry_types', None) or []
                        gtype = gtypes[0] if gtypes else 'Polygon'
                        ml.append(build_qgis_vector_renderer(layer.style, geometry_type=gtype, collection=body_obj))
                    else:
                        ml.append(build_qgis_raster_pipe(layer.style, descriptor=meta_obj))

                if project.view.basemap in ('osm', 'satellite'):
                    bm_id = 'geospace_basemap'
                    bm_name = 'OpenStreetMap' if project.view.basemap == 'osm' else 'Satellite Imagery'
                    bm_url = (
                        'https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png'
                        if project.view.basemap == 'osm'
                        else 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D'
                    )
                    ElementTree.SubElement(custom_order, 'item').text = bm_id
                    ElementTree.SubElement(tree_root, 'layer-tree-layer', id=bm_id, name=bm_name, checked='Qt::Checked')
                    bm_ml = ElementTree.SubElement(project_layers, 'maplayer', type='raster')
                    ElementTree.SubElement(bm_ml, 'id').text = bm_id
                    ElementTree.SubElement(bm_ml, 'layername').text = bm_name
                    ElementTree.SubElement(bm_ml, 'provider').text = 'wms'
                    ElementTree.SubElement(bm_ml, 'datasource').text = f'type=xyz&url={bm_url}&zmax=19&zmin=0'

                ElementTree.indent(root, space='  ')
                qgs_bytes = ElementTree.tostring(root, encoding='utf-8', xml_declaration=True)
                stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', project.name).strip('. ')[:80] or 'project'
                archive.writestr(f'{stem}.qgs', qgs_bytes)

        size = output.tell()
        if size > MAX_PACKAGE_BYTES:
            raise ToolError('QGIS 导出工程包超过 2 GiB 上限', 413)
        output.seek(0)
        return ExportedPackage(output, size, project.name)
    except BaseException:
        output.close()
        raise
