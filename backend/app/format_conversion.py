"""Bounded multi-format spatial export and stateless file conversion."""
from dataclasses import dataclass
from io import StringIO
import csv
import json
import math
from pathlib import Path
import re
import tempfile
from typing import Any, Literal
from urllib.parse import quote
import warnings
import zipfile

import numpy as np
import pyogrio.raw
from pydantic import Field, field_validator, model_validator
from pyproj import CRS, Transformer
import rasterio
from rasterio.enums import ColorInterp
from rasterio.warp import Resampling, calculate_default_transform, reproject
import shapely
from shapely.geometry import mapping, shape
from .coordinates import transform as transform_geometry

from . import file_resources
from .data import MAX_FEATURES
from .file_api import FileUpload
from .import_projection import categorical_bands
from .raster_core import MAX_CELLS, MAX_PIXELS, band_values, clean_band_name, opened
from .registry import ToolError
from .schemas import StrictModel

MAX_EXPORT_BYTES = 32 * 1024 * 1024

VECTOR_FORMATS: dict[str, dict[str, Any]] = {
    'geojson': {
        'ext': '.geojson',
        'driver': 'GeoJSON',
        'media_type': 'application/geo+json',
        'supports_reproject': True,
        'description': 'GeoJSON FeatureCollection (UTF-8 JSON)',
    },
    'geojsonseq': {
        'ext': '.geojsonl',
        'driver': 'GeoJSONSeq',
        # Avoid 'json' substring so gateway HTTP proxy returns raw line-delimited bytes intact.
        'media_type': 'application/x-geo-seq',
        'supports_reproject': True,
        'description': 'Newline-delimited GeoJSON Feature Sequence',
    },
    'gpkg': {
        'ext': '.gpkg',
        'driver': 'GPKG',
        'media_type': 'application/geopackage+sqlite3',
        'supports_reproject': True,
        'description': 'OGC GeoPackage (.gpkg)',
    },
    'shapefile': {
        'ext': '.zip',
        'driver': 'ESRI Shapefile',
        'media_type': 'application/zip',
        'supports_reproject': True,
        'description': 'ESRI Shapefile ZIP bundle (.shp/.shx/.dbf/.prj/.cpg)',
    },
    'filegdb': {
        'ext': '.gdb.zip',
        'driver': 'OpenFileGDB',
        'media_type': 'application/zip',
        'supports_reproject': True,
        'description': 'Esri File Geodatabase ZIP (.gdb.zip, ArcGIS Pro & QGIS native)',
    },
    'fgb': {
        'ext': '.fgb',
        'driver': 'FlatGeobuf',
        'media_type': 'application/octet-stream',
        'supports_reproject': True,
        'description': 'FlatGeobuf binary vector (.fgb)',
    },
    'kml': {
        'ext': '.kml',
        'driver': 'KML',
        'media_type': 'application/vnd.google-earth.kml+xml',
        'supports_reproject': False,
        'description': 'Keyhole Markup Language (.kml, EPSG:4326 only)',
    },
    'gml': {
        'ext': '.gml',
        'driver': 'GML',
        'media_type': 'application/gml+xml',
        'supports_reproject': True,
        'description': 'OGC Geography Markup Language (.gml)',
    },
    'gpx': {
        'ext': '.gpx',
        'driver': 'GPX',
        'media_type': 'application/gpx+xml',
        'supports_reproject': False,
        'description': 'GPS Exchange Format (.gpx, Point/LineString in EPSG:4326 only)',
    },
    'csv': {
        'ext': '.csv',
        'driver': 'CSV',
        'media_type': 'text/csv; charset=utf-8',
        'supports_reproject': True,
        'description': 'CSV attribute table with optional lon/lat/x/y and WKT geometry',
    },
}

RASTER_FORMATS: dict[str, dict[str, Any]] = {
    'gtiff': {
        'ext': '.tif',
        'driver': 'GTiff',
        'media_type': 'image/tiff',
        'supports_reproject': True,
        'description': 'GeoTIFF (.tif) with deflate/lzw/zstd compression',
    },
    'cog': {
        'ext': '.tif',
        'driver': 'COG',
        'media_type': 'image/tiff',
        'supports_reproject': True,
        'description': 'Cloud Optimized GeoTIFF (.tif)',
    },
    'asc': {
        'ext': '.asc',
        'driver': 'AAIGrid',
        'media_type': 'text/plain; charset=utf-8',
        'supports_reproject': True,
        'description': 'Arc/Info ASCII Grid (.asc, single-band north-up)',
    },
    'img': {
        'ext': '.img',
        'driver': 'HFA',
        'media_type': 'application/octet-stream',
        'supports_reproject': True,
        'description': 'ERDAS Imagine HFA (.img)',
    },
    'jp2': {
        'ext': '.jp2',
        'driver': 'JP2OpenJPEG',
        'media_type': 'image/jp2',
        'supports_reproject': True,
        'description': 'JPEG 2000 (.jp2, uint8/int16/uint16)',
    },
    'png': {
        'ext': '.png',
        'driver': 'PNG',
        'media_type': 'image/png',
        'supports_reproject': True,
        'description': 'PNG preview/image with auxiliary georeference (uint8)',
    },
    'jpeg': {
        'ext': '.jpg',
        'driver': 'JPEG',
        'media_type': 'image/jpeg',
        'supports_reproject': True,
        'description': 'JPEG image (uint8, 1 or 3 bands)',
    },
}

VECTOR_ALIASES = {
    'json': 'geojson',
    'geojsonl': 'geojsonseq',
    'ndjson': 'geojsonseq',
    'geopackage': 'gpkg',
    'shp': 'shapefile',
    'shapefile_zip': 'shapefile',
    'zip': 'shapefile',
    'gdb': 'filegdb',
    'fgdb': 'filegdb',
    'gdb_zip': 'filegdb',
    'file_gdb': 'filegdb',
    'flatgeobuf': 'fgb',
}

