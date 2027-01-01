"""Bounded local-file normalization into host-independent GIS resources."""
import base64
import binascii
from contextlib import contextmanager
from datetime import date, datetime
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import zipfile
from xml.etree import ElementTree

import numpy as np
from .band_roles import spectral_info
import pyogrio
from pyogrio import raw
from pyproj import CRS, Transformer
import rasterio
from rasterio.enums import ColorInterp
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds
from shapely import from_wkb, make_valid
from shapely.geometry import mapping
from .coordinates import transform

from .data import MAX_FEATURES, GEOMETRY_TYPES, describe_collection
from .geometry import checked_collection
from .raster_core import MAX_BANDS, MAX_CELLS, MAX_PIXELS, RasterSizeError, checked_tiff_blocks, describe as describe_raster
from .registry import ToolError

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_REQUEST_BYTES = 24 * 1024 * 1024
MAX_CSV_BYTES = (MAX_REQUEST_BYTES - 64 * 1024) * 3 // 4
MAX_GDB_MEMBERS = 512
MAX_GDB_EXTRACT_BYTES = 64 * 1024 * 1024
GDB_FILE_RE = re.compile(
    r'^(?:gdb|timestamps|a[0-9a-f]{8}\.(?:gdbtable(?:\.cdf)?|gdbtablx|gdbindexes|spx|freelist|horizon)|a[0-9a-f]{8}(?:\.[A-Za-z0-9_-]{1,120})?\.atx)$',
    re.IGNORECASE,
)
VECTOR = {'.geojson', '.json', '.gpkg', '.kml', '.gml', '.gpx', '.fgb', '.zip'}
RASTER = {'.tif', '.tiff', '.img', '.jp2', '.dem', '.asc'}
TABLE = {'.csv'}
# This service does not fetch remote schemas or decode executable VRT pixels.
pyogrio.set_gdal_config_options({'GML_FETCH_REMOTE_SCHEMA': 'NO'})


