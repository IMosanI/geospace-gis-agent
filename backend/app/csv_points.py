"""Explicit coordinate columns and CRS for bounded local CSV point imports."""
import csv
from io import StringIO
import math
from typing import Literal

from pydantic import Field, model_validator
from pyproj import Transformer

from .schemas import StrictModel
from .data import MAX_FEATURES
from .registry import ToolError


class CsvOptions(StrictModel):
    encoding: Literal['utf-8-sig', 'gb18030'] = 'utf-8-sig'
    delimiter: Literal[',', ';', '\t'] = ','
    x_field: str | None = Field(default=None, min_length=1, max_length=200)
    y_field: str | None = Field(default=None, min_length=1, max_length=200)
    invalid_rows: Literal['error', 'skip'] = 'error'
    filter_bounds: tuple[float, float, float, float] | None = None
    filter_field: str | None = Field(default=None,min_length=1,max_length=200)
    filter_values: list[str] | None = Field(default=None,min_length=1,max_length=64)

    @model_validator(mode='after')
    def valid_bounds(self):
        if (self.filter_field is None)!=(self.filter_values is None):
            raise ValueError('CSV 属性筛选需要同时提供字段和值列表')
        if self.filter_values and any(len(v)>200 for v in self.filter_values):
            raise ValueError('CSV 筛选值过长')
        if self.filter_bounds is not None:
            w, s, e, n = self.filter_bounds
            if not all(math.isfinite(v) for v in self.filter_bounds) or not -180 <= w < e <= 180 or not -90 <= s < n <= 90:
                raise ValueError('CSV 筛选范围必须为 WGS84 西、南、东、北坐标')
        return self


def read(blob, options):
    try:
        text = blob.decode(options.encoding)
    except UnicodeDecodeError:
        raise ToolError('CSV 编码无法解码；请选择 UTF-8 或 GB18030 后重试') from None
    try:
        reader = csv.reader(StringIO(text, newline=''), delimiter=options.delimiter, strict=True)
        header = next(reader, [])
        if not header or len(header) > 256 or any(not h.strip() or len(h) > 200 for h in header) or len(set(header)) != len(header):
            raise ToolError('CSV 需要非空且不重复的表头，最多 256 列；请核对分隔符')
        rows = []
        for values in reader:
            if not values: continue
            if len(rows) >= 100000:
                raise ToolError('CSV 超过 100000 行，请先按研究区域拆分', 413)
            rows.append((reader.line_num, values))
        return header, rows
    except csv.Error:
        raise ToolError('CSV 引号或字段格式无效') from None


def inspect(blob, options):
    fields, rows = read(blob, options)
    names = {f.casefold(): f for f in fields}
    candidates = [('wgs84lon', 'wgs84lat'), ('longitude', 'latitude'), ('lon', 'lat'), ('经度', '纬度'), ('x', 'y')]
    pair = next(((names[x], names[y]) for x, y in candidates if x in names and y in names), (None, None))
    return {'kind': 'csv', 'driver': 'CSV', 'crs': None, 'fields': fields, 'row_count': len(rows),
            'preview': [values for _, values in rows[:5]], 'suggested_x': pair[0], 'suggested_y': pair[1],
            'encoding': options.encoding, 'delimiter': options.delimiter}


def collection(blob, options, crs):
    fields, rows = read(blob, options)
    if options.x_field not in fields or options.y_field not in fields or options.x_field == options.y_field:
        raise ToolError('请选择不同且存在的 X/经度和 Y/纬度字段')
    if options.filter_field is not None and options.filter_field not in fields:
        raise ToolError('CSV 筛选字段不存在')
    x, y = fields.index(options.x_field), fields.index(options.y_field)
    project = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True)
    features, invalid = [], []
    filtered = 0
    for line, values in rows:
        try:
            if len(values) != len(fields): raise ValueError()
            a, b = float(values[x]), float(values[y])
            if not math.isfinite(a) or not math.isfinite(b): raise ValueError()
            lon, lat = project.transform(a, b, errcheck=True)
            if not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
                raise ValueError()
        except (ValueError, OverflowError, RuntimeError):
            invalid.append(line)
            continue
        if options.filter_bounds is not None:
            w, s, e, n = options.filter_bounds
            if not w <= lon <= e or not s <= lat <= n:
                filtered += 1
                continue
        if options.filter_field is not None and values[fields.index(options.filter_field)] not in options.filter_values:
            filtered += 1
            continue
        if len(features) >= MAX_FEATURES:
            raise ToolError('CSV 筛选后超过 10000 个点；请设置 WGS84 研究范围或先拆分文件', 413)
        features.append({'type': 'Feature', 'id': str(line), 'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
                         'properties': dict(zip(fields, values))})
    if invalid and options.invalid_rows == 'error':
        raise ToolError('CSV 存在无效坐标或列数错误，行号：' + ', '.join(map(str, invalid[:10])) + '；可修正文件或明确选择跳过无效行')
    if not features:
        raise ToolError('CSV 没有可导入的有效点；请核对坐标列、源坐标系和筛选范围')
    return {'type': 'FeatureCollection', 'features': features}, {
        'row_count': len(rows), 'imported_count': len(features), 'invalid_row_count': len(invalid),
        'invalid_row_examples': invalid[:10], 'filtered_row_count': filtered,
        'csv': options.model_dump(mode='json'), 'attribute_types': 'text (source strings preserved)',
    }