RASTER_ALIASES = {
    'tif': 'gtiff',
    'tiff': 'gtiff',
    'geotiff': 'gtiff',
    'aaigrid': 'asc',
    'hfa': 'img',
    'erdas': 'img',
    'jpeg2000': 'jp2',
    'jpg': 'jpeg',
}


def normalize_vector_format(value: str) -> str:
    key = value.strip().lower().lstrip('.')
    key = VECTOR_ALIASES.get(key, key)
    if key not in VECTOR_FORMATS:
        raise ToolError(
            f'不支持的矢量导出格式 "{value}"；可选：{", ".join(sorted(VECTOR_FORMATS))}',
            422,
        )
    return key


def normalize_raster_format(value: str) -> str:
    key = value.strip().lower().lstrip('.')
    key = RASTER_ALIASES.get(key, key)
    if key not in RASTER_FORMATS:
        raise ToolError(
            f'不支持的栅格导出格式 "{value}"；可选：{", ".join(sorted(RASTER_FORMATS))}',
            422,
        )
    return key


def classify_format(value: str) -> tuple[Literal['vector', 'raster'], str]:
    key = value.strip().lower().lstrip('.')
    vec = VECTOR_ALIASES.get(key, key)
    if vec in VECTOR_FORMATS:
        return 'vector', vec
    ras = RASTER_ALIASES.get(key, key)
    if ras in RASTER_FORMATS:
        return 'raster', ras
    raise ToolError(
        f'不支持的导出格式 "{value}"；矢量可选 {", ".join(sorted(VECTOR_FORMATS))}，栅格可选 {", ".join(sorted(RASTER_FORMATS))}',
        422,
    )


def supported_formats() -> dict[str, Any]:
    """Return all supported import and export formats with constraints and options."""
    return {
        'import': {
            'vector': sorted(ext for ext in file_resources.VECTOR),
            'raster': sorted(ext for ext in file_resources.RASTER),
            'table': sorted(ext for ext in file_resources.TABLE),
        },
        'export': {
            'vector': {
                name: {
                    'extension': spec['ext'],
                    'driver': spec['driver'],
                    'media_type': spec['media_type'],
                    'supports_reproject': spec['supports_reproject'],
                    'description': spec['description'],
                }
                for name, spec in VECTOR_FORMATS.items()
            },
            'raster': {
                name: {
                    'extension': spec['ext'],
                    'driver': spec['driver'],
                    'media_type': spec['media_type'],
                    'supports_reproject': spec['supports_reproject'],
                    'description': spec['description'],
                }
                for name, spec in RASTER_FORMATS.items()
            },
        },
        'options': {
            'vector': ['target_crs', 'layer_name', 'encoding', 'include_wkt', 'filename_stem'],
            'raster': ['target_crs', 'resampling', 'bands', 'dtype', 'compress', 'nodata', 'stretch', 'filename_stem'],
            'resampling': ['nearest', 'bilinear', 'cubic', 'average'],
            'compress': ['deflate', 'lzw', 'zstd', 'none'],
            'dtype': ['uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32', 'float64'],
            'stretch': ['none', 'minmax', 'percentile'],
            'encoding': ['UTF-8', 'GBK', 'GB18030', 'LATIN1'],
        },
    }


@dataclass(frozen=True)
class ConvertedFile:
    data: bytes
    media_type: str
    filename: str
    format: str
    crs: str
    kind: Literal['vector', 'raster']
    headers: dict[str, str]


class VectorExportRequest(StrictModel):
    format: str = Field(min_length=1, max_length=40)
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$')
    layer_name: str | None = Field(default=None, min_length=1, max_length=80)
    encoding: Literal['UTF-8', 'GBK', 'GB18030', 'LATIN1'] = 'UTF-8'
    include_wkt: bool = Field(default=True, strict=True)
    filename_stem: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator('format')
    @classmethod
    def check_format(cls, value: str) -> str:
        return normalize_vector_format(value)


class RasterExportRequest(StrictModel):
    format: str = Field(min_length=1, max_length=40)
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$')
    resampling: Literal['nearest', 'bilinear', 'cubic', 'average'] = 'nearest'
    binary_mask_to_continuous: bool = Field(default=False, strict=True)
    bands: list[int] | None = Field(default=None, min_length=1, max_length=16)
    dtype: Literal['uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32', 'float64'] | None = None
    compress: Literal['deflate', 'lzw', 'zstd', 'none'] = 'deflate'
    nodata: float | None = Field(default=None, allow_inf_nan=False)
    stretch: Literal['none', 'minmax', 'percentile'] | None = None
    filename_stem: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator('format')
    @classmethod
    def check_format(cls, value: str) -> str:
        return normalize_raster_format(value)

    @field_validator('bands')
    @classmethod
    def check_bands(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        for b in value:
            if type(b) is not int or not 1 <= b <= 16:
                raise ValueError('波段编号必须为 1–16 之间的整数')
        return value


class LayerExportRequest(StrictModel):
    format: str = Field(min_length=1, max_length=40)
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$')
    layer_name: str | None = Field(default=None, min_length=1, max_length=80)
    encoding: Literal['UTF-8', 'GBK', 'GB18030', 'LATIN1'] | None = None
    include_wkt: bool | None = Field(default=None, strict=True)
    resampling: Literal['nearest', 'bilinear', 'cubic', 'average'] | None = None
    binary_mask_to_continuous: bool | None = Field(default=None, strict=True)
    bands: list[int] | None = Field(default=None, min_length=1, max_length=16)
    dtype: Literal['uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32', 'float64'] | None = None
    compress: Literal['deflate', 'lzw', 'zstd', 'none'] | None = None
    nodata: float | None = Field(default=None, allow_inf_nan=False)
    stretch: Literal['none', 'minmax', 'percentile'] | None = None
    filename_stem: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode='after')
    def check_format_known(self):
        classify_format(self.format)
        return self

    def to_vector_request(self) -> VectorExportRequest:
        raster_only = [
            k for k in ('bands', 'dtype', 'compress', 'nodata', 'resampling', 'stretch', 'binary_mask_to_continuous')
            if getattr(self, k) is not None
        ]
        if raster_only:
            raise ToolError(f'矢量导出不支持栅格参数：{", ".join(raster_only)}', 422)
        fmt = normalize_vector_format(self.format)
        return VectorExportRequest(
            format=fmt,
            target_crs=self.target_crs,
            layer_name=self.layer_name,
            encoding=self.encoding or 'UTF-8',
            include_wkt=True if self.include_wkt is None else self.include_wkt,
            filename_stem=self.filename_stem,
        )

    def to_raster_request(self) -> RasterExportRequest:
        vector_only = [
            k for k in ('layer_name', 'encoding', 'include_wkt')
            if getattr(self, k) is not None
        ]
        if vector_only:
            raise ToolError(f'栅格导出不支持矢量参数：{", ".join(vector_only)}', 422)
        fmt = normalize_raster_format(self.format)
        return RasterExportRequest(
            format=fmt,
            target_crs=self.target_crs,
            resampling=self.resampling or 'nearest',
            binary_mask_to_continuous=self.binary_mask_to_continuous is True,
            bands=self.bands,
            dtype=self.dtype,
            compress=self.compress or 'deflate',
            nodata=self.nodata,
            stretch=self.stretch,
            filename_stem=self.filename_stem,
        )