def decode_upload(request):
    name = request.filename
    if not name or len(name) > 200 or name != Path(name).name or any(c in name for c in (chr(92), '/', ':', chr(0))) or any(ord(c) < 32 for c in name):
        raise ToolError('filename must be a plain file name')
    if request.components is not None:
        if request.content_base64 or Path(request.filename).suffix.lower() != '.zip':
            raise ToolError('Shapefile components require an empty ZIP upload envelope')
        output = BytesIO()
        total = 0
        with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as archive:
            for component in sorted(request.components, key=lambda item: item.filename.casefold()):
                if len(component.content_base64) > (MAX_FILE_BYTES + 2) // 3 * 4:
                    raise ToolError('Shapefile components exceed 16 MiB', 413)
                try:
                    part = base64.b64decode(component.content_base64, validate=True)
                except (ValueError, binascii.Error) as error:
                    raise ToolError('file content must be valid base64') from error
                total += len(part)
                if not part or total > MAX_FILE_BYTES:
                    raise ToolError('empty or oversized Shapefile components', 413)
                archive.writestr(zipfile.ZipInfo(component.filename, date_time=(1980, 1, 1, 0, 0, 0)), part)
        blob = output.getvalue()
        return '.zip', blob
    suffix = Path(name).suffix.lower()
    maximum = MAX_CSV_BYTES if suffix == '.csv' else MAX_FILE_BYTES
    if suffix not in VECTOR | RASTER | TABLE:
        raise ToolError('supported files: CSV points, GeoJSON/GPKG/KML/GML/GPX/FGB, Shapefile/FileGDB ZIP, TIFF/IMG/JP2/DEM/ASC')
    if getattr(request, 'csv', None) is not None and suffix not in TABLE:
        raise ToolError('CSV 选项只能用于 CSV 文件')
    if len(request.content_base64) > (maximum + 2) // 3 * 4:
        raise ToolError('CSV 超过约 18 MiB' if suffix=='.csv' else 'file exceeds 16 MiB', 413)
    try:
        blob = base64.b64decode(request.content_base64, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ToolError('file content must be valid base64') from error
    if not blob or len(blob) > maximum:
        raise ToolError('empty or oversized file', 413)
    if suffix in {'.gml', '.kml', '.gpx'}:
        upper = blob.replace(bytes([0]), b'').upper()
        if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
            raise ToolError('XML entities and document type declarations are unsupported')
    if suffix in VECTOR:
        verify_vector_signature(suffix, blob)
    return suffix, blob


def verify_vector_signature(suffix, blob):
    # Do this before any GDAL driver auto-probing can follow OGR_VRT sources.
    if suffix in {'.geojson','.json'}:
        try:
            body = json.loads(blob)
        except UnicodeDecodeError as error:
            raise ToolError('GeoJSON 文件编码错误，请另存为 UTF-8 后重新选择。') from error
        except json.JSONDecodeError as error:
            raise ToolError(f'GeoJSON 第 {error.lineno} 行第 {error.colno} 列存在语法错误，请检查引号、逗号和括号。') from error
        except (ValueError, RecursionError) as error:
            raise ToolError('GeoJSON 数值过长或嵌套过深，请简化文件。') from error
        if not isinstance(body, dict) or body.get('type') not in ('Feature','FeatureCollection'):
            raise ToolError('GeoJSON 顶层 type 应为 Feature 或 FeatureCollection，请检查文件格式。')
        if body['type'] == 'FeatureCollection' and not isinstance(body.get('features'), list):
            raise ToolError('GeoJSON 的 FeatureCollection 需要 features 数组。')
    elif suffix == '.fgb':
        if blob[:8] != bytes.fromhex('6667620366676201'): raise ToolError('invalid FlatGeobuf signature')
    elif suffix == '.gpkg':
        if blob[:16] != b'SQLite format 3'+bytes([0]) or blob[68:72] not in (b'GPKG', b'GP10'):
            raise ToolError('invalid GeoPackage signature')
    elif suffix in {'.kml','.gpx','.gml'}:
        try: root = ElementTree.fromstring(blob)
        except ElementTree.ParseError as error: raise ToolError('invalid GIS XML document') from error
        local = root.tag.split('}')[-1]
        if suffix == '.kml' and local != 'kml' or suffix == '.gpx' and local != 'gpx' or suffix == '.gml' and local != 'FeatureCollection':
            raise ToolError('XML root does not match the declared GIS format')


def json_collection(blob):
    body = json.loads(blob)
    if body['type'] == 'Feature': body = {'type':'FeatureCollection', 'features':[body]}
    if not isinstance(body.get('features'), list) or len(body['features']) > MAX_FEATURES:
        raise ToolError('GeoJSON feature limit exceeded or invalid collection', 413)
    for index, feature in enumerate(body['features']):
        if not isinstance(feature,dict) or feature.get('geometry') is None:
            fid = feature.get('id', index) if isinstance(feature,dict) else index
            raise ToolError(f'FID {fid}: null geometries require explicit cleanup before importing')
    if any(f.get('properties') is not None and not isinstance(f.get('properties'),dict) for f in body['features']):
        raise ToolError('GeoJSON feature properties must be an object or null')
    declared = body.get('crs')
    crs = 'EPSG:4326' if declared is None else declared.get('properties', {}).get('name') if isinstance(declared,dict) else None
    if crs is None: raise ToolError('invalid declared GeoJSON CRS')
    return body, crs


def _default_layer_name(filename):
    if filename.lower().endswith('.gdb.zip') and len(filename) > 8:
        return filename[:-8]
    return Path(filename).stem


def _is_gdb_zip(members):
    files = [member for member in members if not member.is_dir()]
    if not files:
        return False
    parts_list = [PurePosixPath(member.filename).parts for member in files]
    if any(len(parts) == 1 and parts[0].lower().endswith('.shp') for parts in parts_list):
        return False
    if any(member.filename.lower().endswith('.gdbtable') for member in files):
        return True
    tops = {parts[0].casefold() for parts in parts_list if len(parts) == 2 and parts[0].lower().endswith('.gdb')}
    return len(parts_list) == sum(len(p) == 2 and p[0].lower().endswith('.gdb') for p in parts_list) and len(tops) == 1


def _extract_gdb_zip(archive, root):
    members = archive.infolist()
    if not 1 <= len(members) <= MAX_GDB_MEMBERS or sum(m.file_size for m in members) > MAX_GDB_EXTRACT_BYTES:
        raise ToolError('File Geodatabase archive exceeds extraction limits', 413)
    gdb_dir = root / 'input.gdb'
    gdb_dir.mkdir()
    gdb_resolved = gdb_dir.resolve()
    top_dir = None
    seen = set()
    extract_jobs = []
    for member in members:
        name = member.filename
        relative = PurePosixPath(name)
        mode = member.external_attr >> 16
        if (
            member.flag_bits & 1
            or stat.S_ISLNK(mode)
            or relative.is_absolute()
            or not relative.parts
            or any(c in name for c in (chr(92), ':', chr(0)))
            or any(part in ('', '.', '..') for part in relative.parts)
            or len(name) > 260
            or any(ord(c) < 32 for c in name)
        ):
            raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
        if member.is_dir():
            if len(relative.parts) != 1 or not relative.parts[0].lower().endswith('.gdb'):
                raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
            folder_key = relative.parts[0].casefold()
            if top_dir is None:
                top_dir = folder_key
            elif top_dir != folder_key:
                raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
            continue
        if len(relative.parts) == 1:
            if top_dir not in (None, ''):
                raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
            top_dir = ''
            leaf = relative.parts[0]
        elif len(relative.parts) == 2 and relative.parts[0].lower().endswith('.gdb'):
            folder_key = relative.parts[0].casefold()
            if top_dir is None:
                top_dir = folder_key
            elif top_dir != folder_key:
                raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
            leaf = relative.parts[1]
        else:
            raise ToolError('File Geodatabase archive must contain regular FGDB files at root or inside a single .gdb directory')
        key = leaf.casefold()
        if key in seen or not GDB_FILE_RE.fullmatch(leaf):
            raise ToolError('duplicate or unsupported File Geodatabase component')
        seen.add(key)
        destination = gdb_dir / leaf
        if destination.parent.resolve() != gdb_resolved:
            raise ToolError('invalid archive destination')
        extract_jobs.append((member, destination, key))
    if not extract_jobs:
        raise ToolError('File Geodatabase archive contains no dataset files')
    extracted = 0
    extracted_map = {}
    for member, destination, key in extract_jobs:
        with archive.open(member) as source, destination.open('wb') as output:
            while chunk := source.read(65536):
                extracted += len(chunk)
                if extracted > MAX_GDB_EXTRACT_BYTES:
                    raise ToolError('File Geodatabase archive exceeds extraction limits', 413)
                output.write(chunk)
        extracted_map[key] = destination
    if 'a00000001.gdbtable' not in extracted_map or 'a00000001.gdbtablx' not in extracted_map:
        raise ToolError('invalid File Geodatabase signature')
    for req_key in ('a00000001.gdbtable', 'a00000001.gdbtablx'):
        if extracted_map[req_key].read_bytes()[:4] != b'\x03\x00\x00\x00':
            raise ToolError('invalid File Geodatabase signature')
    for key, path in extracted_map.items():
        if key.endswith('.gdbtable') and path.read_bytes()[:4] != b'\x03\x00\x00\x00':
            raise ToolError('invalid File Geodatabase signature')
    if 'gdb' in extracted_map and extracted_map['gdb'].read_bytes()[:4] not in (b'\x04\x00\x00\x00', b'\x05\x00\x00\x00'):
        raise ToolError('invalid File Geodatabase signature')
    return gdb_dir


@contextmanager
def vector_path(suffix, blob):
    with tempfile.TemporaryDirectory(prefix='geospace-file-') as scratch:
        root = Path(scratch)
        if suffix == '.zip':
            try:
                archive = zipfile.ZipFile(BytesIO(blob))
            except zipfile.BadZipFile as error:
                raise ToolError('invalid Shapefile or File Geodatabase ZIP') from error
            with archive:
                members = archive.infolist()
                if _is_gdb_zip(members):
                    yield _extract_gdb_zip(archive, root)
                    return
                if not 1 <= len(members) <= 16 or sum(m.file_size for m in members) > 32 * 1024 * 1024:
                    raise ToolError('Shapefile archive exceeds extraction limits', 413)
                paths = []
                seen = set()
                for member in members:
                    name = member.filename
                    relative = PurePosixPath(name)
                    mode = member.external_attr >> 16
                    if relative.is_absolute() or len(relative.parts) != 1 or any(c in name for c in (chr(92), ':', chr(0))) or name in ('.','..') or stat.S_ISLNK(mode) or member.is_dir() or member.flag_bits & 1 or len(name) > 200 or any(ord(c) < 32 for c in name):
                        raise ToolError('archive must contain regular Shapefile components at its root')
                    key = name.casefold()
                    if key in seen or relative.suffix.lower() not in {'.shp','.shx','.dbf','.prj','.cpg','.qix','.sbn','.sbx','.qpj'}:
                        raise ToolError('duplicate or unsupported archive component')
                    seen.add(key); paths.append(root / name)
                shp = [p for p in paths if p.suffix.lower() == '.shp']
                if len(shp) != 1:
                    raise ToolError('Select exactly one .shp and its matching .shx/.dbf components')
                missing = {'.shx','.dbf'} - {p.suffix.lower() for p in paths if p.stem.casefold() == shp[0].stem.casefold()}
                if missing:
                    raise ToolError('Shapefile is missing matching components: ' + ', '.join(sorted(missing)))
                if any(p.stem.casefold() != shp[0].stem.casefold() for p in paths):
                    raise ToolError('ZIP components must belong to the same Shapefile')
                extracted = 0
                for member, destination in zip(members, paths):
                    # All final paths are verified children of the private temporary root.
                    if destination.parent.resolve() != root.resolve():
                        raise ToolError('invalid archive destination')
                    with archive.open(member) as source, destination.open('wb') as output:
                        while chunk := source.read(65536):
                            extracted += len(chunk)
                            if extracted > 32 * 1024 * 1024: raise ToolError('Shapefile archive exceeds extraction limits', 413)
                            output.write(chunk)
                if shp[0].read_bytes()[:4] != bytes.fromhex('0000270a'): raise ToolError('invalid Shapefile signature')
                yield shp[0]
        else:
            path = root / ('input' + suffix); path.write_bytes(blob); yield path


def spatial_layers(path):
    expected = {
        '.geojson': 'GeoJSON', '.json': 'GeoJSON', '.gpkg': 'GPKG', '.kml': 'KML',
        '.gml': 'GML', '.gpx': 'GPX', '.fgb': 'FlatGeobuf', '.shp': 'ESRI Shapefile',
        '.gdb': 'OpenFileGDB',
    }[path.suffix.lower()]
    if path.suffix.lower() == '.gdb':
        listed = pyogrio.list_layers(path)
        layers = [{'name': str(name), 'geometry_type': str(kind)} for name, kind in listed if kind is not None]
        probe = layers[0]['name'] if layers else (str(listed[0][0]) if len(listed) else None)
        actual = (pyogrio.read_info(path, layer=probe) if probe is not None else pyogrio.read_info(path))['driver']
        if actual != expected:
            raise ToolError('vector driver does not match the declared format')
        return layers
    actual = pyogrio.read_info(path, layer=0)['driver']
    if actual not in ({'KML', 'LIBKML'} if expected == 'KML' else {expected}):
        raise ToolError('vector driver does not match the declared format')
    return [{'name': str(name), 'geometry_type': str(kind)} for name, kind in pyogrio.list_layers(path) if kind is not None]


def selected_layer(path, requested):
    layers = spatial_layers(path)
    if not layers:
        raise ToolError('file has no spatial layers')
    if requested is None:
        if len(layers) != 1:
            raise ToolError('file has multiple layers; choose one before importing')
        return layers[0]['name']
    if requested not in [l['name'] for l in layers]:
        raise ToolError('selected layer is not present in file')
    return requested


def resolve_crs(actual, supplied, override=False):
    try:
        chosen = CRS.from_user_input(supplied) if supplied else None
        known = CRS.from_user_input(actual) if actual and not override else None
    except ValueError as error:
        raise ToolError('source CRS must be a valid EPSG code') from error
    if override and chosen is None:
        raise ToolError('source CRS correction requires an explicit source_crs')
    if known and chosen and known != chosen and not override:
        raise ToolError('supplied CRS conflicts with the coordinate system declared in the file')
    if known is None and chosen is None:
        raise ToolError('file has no CRS; specify its actual source CRS before importing')
    return chosen if override else known or chosen


def scalar(value):
    if isinstance(value, np.ndarray): return [scalar(v) for v in value.tolist()]
    if isinstance(value, np.generic): value = value.item()
    if value is None or isinstance(value, (str, bool, int)): return value
    if isinstance(value, float): return value if math.isfinite(value) else None
    if isinstance(value, (date, datetime)): return value.isoformat()
    raise ToolError('unsupported attribute value type')


def import_size_error(width, height, count):
    pixels = width * height
    reason = (f'{pixels:,} 像元，超过普通导入上限 {MAX_PIXELS:,} 像元' if pixels > MAX_PIXELS
              else f'{pixels * count:,} 个波段采样值，超过上限 {MAX_CELLS:,}')
    return ToolError(f'栅格尺寸 {width}×{height}，{reason}。请使用 GeoTIFF 分块上传（/v1/files/uploads）托管导入，或先裁剪、降采样。', 413)


@contextmanager
def raster_source(blob, suffix):
    expected = {'.tif':'GTiff', '.tiff':'GTiff', '.img':'HFA', '.jp2':'JP2OpenJPEG', '.dem':'USGSDEM', '.asc':'AAIGrid'}[suffix]
    if suffix in {'.tif','.tiff'}:
        if blob[:4] not in (b'II*'+bytes([0]), b'MM'+bytes([0])+b'*', b'II+'+bytes([0]), b'MM'+bytes([0])+b'+'):
            raise ToolError('TIFF 文件解码失败，请检查文件头或格式。')
        try:
            checked_tiff_blocks(blob)
        except RasterSizeError as error:
            raise import_size_error(error.width, error.height, error.samples) from error
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO'):
        with MemoryFile(blob) as mem, mem.open(driver=expected) as ds:
            if ds.driver != expected: raise ToolError('file driver does not match the declared format')
            pixels = ds.width * ds.height
            if pixels > MAX_PIXELS or pixels * ds.count > MAX_CELLS:
                raise import_size_error(ds.width, ds.height, ds.count)
            if not 1 <= ds.count <= MAX_BANDS or any(np.dtype(t).kind not in 'uif' for t in ds.dtypes):
                raise ToolError('raster exceeds supported pixel/band/type limits', 413)
            if any(w*h*np.dtype(t).itemsize > 16*1024*1024 for (h,w),t in zip(ds.block_shapes,ds.dtypes)):
                raise ToolError('raster decoded block exceeds memory limit', 413)
            yield ds



def finite_bounds(bounds):
    if bounds is not None and len(bounds) == 4 and all(math.isfinite(x) for x in bounds):
        return [float(x) for x in bounds]
    return None


def display_crs(value):
    if not value:
        return None
    try:
        crs=CRS.from_user_input(value)
        code=crs.to_epsg()
        if code and crs.equals(CRS.from_epsg(code),ignore_axis_order=True):
            return f'EPSG:{code}'
        if crs.equals(CRS.from_epsg(4326),ignore_axis_order=True):
            return 'EPSG:4326'
    except ValueError:
        pass
    return value


def inspect(request):
    suffix, blob = decode_upload(request)
    if suffix in TABLE:
        from . import csv_points
        return {**csv_points.inspect(blob, request.csv or csv_points.CsvOptions()), 'filename': request.filename, 'byte_size': len(blob)}
    if suffix in {'.geojson','.json'}:
        body, crs = json_collection(blob)
        fields = sorted({key for f in body['features'] for key in (f.get('properties') or {})})
        return {'kind':'vector','filename':request.filename,'byte_size':len(blob),'layers':[{'name':'input','geometry_type':'Mixed','crs':display_crs(crs),'feature_count':len(body['features']),'fields':fields,'driver':'GeoJSON'}]}
    if suffix in VECTOR:
        with vector_path(suffix, blob) as path:
            result = []
            for layer in spatial_layers(path):
                info = pyogrio.read_info(path, layer=layer['name'])
                result.append({**layer, 'crs': display_crs(info['crs']), 'feature_count': int(info['features']), 'fields': [str(f) for f in info['fields']], 'driver': info['driver'], 'source_bounds': finite_bounds(info.get('total_bounds'))})
            return {'kind': 'vector', 'filename': request.filename, 'layers': result, 'byte_size': len(blob)}
    with raster_source(blob, suffix) as ds:
        return {'kind': 'raster', 'spectral': spectral_info(ds, request.filename, True), 'filename': request.filename, 'width': ds.width, 'height': ds.height, 'count': ds.count, 'crs': display_crs(ds.crs.to_string()) if ds.crs else None, 'driver': ds.driver, 'byte_size': len(blob)}


def repair_surface(source, repaired, fid, provenance):
    from shapely.geometry import MultiPolygon
    polygons = []
    audit = {'fid': str(fid), 'lines': 0, 'points': 0, 'source_area': source.area}

    def collect(part):
        if part.is_empty:
            return
        if part.geom_type == 'Polygon':
            polygons.append(part)
        elif hasattr(part, 'geoms'):
            for child in part.geoms:
                collect(child)
        elif part.geom_type in ('LineString', 'LinearRing'):
            audit['lines'] += 1
        elif part.geom_type == 'Point':
            audit['points'] += 1
        else:
            raise ToolError(f'FID {fid} 修复后包含无法识别的几何类型')

    collect(repaired)
    if not polygons:
        raise ToolError(f'FID {fid} 修复后没有有效面，不能将退化线或点作为面导入')
    surface = polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)
    audit.update(parts=len(polygons), repaired_area=surface.area, area_delta=surface.area-source.area)
    provenance['repair_area_units'] = 'source CRS units squared, before coordinate transformation'
    provenance.setdefault('surface_repairs', []).append(audit)
    return surface


