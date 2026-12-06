"""ArcGIS Pro (.mapx / .aprx / portable bundle .zip) import & export with optional native ArcPy bridge."""

from __future__ import annotations

import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4
from xml.etree import ElementTree
import zipfile
import zlib

import numpy as np
import pyogrio.raw
from pydantic import Field
import shapely

from .arcpy_engine import bridge as arcpy_bridge
from .format_conversion import _build_ogr_columns, _shapefile_geom_family
from .large_rasters import MAX_UPLOAD_BYTES
from .projection_api import projection_info
from .project_packages import CHUNK_BYTES, ExportedPackage, MAX_PACKAGE_BYTES, _raster, _receipt
from . import qgis_projects
from .raster_display import validate_display
from .registry import ToolError
from .schemas import DatasetDescriptor, StrictModel
from .source_support import SourceError
from .sources import checked_url
from .style_files import build_cim_layer_definition, export_lyrx_style, parse_cim_layer_style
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
    WmsDisplay,
)
from .workspace_store import canonical, now, version

MAX_MAPX_BYTES = 8 * 1024 * 1024
MAX_APRX_BYTES = 32 * 1024 * 1024
MAX_LAYERS = 100
MAX_WMS_CONNECTIONS = 20


class ArcgisMapxImport(StrictModel):
    request_key: str = Field(pattern=r'^[A-Za-z0-9-]{1,128}$')
    content: str = Field(min_length=1, max_length=MAX_MAPX_BYTES)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    filename: str = Field(default='map.mapx', min_length=1, max_length=200)


def is_arcgis_archive(archive: zipfile.ZipFile) -> bool:
    names = [m.filename for m in archive.infolist() if not m.is_dir() and not m.filename.startswith('__MACOSX/')]
    if 'manifest.json' in names:
        return False
    lower = [n.lower() for n in names]
    if 'gisproject.xml' in lower:
        return True
    return any(n.endswith(('.mapx', '.aprx')) for n in lower)


def _strip_arcgis_suffix(filename: str) -> str:
    stem = Path(filename.replace('\\', '/')).name
    for ext in ('.mapx', '.aprx', '.zip'):
        if stem.lower().endswith(ext) and len(stem) > len(ext):
            stem = stem[:-len(ext)]
    return stem.strip()


def _parse_cim_srs(sr: Any, warnings: list[str], *, warn_on_unsupported: bool = True) -> str:
    if isinstance(sr, dict):
        wkid = sr.get('latestWkid') or sr.get('wkid')
        if isinstance(wkid, int) and wkid > 0:
            code = f'EPSG:{wkid}'
            try:
                return projection_info(code)['code']
            except ValueError:
                if warn_on_unsupported:
                    warnings.append(f'ArcGIS Pro 工程坐标系 {code} 暂不支持显示，已回退为 EPSG:3857。')
                return 'EPSG:3857'
        if warn_on_unsupported and sr.get('wkt'):
            warnings.append('ArcGIS Pro 自定义 WKT 坐标系无标准 EPSG 编码，已回退为 EPSG:3857。')
    return 'EPSG:3857'


def _srs_epsg_hint(sr: Any) -> str | None:
    if not isinstance(sr, dict):
        return None
    wkid = sr.get('latestWkid') or sr.get('wkid')
    if isinstance(wkid, int) and 1000 <= wkid <= 999999:
        try:
            return projection_info(f'EPSG:{wkid}')['code']
        except ValueError:
            return None
    return None


def _parse_cim_extent(extent: Any, fallback_crs: str) -> tuple[tuple[float, float], float]:
    from pyproj import CRS
    from rasterio.warp import transform_bounds

    if not isinstance(extent, dict):
        return (104.07, 30.67), 9.0
    try:
        xmin = float(extent['xmin'])
        ymin = float(extent['ymin'])
        xmax = float(extent['xmax'])
        ymax = float(extent['ymax'])
        if not all(math.isfinite(v) for v in (xmin, ymin, xmax, ymax)) or xmin >= xmax or ymin >= ymax:
            return (104.07, 30.67), 9.0
        sr = extent.get('spatialReference')
        src = CRS.from_user_input(f'EPSG:{sr.get("latestWkid") or sr.get("wkid")}') if isinstance(sr, dict) and (sr.get('latestWkid') or sr.get('wkid')) else CRS.from_user_input(fallback_crs)
        west, south, east, north = transform_bounds(src, 'EPSG:4326', xmin, ymin, xmax, ymax, densify_pts=21)
        if not all(math.isfinite(v) for v in (west, south, east, north)):
            return (104.07, 30.67), 9.0
        west, east = qgis_projects._clamp(west, -180.0, 180.0), qgis_projects._clamp(east, -180.0, 180.0)
        south, north = qgis_projects._clamp(south, -85.0, 85.0), qgis_projects._clamp(north, -85.0, 85.0)
        if west >= east or south >= north:
            return (104.07, 30.67), 9.0
        lon = round((west + east) / 2.0, 6)
        lat = round((south + north) / 2.0, 6)
        span = max(east - west, (north - south) / max(math.cos(math.radians(lat)), 0.1), 1e-5)
        zoom = round(qgis_projects._clamp(math.log2(360.0 / span), 0.0, 20.0), 2)
        return (lon, lat), zoom
    except Exception:
        return (104.07, 30.67), 9.0