class FileConvertRequest(StrictModel):
    upload: FileUpload
    format: str = Field(min_length=1, max_length=40)
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$')
    layer_name: str | None = Field(default=None, min_length=1, max_length=80)
    encoding: Literal['UTF-8', 'GBK', 'GB18030', 'LATIN1'] | None = None
    include_wkt: bool | None = Field(default=None, strict=True)
    resampling: Literal['nearest', 'bilinear', 'cubic', 'average'] | None = None
    binary_mask_to_continuous: bool | None = Field(default=None, strict=True)
    bands: list[int] | None = Field(default=None, min_length=1, max_length=16)
    dtype: Literal['uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32', 'float64'] | None = None
    compress: Literal['deflate', 'lzw', 'zstd', 'none'] | None = None
    nodata: float | None = Field(default=None, allow_inf_nan=False)
    stretch: Literal['none', 'minmax', 'percentile'] | None = None
    filename_stem: str | None = Field(default=None, min_length=1, max_length=120)

    def as_layer_request(self) -> LayerExportRequest:
        return LayerExportRequest(
            format=self.format,
            target_crs=self.target_crs,
            layer_name=self.layer_name,
            encoding=self.encoding,
            include_wkt=self.include_wkt,
            resampling=self.resampling,
            binary_mask_to_continuous=self.binary_mask_to_continuous,
            bands=self.bands,
            dtype=self.dtype,
            compress=self.compress,
            nodata=self.nodata,
            stretch=self.stretch,
            filename_stem=self.filename_stem,
        )


def _validate_crs(code: str | None, default: str = 'EPSG:4326') -> tuple[CRS, str]:
    text = code or default
    try:
        crs = CRS.from_user_input(text)
    except Exception as error:
        raise ToolError(f'无效的目标坐标系 "{text}"', 422) from error
    if not (crs.is_geographic or crs.is_projected) or len(crs.axis_info) != 2:
        raise ToolError(f'目标坐标系必须为二维地理或投影坐标系："{text}"', 422)
    return crs, crs.to_string()


def _safe_ascii_stem(raw_name: str | None, fallback: str) -> str:
    stem = re.sub(r'[^A-Za-z0-9_-]+', '_', str(raw_name or '')).strip('_')
    return (stem[:48] if stem else fallback)


def _content_disposition(ascii_filename: str, display_filename: str | None = None) -> str:
    header = f'attachment; filename="{ascii_filename}"'
    if display_filename and display_filename != ascii_filename:
        header += f"; filename*=UTF-8''{quote(display_filename)}"
    return header


def _serialize_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _shapefile_geom_family(geom_type: str) -> str:
    if geom_type in ('Point', 'MultiPoint'):
        return 'point'
    if geom_type in ('LineString', 'MultiLineString'):
        return 'line'
    if geom_type in ('Polygon', 'MultiPolygon'):
        return 'polygon'
    return 'other'


def _build_ogr_columns(
    properties_list: list[dict[str, Any]],
    *,
    allow_native_bool: bool,
) -> tuple[list[str], list[np.ndarray], list[np.ndarray]]:
    """Infer uniform column types for pyogrio.raw.write with explicit NULL masks."""
    keys: list[str] = []
    seen_keys: set[str] = set()
    for props in properties_list:
        for k in props:
            sk = str(k)
            if sk not in seen_keys:
                seen_keys.add(sk)
                keys.append(sk)

    if not keys:
        return [], [], []

    fields: list[str] = []
    field_data: list[np.ndarray] = []
    field_mask: list[np.ndarray] = []
    n = len(properties_list)

    for key in keys:
        raw_vals = [props.get(key) for props in properties_list]
        non_null = [v for v in raw_vals if v is not None]
        mask = np.array([v is None for v in raw_vals], dtype=bool)
        fields.append(key)
        field_mask.append(mask)

        if non_null and all(isinstance(v, bool) for v in non_null):
            if allow_native_bool:
                arr = np.array([bool(v) if v is not None else False for v in raw_vals], dtype=bool)
            else:
                arr = np.array([1 if v is True else 0 for v in raw_vals], dtype=np.int32)
            field_data.append(arr)
        elif non_null and all(isinstance(v, int) and not isinstance(v, bool) for v in non_null):
            if all(-(2**63) <= v <= 2**63 - 1 for v in non_null):
                arr = np.array([int(v) if v is not None else 0 for v in raw_vals], dtype=np.int64)
            else:
                arr = np.array([float(v) if v is not None else np.nan for v in raw_vals], dtype=np.float64)
            field_data.append(arr)
        elif non_null and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
            arr = np.array([float(v) if (v is not None and math.isfinite(float(v))) else np.nan for v in raw_vals], dtype=np.float64)
            field_data.append(arr)
        else:
            arr = np.empty(n, dtype=object)
            for idx, v in enumerate(raw_vals):
                arr[idx] = None if v is None else str(_serialize_scalar(v))
            field_data.append(arr)

    return fields, field_data, field_mask