def prepared_geometry(geometry, repair, provenance, fid):
    if geometry.is_empty:
        raise ToolError(f'FID {fid} 为空几何，请先清理')
    if repair and not geometry.is_valid and not geometry.is_empty:
        from .data import valid_vertical_geometry
        if valid_vertical_geometry(geometry):
            return geometry
        repaired = make_valid(geometry)
        if geometry.geom_type in ('Polygon', 'MultiPolygon'):
            repaired = repair_surface(geometry, repaired, fid, provenance)
        geometry = repaired
        provenance['repaired_feature_count'] += 1
        if geometry.is_empty or not geometry.is_valid or geometry.geom_type not in GEOMETRY_TYPES:
            raise ToolError(f'FID {fid}: geometry repair produced an empty or unsupported geometry; clean this feature explicitly before importing')
    return geometry


def normalized_geometry(geometry, repair, provenance):
    result = mapping(geometry)
    if repair and 'coordinates' in result:
        def clamp(coords):
            if coords and isinstance(coords[0], (int, float)):
                position = list(coords)
                for index, bound in ((0, 180), (1, 90)):
                    value = position[index]
                    if bound < value <= bound + 1e-8:
                        position[index] = float(bound)
                        provenance['clamped_coordinate_count'] += 1
                    elif -bound - 1e-8 <= value < -bound:
                        position[index] = float(-bound)
                        provenance['clamped_coordinate_count'] += 1
                return position
            return [clamp(item) for item in coords]
        result['coordinates'] = clamp(result['coordinates'])
    return result