def _parse_cim_data_connection(dc: Any) -> tuple[str, str | None, bool, str]:
    """Return (rel_or_path, sublayer, is_enterprise_or_remote, sanitized_display_path)."""
    if not isinstance(dc, dict):
        return '', None, False, ''
    wcs = str(dc.get('workspaceConnectionString') or '').strip()
    dataset = str(dc.get('dataset') or '').strip() or None
    factory = str(dc.get('workspaceFactory') or '').strip()

    raw_display = f'{wcs} | dataset={dataset}' if wcs and dataset else (wcs or dataset or '')
    sanitized = qgis_projects._sanitize_source_text(raw_display)

    if factory.lower() in ('sde', 'enterprisegeodatabase', 'featureservice', 'sql') or any(
        tok in wcs.lower() for tok in ('server=', 'instance=', 'password=', 'encrypted_password=')
    ):
        return '', dataset, True, sanitized

    db_path = ''
    for part in wcs.split(';'):
        if part.strip().upper().startswith('DATABASE='):
            db_path = part.strip()[9:].strip()
            break
    if not db_path and not wcs and dataset:
        return dataset, None, False, sanitized

    if not db_path:
        return '', dataset, True, sanitized

    lower_db = db_path.lower()
    if lower_db.endswith('.gdb'):
        return db_path, dataset, False, sanitized or db_path
    if lower_db.endswith('.gpkg'):
        clean_ds = dataset[5:] if dataset and dataset.lower().startswith('main.') else dataset
        return db_path, clean_ds, False, sanitized or db_path
    if dataset and not any(c in dataset for c in ('/', '\\', '|')):
        joined = db_path.rstrip('/\\') + '/' + dataset
        return joined, None, False, qgis_projects._sanitize_source_text(joined)
    return db_path, dataset, False, qgis_projects._sanitize_source_text(db_path)


def _flatten_cim_layers(
    layer_defs: list[dict[str, Any]],
    map_layer_uris: list[str] | None,
    warnings: list[str],
) -> list[tuple[dict[str, Any], bool]]:
    by_uri = {str(d.get('uRI')): d for d in layer_defs if isinstance(d, dict) and d.get('uRI')}
    if map_layer_uris and by_uri:
        roots = [by_uri[uri] for uri in map_layer_uris if uri in by_uri]
        seen_top = set(map_layer_uris)
        for d in layer_defs:
            if isinstance(d, dict) and d.get('uRI') not in seen_top and d not in roots:
                roots.append(d)
    else:
        referenced_children: set[str] = set()
        for d in layer_defs:
            if isinstance(d, dict) and d.get('type') == 'CIMGroupLayer':
                for child_uri in d.get('layers') or []:
                    referenced_children.add(str(child_uri))
        roots = [d for d in layer_defs if isinstance(d, dict) and str(d.get('uRI')) not in referenced_children]

    has_groups = False
    ordered: list[tuple[dict[str, Any], bool]] = []
    visited: set[int] = set()

    def walk(layer_def: dict[str, Any], parent_vis: bool) -> None:
        nonlocal has_groups
        if id(layer_def) in visited:
            return
        visited.add(id(layer_def))
        own_vis = layer_def.get('visibility') is not False
        eff_vis = parent_vis and own_vis
        if layer_def.get('type') == 'CIMGroupLayer':
            has_groups = True
            for child_uri in layer_def.get('layers') or []:
                child = by_uri.get(str(child_uri))
                if child is not None:
                    walk(child, eff_vis)
            return
        ordered.append((layer_def, eff_vis))

    for root_def in roots:
        walk(root_def, True)

    if has_groups:
        warnings.append('ArcGIS Pro 图层组已按显示顺序展平，组可见性已合并到子图层。')
    return ordered


def _parse_arcgis_wms(
    layer_def: dict[str, Any],
    layer_name: str,
    wms_connections: dict[tuple[str, str], WmsConnection],
    project_id: str,
    warnings: list[str],
) -> tuple[WmsConnection | None, WmsResource | None, str, str | None]:
    conn_info = layer_def.get('serviceConnection') if isinstance(layer_def.get('serviceConnection'), dict) else layer_def
    raw_url = str(conn_info.get('url') or '').strip()
    version_val = str(conn_info.get('wmsVersion') or conn_info.get('version') or '1.3.0').strip()
    if version_val not in ('1.1.1', '1.3.0'):
        version_val = '1.3.0'
    sub = layer_def.get('subLayers') or conn_info.get('layers') or conn_info.get('layerNames') or []
    first_sub = sub[0] if isinstance(sub, list) and sub else None
    sub_name = (
        str(first_sub.get('name') or first_sub.get('layerName') or '').strip()
        if isinstance(first_sub, dict)
        else str(first_sub or '').strip()
    )
    if not sub_name:
        sub_name = str(conn_info.get('layerName') or '').strip()

    parsed = urlsplit(raw_url)
    if parsed.username or parsed.password or not raw_url:
        warnings.append(f'ArcGIS Pro WMS 图层“{layer_name}”含凭据或缺少地址，未保留敏感信息；请在 WMS 面板重新连接。')
        clean_ep = urlunsplit((parsed.scheme or 'https', parsed.hostname or '', parsed.path, '', ''))
        return None, None, qgis_projects._sanitize_source_text(clean_ep or raw_url) or 'wms', sub_name or None

    endpoint = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', ''))
    try:
        checked_url(endpoint, endpoint=True, hosts={parsed.hostname})
    except SourceError:
        warnings.append(f'ArcGIS Pro WMS 图层“{layer_name}”地址非公共无凭据 HTTPS 服务，需手动重新绑定。')
        return None, None, qgis_projects._sanitize_source_text(endpoint or raw_url) or 'wms', sub_name or None

    if not sub_name or ',' in sub_name or len(sub_name) > 500:
        warnings.append(f'ArcGIS Pro WMS 图层“{layer_name}”缺少单一子图层名，需在 WMS 面板选择图层。')
        return None, None, endpoint, sub_name or None

    identity = (endpoint, version_val)
    if identity not in wms_connections:
        if len(wms_connections) >= MAX_WMS_CONNECTIONS:
            raise ToolError('ArcGIS Pro 工程包含超过 20 个 WMS 连接', 413)
        wms_connections[identity] = WmsConnection(
            id=str(uuid4()),
            project_id=project_id,
            name=f'ArcGIS WMS ({parsed.hostname})',
            endpoint=endpoint,
            version=version_val,
            created_at=now(),
            active=False,
            layers=[],
            managed=False,
        )
    conn = wms_connections[identity]
    layer_meta = WmsLayer(name=sub_name, title=layer_name[:500], crs=['EPSG:3857'], styles=[])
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
        layer_name=sub_name,
        title=layer_meta.title,
        crs=layer_meta.crs,
        styles=[],
        provenance={'arcgis_import': True},
    )
    descriptor.version = 'sha256:' + version(
        descriptor.model_dump(mode='json', exclude={'id', 'name', 'version', 'created_at', 'connection_id', 'provenance'})
    )
    return conn, descriptor, endpoint, sub_name