def export_vector(
    collection: dict[str, Any],
    request: VectorExportRequest,
    *,
    default_name: str = 'layer',
) -> ConvertedFile:
    """Convert an internal WGS84 GeoJSON FeatureCollection to the requested vector format."""
    fmt = request.format
    spec = VECTOR_FORMATS[fmt]
    dst_crs, dst_crs_str = _validate_crs(request.target_crs, 'EPSG:4326')

    if fmt in ('kml', 'gpx') and dst_crs != CRS.from_epsg(4326):
        raise ToolError(f'{fmt.upper()} 格式仅支持 WGS84 (EPSG:4326) 坐标系', 422)

    features = list(collection.get('features') or [])
    if len(features) > MAX_FEATURES:
        raise ToolError('矢量要素数超出安全导出上限', 413)

    need_transform = dst_crs != CRS.from_epsg(4326)
    transformer = Transformer.from_crs('EPSG:4326', dst_crs, always_xy=True) if need_transform else None

    geoms = []
    props_list: list[dict[str, Any]] = []
    raw_features: list[dict[str, Any]] = []
    geom_types: list[str] = []

    for feat in features:
        raw_geom = feat.get('geometry') if isinstance(feat, dict) else None
        if raw_geom is None:
            raise ToolError('存在空几何要素，请先清理后再导出', 422)
        geom = shape(raw_geom)
        if need_transform:
            geom = transform_geometry(transformer.transform, geom)
        geoms.append(geom)
        geom_types.append(geom.geom_type)
        props = dict((feat.get('properties') or {}) if isinstance(feat, dict) else {})
        props_list.append(props)
        item: dict[str, Any] = {
            'type': 'Feature',
            'geometry': mapping(geom),
            'properties': props,
        }
        if feat.get('id') is not None:
            item['id'] = feat['id']
        raw_features.append(item)

    if fmt == 'gpx':
        unsupported = sorted(set(geom_types) - {'Point', 'LineString', 'MultiLineString'})
        if unsupported:
            raise ToolError(
                f'GPX 格式仅支持 Point / LineString / MultiLineString，不支持 {", ".join(unsupported)}',
                422,
            )

    stem_display = (request.filename_stem or default_name or 'layer').strip() or 'layer'
    stem_ascii = _safe_ascii_stem(stem_display, 'layer')
    out_filename = f'{stem_ascii}{spec["ext"]}'
    display_filename = f'{stem_display}{spec["ext"]}'
    layer_name = (request.layer_name or stem_display)[:80]

    data: bytes
    if fmt == 'geojson':
        out_fc: dict[str, Any] = {'type': 'FeatureCollection', 'features': raw_features}
        if need_transform:
            out_fc['crs'] = {'type': 'name', 'properties': {'name': dst_crs_str}}
        data = json.dumps(out_fc, ensure_ascii=False, indent=2).encode('utf-8')

    elif fmt == 'geojsonseq':
        lines = [json.dumps(f, ensure_ascii=False, separators=(',', ':')) for f in raw_features]
        data = ('\n'.join(lines) + ('\n' if lines else '')).encode('utf-8')

    elif fmt == 'csv':
        buf = StringIO()
        all_keys: list[str] = []
        seen: set[str] = set()
        for props in props_list:
            for k in props:
                sk = str(k)
                if sk not in seen:
                    seen.add(sk)
                    all_keys.append(sk)

        is_all_points = bool(geom_types) and all(gt == 'Point' for gt in geom_types)
        x_col, y_col = ('lon', 'lat') if dst_crs.is_geographic else ('x', 'y')
        if x_col in seen or y_col in seen:
            x_col, y_col = '_geom_x', '_geom_y'

        header = list(all_keys)
        if is_all_points:
            header.extend([x_col, y_col])
        if request.include_wkt:
            wkt_col = '_geom_wkt' if 'wkt' in seen else 'wkt'
            header.append(wkt_col)

        writer = csv.writer(buf, lineterminator='\n')
        writer.writerow(header)
        for geom, props in zip(geoms, props_list):
            row = [_serialize_scalar(props.get(k)) for k in all_keys]
            if is_all_points:
                row.extend([geom.x, geom.y])
            if request.include_wkt:
                row.append(geom.wkt)
            writer.writerow(row)
        try:
            text_bytes = buf.getvalue().encode(request.encoding)
        except UnicodeEncodeError as error:
            raise ToolError(
                f'属性中包含无法使用 {request.encoding} 编码的字符，请改用 UTF-8 或 GB18030',
                422,
            ) from error
        data = (b'\xef\xbb\xbf' + text_bytes) if request.encoding == 'UTF-8' else text_bytes

    else:
        # OGR vector formats written via pyogrio.raw.write
        promote_to_multi = None
        if fmt in ('shapefile', 'filegdb'):
            families = {_shapefile_geom_family(gt) for gt in geom_types}
            if 'other' in families or len(families) > 1:
                label = 'ESRI Shapefile' if fmt == 'shapefile' else 'File Geodatabase 单要素类'
                raise ToolError(
                    f'{label} 要求单一几何大类（Point / LineString / Polygon），不支持混合类型',
                    422,
                )
            if not geom_types:
                geometry_type = 'Point'
            elif len(set(geom_types)) == 1:
                geometry_type = geom_types[0]
            else:
                fam = next(iter(families))
                geometry_type = {'point': 'MultiPoint', 'line': 'MultiLineString', 'polygon': 'MultiPolygon'}[fam]
                promote_to_multi = True
        elif not geom_types:
            geometry_type = 'Point' if fmt == 'gpx' else 'Unknown'
        elif len(set(geom_types)) == 1:
            geometry_type = geom_types[0]
        else:
            geometry_type = 'Unknown'

        wkb_array = np.array([shapely.to_wkb(g) for g in geoms], dtype=object) if geoms else np.array([], dtype=object)
        fields, field_data, field_mask = _build_ogr_columns(
            props_list,
            allow_native_bool=(fmt in ('gpkg', 'fgb')),
        )

        with tempfile.TemporaryDirectory(prefix='geospace-vexport-') as scratch:
            root = Path(scratch)
            out_ext = '.shp' if fmt == 'shapefile' else '.gdb' if fmt == 'filegdb' else spec['ext']
            out_path = root / f'{stem_ascii}{out_ext}'
            gdb_layer = re.sub(r'[^A-Za-z0-9_]', '_', layer_name)[:64] or 'layer'
            if not (gdb_layer[0].isalpha() or gdb_layer[0] == '_'):
                gdb_layer = ('L_' + gdb_layer)[:64]
            kwargs: dict[str, Any] = {
                'driver': spec['driver'],
                'geometry_type': geometry_type,
                'crs': dst_crs_str,
            }
            if fmt in ('gpkg', 'kml'):
                kwargs['layer'] = layer_name
            elif fmt == 'filegdb':
                kwargs['layer'] = gdb_layer
            if fmt == 'shapefile':
                kwargs['encoding'] = request.encoding
                if promote_to_multi:
                    kwargs['promote_to_multi'] = True
            elif fmt == 'filegdb' and promote_to_multi:
                kwargs['promote_to_multi'] = True
            if fmt == 'gpx':
                kwargs['dataset_options'] = {'GPX_USE_EXTENSIONS': 'YES'}

            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)
                pyogrio.raw.write(
                    out_path,
                    wkb_array,
                    field_data,
                    fields,
                    field_mask=field_mask or None,
                    **kwargs,
                )

            if fmt == 'shapefile':
                allowed_exts = {'.shp', '.shx', '.dbf', '.prj', '.cpg'}
                sidecars = sorted(
                    p for p in root.iterdir()
                    if p.is_file() and p.stem == stem_ascii and p.suffix.lower() in allowed_exts
                )
                if not any(p.suffix.lower() == '.shp' for p in sidecars):
                    raise ToolError('Shapefile 导出未生成主 .shp 文件', 500)
                zip_path = root / f'{stem_ascii}.zip'
                with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                    for p in sidecars:
                        info = zipfile.ZipInfo(p.name, date_time=(1980, 1, 1, 0, 0, 0))
                        zf.writestr(info, p.read_bytes())
                data = zip_path.read_bytes()
            elif fmt == 'filegdb':
                gdb_files = sorted(p for p in out_path.iterdir() if p.is_file())
                if not gdb_files or not any(p.name.lower() == 'a00000001.gdbtable' for p in gdb_files):
                    raise ToolError('File Geodatabase 导出未生成有效数据表', 500)
                zip_path = root / f'{stem_ascii}.gdb.zip'
                folder = f'{stem_ascii}.gdb'
                with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                    for p in gdb_files:
                        info = zipfile.ZipInfo(f'{folder}/{p.name}', date_time=(1980, 1, 1, 0, 0, 0))
                        zf.writestr(info, p.read_bytes())
                data = zip_path.read_bytes()
            else:
                data = out_path.read_bytes()

    if len(data) > MAX_EXPORT_BYTES:
        raise ToolError('导出文件超过 32 MiB 限制，请筛选要素或精简属性后重试', 413)

    headers = {
        'Content-Disposition': _content_disposition(out_filename, display_filename),
        'X-Content-Type-Options': 'nosniff',
        'X-GeoSpace-Export-Format': fmt,
        'X-GeoSpace-Export-CRS': dst_crs_str,
        'X-GeoSpace-Feature-Count': str(len(features)),
    }
    return ConvertedFile(
        data=data,
        media_type=spec['media_type'],
        filename=out_filename,
        format=fmt,
        crs=dst_crs_str,
        kind='vector',
        headers=headers,
    )