def validated_import_collection(collection):
    try:
        return checked_collection(collection)
    except (ValueError, TypeError) as error:
        raise ToolError('GIS data validation failed: ' + str(error)) from error


def normalize_upload(request, *, decoded=None):
    """Validate and decode an uploaded vector, CSV, or raster file without writing to Store."""
    suffix, blob = decoded or decode_upload(request)
    name = request.name or _default_layer_name(request.filename)
    provenance = {'kind': 'uploaded_file', 'filename': request.filename, 'source_sha256': hashlib.sha256(blob).hexdigest()}
    windowed = request.filter_bounds is not None or request.feature_limit is not None
    if windowed and (suffix not in VECTOR or suffix in {'.geojson','.json'}):
        raise ToolError('此范围/分批选项适用于 GPKG、Shapefile 等矢量文件；CSV 请使用 CSV 筛选选项')
    if suffix in TABLE:
        from . import csv_points
        if request.repair_geometry or request.override_source_crs or request.layer:
            raise ToolError('CSV 点导入不使用图层选择、几何修复或声明坐标系纠正')
        crs = resolve_crs(None, request.source_crs)
        collection, details = csv_points.collection(blob, request.csv or csv_points.CsvOptions(), crs)
        provenance.update(details, driver='CSV', source_crs=crs.to_string(), output_crs='EPSG:4326')
        collection['metadata'] = {'origin': provenance}
        collection = validated_import_collection(collection)
        descriptor = describe_collection(name, collection).model_copy(update={'provenance': provenance})
        return {'kind': 'dataset', 'name': name, 'descriptor': descriptor, 'collection': collection, 'provenance': provenance}
    if request.repair_geometry and suffix in RASTER:
        raise ToolError('geometry repair is available only for vector files')
    if request.repair_geometry:
        provenance.update(geometry_repair='shapely.make_valid', repaired_feature_count=0, clamped_coordinate_count=0)
    if request.override_source_crs:
        provenance.update(source_crs_override=True)
    if suffix in {'.geojson','.json'}:
        from shapely.geometry import shape
        collection, declared = json_collection(blob)
        if request.layer not in (None,'input'): raise ToolError('selected layer is not present in file')
        if request.override_source_crs: provenance['declared_source_crs'] = declared
        crs = resolve_crs(declared, request.source_crs, request.override_source_crs)
        collection.pop('crs',None)
        forward = Transformer.from_crs(crs,'EPSG:4326',always_xy=True) if crs != CRS.from_epsg(4326) else None
        if forward or request.repair_geometry:
            for index, feature in enumerate(collection['features']):
                geometry = prepared_geometry(shape(feature['geometry']), request.repair_geometry, provenance, feature.get('id', index))
                feature['geometry'] = normalized_geometry(transform(forward.transform, geometry) if forward else geometry, request.repair_geometry, provenance)
        provenance.update(driver='GeoJSON',layer='input',source_crs=crs.to_string(),output_crs='EPSG:4326',encoding='UTF-8')
        metadata = collection.setdefault('metadata',{})
        if not isinstance(metadata,dict): raise ToolError('GeoJSON metadata must be an object')
        metadata['origin'] = provenance
        collection = validated_import_collection(collection)
        descriptor = describe_collection(name,collection).model_copy(update={'provenance':provenance})
        return {'kind': 'dataset', 'name': name, 'descriptor': descriptor, 'collection': collection, 'provenance': provenance}
    if suffix in VECTOR:
        with vector_path(suffix, blob) as path:
            layer = selected_layer(path, request.layer)
            info = pyogrio.read_info(path, layer=layer)
            if info['features'] > MAX_FEATURES and not windowed: raise ToolError('vector file exceeds feature limit；请设置研究范围或明确分批导入', 413)
            if request.override_source_crs: provenance['declared_source_crs'] = info['crs']
            crs = resolve_crs(info['crs'], request.source_crs, request.override_source_crs)
            bbox = transform_bounds('EPSG:4326',crs,*request.filter_bounds,densify_pts=21) if request.filter_bounds is not None else None
            limit=request.feature_limit or MAX_FEATURES
            meta, fids, geometries, fields = raw.read(path, layer=layer, bbox=bbox,skip_features=request.feature_offset,
                max_features=limit+1, return_fids=True, datetime_as_string=True)
            if geometries is None or len(geometries)==0:raise ToolError('所选范围/批次没有要素')
            has_more=len(geometries)>limit
            if has_more and request.feature_limit is None:raise ToolError('筛选后仍超过要素上限，请明确分批导入',413)
            if has_more:
                geometries=geometries[:limit];fids=fids[:limit];fields=[values[:limit] for values in fields]
            transformer = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True)
            features = []
            for index, wkb in enumerate(geometries):
                if wkb is None: raise ToolError(f'FID {fids[index]}: null geometries require explicit cleanup before importing')
                geometry = transform(transformer.transform, prepared_geometry(from_wkb(wkb), request.repair_geometry, provenance, fids[index]))
                features.append({'type': 'Feature', 'id': str(fids[index]), 'geometry': normalized_geometry(geometry, request.repair_geometry, provenance), 'properties': {str(field): scalar(values[index]) for field, values in zip(meta['fields'], fields)}})
            provenance.update(driver=info['driver'], layer=layer, source_crs=crs.to_string(), output_crs='EPSG:4326', encoding=meta.get('encoding'))
            if windowed:provenance.update(filter_bounds=request.filter_bounds,feature_offset=request.feature_offset,feature_limit=request.feature_limit,
                source_feature_count=int(info['features']),has_more=has_more,next_offset=request.feature_offset+len(geometries) if has_more else None)
            collection = validated_import_collection({'type': 'FeatureCollection', 'features': features, 'metadata': {'origin': provenance}})
            descriptor = describe_collection(name, collection).model_copy(update={'provenance': provenance})
            return {'kind': 'dataset', 'name': name, 'descriptor': descriptor, 'collection': collection, 'provenance': provenance,
                    'has_more': has_more, 'next_offset': provenance.get('next_offset')}
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO', GDAL_TIFF_INTERNAL_MASK=True):
        with raster_source(blob, suffix) as ds:
            if ds.driver == 'VRT': raise ToolError('external VRT resources require a controlled resource bundle')
            if request.override_source_crs: provenance['declared_source_crs'] = ds.crs.to_string() if ds.crs else None
            crs = resolve_crs(ds.crs, request.source_crs, request.override_source_crs)
            indexed = ds.count == 1 and ds.colorinterp == (ColorInterp.palette,) and ds.dtypes[0] in ('uint8', 'uint16')
            dtype, nodata = (ds.dtypes[0], None) if indexed else ('float64', float('nan'))
            normalization = 'indexed GeoTIFF with source color table and mask' if indexed else 'float64 GeoTIFF with per-band NoData masks'
            provenance.update(spectral=spectral_info(ds, request.filename), driver=ds.driver, source_crs=crs.to_string(), normalization=normalization)
            with MemoryFile() as result:
                with result.open(driver='GTiff', width=ds.width, height=ds.height, count=ds.count, crs=crs, transform=ds.transform, dtype=dtype, nodata=nodata, compress='deflate') as output:
                    for index in range(1, ds.count+1):
                        raw_values = ds.read(index, masked=True)
                        if np.dtype(raw_values.dtype).kind in 'ui' and np.dtype(raw_values.dtype).itemsize == 8:
                            valid_values = raw_values.compressed()
                            if np.any(valid_values > 2**53-1) or np.dtype(raw_values.dtype).kind == 'i' and np.any(valid_values < -(2**53-1)):
                                raise ToolError('64-bit integer pixels exceed exact float64 normalization range')
                        if indexed:
                            output.write(raw_values.filled(0), index)
                            output.write_mask(~np.ma.getmaskarray(raw_values))
                        else:
                            values = raw_values.astype('float64')
                            output.write(values.filled(float('nan')), index)
                            output.update_tags(index, GEOSPACE_SOURCE_DTYPE=ds.dtypes[index-1])
                        if ds.descriptions[index-1]: output.set_band_description(index, ds.descriptions[index-1])
                        if ds.units[index-1]: output.set_band_unit(index, ds.units[index-1])
                    output.scales = ds.scales; output.offsets = ds.offsets
                    if provenance['spectral'].get('continuous_semantics') == 'interpolated_binary_fraction':
                        # Keep the explicitly confirmed numerical interpretation across normalized imports.
                        output.update_tags(**{k:ds.tags()[k] for k in
                            ('GEOSPACE_SEMANTICS', 'GEOSPACE_RESAMPLING', 'GEOSPACE_SOURCE_ROLE')})
                    if indexed:
                        output.write_colormap(1, ds.colormap(1))
                    else:
                        supported_colors = (ColorInterp.gray, ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha)
                        output.colorinterp = tuple(color if color in supported_colors else ColorInterp.undefined for color in ds.colorinterp)
                normalized = result.read()
    descriptor = describe_raster(normalized, name, provenance=provenance)
    return {'kind': 'raster', 'name': name, 'descriptor': descriptor, 'blob': normalized, 'provenance': provenance}


def imported(request, store):
    decoded = decode_upload(request)
    normalized = normalize_upload(request, decoded=decoded)
    from .import_projection import vector_copy, converted_raster
    descriptor = normalized['descriptor']
    source = decoded[1]
    if normalized['kind'] == 'dataset':
        projected = vector_copy(request, normalized) if request.target_crs else None
        try: store.save_dataset(descriptor, normalized['collection'], original=source, projected=projected)
        except Exception as error: raise ToolError('GIS resource storage unavailable', 503) from error
        result = {'kind': 'dataset', 'descriptor': descriptor, 'resource': {'kind': 'dataset', 'id': descriptor.id, 'version': descriptor.version}}
        if 'has_more' in normalized:
            result['has_more'] = normalized['has_more']
            result['next_offset'] = normalized['next_offset']
        return result
    if request.target_crs:
        return converted_raster(store,request,descriptor,normalized['blob'],original_bytes=source)
    try: store.save_raster(descriptor, normalized['blob'], original=source)
    except Exception as error: raise ToolError('GIS resource storage unavailable', 503) from error
    return {'kind': 'raster', 'descriptor': descriptor, 'resource': {'kind': 'raster', 'id': descriptor.id, 'version': descriptor.version}}