def _apply_arcgis_plan(
    *,
    repo,
    project_name: str,
    crs_code: str,
    center: tuple[float, float],
    zoom: float,
    ordered_layers: list[tuple[dict[str, Any], bool]],
    warnings: list[str],
    fingerprint: str,
    request_key: str,
    format_tag: str,
    bundle_context: tuple[zipfile.ZipFile, PurePosixPath, dict[str, zipfile.ZipInfo], dict[str, zipfile.ZipInfo], set[str], Path] | None = None,
) -> dict[str, Any]:
    project = ProjectRecord(
        id=str(uuid4()),
        name=ProjectCreate(name=project_name[:200] or 'ArcGIS Pro 工程').name,
        created_at=now(),
        updated_at=now(),
        view=MapView(center=center, zoom=zoom, basemap='blank', crs=crs_code),
    )

    wms_connections: dict[tuple[str, str], WmsConnection] = {}
    wms_resources: list[WmsResource] = []
    datasets_to_save: list[tuple] = []
    rasters_to_save: list[tuple] = []
    managed_to_save: list[tuple] = []
    bundled_cache: dict[tuple[str, str, str | None], tuple[ResourceRef, object, dict | None]] = {}
    missing_count = 0

    for layer_def, visible in ordered_layers:
        ltype = str(layer_def.get('type') or '')
        layer_name = str(layer_def.get('name') or 'ArcGIS 图层').strip()[:200] or 'ArcGIS 图层'

        if ltype == 'CIMTiledServiceLayer':
            sc = layer_def.get('serviceConnection') if isinstance(layer_def.get('serviceConnection'), dict) else {}
            url = str(sc.get('url') or layer_def.get('url') or '')
            detected = qgis_projects._detect_xyz_basemap(url)
            if detected and visible and project.view.basemap == 'blank':
                project.view.basemap = detected
                warnings.append(f'在线切片底图“{layer_name}”已切换为工程内置{"卫星影像" if detected == "satellite" else "OSM"}底图。')
            else:
                warnings.append(f'在线切片图层“{layer_name}”暂不支持作为独立图层导入，已跳过。')
            continue

        if len(project.layers) >= MAX_LAYERS:
            raise ToolError('ArcGIS Pro 工程包含超过 100 个图层，请精简后导入', 413)

        if ltype == 'CIMWMSServiceLayer':
            style = LayerStyle(
                opacity=round(qgis_projects._clamp(1.0 - float(layer_def.get('transparency', 0) or 0) / 100.0, 0.0, 1.0), 3),
                wms=WmsDisplay(),
            )
            _, descriptor, ep_hint, sub_hint = _parse_arcgis_wms(layer_def, layer_name, wms_connections, project.id, warnings)
            if descriptor is not None:
                wms_resources.append(descriptor)
                ref = ResourceRef(kind='wms', id=descriptor.id, version=descriptor.version)
                legacy_src = LegacySource(path=descriptor.endpoint, kind='wms', origin='arcgis', layer=descriptor.layer_name)
            else:
                missing_count += 1
                pid = str(uuid4())
                ref = ResourceRef(kind='wms', id=pid, version='sha256:' + hashlib.sha256(pid.encode()).hexdigest())
                legacy_src = LegacySource(path=ep_hint or 'wms', kind='wms', origin='arcgis', layer=sub_hint)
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

        if ltype not in ('CIMFeatureLayer', 'CIMRasterLayer'):
            warnings.append(f'ArcGIS Pro 图层“{layer_name}”类型（{ltype or "unknown"}）暂不支持，已跳过。')
            continue

        layer_kind = 'vector' if ltype == 'CIMFeatureLayer' else 'raster'
        style = parse_cim_layer_style(layer_def, layer_kind, layer_name, warnings)
        dc = (
            (layer_def.get('featureTable') or {}).get('dataConnection')
            if layer_kind == 'vector' and isinstance(layer_def.get('featureTable'), dict)
            else layer_def.get('dataConnection')
        )
        rel_path, sublayer, is_remote, display_path = _parse_cim_data_connection(dc)
        if is_remote:
            warnings.append(f'图层“{layer_name}”指向企业数据库或远程服务，出于安全原因已剥离凭据；请使用“重新绑定”替换本地兼容数据。')

        imported_item = None
        if bundle_context is not None and not is_remote and rel_path:
            archive, project_dir, exact_map, folded_map, dir_prefixes, scratch_dir = bundle_context
            target_type, zip_key = qgis_projects._resolve_zip_relative(
                rel_path, project_dir, exact_map, folded_map, dir_prefixes
            )
            if target_type and zip_key:
                cache_key = (layer_kind, zip_key, sublayer)
                if cache_key in bundled_cache:
                    cached_ref, cached_desc, cached_coll = bundled_cache[cache_key]
                    imported_item = {'ref': cached_ref, 'descriptor': cached_desc, 'collection': cached_coll}
                else:
                    sr_hint = _srs_epsg_hint((dc or {}).get('spatialReference')) or (crs_code if crs_code != 'EPSG:3857' else None)
                    res = qgis_projects._import_bundled_dataset_or_raster(
                        kind=layer_kind,
                        layer_name=layer_name,
                        sublayer=sublayer,
                        layer_epsg=sr_hint,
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
                warnings.append(f'ArcGIS 图层“{layer_name}”引用的相对路径资源在压缩包内未找到，保留为待重新绑定图层。')

        if imported_item is not None:
            ref = imported_item['ref']
            desc = imported_item['descriptor']
            coll = imported_item['collection']
            if style.classification is not None and coll is not None:
                try:
                    validate_classification(coll, style.classification)
                except ToolError:
                    style.classification = None
                    warnings.append(f'图层“{layer_name}”分级字段缺少可用数值，已恢复单色样式。')
            if style.raster is not None and layer_kind == 'raster':
                try:
                    validate_display(style.raster, desc.count)
                except ValueError:
                    style.raster = RasterDisplay()
                    warnings.append(f'图层“{layer_name}”波段索引超出实际波段数，已重置为第 1 波段灰度显示。')
            legacy_src = None
        else:
            missing_count += 1
            sanitized = display_path or layer_name
            pid = str(uuid4())
            ref = ResourceRef(
                kind='dataset' if layer_kind == 'vector' else 'raster',
                id=pid,
                version='sha256:' + hashlib.sha256(
                    canonical({'path': sanitized, 'layer': sublayer, 'kind': layer_kind, 'id': pid}).encode()
                ).hexdigest(),
            )
            legacy_src = LegacySource(
                path=sanitized[:4096],
                kind=layer_kind,
                origin='arcgis',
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
        for p in linked:
            p.unlink(missing_ok=True)
        raise


def _parse_mapx_payload(doc: Any, explicit_name: str | None, filename: str, warnings: list[str]):
    if not isinstance(doc, dict):
        raise ToolError('ArcGIS .mapx 文档必须为 JSON 对象', 422)
    if doc.get('type') == 'CIMMapDocument' or isinstance(doc.get('mapDefinition'), dict):
        map_def = doc.get('mapDefinition')
        if not isinstance(map_def, dict):
            raise ToolError('ArcGIS .mapx 缺少 mapDefinition', 422)
        layer_defs = doc.get('layerDefinitions')
        if not isinstance(layer_defs, list):
            layer_defs = []
    elif doc.get('type') == 'CIMMap':
        map_def = doc
        layer_defs = doc.get('layerDefinitions') if isinstance(doc.get('layerDefinitions'), list) else []
    else:
        raise ToolError('不是有效的 ArcGIS Pro .mapx 地图文档（需包含 CIMMapDocument 或 CIMMap）', 422)

    project_name = (
        (explicit_name or '').strip()
        or str(map_def.get('name') or '').strip()
        or _strip_arcgis_suffix(filename)
        or 'ArcGIS Pro 工程'
    )[:200]
    crs_code = _parse_cim_srs(map_def.get('spatialReference'), warnings)
    ext = map_def.get('defaultViewingExtent') or map_def.get('initialExtent')
    center, zoom = _parse_cim_extent(ext, crs_code)
    uris = map_def.get('layers') if isinstance(map_def.get('layers'), list) else None
    ordered_layers = _flatten_cim_layers(layer_defs, [str(u) for u in uris] if uris else None, warnings)
    return project_name, crs_code, center, zoom, ordered_layers


def import_arcgis_mapx(repo, request: ArcgisMapxImport) -> dict[str, Any]:
    blob = request.content.encode('utf-8')
    if len(blob) > MAX_MAPX_BYTES:
        raise ToolError('ArcGIS Pro .mapx 文件超过 8 MiB', 413)
    fingerprint = version({'arcgis_mapx': request.content, 'name': request.name, 'filename': request.filename})
    with repo.store._connect() as connection:
        previous = _receipt(connection, request.request_key, fingerprint)
        if previous:
            return previous
    try:
        doc = json.loads(request.content)
    except ValueError:
        raise ToolError('ArcGIS Pro .mapx JSON 解析失败', 422) from None
    warnings: list[str] = []
    project_name, crs_code, center, zoom, ordered_layers = _parse_mapx_payload(
        doc, request.name, request.filename, warnings
    )
    return _apply_arcgis_plan(
        repo=repo,
        project_name=project_name,
        crs_code=crs_code,
        center=center,
        zoom=zoom,
        ordered_layers=ordered_layers,
        warnings=warnings,
        fingerprint=fingerprint,
        request_key=request.request_key,
        format_tag='arcgis-mapx',
    )


def _extract_aprx_opc(aprx_zip: zipfile.ZipFile, explicit_name: str | None, filename: str, scratch_dir: Path, warnings: list[str]):
    exact_map, _, _ = qgis_projects._scan_safe_zip(aprx_zip)
    xml_member = next((m for k, m in exact_map.items() if k.lower() == 'gisproject.xml'), None)
    if xml_member is None:
        raise ToolError('ArcGIS Pro .aprx 文件缺少 GISProject.xml 清单', 422)
    xml_bytes = qgis_projects._read_member_capped(aprx_zip, xml_member, MAX_MAPX_BYTES, 'GISProject.xml 超过 8 MiB')
    upper = xml_bytes.replace(b'\x00', b'').upper()
    if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ToolError('ArcGIS Pro .aprx XML 不支持 DOCTYPE 或实体声明', 422)
    try:
        proj_root = ElementTree.fromstring(xml_bytes.decode('utf-8-sig'))
    except (UnicodeDecodeError, ElementTree.ParseError):
        raise ToolError('GISProject.xml 解析失败', 422) from None

    # Optional licensed native ArcPy inspection path
    if arcpy_bridge.executable() is not None:
        staged = scratch_dir / 'staged.aprx'
        with zipfile.ZipFile(staged, 'w', compression=zipfile.ZIP_DEFLATED) as out_zip:
            for item in exact_map.values():
                data = qgis_projects._read_member_capped(aprx_zip, item, MAX_APRX_BYTES, '.aprx 条目超过大小限制')
                out_zip.writestr(item.filename, data)
        try:
            arcpy_info = arcpy_bridge.inspect_aprx(staged)
            maps = arcpy_info.get('maps') or []
            if maps:
                first_map = maps[0]
                if len(maps) > 1:
                    warnings.append(f'ArcGIS Pro 工程包含 {len(maps)} 个地图视图，已导入首个地图“{first_map.get("name")}”。')
                project_name = (
                    (explicit_name or '').strip()
                    or str(first_map.get('name') or '').strip()
                    or _strip_arcgis_suffix(filename)
                    or 'ArcGIS Pro 工程'
                )[:200]
                wkid = first_map.get('wkid')
                crs_code = _parse_cim_srs({'wkid': wkid} if wkid else None, warnings)
                ordered_layers: list[tuple[dict[str, Any], bool]] = []
                for lyr in first_map.get('layers') or []:
                    if lyr.get('is_group'):
                        continue
                    cim = lyr.get('cim') if isinstance(lyr.get('cim'), dict) else None
                    if cim is None:
                        conn = lyr.get('connection') if isinstance(lyr.get('connection'), dict) else {}
                        ds_path = lyr.get('datasource') or conn.get('dataset') or lyr.get('name') or ''
                        if lyr.get('is_raster'):
                            cim = {'type': 'CIMRasterLayer', 'name': lyr.get('name'), 'dataConnection': {'workspaceConnectionString': f'DATABASE={Path(ds_path).parent}', 'dataset': Path(ds_path).name}}
                        elif lyr.get('is_feature'):
                            cim = {'type': 'CIMFeatureLayer', 'name': lyr.get('name'), 'featureTable': {'dataConnection': {'workspaceConnectionString': f'DATABASE={Path(ds_path).parent}', 'dataset': Path(ds_path).name}}}
                        else:
                            continue
                    ordered_layers.append((cim, bool(lyr.get('visible', True))))
                return project_name, crs_code, (104.07, 30.67), 9.0, ordered_layers
        except ToolError as error:
            warnings.append(f'ArcPy 读取 .aprx 失败（{error}），已切换为纯开源 CIM 解析模式。')

    # Pure open-source .aprx CIM JSON scanner (zero Esri license required)
    maps: list[dict[str, Any]] = []
    layer_defs: list[dict[str, Any]] = []
    for member in exact_map.values():
        if member.file_size > MAX_MAPX_BYTES:
            continue
        raw = qgis_projects._read_member_capped(aprx_zip, member, MAX_MAPX_BYTES, '.aprx CIM 定义超过 8 MiB')
        stripped = raw.lstrip()
        if not stripped.startswith(b'{'):
            continue
        try:
            obj = json.loads(raw.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        ctype = obj.get('type', '')
        if ctype == 'CIMMap':
            maps.append(obj)
        elif ctype in ('CIMFeatureLayer', 'CIMRasterLayer', 'CIMGroupLayer', 'CIMWMSServiceLayer', 'CIMTiledServiceLayer'):
            layer_defs.append(obj)

    title_node = proj_root.findtext('.//Title') or proj_root.findtext('.//Name') or ''
    if maps:
        if len(maps) > 1:
            warnings.append(f'ArcGIS Pro 工程包含 {len(maps)} 个地图，已导入首个地图“{maps[0].get("name") or "Map"}”。')
        m0 = maps[0]
        project_name = ((explicit_name or '').strip() or str(m0.get('name') or '').strip() or title_node.strip() or _strip_arcgis_suffix(filename) or 'ArcGIS Pro 工程')[:200]
        crs_code = _parse_cim_srs(m0.get('spatialReference'), warnings)
        center, zoom = _parse_cim_extent(m0.get('defaultViewingExtent') or m0.get('initialExtent'), crs_code)
        uris = [str(u) for u in m0.get('layers')] if isinstance(m0.get('layers'), list) else None
        ordered_layers = _flatten_cim_layers(layer_defs, uris, warnings)
    else:
        project_name = ((explicit_name or '').strip() or title_node.strip() or _strip_arcgis_suffix(filename) or 'ArcGIS Pro 工程')[:200]
        crs_code = 'EPSG:3857'
        center, zoom = (104.07, 30.67), 9.0
        ordered_layers = _flatten_cim_layers(layer_defs, None, warnings)

    if not ordered_layers:
        warnings.append('此 .aprx 未包含可直接解析的 CIM JSON 图层（可能为旧版二进制流格式）；建议在 ArcGIS Pro 中导出为 .mapx 后再导入。')
    elif arcpy_bridge.executable() is None:
        warnings.append('已使用开源 CIM 解析器导入 .aprx 结构与样式（未启用本机 ArcPy，本地磁盘路径需通过“重新绑定”加载或随 .zip 一起打包）。')

    return project_name, crs_code, center, zoom, ordered_layers


def import_arcgis_archive(repo, archive: zipfile.ZipFile, archive_sha256: str, request_key: str, name: str | None = None) -> dict[str, Any]:
    fingerprint = version({'archive_sha256': archive_sha256, 'name': name})
    with repo.store._connect() as connection:
        previous = _receipt(connection, request_key, fingerprint)
        if previous:
            return previous
    try:
        exact_map, folded_map, dir_prefixes = qgis_projects._scan_safe_zip(archive)
        warnings: list[str] = []

        # Shape A: archive itself IS an .aprx OPC container
        has_root_gisproject = any(k.lower() == 'gisproject.xml' for k in exact_map)
        mapx_members = [m for m in exact_map.values() if m.filename.lower().endswith('.mapx')]
        aprx_members = [m for m in exact_map.values() if m.filename.lower().endswith('.aprx')]

        with tempfile.TemporaryDirectory(prefix='.arcgis-import-', dir=repo.store.path.parent) as scratch:
            scratch_path = Path(scratch)
            if has_root_gisproject:
                project_name, crs_code, center, zoom, ordered_layers = _extract_aprx_opc(
                    archive, name, 'project.aprx', scratch_path, warnings
                )
                return _apply_arcgis_plan(
                    repo=repo,
                    project_name=project_name,
                    crs_code=crs_code,
                    center=center,
                    zoom=zoom,
                    ordered_layers=ordered_layers,
                    warnings=warnings,
                    fingerprint=fingerprint,
                    request_key=request_key,
                    format_tag='arcgis-aprx',
                    bundle_context=(archive, PurePosixPath('.'), exact_map, folded_map, dir_prefixes, scratch_path),
                )

            if mapx_members:
                if len(mapx_members) != 1:
                    raise ToolError('ArcGIS 便携包必须只包含一个 .mapx 地图文件', 422)
                mm = mapx_members[0]
                raw = qgis_projects._read_member_capped(archive, mm, MAX_MAPX_BYTES, 'ArcGIS .mapx 文件超过 8 MiB')
                try:
                    doc = json.loads(raw.decode('utf-8-sig'))
                except (UnicodeDecodeError, ValueError):
                    raise ToolError('压缩包内的 .mapx JSON 无效', 422) from None
                project_dir = PurePosixPath(mm.filename).parent
                filename = PurePosixPath(mm.filename).name
                project_name, crs_code, center, zoom, ordered_layers = _parse_mapx_payload(doc, name, filename, warnings)
                return _apply_arcgis_plan(
                    repo=repo,
                    project_name=project_name,
                    crs_code=crs_code,
                    center=center,
                    zoom=zoom,
                    ordered_layers=ordered_layers,
                    warnings=warnings,
                    fingerprint=fingerprint,
                    request_key=request_key,
                    format_tag='arcgis-bundle',
                    bundle_context=(archive, project_dir, exact_map, folded_map, dir_prefixes, scratch_path),
                )

            if len(aprx_members) != 1:
                raise ToolError('ArcGIS 压缩包必须包含唯一的 .aprx 或 .mapx 工程文件', 422)
            am = aprx_members[0]
            aprx_bytes = qgis_projects._read_member_capped(archive, am, MAX_APRX_BYTES, '嵌套 .aprx 文件超过 32 MiB')
            project_dir = PurePosixPath(am.filename).parent
            filename = PurePosixPath(am.filename).name
            with zipfile.ZipFile(BytesIO(aprx_bytes)) as inner_aprx:
                project_name, crs_code, center, zoom, ordered_layers = _extract_aprx_opc(
                    inner_aprx, name, filename, scratch_path, warnings
                )
            return _apply_arcgis_plan(
                repo=repo,
                project_name=project_name,
                crs_code=crs_code,
                center=center,
                zoom=zoom,
                ordered_layers=ordered_layers,
                warnings=warnings,
                fingerprint=fingerprint,
                request_key=request_key,
                format_tag='arcgis-bundle',
                bundle_context=(archive, project_dir, exact_map, folded_map, dir_prefixes, scratch_path),
            )
    except (zipfile.BadZipFile, zlib.error) as error:
        raise ToolError('ArcGIS 工程压缩包无效：' + str(error).splitlines()[0][:180], 422) from None


def _extent_dict_for_view(view: MapView) -> dict[str, Any]:
    xmin, ymin, xmax, ymax = qgis_projects._canvas_extent_for_view(view)
    wkid = int(view.crs.split(':', 1)[1]) if view.crs.startswith('EPSG:') and view.crs.split(':', 1)[1].isdigit() else 4326
    return {
        'xmin': xmin,
        'ymin': ymin,
        'xmax': xmax,
        'ymax': ymax,
        'spatialReference': {'wkid': wkid, 'latestWkid': wkid},
    }


def export_arcgis_package(repo, project_id: str) -> ExportedPackage:
    """Export project into a portable ArcGIS Pro bundle (.arcgis.zip): .mapx + project.gdb + rasters + .lyrx."""
    from .format_conversion import VectorExportRequest, export_vector
    from .wms import WmsResource

    output = tempfile.TemporaryFile(mode='w+b')
    try:
        total = 0
        with tempfile.TemporaryDirectory(prefix='geospace-arcgis-exp-') as scratch:
            scratch_path = Path(scratch)
            gdb_dir = scratch_path / 'project.gdb'
            gdb_created = False

            with repo.store._connect() as connection:
                connection.execute('BEGIN')
                project = repo._project(connection, project_id)
                wkid = int(project.view.crs.split(':', 1)[1]) if project.view.crs.startswith('EPSG:') and project.view.crs.split(':', 1)[1].isdigit() else 3857
                layer_defs: list[dict[str, Any]] = []
                layer_uris: list[str] = []
                written_keys: dict[tuple[str, str, str], tuple[str, dict[str, Any], Any, Any]] = {}
                raster_idx = 0
                vector_idx = 0

                with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                    for idx, layer in enumerate(project.layers):
                        ref = layer.resource
                        uri = f'CIMPATH=map/layer_{idx:03d}.json'
                        layer_uris.append(uri)

                        if ref.kind == 'wms':
                            row = connection.execute('SELECT record FROM gis_wms_resources WHERE id=?', (ref.id,)).fetchone()
                            transp = round((1.0 - qgis_projects._clamp(layer.style.opacity, 0.0, 1.0)) * 100.0, 1)
                            if row is not None:
                                wms = WmsResource.model_validate_json(row[0])
                                ep, ver, lname = wms.endpoint, wms.wms_version, wms.layer_name
                            elif layer.legacy_source:
                                ep, ver, lname = layer.legacy_source.path, '1.3.0', layer.legacy_source.layer or ''
                            else:
                                raise ToolError('工程WMS连接定义缺失，无法导出 ArcGIS Pro 工程包', 404)
                            layer_defs.append({
                                'type': 'CIMWMSServiceLayer',
                                'uRI': uri,
                                'name': layer.name,
                                'visibility': layer.visible,
                                'transparency': transp,
                                'serviceConnection': {
                                    'type': 'CIMWMSServiceConnection',
                                    'url': ep,
                                    'wmsVersion': ver,
                                },
                                'subLayers': [{'name': lname}] if lname else [],
                            })
                            continue

                        identity = (ref.kind, ref.id, ref.version)
                        if identity in written_keys:
                            kind, dc, meta_obj, body_obj = written_keys[identity]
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
                                features = list(body_obj.get('features') or [])
                                geoms = [shapely.from_geojson(json.dumps(f['geometry'])) if isinstance(f.get('geometry'), dict) else None for f in features]
                                if any(g is None for g in geoms):
                                    raise ToolError(f'矢量图层“{layer.name}”包含空几何，无法导出', 422)
                                geom_types = [g.geom_type for g in geoms]
                                families = {_shapefile_geom_family(gt) for gt in geom_types}
                                if 'other' in families or len(families) > 1:
                                    gpkg_layer = f'layer_{vector_idx:03d}'
                                    converted = export_vector(
                                        body_obj,
                                        VectorExportRequest(format='gpkg', layer_name=gpkg_layer, target_crs='EPSG:4326'),
                                        default_name=f'v{vector_idx:03d}',
                                    )
                                    rel = f'data/v{vector_idx:03d}.gpkg'
                                    total += len(converted.data)
                                    if total > MAX_PACKAGE_BYTES:
                                        raise ToolError('ArcGIS Pro 导出工程包超过 2 GiB 上限', 413)
                                    archive.writestr(rel, converted.data)
                                    dc = {
                                        'type': 'CIMStandardDataConnection',
                                        'workspaceConnectionString': f'DATABASE=.\\{rel.replace("/", "\\")}',
                                        'workspaceFactory': 'Sql',
                                        'dataset': gpkg_layer,
                                        'datasetType': 'esriDTFeatureClass',
                                    }
                                else:
                                    fc_name = f'fc_{vector_idx:03d}'
                                    promote_to_multi = False
                                    if not geom_types:
                                        gtype = 'Point'
                                    elif len(set(geom_types)) == 1:
                                        gtype = geom_types[0]
                                    else:
                                        fam = next(iter(families))
                                        gtype = {'point': 'MultiPoint', 'line': 'MultiLineString', 'polygon': 'MultiPolygon'}[fam]
                                        promote_to_multi = True
                                    wkb_array = np.array([shapely.to_wkb(g) for g in geoms], dtype=object) if geoms else np.array([], dtype=object)
                                    props_list = [dict(f.get('properties') or {}) for f in features]
                                    fields, field_data, field_mask = _build_ogr_columns(props_list, allow_native_bool=False)
                                    write_kwargs: dict[str, Any] = {
                                        'layer': fc_name,
                                        'driver': 'OpenFileGDB',
                                        'geometry_type': gtype,
                                        'crs': 'EPSG:4326',
                                    }
                                    if promote_to_multi:
                                        write_kwargs['promote_to_multi'] = True
                                    pyogrio.raw.write(
                                        gdb_dir,
                                        wkb_array,
                                        field_data,
                                        fields,
                                        field_mask=field_mask or None,
                                        **write_kwargs,
                                    )
                                    gdb_created = True
                                    dc = {
                                        'type': 'CIMStandardDataConnection',
                                        'workspaceConnectionString': 'DATABASE=.\\data\\project.gdb',
                                        'workspaceFactory': 'FileGDB',
                                        'dataset': fc_name,
                                        'datasetType': 'esriDTFeatureClass',
                                    }
                                vector_idx += 1
                                written_keys[identity] = ('vector', dc, meta_obj, body_obj)
                            elif kind == 'raster' and source_stream is not None:
                                rel = f'data/r{raster_idx:03d}.tif'
                                size = 0
                                with source_stream, archive.open(rel, 'w', force_zip64=True) as target:
                                    while chunk := source_stream.read(CHUNK_BYTES):
                                        size += len(chunk)
                                        total += len(chunk)
                                        if size > MAX_UPLOAD_BYTES or total > MAX_PACKAGE_BYTES:
                                            raise ToolError('ArcGIS Pro 导出工程包超过大小上限', 413)
                                        target.write(chunk)
                                dc = {
                                    'type': 'CIMStandardDataConnection',
                                    'workspaceConnectionString': 'DATABASE=.\\data',
                                    'workspaceFactory': 'Raster',
                                    'dataset': f'r{raster_idx:03d}.tif',
                                    'datasetType': 'esriDTRasterDataset',
                                }
                                raster_idx += 1
                                written_keys[identity] = ('raster', dc, meta_obj, None)
                            elif layer.legacy_source is not None:
                                kind = 'raster' if layer.legacy_source.kind == 'raster' else 'vector'
                                dc = {
                                    'type': 'CIMStandardDataConnection',
                                    'workspaceConnectionString': f'DATABASE={layer.legacy_source.path}',
                                    'dataset': layer.legacy_source.layer or layer.name,
                                }
                            else:
                                raise ToolError(f'图层“{layer.name}”关联资源缺失，无法导出 ArcGIS Pro 工程包', 404)

                        gtypes = getattr(meta_obj, 'geometry_types', None) or []
                        gtype = gtypes[0] if gtypes else 'Polygon'
                        layer_def = build_cim_layer_definition(
                            layer.style,
                            kind,
                            layer.name,
                            geometry_type=gtype,
                            collection=body_obj,
                            descriptor=meta_obj,
                            data_connection=dc,
                            visible=layer.visible,
                            uri=uri,
                        )
                        layer_defs.append(layer_def)

                        safe_lyr = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', layer.name).strip('. ')[:60] or f'layer_{idx:03d}'
                        lyrx_text = export_lyrx_style(
                            layer.style,
                            kind,
                            layer.name,
                            geometry_type=gtype,
                            collection=body_obj,
                            descriptor=meta_obj,
                        )
                        archive.writestr(f'styles/l{idx:03d}_{safe_lyr}.lyrx', lyrx_text.encode('utf-8'))

                    if gdb_created and gdb_dir.is_dir():
                        for p in sorted(gdb_dir.iterdir()):
                            if p.is_file():
                                raw_bytes = p.read_bytes()
                                total += len(raw_bytes)
                                if total > MAX_PACKAGE_BYTES:
                                    raise ToolError('ArcGIS Pro 导出工程包超过 2 GiB 上限', 413)
                                archive.writestr(f'data/project.gdb/{p.name}', raw_bytes)

                    if project.view.basemap in ('osm', 'satellite'):
                        bm_uri = 'CIMPATH=map/geospace_basemap.json'
                        bm_url = (
                            'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
                            if project.view.basemap == 'osm'
                            else 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
                        )
                        layer_uris.append(bm_uri)
                        layer_defs.append({
                            'type': 'CIMTiledServiceLayer',
                            'uRI': bm_uri,
                            'name': 'OpenStreetMap' if project.view.basemap == 'osm' else 'Satellite Imagery',
                            'visibility': True,
                            'serviceConnection': {'type': 'CIMWebServiceConnection', 'url': bm_url},
                        })

                    mapx_doc = {
                        'type': 'CIMMapDocument',
                        'version': '3.3.0',
                        'build': 52636,
                        'mapDefinition': {
                            'type': 'CIMMap',
                            'name': project.name,
                            'uRI': 'CIMPATH=map/map.xml',
                            'spatialReference': {'wkid': wkid, 'latestWkid': wkid},
                            'defaultViewingExtent': _extent_dict_for_view(project.view),
                            'layers': layer_uris,
                        },
                        'layerDefinitions': layer_defs,
                    }
                    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', project.name).strip('. ')[:80] or 'project'
                    archive.writestr(f'{stem}.mapx', json.dumps(mapx_doc, ensure_ascii=False, indent=2).encode('utf-8'))

        size = output.tell()
        if size > MAX_PACKAGE_BYTES:
            raise ToolError('ArcGIS Pro 导出工程包超过 2 GiB 上限', 413)
        output.seek(0)
        return ExportedPackage(output, size, project.name)
    except BaseException:
        output.close()
        raise