def _stretch_band(
    values: np.ndarray,
    valid: np.ndarray,
    mode: Literal['none', 'minmax', 'percentile'],
    target_dtype: str,
) -> np.ndarray:
    info = np.iinfo(np.dtype(target_dtype))
    out_min = 0.0
    out_max = float(info.max)
    valid_vals = values[valid]
    if valid_vals.size == 0 or mode == 'none':
        return values
    if mode == 'percentile':
        lo, hi = np.percentile(valid_vals, [2.0, 98.0])
    else:
        lo, hi = float(valid_vals.min()), float(valid_vals.max())
    stretched = np.zeros_like(values, dtype='float64')
    if hi <= lo:
        stretched[valid] = out_max if hi > 0 else 0.0
    else:
        norm = np.clip((values[valid] - lo) / (hi - lo), 0.0, 1.0)
        stretched[valid] = out_min + norm * (out_max - out_min)
    return stretched


def _free_integer_nodata(arrays, masks, info):
    """Find a code unused by every valid, rounded band, or None if the type is full."""
    preferred = -9999 if info.min <= -9999 else 0
    if not any(np.any(valid & (a == preferred)) for a, valid in zip(arrays, masks)):
        return preferred

    # At most N + 1 candidates for N pixels, even for a uint32 destination.
    cells = sum(a.size for a in arrays)
    high = info.max if info.bits <= 16 else cells
    low = max(info.min, high - cells)
    used = np.zeros(high - low + 1, dtype=bool)
    for a, valid in zip(arrays, masks):
        selected = a[valid & (a >= low) & (a <= high)]
        used[selected.astype('int64') - low] = True
    return None if used.all() else high - int(np.argmin(used[::-1]))


def export_raster(
    descriptor: Any,
    blob: Any,
    request: RasterExportRequest,
    *,
    default_name: str = 'raster',
) -> ConvertedFile:
    """Convert an internal GeoTIFF raster (including ManagedRasterFile) to the requested format."""
    fmt = request.format
    spec = RASTER_FORMATS[fmt]

    with opened(blob) as ds:
        bands = list(request.bands or range(1, ds.count + 1))
        for b in bands:
            if b > ds.count:
                raise ToolError(f'波段编号 {b} 超出源栅格波段数 ({ds.count})', 422)

        categorical = categorical_bands(ds, descriptor).intersection(bands)
        band_arrays: list[np.ndarray] = []
        valid_masks: list[np.ndarray] = []
        descriptions: list[str] = []
        units: list[str | None] = []
        for b in bands:
            vals, mask = band_values(ds, b)
            band_arrays.append(vals)
            valid_masks.append(mask)
            descriptions.append(ds.descriptions[b - 1] or f'Band {b}')
            units.append(ds.units[b - 1])

        src_crs = CRS.from_user_input(ds.crs)
        if request.target_crs:
            dst_crs, dst_crs_str = _validate_crs(request.target_crs)
        else:
            dst_crs, dst_crs_str = src_crs, src_crs.to_string()

        need_reproject = dst_crs != src_crs
        continuous_mask = request.binary_mask_to_continuous
        if continuous_mask:
            # Explicit semantic conversion is NOT a general exemption for classification/QA.
            # Only a server-generated, single 0/1 analytical mask can be treated as 0..1
            # continuous values. A nominal land-cover code or bitfield is never interpolated.
            operation = (getattr(descriptor, 'provenance', {}) or {}).get('operation') or {}
            binary_semantics = str(operation.get('output_semantics', '')).startswith('binary mask:')
            if (getattr(descriptor, 'role', None) != 'mask' or not binary_semantics
                    or len(bands) != 1 or ds.count != 1 or ds.colorinterp[0] in (ColorInterp.alpha, ColorInterp.palette)
                    or not valid_masks[0].any()
                    or not np.all(np.isin(band_arrays[0][valid_masks[0]], [0, 1]))):
                raise ToolError('连续化仅支持本服务产生的单波段 0/1 分析掩膜；分类编码和 QA 不允许连续化。', 422)
            if (not need_reproject or request.resampling not in ('bilinear', 'average')
                    or fmt not in ('gtiff', 'cog') or request.dtype not in (None, 'float32', 'float64')
                    or request.stretch not in (None, 'none')):
                raise ToolError('连续化必须重投影，选 bilinear 或 average，导出浮点 GeoTIFF/COG，不得拉伸。', 422)
            categorical = set()
            descriptions = ['Interpolated binary proportion (continuous)']
            units = [None]
        if need_reproject:
            if categorical and request.resampling != 'nearest':
                raise ToolError(
                    f'分类、掩膜或 QA 波段 {sorted(categorical)} 不能使用 {request.resampling} 插值。'
                    '请选择最邻近重采样（nearest），或仅导出连续波段。只有分析二值掩膜可显式确认连续化。', 422,
                )
            dst_transform, dst_width, dst_height = calculate_default_transform(
                src_crs, dst_crs, ds.width, ds.height, *ds.bounds
            )
            if dst_width * dst_height > MAX_PIXELS or dst_width * dst_height * len(bands) > MAX_CELLS:
                raise ToolError('重投影后栅格超过像元上限', 413)
            reproj_arrays: list[np.ndarray] = []
            reproj_masks: list[np.ndarray] = []
            resampling_alg = getattr(Resampling, request.resampling)
            for vals, mask in zip(band_arrays, valid_masks):
                dst_arr = np.full((dst_height, dst_width), np.nan, dtype='float64')
                reproject(
                    np.where(mask, vals, np.nan),
                    dst_arr,
                    src_transform=ds.transform,
                    src_crs=src_crs,
                    src_nodata=np.nan,
                    dst_transform=dst_transform,
                    dst_crs=dst_crs,
                    dst_nodata=np.nan,
                    resampling=resampling_alg,
                )
                reproj_arrays.append(dst_arr)
                reproj_masks.append(np.isfinite(dst_arr))
            band_arrays = reproj_arrays
            valid_masks = reproj_masks
        else:
            dst_transform, dst_width, dst_height = ds.transform, ds.width, ds.height

        src_dtypes = [ds.dtypes[b - 1] for b in bands]
        unscaled = all(ds.scales[b - 1] == 1.0 and ds.offsets[b - 1] == 0.0 for b in bands)
        colorinterp = tuple(ds.colorinterp[b - 1] for b in bands)

    if fmt == 'asc':
        if len(bands) != 1:
            raise ToolError('ASCII Grid (.asc) 仅支持导出单个波段，请通过 bands=[1] 指定波段', 422)
        if dst_transform.b != 0 or dst_transform.d != 0:
            raise ToolError('ASCII Grid (.asc) 仅支持正北朝上的规则网格（无旋转仿射）', 422)
    elif fmt == 'png' and len(bands) not in (1, 3, 4):
        raise ToolError('PNG 导出仅支持 1、3 或 4 个波段，请通过 bands 参数选择波段', 422)
    elif fmt == 'jpeg' and len(bands) not in (1, 3):
        raise ToolError('JPEG 导出仅支持 1 或 3 个波段，请通过 bands 参数选择波段', 422)

    # Resolve target dtype & stretch
    if fmt in ('png', 'jpeg'):
        if request.dtype not in (None, 'uint8'):
            raise ToolError(f'{fmt.upper()} 仅支持 uint8 像元类型', 422)
        target_dtype = 'uint8'
        already_u8 = (
            all(dt == 'uint8' for dt in src_dtypes)
            and unscaled
            and not need_reproject
            and all((not m.any()) or (0.0 <= float(a[m].min()) and float(a[m].max()) <= 255.0) for a, m in zip(band_arrays, valid_masks))
        )
        stretch_mode = request.stretch or ('none' if already_u8 else 'percentile')
    elif fmt == 'jp2':
        if request.dtype is not None and request.dtype not in ('uint8', 'int16', 'uint16'):
            raise ToolError('JP2 格式仅支持 uint8 / int16 / uint16 整型像元', 422)
        # A single JP2 can publish a GDAL dataset-level NoData tuple, not
        # separate validity masks for each band. Never silently merge masks.
        if any(not np.array_equal(m, valid_masks[0]) for m in valid_masks[1:]):
            raise ToolError('单文件 JP2 无法保留各波段不同的有效像元掩膜，请分波段导出或改用 GeoTIFF / COG。', 422)
        stretch_mode = request.stretch or 'none'
        if request.dtype is not None:
            target_dtype = request.dtype
        elif all(dt in ('uint8', 'int16', 'uint16') for dt in src_dtypes) and len(set(src_dtypes)) == 1 and unscaled and not need_reproject:
            target_dtype = src_dtypes[0]
        elif stretch_mode != 'none':
            target_dtype = 'uint16'
        else:
            # Check if all valid values happen to be integers fitting uint8/uint16/int16
            inferred = None
            for cand in ('uint8', 'uint16', 'int16'):
                info = np.iinfo(np.dtype(cand))
                fits = all(
                    (not m.any()) or (
                        np.all(a[m] == np.rint(a[m]))
                        and float(a[m].min()) >= info.min
                        and float(a[m].max()) <= info.max
                    )
                    for a, m in zip(band_arrays, valid_masks)
                )
                if fits:
                    inferred = cand
                    break
            if inferred is None:
                raise ToolError(
                    'JP2 格式仅支持 uint8 / int16 / uint16 整型像元；浮点栅格请指定 dtype="uint16" 并配合 stretch="minmax" 或 "percentile"',
                    422,
                )
            target_dtype = inferred
    else:
        stretch_mode = request.stretch or 'none'
        if request.dtype is not None:
            target_dtype = request.dtype
        elif len(set(src_dtypes)) == 1 and unscaled and not (need_reproject and request.resampling != 'nearest'):
            target_dtype = src_dtypes[0]
        else:
            target_dtype = 'float32'

    is_float = np.dtype(target_dtype).kind == 'f'
    if not is_float and stretch_mode != 'none':
        band_arrays = [_stretch_band(a, m, stretch_mode, target_dtype) for a, m in zip(band_arrays, valid_masks)]
    elif is_float and stretch_mode != 'none':
        raise ToolError('stretch 参数仅适用于整型目标 dtype（如 uint8 / uint16）', 422)

    # One NoData code applies across all output bands. Check in the actual
    # destination dtype: rounding or stretching can turn a valid value into it.
    internal_mask = False
    if is_float:
        nodata_val: float | int | None = (
            float(request.nodata)
            if request.nodata is not None
            else (-9999.0 if fmt == 'asc' else float('nan'))
        )
        with np.errstate(over='ignore', invalid='ignore'):
            nodata_val = float(np.dtype(target_dtype).type(nodata_val))
            cast_arrays = [
                np.where(m, a, nodata_val).astype(target_dtype)
                for a, m in zip(band_arrays, valid_masks)
            ]
        if math.isinf(nodata_val) or any(not np.isfinite(a[m]).all() for a, m in zip(cast_arrays, valid_masks)):
            raise ToolError(f'像元值或 NoData 超出 {target_dtype} 表示范围，请改用 float64。', 422)
    else:
        info = np.iinfo(np.dtype(target_dtype))
        cast_arrays = []
        for a, m in zip(band_arrays, valid_masks):
            vals = np.rint(a[m])
            if vals.size:
                lo, hi = float(vals.min()), float(vals.max())
                if lo < info.min or hi > info.max:
                    raise ToolError(
                        f'像元值范围 [{lo:.3g}, {hi:.3g}] 超出 {target_dtype} 范围 [{info.min}, {info.max}]；请改用 float32 或开启 stretch',
                        422,
                    )
            filled = np.zeros(a.shape, dtype=target_dtype)
            filled[m] = vals
            cast_arrays.append(filled)

        nodata_val = None
        if request.nodata is not None:
            if request.nodata != math.trunc(request.nodata) or not info.min <= request.nodata <= info.max:
                raise ToolError(f'nodata 值 {request.nodata} 超出 {target_dtype} 表示范围 [{info.min}, {info.max}]', 422)
            nodata_val = int(request.nodata)
        elif fmt not in ('png', 'jpeg') and any(not m.all() for m in valid_masks):
            nodata_val = _free_integer_nodata(cast_arrays, valid_masks, info)
            if nodata_val is None:
                if fmt not in ('gtiff', 'cog') or any(not np.array_equal(m, valid_masks[0]) for m in valid_masks[1:]):
                    raise ToolError(f'{target_dtype} 无可用的 NoData 值，无法无损保存各波段掩膜，请选更宽的类型或分波段导出。', 422)
                internal_mask = True
        if nodata_val is not None:
            for a, m in zip(cast_arrays, valid_masks):
                a[~m] = nodata_val

    if (nodata_val is not None and fmt not in ('png', 'jpeg') and math.isfinite(nodata_val) and
            any(np.any(m & (a == nodata_val)) for a, m in zip(cast_arrays, valid_masks))):
        raise ToolError(f'NoData 值 {nodata_val} 与转换后的有效像元冲突，请更换 NoData 或选择其他像元类型。', 422)

    # For PNG with transparent NoData, append alpha band if 1 or 3 bands have holes.
    if fmt == 'png' and len(cast_arrays) in (1, 3) and any(not m.all() for m in valid_masks):
        combined_valid = np.logical_and.reduce(valid_masks)
        alpha = np.where(combined_valid, 255, 0).astype('uint8')
        if len(cast_arrays) == 1:
            rgb = cast_arrays[0]
            cast_arrays = [rgb, rgb, rgb, alpha]
            descriptions = [descriptions[0], descriptions[0], descriptions[0], 'Alpha']
        else:
            cast_arrays = [*cast_arrays, alpha]
            descriptions = [*descriptions, 'Alpha']

    stacked = np.stack(cast_arrays, axis=0)
    out_count = stacked.shape[0]
    stem_display = (request.filename_stem or default_name or descriptor.name or 'raster').strip() or 'raster'
    stem_ascii = _safe_ascii_stem(stem_display, 'raster')
    out_filename = f'{stem_ascii}{spec["ext"]}'
    display_filename = f'{stem_display}{spec["ext"]}'

    with tempfile.TemporaryDirectory(prefix='geospace-rexport-') as scratch:
        out_path = Path(scratch) / out_filename
        profile: dict[str, Any] = {
            'driver': spec['driver'],
            'width': dst_width,
            'height': dst_height,
            'count': out_count,
            'dtype': target_dtype,
            'crs': dst_crs,
            'transform': dst_transform,
        }
        if nodata_val is not None and fmt not in ('png', 'jpeg'):
            profile['nodata'] = nodata_val
        if fmt == 'gtiff' and request.compress != 'none':
            profile['compress'] = request.compress
        elif fmt == 'cog':
            profile['compress'] = request.compress.upper()
            if categorical:
                profile['overview_resampling'] = 'nearest'
        elif fmt == 'jp2':
            # OpenJPEG defaults to irreversible, lossy coding even for an
            # integer class raster. Store metadata in the JP2 XML box rather
            # than relying on a sibling .aux.xml that is never downloaded.
            profile.update(REVERSIBLE='YES', QUALITY=100, YCC='NO', WRITE_METADATA='YES')
            profile.pop('nodata', None)

        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO',
                          GDAL_CACHEMAX=16 * 1024 * 1024, GDAL_TIFF_INTERNAL_MASK=True):
            with rasterio.open(out_path, 'w', **profile) as out_ds:
                out_ds.write(stacked)
                if internal_mask:
                    out_ds.write_mask(valid_masks[0])
                if fmt == 'jp2':
                    if nodata_val is not None:
                        out_ds.update_tags(NODATA_VALUES=' '.join([str(nodata_val)] * out_count))
                    # Per-band tags are sidecar-only in this driver. Carry
                    # discrete band identities through filename changes, too.
                    out_ds.update_tags(**{f'GEOSPACE_BAND_{idx}_ROLE': 'categorical'
                                          for idx, source in enumerate(bands, 1) if source in categorical})
                if continuous_mask:
                    out_ds.update_tags(GEOSPACE_SEMANTICS='interpolated_binary_fraction',
                                       GEOSPACE_RESAMPLING=request.resampling,
                                       GEOSPACE_SOURCE_ROLE='binary_analytical_mask')
                if fmt in ('gtiff', 'cog'):
                    from .raster_core import analysis_tags
                    operation=descriptor.provenance.get('operation')
                    if isinstance(operation,dict) and not continuous_mask:
                        out_ds.update_tags(**analysis_tags(dict(operation)))
                    for idx, source_band in enumerate(bands, 1):
                        if source_band in categorical:
                            out_ds.update_tags(idx, ROLE='categorical')
                if fmt in ('gtiff', 'cog', 'img'):
                    for idx, name in enumerate(descriptions[:out_count], 1):
                        out_ds.set_band_description(idx, clean_band_name(name, 128))
                    for idx, unit in enumerate(units[:out_count], 1):
                        if unit:
                            out_ds.set_band_unit(idx, unit)
                    if out_count == len(colorinterp) and fmt in ('gtiff', 'cog'):
                        supported_ci = (ColorInterp.gray, ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha)
                        out_ds.colorinterp = tuple(ci if ci in supported_ci else ColorInterp.undefined for ci in colorinterp)

        data = out_path.read_bytes()

    if len(data) > MAX_EXPORT_BYTES:
        raise ToolError('导出栅格超过 32 MiB 限制，请先裁剪或调整 dtype/压缩参数', 413)

    headers = {
        'Content-Disposition': _content_disposition(out_filename, display_filename),
        'X-Content-Type-Options': 'nosniff',
        'X-GeoSpace-Export-Format': fmt,
        'X-GeoSpace-Export-CRS': dst_crs_str,
        'X-GeoSpace-Raster-Shape': f'{out_count}x{dst_height}x{dst_width}',
        'X-GeoSpace-Raster-Dtype': target_dtype,
    }
    if continuous_mask:
        headers['X-GeoSpace-Raster-Semantics'] = 'interpolated_binary_fraction'
    return ConvertedFile(
        data=data,
        media_type=spec['media_type'],
        filename=out_filename,
        format=fmt,
        crs=dst_crs_str,
        kind='raster',
        headers=headers,
    )


def convert_uploaded_file(request: FileConvertRequest) -> ConvertedFile:
    """Statelessly convert an uploaded spatial file into a target format without saving to Store."""
    normalized = file_resources.normalize_upload(request.upload)
    target_kind, _ = classify_format(request.format)
    layer_req = request.as_layer_request()

    if normalized['kind'] == 'dataset':
        if target_kind == 'raster':
            raise ToolError(
                '输入文件是矢量数据，目标格式是栅格格式；请导入工程后使用 vector.rasterize 工具执行矢量转栅格',
                422,
            )
        return export_vector(
            normalized['collection'],
            layer_req.to_vector_request(),
            default_name=normalized['name'],
        )

    if target_kind == 'vector':
        raise ToolError(
            '输入文件是栅格数据，目标格式是矢量格式；请导入工程后使用 raster.polygonize 或 raster.points 工具执行栅格转矢量',
            422,
        )
    return export_raster(
        normalized['descriptor'],
        normalized['blob'],
        layer_req.to_raster_request(),
        default_name=normalized['name'],
    )
