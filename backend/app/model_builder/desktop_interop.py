"""Pure open-source desktop modeling interop: QGIS (.model3) & ArcGIS Pro (.atbx / ArcPy .py)."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from io import BytesIO
import json
import math
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Any, Callable, Literal
from xml.etree import ElementTree
import zipfile

from pydantic import Field

from ..json_values import finite_web_number
from ..registry import ToolError, get_registration
from ..schemas import StrictModel
from ..workspace_models import ProjectCreate
from .compiler import _param_port_types
from .models import (
    Edge,
    GroupColor,
    InputNode,
    ModelGraph,
    ModelGroup,
    ModelNote,
    OutputNode,
    ParamNode,
    Position,
    Size,
    ToolNode,
)

MAX_MODEL3_BYTES = 2 * 1024 * 1024
MAX_ATBX_BYTES = 4 * 1024 * 1024
MAX_ATBX_MEMBERS = 256
MAX_ATBX_UNCOMPRESSED = 16 * 1024 * 1024
MAX_ATBX_MEMBER_BYTES = 4 * 1024 * 1024
MAX_GRAPH_NODES = 64
MAX_GRAPH_EDGES = 128
MAX_GRAPH_GROUPS = 24
MAX_GRAPH_NOTES = 32

_QGIS_LAYER_PARAM_TYPES = {
    'vector', 'source', 'raster', 'layer', 'multilayer', 'maplayer', 'extent',
}
_QGIS_OUTPUT_PARAM_TYPES = {
    'sink', 'vectorDestination', 'rasterDestination', 'fileDestination', 'folderDestination',
}
_ARCGIS_ITERATOR_HINTS = (
    'iterator', 'iterate', 'forloop', 'whileloop',
)
_ARCGIS_LOGIC_HINTS = (
    'calculatevalue', 'mergebranch', 'collectvalues', 'parsepath', 'stop',
    'ifvalue', 'iftimes', 'ifspatial', 'ifdatatype', 'ifexpression', 'ifselection',
)
_ARCGIS_DATA_TYPES = {
    'defeaturelayer', 'defeatureclass', 'deshapefile', 'derasterdataset', 'derasterlayer',
    'derasterband', 'detable', 'detableview', 'defeaturedataset', 'demosaicdataset',
    'gpfeaturelayer', 'gpfeaturerecordsetlayer', 'gprasterlayer', 'gprasterdatalayer',
    'gpvaluetable', 'defile', 'delayer',
}

_UNIT_SCALE_METERS: dict[str, tuple[str, float]] = {
    'm': ('m', 1.0), 'meter': ('m', 1.0), 'meters': ('m', 1.0),
    'km': ('km', 1.0), 'kilometer': ('km', 1.0), 'kilometers': ('km', 1.0),
    'ft': ('m', 0.3048), 'foot': ('m', 0.3048), 'feet': ('m', 0.3048),
    'us-ft': ('m', 0.3048006096), 'yard': ('m', 0.9144), 'yards': ('m', 0.9144),
    'mi': ('km', 1.609344), 'mile': ('km', 1.609344), 'miles': ('km', 1.609344),
}

_QGIS_PREDICATES = {
    0: 'intersects',
    1: 'contains',
    2: 'disjoint',
    3: 'intersects',
    4: 'overlaps',
    5: 'within',
    6: 'touches',
    7: 'intersects',
}
_GEOSPACE_TO_QGIS_PREDICATE = {
    'intersects': 0,
    'contains': 1,
    'disjoint': 2,
    'overlaps': 4,
    'within': 5,
    'touches': 6,
    'covers': 1,
}
_ARCGIS_PREDICATES = {
    'intersect': 'intersects',
    'intersects': 'intersects',
    'intersect_3d': 'intersects',
    'within': 'within',
    'within_a_distance': 'intersects',
    'completely_within': 'within',
    'contains': 'contains',
    'completely_contains': 'contains',
    'have_their_center_in': 'within',
    'share_a_line_segment_with': 'touches',
    'boundary_touches': 'touches',
    'overlaps': 'overlaps',
    'disjoint': 'disjoint',
}
_GEOSPACE_TO_ARCGIS_PREDICATE = {
    'intersects': 'INTERSECT',
    'within': 'WITHIN',
    'contains': 'CONTAINS',
    'covers': 'COMPLETELY_CONTAINS',
    'touches': 'BOUNDARY_TOUCHES',
    'overlaps': 'INTERSECT',
    'disjoint': 'ARE_IDENTICAL_TO',
}
_QGIS_OPERATORS = {0: 'eq', 2: 'gt', 3: 'gte', 4: 'lt', 5: 'lte', 6: 'contains'}
_GEOSPACE_TO_QGIS_OP = {'eq': 0, 'gt': 2, 'gte': 3, 'lt': 4, 'lte': 5, 'contains': 6}
_OP_SYMBOLS = {'eq': '=', 'gt': '>', 'gte': '>=', 'lt': '<', 'lte': '<=', 'contains': 'LIKE'}
_RESAMPLING_ALIASES = {
    'nearest': 'nearest', 'near': 'nearest', '0': 'nearest',
    'bilinear': 'bilinear', '1': 'bilinear',
    'cubic': 'cubic', '2': 'cubic', 'cubicspline': 'cubic',
    'average': 'average', '5': 'average',
}
_ARCGIS_RESAMPLING = {'nearest': 'NEAREST', 'bilinear': 'BILINEAR', 'cubic': 'CUBIC', 'average': 'MAJORITY'}
_FOCAL_ALIASES = {
    'mean': 'mean', 'sum': 'sum', 'minimum': 'min', 'min': 'min',
    'maximum': 'max', 'max': 'max', 'std': 'std', 'range': 'range',
    'variety': 'count', 'count': 'count',
}


class DesktopModelImportRequest(StrictModel):
    filename: str = Field(min_length=1, max_length=240)
    content_text: str | None = Field(default=None, max_length=MAX_MODEL3_BYTES)
    content_base64: str | None = Field(default=None, max_length=6 * 1024 * 1024)
    model_name: str | None = Field(default=None, max_length=200)


class DesktopModelExportRequest(StrictModel):
    format: Literal['qgis_model3', 'arcgis_atbx', 'arcpy_py']
    graph: ModelGraph


@dataclass(frozen=True)
class ToolMappingSpec:
    geospace_id: str
    qgis_algs: tuple[str, ...] = ()
    qgis_ports: dict[str, str] = field(default_factory=dict)
    qgis_params: dict[str, str] = field(default_factory=dict)
    qgis_output_socket: str = 'OUTPUT'
    arcgis_algs: tuple[str, ...] = ()
    arcgis_ports: dict[str, str] = field(default_factory=dict)
    arcgis_params: dict[str, str] = field(default_factory=dict)
    arcgis_output_param: str = 'out_feature_class'
    default_params: dict[str, Any] = field(default_factory=dict)
    postprocess: Callable[..., str | None] | None = None


def _postprocess_buffer(params: dict[str, Any], warnings: list[str], source_fmt: str, wired: set[str] | None = None) -> None:
    wired = wired or set()
    if 'dissolve' in params and isinstance(params['dissolve'], str):
        raw_d = params['dissolve'].strip().upper()
        params['dissolve'] = raw_d in ('ALL', 'LIST', 'TRUE', '1', 'YES')
    if 'dissolve' not in params and 'dissolve' not in wired:
        params['dissolve'] = True
    dist = params.get('distance')
    if isinstance(dist, str):
        parsed_val, parsed_unit, note = _parse_arcgis_distance(dist)
        if parsed_val is not None:
            params['distance'] = parsed_val
            params['unit'] = parsed_unit
            if note:
                warnings.append(note)
        else:
            params['distance'] = 100.0
            params.setdefault('unit', 'm')
            warnings.append(note or f'缓冲区距离表达式 "{dist}" 无法直接解析为固定数值，已回退为 100 m。')
    elif isinstance(dist, (int, float)) and not isinstance(dist, bool):
        params['distance'] = float(dist)
        params.setdefault('unit', 'm')
    elif 'distance' not in wired and dist is None:
        params['distance'] = 100.0
        params.setdefault('unit', 'm')
        warnings.append('缓冲区工具未指定距离，已回退为默认 100 m。')
    if params.get('unit') not in ('m', 'km'):
        params['unit'] = 'm'


def _postprocess_dissolve(params: dict[str, Any], _warnings: list[str], _source_fmt: str, wired: set[str] | None = None) -> str | None:
    wired = wired or set()
    if 'group_field' in wired:
        params.pop('group_field', None)
        return 'vector.dissolve_field'
    gf = params.get('group_field')
    if isinstance(gf, list):
        gf = next((str(x).strip() for x in gf if str(x).strip()), '')
    elif gf is not None:
        gf = str(gf).strip()
    if gf:
        params['group_field'] = gf
        return 'vector.dissolve_field'
    params.pop('group_field', None)
    return 'vector.dissolve'


def _postprocess_spatial_join(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    _normalize_predicate(params, warnings, allow_disjoint=False)
    jt = params.get('join_type')
    if isinstance(jt, bool):
        params['join_type'] = 'inner' if jt else 'left'
    elif isinstance(jt, str):
        low = jt.strip().upper()
        if low in ('KEEP_COMMON', 'INNER', 'TRUE', '1'):
            params['join_type'] = 'inner'
        elif low in ('KEEP_ALL', 'LEFT', 'FALSE', '0'):
            params['join_type'] = 'left'
        else:
            params['join_type'] = 'left'
    mm = params.get('match_mode')
    if isinstance(mm, (int, float)) and not isinstance(mm, bool):
        params['match_mode'] = 'first' if int(mm) == 1 else 'all'
    elif isinstance(mm, str):
        low = mm.strip().upper()
        params['match_mode'] = 'all' if low in ('JOIN_ONE_TO_MANY', 'ALL', '0') else 'first'


def _postprocess_select_location(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    _normalize_predicate(params, warnings, allow_disjoint=True)
    inv = params.get('invert')
    if isinstance(inv, str):
        params['invert'] = inv.strip().upper() in ('INVERT', 'TRUE', '1', 'YES')


def _postprocess_query(params: dict[str, Any], warnings: list[str], source_fmt: str) -> None:
    if '_where' in params:
        where_raw = str(params.pop('_where') or '').strip()
        if where_raw:
            m = re.match(
                r'^"?([A-Za-z_][A-Za-z0-9_]*)"?\s*(=|>=|<=|>|<|ILIKE|LIKE)\s*(.+)$',
                where_raw,
                re.IGNORECASE,
            )
            if m and not re.search(r'\b(AND|OR|IN|NOT|IS)\b', m.group(3), re.IGNORECASE):
                fld, sym, raw_val = m.group(1), m.group(2).upper(), m.group(3).strip()
                op_map = {'=': 'eq', '>': 'gt', '>=': 'gte', '<': 'lt', '<=': 'lte', 'LIKE': 'contains', 'ILIKE': 'contains'}
                params['field'] = fld
                params['operator'] = op_map.get(sym, 'eq')
                if raw_val.startswith("'") and raw_val.endswith("'"):
                    val_str = raw_val[1:-1].strip('%')
                    params['value'] = val_str
                else:
                    try:
                        num = float(raw_val)
                        params['value'] = int(num) if num.is_integer() else num
                    except ValueError:
                        params['value'] = raw_val
            else:
                warnings.append(f'ArcGIS 属性筛选 SQL "{where_raw}" 较复杂，请按需在节点中微调条件。')
    op = params.get('operator')
    if isinstance(op, (int, float)) and not isinstance(op, bool):
        mapped = _QGIS_OPERATORS.get(int(op))
        if mapped:
            params['operator'] = mapped
        else:
            params['operator'] = 'eq'
            warnings.append(f'QGIS 属性筛选操作符代码 {int(op)} 暂不支持，已回退为等于 (eq)。')
    elif isinstance(op, str) and op not in _OP_SYMBOLS:
        params['operator'] = 'eq'


def _postprocess_multi_ring(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    raw = params.get('distances')
    step = params.pop('_step_distance', None)
    rings = params.pop('_rings', None)
    vals: list[float] = []
    if isinstance(raw, list):
        for item in raw:
            try:
                f = float(item)
                if math.isfinite(f) and 0 < f <= 100000:
                    vals.append(f)
            except (TypeError, ValueError):
                pass
    elif isinstance(raw, str):
        for token in re.split(r'[;,\s]+', raw.strip()):
            if not token:
                continue
            num, unit, _ = _parse_arcgis_distance(token)
            if num is not None:
                f = num * 1000.0 if unit == 'km' else num
                if 0 < f <= 100000:
                    vals.append(f)
    elif step is not None and rings is not None:
        try:
            s_val = float(step)
            r_cnt = max(1, min(20, int(rings)))
            if math.isfinite(s_val) and s_val > 0:
                vals = [round(s_val * (i + 1), 6) for i in range(r_cnt) if s_val * (i + 1) <= 100000]
        except (TypeError, ValueError):
            pass
    vals = sorted(set(vals))
    if not vals:
        vals = [100.0, 200.0]
        warnings.append('多环缓冲区未解析出有效距离序列，已默认设为 [100, 200]。')
    params['distances'] = vals[:20]


def _postprocess_reclassify(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    table = params.pop('_table', None)
    breaks: list[float] = []
    new_values: list[float] = []
    if isinstance(table, list) and len(table) >= 3:
        rows = [table[i:i + 3] for i in range(0, len(table) - 2, 3)]
        parsed_rows: list[tuple[float, float, float]] = []
        for row in rows:
            try:
                lo, hi, val = float(row[0]), float(row[1]), float(row[2])
                if math.isfinite(lo) and math.isfinite(hi) and math.isfinite(val) and lo < hi:
                    parsed_rows.append((lo, hi, val))
            except (TypeError, ValueError):
                pass
        if parsed_rows:
            parsed_rows.sort(key=lambda r: r[0])
            contiguous = all(abs(parsed_rows[i][1] - parsed_rows[i + 1][0]) < 1e-6 for i in range(len(parsed_rows) - 1))
            if contiguous:
                breaks = [parsed_rows[0][0]] + [r[1] for r in parsed_rows]
                new_values = [r[2] for r in parsed_rows]
            else:
                warnings.append('重分类区间存在间隔或重叠，已按断点上界顺序转换，请检查边界值。')
                breaks = [parsed_rows[0][0]]
                for r in parsed_rows:
                    if r[1] > breaks[-1]:
                        breaks.append(r[1])
                        new_values.append(r[2])
    elif isinstance(table, str):
        parsed_rows = []
        for seg in table.split(';'):
            parts = seg.strip().split()
            if len(parts) >= 3:
                try:
                    lo, hi, val = float(parts[0]), float(parts[1]), float(parts[2])
                    if math.isfinite(lo) and math.isfinite(hi) and math.isfinite(val) and lo < hi:
                        parsed_rows.append((lo, hi, val))
                except ValueError:
                    pass
        if parsed_rows:
            parsed_rows.sort(key=lambda r: r[0])
            breaks = [parsed_rows[0][0]] + [r[1] for r in parsed_rows]
            new_values = [r[2] for r in parsed_rows]
    if len(breaks) >= 2 and len(new_values) == len(breaks) - 1:
        params['breaks'] = breaks
        params['new_values'] = new_values
    elif not params.get('breaks') or not params.get('new_values'):
        params['breaks'] = [0.0, 50.0, 100.0]
        params['new_values'] = [1.0, 2.0]
        warnings.append('栅格重分类映射表未能完整解析，已设为示例区间 [0, 50, 100] -> [1, 2]。')


def _postprocess_slope(params: dict[str, Any], _warnings: list[str], _source_fmt: str) -> None:
    params.setdefault('elevation_unit', 'm')
    as_pct = params.pop('_as_percent', None)
    meas = params.get('unit')
    if as_pct is True or (isinstance(meas, str) and meas.strip().upper() in ('PERCENT_RISE', 'PERCENT')):
        params['unit'] = 'percent'
    elif params.get('unit') not in ('degree', 'percent'):
        params['unit'] = 'degree'


def _postprocess_polygonize(params: dict[str, Any], _warnings: list[str], _source_fmt: str) -> None:
    eight = params.pop('_eight_connected', None)
    if eight is True:
        params['connectivity'] = 8
    elif params.get('connectivity') not in (4, 8):
        params['connectivity'] = 4


def _postprocess_resample(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    if 'resampling' in params:
        alias = _RESAMPLING_ALIASES.get(str(params['resampling']).strip().lower())
        params['resampling'] = alias or 'nearest'
    cs = params.get('cell_size')
    if isinstance(cs, str):
        parts = [p for p in re.split(r'[\s,;]+', cs.strip()) if p]
        try:
            params['cell_size'] = float(parts[0])
        except (ValueError, IndexError):
            params['cell_size'] = 30.0
            warnings.append(f'重采样像元大小 "{cs}" 无法解析，已回退为 30。')
    elif not isinstance(cs, (int, float)) or isinstance(cs, bool) or cs <= 0:
        params.setdefault('cell_size', 30.0)


def _postprocess_focal(params: dict[str, Any], _warnings: list[str], _source_fmt: str) -> None:
    stat_raw = params.get('statistic')
    if isinstance(stat_raw, str):
        params['statistic'] = _FOCAL_ALIASES.get(stat_raw.strip().lower(), 'mean')
    neigh = params.pop('_neighborhood', None)
    if isinstance(neigh, str):
        m = re.search(r'(\d+)', neigh)
        if m:
            w = max(3, min(15, int(m.group(1))))
            params['window_size'] = w if w % 2 == 1 else w + 1


def _postprocess_calc(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    expr = params.get('expression')
    if isinstance(expr, str):
        converted = re.sub(r'[A-Za-z_][A-Za-z0-9_]*@(\d+)', r'B\1', expr)
        converted = re.sub(r'"([^"]+)@(\d+)"', r'B\2', converted)
        if converted != expr:
            warnings.append('栅格计算器表达式已将 QGIS 图层@波段语法简写为 GeoSpace B1/B2 语法，请在运行前核对。')
        params['expression'] = converted.strip() or 'B1'
    elif not expr:
        params['expression'] = 'B1'
        warnings.append('栅格计算器表达式为空，已填入占位表达式 B1。')


def _postprocess_clip_bbox(params: dict[str, Any], warnings: list[str], _source_fmt: str) -> None:
    raw = params.get('bbox')
    if isinstance(raw, list) and len(raw) == 4:
        return
    if isinstance(raw, str):
        nums = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', raw.split('[', 1)[0])]
        if len(nums) == 4:
            if raw.count(',') == 3 and nums[1] > nums[2]:
                # QGIS extent strings are "xmin,xmax,ymin,ymax [CRS]"
                params['bbox'] = [nums[0], nums[2], nums[1], nums[3]]
            else:
                params['bbox'] = nums
            return
    params['bbox'] = [-180.0, -90.0, 180.0, 90.0]
    warnings.append('按范围裁剪栅格的 bbox 参数未能从原模型解析，已填入默认范围 [-180, -90, 180, 90]。')


def _normalize_predicate(params: dict[str, Any], warnings: list[str], *, allow_disjoint: bool) -> None:
    allowed = {'intersects', 'within', 'contains', 'covers', 'touches', 'overlaps'}
    if allow_disjoint:
        allowed.add('disjoint')
    raw = params.get('predicate')
    chosen = None
    if isinstance(raw, list) and raw:
        raw = raw[0]
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        chosen = _QGIS_PREDICATES.get(int(raw))
    elif isinstance(raw, str):
        key = raw.strip().lower()
        chosen = key if key in allowed else _ARCGIS_PREDICATES.get(key)
    if chosen and chosen in allowed:
        params['predicate'] = chosen
    elif raw is not None:
        params['predicate'] = 'intersects'
        warnings.append(f'空间关系谓词 "{raw}" 已近似映射为 intersects。')


def _parse_arcgis_distance(raw: str) -> tuple[float | None, str, str | None]:
    text = raw.strip()
    m = re.match(r'^([-+]?\d+(?:\.\d+)?)\s*([A-Za-z-]+)?$', text)
    if not m:
        return None, 'm', f'缓冲区距离 "{raw}" 非固定数值表达式。'
    val = float(m.group(1))
    if not math.isfinite(val) or val <= 0:
        return None, 'm', f'缓冲区距离 "{raw}" 非正数。'
    unit_raw = (m.group(2) or 'meters').strip().lower()
    if unit_raw in _UNIT_SCALE_METERS:
        target_unit, factor = _UNIT_SCALE_METERS[unit_raw]
        converted = round(val * factor, 6)
        note = None if abs(factor - 1.0) < 1e-9 else f'距离参数 "{raw}" 已换算为 {converted} {target_unit}。'
        return converted, target_unit, note
    return val, 'm', f'未识别的距离单位 "{unit_raw}"，已按米 (m) 导入。'


TOOL_SPECS: tuple[ToolMappingSpec, ...] = (
    ToolMappingSpec(
        geospace_id='vector.buffer',
        qgis_algs=('native:buffer', 'qgis:fixeddistancebuffer'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'DISTANCE': 'distance', 'DISSOLVE': 'dissolve'},
        arcgis_algs=('analysis.Buffer', 'Buffer_analysis', 'Buffer'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'buffer_distance_or_field': 'distance', 'dissolve_option': 'dissolve'},
        postprocess=_postprocess_buffer,
    ),
    ToolMappingSpec(
        geospace_id='vector.multiple_ring_buffer',
        qgis_algs=('native:multiringconstantbuffer',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'DISTANCE': '_step_distance', 'RINGS': '_rings'},
        arcgis_algs=('analysis.MultipleRingBuffer', 'MultipleRingBuffer_analysis', 'MultipleRingBuffer'),
        arcgis_ports={'Input_Features': 'source'},
        arcgis_params={'Distances': 'distances'},
        postprocess=_postprocess_multi_ring,
    ),
    ToolMappingSpec(
        geospace_id='vector.intersection',
        qgis_algs=('native:clip', 'qgis:clip'),
        qgis_ports={'INPUT': 'left', 'OVERLAY': 'right'},
        arcgis_algs=('analysis.Clip', 'Clip_analysis'),
        arcgis_ports={'in_features': 'left', 'clip_features': 'right'},
    ),
    ToolMappingSpec(
        geospace_id='vector.overlay_intersection',
        qgis_algs=('native:intersection', 'qgis:intersection'),
        qgis_ports={'INPUT': 'source', 'OVERLAY': 'overlay'},
        arcgis_algs=('analysis.Intersect', 'Intersect_analysis'),
        arcgis_ports={'in_features': 'source', 'in_features_1': 'source', 'in_features_2': 'overlay'},
    ),
    ToolMappingSpec(
        geospace_id='vector.union',
        qgis_algs=('native:union', 'qgis:union'),
        qgis_ports={'INPUT': 'source', 'OVERLAY': 'overlay'},
        arcgis_algs=('analysis.Union', 'Union_analysis'),
        arcgis_ports={'in_features': 'source', 'in_features_1': 'source', 'in_features_2': 'overlay'},
    ),
    ToolMappingSpec(
        geospace_id='vector.difference',
        qgis_algs=('native:difference', 'qgis:difference'),
        qgis_ports={'INPUT': 'source', 'OVERLAY': 'mask'},
        arcgis_algs=('analysis.Erase', 'Erase_analysis'),
        arcgis_ports={'in_features': 'source', 'erase_features': 'mask'},
    ),
    ToolMappingSpec(
        geospace_id='vector.symmetric_difference',
        qgis_algs=('native:symmetricaldifference', 'qgis:symmetricaldifference'),
        qgis_ports={'INPUT': 'source', 'OVERLAY': 'overlay'},
        arcgis_algs=('analysis.SymDiff', 'SymDiff_analysis'),
        arcgis_ports={'in_features': 'source', 'update_features': 'overlay'},
    ),
    ToolMappingSpec(
        geospace_id='vector.identity',
        arcgis_algs=('analysis.Identity', 'Identity_analysis'),
        arcgis_ports={'in_features': 'source', 'identity_features': 'overlay'},
    ),
    ToolMappingSpec(
        geospace_id='vector.update',
        arcgis_algs=('analysis.Update', 'Update_analysis'),
        arcgis_ports={'in_features': 'source', 'update_features': 'overlay'},
    ),
    ToolMappingSpec(
        geospace_id='vector.dissolve',
        qgis_algs=('native:dissolve', 'qgis:dissolve'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'FIELD': 'group_field'},
        arcgis_algs=('management.Dissolve', 'Dissolve_management'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'dissolve_field': 'group_field'},
        postprocess=_postprocess_dissolve,
    ),
    ToolMappingSpec(
        geospace_id='vector.dissolve_field',
        qgis_algs=('native:dissolve',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'FIELD': 'group_field'},
        arcgis_algs=('management.Dissolve',),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'dissolve_field': 'group_field'},
        postprocess=_postprocess_dissolve,
    ),
    ToolMappingSpec(
        geospace_id='vector.merge',
        qgis_algs=('native:mergevectorlayers',),
        qgis_ports={'LAYERS': 'source'},
        arcgis_algs=('management.Merge', 'Merge_management'),
        arcgis_ports={'inputs': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.spatial_join',
        qgis_algs=('native:joinattributesbylocation', 'qgis:joinattributesbylocation'),
        qgis_ports={'INPUT': 'source', 'JOIN': 'overlay'},
        qgis_params={'PREDICATE': 'predicate', 'DISCARD_NONMATCHING': 'join_type', 'METHOD': 'match_mode'},
        arcgis_algs=('analysis.SpatialJoin', 'SpatialJoin_analysis'),
        arcgis_ports={'target_features': 'source', 'join_features': 'overlay'},
        arcgis_params={'match_option': 'predicate', 'join_type': 'join_type', 'join_operation': 'match_mode'},
        postprocess=_postprocess_spatial_join,
    ),
    ToolMappingSpec(
        geospace_id='vector.attribute_join',
        qgis_algs=('native:joinattributestable',),
        qgis_ports={'INPUT': 'source', 'INPUT_2': 'overlay'},
        qgis_params={'FIELD': 'target_field', 'FIELD_2': 'join_field', 'DISCARD_NONMATCHING': 'join_type', 'METHOD': 'match_mode'},
        arcgis_algs=('management.JoinField', 'JoinField_management', 'management.AddJoin'),
        arcgis_ports={'in_data': 'source', 'join_table': 'overlay'},
        arcgis_params={'in_field': 'target_field', 'join_field': 'join_field'},
        postprocess=_postprocess_spatial_join,
    ),
    ToolMappingSpec(
        geospace_id='vector.select_location',
        qgis_algs=('native:extractbylocation', 'native:selectbylocation'),
        qgis_ports={'INPUT': 'source', 'INTERSECT': 'overlay'},
        qgis_params={'PREDICATE': 'predicate'},
        arcgis_algs=('management.SelectLayerByLocation', 'SelectLayerByLocation_management'),
        arcgis_ports={'in_layer': 'source', 'select_features': 'overlay'},
        arcgis_params={'overlap_type': 'predicate', 'invert_spatial_relationship': 'invert'},
        postprocess=_postprocess_select_location,
    ),
    ToolMappingSpec(
        geospace_id='vector.query',
        qgis_algs=('native:extractbyattribute',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'FIELD': 'field', 'OPERATOR': 'operator', 'VALUE': 'value'},
        arcgis_algs=('analysis.Select', 'Select_analysis'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'where_clause': '_where'},
        postprocess=_postprocess_query,
    ),
    ToolMappingSpec(
        geospace_id='vector.near',
        qgis_algs=('native:joinbynearest',),
        qgis_ports={'INPUT': 'source', 'INPUT_2': 'overlay'},
        qgis_params={'MAX_DISTANCE': 'maximum_distance'},
        arcgis_algs=('analysis.Near', 'Near_analysis'),
        arcgis_ports={'in_features': 'source', 'near_features': 'overlay'},
        arcgis_params={'search_radius': 'maximum_distance'},
    ),
    ToolMappingSpec(
        geospace_id='vector.generate_near_table',
        arcgis_algs=('analysis.GenerateNearTable', 'GenerateNearTable_analysis'),
        arcgis_ports={'in_features': 'source', 'near_features': 'overlay'},
        arcgis_params={'search_radius': 'search_radius', 'closest_count': 'closest_count'},
    ),
    ToolMappingSpec(
        geospace_id='vector.centroid',
        qgis_algs=('native:centroids',),
        qgis_ports={'INPUT': 'source'},
        arcgis_algs=('management.FeatureToPoint', 'FeatureToPoint_management'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.representative_point',
        qgis_algs=('native:pointonsurface',),
        qgis_ports={'INPUT': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.convex_hull',
        qgis_algs=('native:convexhull',),
        qgis_ports={'INPUT': 'source'},
        arcgis_algs=('management.MinimumBoundingGeometry', 'MinimumBoundingGeometry_management'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.envelope',
        qgis_algs=('native:boundingboxes',),
        qgis_ports={'INPUT': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.simplify',
        qgis_algs=('native:simplifygeometries',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'TOLERANCE': 'tolerance'},
        arcgis_algs=('cartography.SimplifyPolygon', 'cartography.SimplifyLine', 'SimplifyPolygon_cartography', 'SimplifyLine_cartography'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'tolerance': 'tolerance'},
        default_params={'tolerance': 10.0},
    ),
    ToolMappingSpec(
        geospace_id='vector.smooth',
        qgis_algs=('native:smoothgeometry',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'ITERATIONS': 'iterations'},
        arcgis_algs=('cartography.SmoothPolygon', 'cartography.SmoothLine'),
        arcgis_ports={'in_features': 'source'},
        default_params={'iterations': 1},
    ),
    ToolMappingSpec(
        geospace_id='vector.explode',
        qgis_algs=('native:multiparttosingleparts',),
        qgis_ports={'INPUT': 'source'},
        arcgis_algs=('management.MultipartToSinglepart', 'MultipartToSinglepart_management'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.extract_vertices',
        qgis_algs=('native:extractvertices',),
        qgis_ports={'INPUT': 'source'},
        arcgis_algs=('management.FeatureVerticesToPoints', 'FeatureVerticesToPoints_management'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.boundary',
        qgis_algs=('native:boundary',),
        qgis_ports={'INPUT': 'source'},
        arcgis_algs=('management.PolygonToLine', 'PolygonToLine_management'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.points_along',
        qgis_algs=('native:pointsalonglines',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'DISTANCE': 'spacing'},
        arcgis_algs=('management.GeneratePointsAlongLines', 'GeneratePointsAlongLines_management'),
        arcgis_ports={'Input_Features': 'source'},
        arcgis_params={'Distance': 'spacing'},
        default_params={'spacing': 100.0},
    ),
    ToolMappingSpec(
        geospace_id='vector.create_grid',
        qgis_algs=('native:creategrid',),
        qgis_ports={'EXTENT': 'source'},
        qgis_params={'HSPACING': 'cell_size'},
        arcgis_algs=('management.CreateFishnet', 'CreateFishnet_management'),
        arcgis_ports={'template': 'source'},
        arcgis_params={'cell_width': 'cell_size'},
        default_params={'cell_size': 1000.0},
    ),
    ToolMappingSpec(
        geospace_id='vector.voronoi',
        qgis_algs=('qgis:voronoipolygons', 'native:voronoipolygons'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'BUFFER': 'padding'},
        arcgis_algs=('analysis.CreateThiessenPolygons', 'CreateThiessenPolygons_analysis'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.delaunay',
        qgis_algs=('qgis:delaunaytriangulation', 'native:delaunaytriangulation'),
        qgis_ports={'INPUT': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.frequency',
        arcgis_algs=('analysis.Frequency', 'Frequency_analysis'),
        arcgis_ports={'in_table': 'source'},
        arcgis_params={'frequency_fields': 'field'},
    ),
    ToolMappingSpec(
        geospace_id='vector.summary',
        qgis_algs=('qgis:basicstatisticsforfields', 'qgis:statisticsbycategories'),
        qgis_ports={'INPUT_LAYER': 'source', 'INPUT': 'source'},
        qgis_params={'FIELD_NAME': 'field', 'CATEGORIES_FIELD_NAME': 'group_field'},
        arcgis_algs=('analysis.Statistics', 'Statistics_analysis'),
        arcgis_ports={'in_table': 'source'},
        arcgis_params={'case_field': 'group_field'},
    ),
    ToolMappingSpec(
        geospace_id='vector.summarize_within',
        arcgis_algs=('analysis.SummarizeWithin', 'SummarizeWithin_analysis'),
        arcgis_ports={'in_polygons': 'source', 'in_sum_features': 'overlay'},
        arcgis_params={'group_field': 'field'},
    ),
    ToolMappingSpec(
        geospace_id='vector.summarize_nearby',
        arcgis_algs=('analysis.SummarizeNearby', 'SummarizeNearby_analysis'),
        arcgis_ports={'in_features': 'source', 'in_sum_features': 'overlay'},
        arcgis_params={'distances': 'distances'},
        postprocess=_postprocess_multi_ring,
    ),
    ToolMappingSpec(
        geospace_id='vector.tabulate_intersection',
        arcgis_algs=('analysis.TabulateIntersection', 'TabulateIntersection_analysis'),
        arcgis_ports={'in_zone_features': 'source', 'in_class_features': 'overlay'},
        arcgis_params={'zone_fields': 'zone_field', 'class_fields': 'class_field', 'sum_fields': 'sum_field'},
    ),
    ToolMappingSpec(
        geospace_id='vector.polygon_neighbors',
        arcgis_algs=('analysis.PolygonNeighbors', 'PolygonNeighbors_analysis'),
        arcgis_ports={'in_features': 'source'},
    ),
    ToolMappingSpec(
        geospace_id='vector.count_overlaps',
        arcgis_algs=('analysis.CountOverlappingFeatures', 'CountOverlappingFeatures_analysis'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'min_overlap_count': 'minimum_count'},
    ),
    ToolMappingSpec(
        geospace_id='vector.rasterize',
        qgis_algs=('gdal:rasterize',),
        qgis_ports={'INPUT': 'source', 'EXTENT': 'reference'},
        qgis_params={'FIELD': 'field', 'BURN': 'burn_value', 'WIDTH': 'cell_size', 'NODATA': 'fill_value'},
        arcgis_algs=('conversion.FeatureToRaster', 'conversion.PolygonToRaster', 'FeatureToRaster_conversion'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'field': 'field', 'cell_size': 'cell_size'},
        arcgis_output_param='out_raster',
    ),
    ToolMappingSpec(
        geospace_id='raster.clip_mask',
        qgis_algs=('gdal:cliprasterbymasklayer',),
        qgis_ports={'INPUT': 'source', 'MASK': 'mask'},
        qgis_params={'CROP_TO_CUTLINE': 'crop', 'TOUCHING': 'all_touched'},
        arcgis_algs=('sa.ExtractByMask', 'ExtractByMask_sa', 'ExtractByMask'),
        arcgis_ports={'in_raster': 'source', 'in_mask_data': 'mask'},
        arcgis_output_param='out_raster',
    ),
    ToolMappingSpec(
        geospace_id='raster.clip',
        qgis_algs=('gdal:cliprasterbyextent',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'PROJWIN': 'bbox'},
        arcgis_algs=('management.Clip', 'Clip_management'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'rectangle': 'bbox'},
        arcgis_output_param='out_raster',
        postprocess=_postprocess_clip_bbox,
    ),
    ToolMappingSpec(
        geospace_id='raster.reproject',
        qgis_algs=('gdal:warpreproject',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'TARGET_CRS': 'target_crs'},
        arcgis_algs=('management.ProjectRaster', 'ProjectRaster_management'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'out_coor_system': 'target_crs'},
        arcgis_output_param='out_raster',
        default_params={'target_crs': 'EPSG:3857'},
    ),
    ToolMappingSpec(
        geospace_id='raster.resample',
        arcgis_algs=('management.Resample', 'Resample_management'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'cell_size': 'cell_size', 'resampling_type': 'resampling'},
        arcgis_output_param='out_raster',
        postprocess=_postprocess_resample,
    ),
    ToolMappingSpec(
        geospace_id='raster.zonal',
        qgis_algs=('native:zonalstatisticsfb', 'qgis:zonalstatistics'),
        qgis_ports={'INPUT_RASTER': 'source', 'INPUT': 'zones'},
        qgis_params={'RASTER_BAND': 'band'},
        arcgis_algs=('sa.ZonalStatisticsAsTable', 'sa.ZonalStatistics', 'ZonalStatisticsAsTable_sa', 'ZonalStatistics_sa'),
        arcgis_ports={'in_value_raster': 'source', 'in_zone_data': 'zones'},
        arcgis_output_param='out_table',
    ),
    ToolMappingSpec(
        geospace_id='raster.focal',
        arcgis_algs=('sa.FocalStatistics', 'FocalStatistics_sa'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'statistics_type': 'statistic', 'ignore_nodata': 'ignore_nodata', 'neighborhood': '_neighborhood'},
        arcgis_output_param='out_raster',
        postprocess=_postprocess_focal,
    ),
    ToolMappingSpec(
        geospace_id='raster.kernel_density',
        qgis_algs=('qgis:heatmapkerneldensityestimation',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'RADIUS': 'radius', 'WEIGHT_FIELD': 'weight_field'},
        arcgis_algs=('sa.KernelDensity', 'KernelDensity_sa'),
        arcgis_ports={'in_features': 'source'},
        arcgis_params={'population_field': 'weight_field', 'search_radius': 'radius'},
        arcgis_output_param='out_raster',
    ),
    ToolMappingSpec(
        geospace_id='raster.cost_distance',
        arcgis_algs=('sa.CostDistance', 'CostDistance_sa'),
        arcgis_ports={'in_source_data': 'source', 'in_cost_raster': 'cost'},
        arcgis_params={'maximum_distance': 'maximum_cost'},
        arcgis_output_param='out_distance_raster',
    ),
    ToolMappingSpec(
        geospace_id='raster.reclassify',
        qgis_algs=('native:reclassifybytable',),
        qgis_ports={'INPUT_RASTER': 'source'},
        qgis_params={'RASTER_BAND': 'band', 'TABLE': '_table'},
        arcgis_algs=('sa.Reclassify', 'Reclassify_sa'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'remap': '_table'},
        arcgis_output_param='out_raster',
        postprocess=_postprocess_reclassify,
    ),
    ToolMappingSpec(
        geospace_id='raster.calculator',
        qgis_algs=('qgis:rastercalculator', 'native:rastercalc'),
        qgis_ports={'LAYERS': 'source'},
        qgis_params={'EXPRESSION': 'expression'},
        arcgis_algs=('sa.RasterCalculator', 'ia.RasterCalculator', 'RasterCalculator_sa'),
        arcgis_ports={'rasters': 'source'},
        arcgis_params={'expression': 'expression'},
        arcgis_output_param='output_raster',
        postprocess=_postprocess_calc,
    ),
    ToolMappingSpec(
        geospace_id='raster.polygonize',
        qgis_algs=('gdal:polygonize',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'BAND': 'band', 'EIGHT_CONNECTEDNESS': '_eight_connected'},
        arcgis_algs=('conversion.RasterToPolygon', 'RasterToPolygon_conversion'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_output_param='out_polygon_features',
        postprocess=_postprocess_polygonize,
    ),
    ToolMappingSpec(
        geospace_id='raster.stats',
        qgis_algs=('native:rasterlayerstatistics',),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'BAND': 'band'},
    ),
    ToolMappingSpec(
        geospace_id='terrain.slope',
        qgis_algs=('native:slope', 'gdal:slope'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'Z_FACTOR': 'z_factor', 'AS_PERCENT': '_as_percent'},
        arcgis_algs=('sa.Slope', 'ddd.Slope', 'Slope_sa', 'Slope_3d'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'output_measurement': 'unit', 'z_factor': 'z_factor'},
        arcgis_output_param='out_raster',
        default_params={'elevation_unit': 'm', 'unit': 'degree'},
        postprocess=_postprocess_slope,
    ),
    ToolMappingSpec(
        geospace_id='terrain.aspect',
        qgis_algs=('native:aspect', 'gdal:aspect'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'Z_FACTOR': 'z_factor'},
        arcgis_algs=('sa.Aspect', 'ddd.Aspect', 'Aspect_sa', 'Aspect_3d'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'z_factor': 'z_factor'},
        arcgis_output_param='out_raster',
        default_params={'elevation_unit': 'm'},
    ),
    ToolMappingSpec(
        geospace_id='terrain.hillshade',
        qgis_algs=('native:hillshade', 'gdal:hillshade'),
        qgis_ports={'INPUT': 'source'},
        qgis_params={'Z_FACTOR': 'z_factor', 'AZIMUTH': 'azimuth', 'V_ANGLE': 'altitude', 'ALTITUDE': 'altitude', 'MULTIDIRECTIONAL': 'multidirectional'},
        arcgis_algs=('sa.Hillshade', 'ddd.Hillshade', 'Hillshade_sa', 'Hillshade_3d'),
        arcgis_ports={'in_raster': 'source'},
        arcgis_params={'azimuth': 'azimuth', 'altitude': 'altitude', 'z_factor': 'z_factor'},
        arcgis_output_param='out_raster',
        default_params={'elevation_unit': 'm'},
    ),
)

_BY_GEOSPACE: dict[str, ToolMappingSpec] = {spec.geospace_id: spec for spec in TOOL_SPECS}
_BY_QGIS_ALG: dict[str, ToolMappingSpec] = {}
_BY_ARCGIS_ALG: dict[str, ToolMappingSpec] = {}
for _spec in TOOL_SPECS:
    for _qa in _spec.qgis_algs:
        _BY_QGIS_ALG.setdefault(_qa.casefold(), _spec)
    for _aa in _spec.arcgis_algs:
        _BY_ARCGIS_ALG.setdefault(_aa.casefold(), _spec)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _float_val(raw: Any, default: float) -> float:
    try:
        v = float(raw)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _safe_filename_stem(name: str, fallback: str = 'geospace_model') -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', (name or '').strip()).strip('. ')
    return cleaned[:80] or fallback


class _IdAllocator:
    """Allocate deterministic Pydantic-safe NodeIds matching ^[A-Za-z0-9-]{1,48}$."""

    def __init__(self) -> None:
        self._used: set[str] = set()

    def alloc(self, raw: str | None, prefix: str = 'n') -> str:
        base = re.sub(r'[^A-Za-z0-9-]+', '-', (raw or '').strip()).strip('-')
        if not base:
            base = prefix
        base = base[:42]
        candidate = base
        idx = 2
        while candidate in self._used or not re.fullmatch(r'[A-Za-z0-9-]{1,48}', candidate):
            suffix = f'-{idx}'
            candidate = f'{base[:48 - len(suffix)]}{suffix}'
            idx += 1
        self._used.add(candidate)
        return candidate


def _qgis_color_to_group(raw: Any) -> GroupColor:
    text = str(raw or '').strip()
    m = re.match(r'^(\d+),(\d+),(\d+)', text)
    if not m:
        return 'slate'
    r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if r > 180 and b < 120 and g > 120:
        return 'amber'
    if r > 180 and g < 120:
        return 'rose'
    if g >= max(r, b) and g > 130:
        return 'emerald'
    if b >= max(r, g) and r > 130:
        return 'violet'
    if b > max(r, g):
        return 'blue'
    return 'slate'


def _normalize_layout(
    nodes: list[Any],
    groups: list[ModelGroup],
    notes: list[ModelNote],
) -> None:
    pts: list[tuple[float, float]] = []
    for n in nodes:
        pts.append((n.position.x, n.position.y))
    for g in groups:
        pts.append((g.position.x, g.position.y))
    for note in notes:
        pts.append((note.position.x, note.position.y))
    if not pts:
        return
    min_x = min(x for x, _ in pts)
    min_y = min(y for _, y in pts)
    max_x = max(x for x, _ in pts)
    max_y = max(y for _, y in pts)
    span_x = max(1.0, max_x - min_x)
    span_y = max(1.0, max_y - min_y)
    scale = min(1.0, 18000.0 / max(span_x, span_y))
    # Auto-space nodes cleanly when all desktop coordinates collapsed at origin
    all_zero = span_x <= 2.0 and span_y <= 2.0 and len(nodes) > 1
    for idx, n in enumerate(nodes):
        if all_zero:
            n.position = Position(x=float(80 + (idx % 5) * 280), y=float(80 + (idx // 5) * 180))
        else:
            nx = _clamp(80.0 + (n.position.x - min_x) * scale, 40.0, 19500.0)
            ny = _clamp(80.0 + (n.position.y - min_y) * scale, 40.0, 19500.0)
            n.position = Position(x=round(nx, 2), y=round(ny, 2))
    for g in groups:
        gx = _clamp(80.0 + (g.position.x - min_x) * scale, 40.0, 19500.0)
        gy = _clamp(80.0 + (g.position.y - min_y) * scale, 40.0, 19500.0)
        g.position = Position(x=round(gx, 2), y=round(gy, 2))
        g.size = Size(
            width=round(_clamp(g.size.width * scale, 120.0, 6000.0), 2),
            height=round(_clamp(g.size.height * scale, 80.0, 6000.0), 2),
        )
    for note in notes:
        nx = _clamp(80.0 + (note.position.x - min_x) * scale, 40.0, 19500.0)
        ny = _clamp(80.0 + (note.position.y - min_y) * scale, 40.0, 19500.0)
        note.position = Position(x=round(nx, 2), y=round(ny, 2))


def _append_note(
    notes: list[ModelNote],
    alloc: _IdAllocator,
    warnings: list[str],
    title: str,
    text: str,
    x: float,
    y: float,
    color: GroupColor = 'amber',
) -> None:
    if len(notes) >= MAX_GRAPH_NOTES:
        if '备注数量已达画板上限 (32)，其余提示仅记录在导入日志中。' not in warnings:
            warnings.append('备注数量已达画板上限 (32)，其余提示仅记录在导入日志中。')
        return
    notes.append(
        ModelNote(
            id=alloc.alloc('note', 'note'),
            title=title[:120] or '导入提示',
            text=text[:2000],
            color=color,
            position=Position(x=0.0, y=0.0),  # Normalized alongside actual desktop coordinates below
        )
    )
    # Stash raw coords before normalization
    notes[-1].__dict__['_raw_pos'] = (x, y)


def _finalize_graph(
    name: str,
    nodes: list[Any],
    edges: list[Edge],
    groups: list[ModelGroup],
    notes: list[ModelNote],
    raw_positions: dict[str, tuple[float, float]],
    warnings: list[str],
) -> ModelGraph:
    if len(nodes) > MAX_GRAPH_NODES:
        raise ToolError(f'桌面模型包含 {len(nodes)} 个节点，超过 GeoSpace 建模画板上限 ({MAX_GRAPH_NODES})。', 400)
    if len(edges) > MAX_GRAPH_EDGES:
        raise ToolError(f'桌面模型包含 {len(edges)} 条连线，超过 GeoSpace 建模画板上限 ({MAX_GRAPH_EDGES})。', 400)

    # Align ParamNode value_type with connected ToolNode scalar ports and strip conflicting fixed values
    node_map = {n.id: n for n in nodes}
    clean_edges: list[Edge] = []
    seen_targets: set[tuple[str, str]] = set()
    for edge in edges:
        src = node_map.get(edge.source)
        tgt = node_map.get(edge.target)
        if src is None or tgt is None or src.id == tgt.id:
            continue
        key = (tgt.id, edge.target_port)
        if key in seen_targets:
            warnings.append(f'节点 "{tgt.label or tgt.id}" 的端口 "{edge.target_port}" 存在多条桌面连线，已保留第一条。')
            continue
        if isinstance(src, ParamNode) and isinstance(tgt, ToolNode):
            reg = get_registration(tgt.tool_id)
            try:
                allowed = _param_port_types(reg, edge.target_port)
            except ValueError:
                warnings.append(f'共享参数 "{src.label or src.id}" 无法绑定到工具 "{tgt.label or tgt.tool_id}" 的端口 "{edge.target_port}"，已断开该连线。')
                continue
            if src.value_type not in allowed:
                if allowed == {'integer'} and src.value_type == 'number' and src.value is not None:
                    src.value_type = 'integer'
                    src.value = int(round(float(src.value)))
                elif 'string' in allowed and src.value_type != 'string':
                    src.value_type = 'string'
                    src.value = '' if src.value is None else str(src.value)
                elif 'number' in allowed and src.value_type == 'string':
                    try:
                        src.value = float(src.value) if src.value is not None else 0.0
                        src.value_type = 'number'
                    except (TypeError, ValueError):
                        warnings.append(f'共享参数 "{src.label or src.id}" 与端口 "{edge.target_port}" 类型不匹配，已断开连线。')
                        continue
            tgt.parameters.pop(edge.target_port, None)
        seen_targets.add(key)
        clean_edges.append(edge)

    # Normalize negative / arbitrary desktop canvas coordinates into [40, 19500]
    all_raw = list(raw_positions.values()) + [n.__dict__.get('_raw_pos', (0.0, 0.0)) for n in notes]
    if all_raw:
        min_x = min(p[0] for p in all_raw)
        min_y = min(p[1] for p in all_raw)
        max_x = max(p[0] for p in all_raw)
        max_y = max(p[1] for p in all_raw)
        span = max(1.0, max_x - min_x, max_y - min_y)
        scale = min(1.0, 18000.0 / span)
        all_zero = (max_x - min_x) <= 2.0 and (max_y - min_y) <= 2.0 and len(nodes) > 1
        for idx, n in enumerate(nodes):
            if all_zero:
                n.position = Position(x=float(80 + (idx % 5) * 280), y=float(80 + (idx // 5) * 180))
            else:
                rx, ry = raw_positions.get(n.id, (0.0, 0.0))
                n.position = Position(
                    x=round(_clamp(80.0 + (rx - min_x) * scale, 40.0, 19500.0), 2),
                    y=round(_clamp(80.0 + (ry - min_y) * scale, 40.0, 19500.0), 2),
                )
        for g in groups:
            rx, ry = raw_positions.get(g.id, (0.0, 0.0))
            g.position = Position(
                x=round(_clamp(80.0 + (rx - min_x) * scale, 40.0, 19500.0), 2),
                y=round(_clamp(80.0 + (ry - min_y) * scale, 40.0, 19500.0), 2),
            )
            g.size = Size(
                width=round(_clamp(g.size.width * scale, 120.0, 6000.0), 2),
                height=round(_clamp(g.size.height * scale, 80.0, 6000.0), 2),
            )
        for note in notes:
            rx, ry = note.__dict__.pop('_raw_pos', (0.0, 0.0))
            note.position = Position(
                x=round(_clamp(80.0 + (rx - min_x) * scale, 40.0, 19500.0), 2),
                y=round(_clamp(80.0 + (ry - min_y) * scale, 40.0, 19500.0), 2),
            )
    else:
        _normalize_layout(nodes, groups, notes)

    safe_name = (name or '').strip()
    if not safe_name:
        safe_name = '导入桌面模型'
    else:
        ProjectCreate.nonblank(safe_name)

    return ModelGraph.model_validate({
        'version': 1,
        'name': safe_name[:200],
        'nodes': [n.model_dump(mode='json') for n in nodes],
        'edges': [e.model_dump(mode='json') for e in clean_edges],
        'groups': [g.model_dump(mode='json') for g in groups[:MAX_GRAPH_GROUPS]],
        'notes': [nt.model_dump(mode='json') for nt in notes[:MAX_GRAPH_NOTES]],
    })


def _topological_nodes(graph: ModelGraph) -> list[Any]:
    node_map = {n.id: n for n in graph.nodes}
    indegree = {n.id: 0 for n in graph.nodes}
    outgoing: dict[str, list[str]] = {n.id: [] for n in graph.nodes}
    for edge in graph.edges:
        if edge.source in node_map and edge.target in node_map:
            indegree[edge.target] += 1
            outgoing[edge.source].append(edge.target)
    queue = [n.id for n in graph.nodes if indegree[n.id] == 0]
    ordered: list[Any] = []
    idx = 0
    while idx < len(queue):
        cur = queue[idx]
        idx += 1
        ordered.append(node_map[cur])
        for nxt in outgoing[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if len(ordered) != len(graph.nodes):
        raise ToolError('模型包含循环连接，无法导出为线性脚本或顺序模型。', 400)
    return ordered


def _sanitize_tool_params(tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
    reg = get_registration(tool_id)
    allowed_fields = set(reg.model.model_fields) - set(reg.reference_slots) - {'geometry', 'coordinate', 'dataset_id', 'grid'}
    cleaned: dict[str, Any] = {}
    for k, v in params.items():
        if k in allowed_fields and v is not None:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and not finite_web_number(v):
                continue
            cleaned[k] = v
    return cleaned


def _apply_postprocess(
    spec: ToolMappingSpec,
    params: dict[str, Any],
    warnings: list[str],
    source_fmt: str,
    wired_ports: set[str] | None = None,
) -> str:
    merged = {**spec.default_params, **params}
    tool_id = spec.geospace_id
    if spec.postprocess is not None:
        if spec.postprocess in (_postprocess_buffer, _postprocess_dissolve):
            override = spec.postprocess(merged, warnings, source_fmt, wired_ports or set())
        else:
            override = spec.postprocess(merged, warnings, source_fmt)
        if isinstance(override, str):
            tool_id = override
    cleaned = _sanitize_tool_params(tool_id, merged)
    params.clear()
    params.update(cleaned)
    return tool_id


# ---------------------------------------------------------------------------
# QGIS .model3 XML Codec, Parser & Exporter
# ---------------------------------------------------------------------------

def _assert_safe_xml_header(xml_text: str) -> None:
    raw_bytes = xml_text.encode('utf-8')
    if len(raw_bytes) > MAX_MODEL3_BYTES:
        raise ToolError('QGIS 模型文件不能超过 2 MiB。', 413)
    head = xml_text[:8192]
    if re.search(r'<!ENTITY\b', head, re.IGNORECASE):
        raise ToolError('QGIS 模型 XML 包含不安全的 ENTITY 声明，已被拒绝。', 400)
    for m in re.finditer(r'<!DOCTYPE\b([^>]*)>', head, re.IGNORECASE | re.DOTALL):
        body = m.group(1)
        if '[' in body or re.search(r'\b(SYSTEM|PUBLIC)\b', body, re.IGNORECASE):
            raise ToolError('QGIS 模型 XML 包含外部 DTD 声明，已被拒绝。', 400)


def _decode_qgis_option(elem: ElementTree.Element) -> Any:
    otype = (elem.attrib.get('type') or '').strip()
    if otype == 'Map':
        result: dict[str, Any] = {}
        for child in elem:
            if child.tag != 'Option':
                continue
            name = child.attrib.get('name')
            if name is not None:
                result[name] = _decode_qgis_option(child)
        return result
    if otype == 'List':
        return [_decode_qgis_option(child) for child in elem if child.tag == 'Option']
    if otype == 'invalid' or ('value' not in elem.attrib and otype == ''):
        return None
    val = elem.attrib.get('value', '')
    if otype == 'bool':
        return val.strip().lower() in ('true', '1', 'yes')
    if otype in ('int', 'longlong', 'uint', 'qint64'):
        try:
            return int(float(val))
        except ValueError:
            return 0
    if otype in ('double', 'float'):
        try:
            f = float(val)
            return f if math.isfinite(f) else 0.0
        except ValueError:
            return 0.0
    if otype == 'StringList':
        return [child.attrib.get('value', '') for child in elem if child.tag == 'Option']
    return val


def _encode_qgis_option(name: str | None, value: Any) -> ElementTree.Element:
    attrib: dict[str, str] = {}
    if name is not None:
        attrib['name'] = name
    if value is None:
        attrib['type'] = 'invalid'
        return ElementTree.Element('Option', attrib)
    if isinstance(value, bool):
        attrib['type'] = 'bool'
        attrib['value'] = 'true' if value else 'false'
        return ElementTree.Element('Option', attrib)
    if isinstance(value, int):
        attrib['type'] = 'int'
        attrib['value'] = str(value)
        return ElementTree.Element('Option', attrib)
    if isinstance(value, float):
        attrib['type'] = 'double'
        attrib['value'] = str(value if math.isfinite(value) else 0.0)
        return ElementTree.Element('Option', attrib)
    if isinstance(value, dict):
        attrib['type'] = 'Map'
        elem = ElementTree.Element('Option', attrib)
        for k, v in value.items():
            elem.append(_encode_qgis_option(str(k), v))
        return elem
    if isinstance(value, list):
        attrib['type'] = 'List'
        elem = ElementTree.Element('Option', attrib)
        for item in value:
            elem.append(_encode_qgis_option(None, item))
        return elem
    attrib['type'] = 'QString'
    attrib['value'] = str(value)
    return ElementTree.Element('Option', attrib)


def parse_qgis_model3(xml_text: str, filename: str = 'model.model3') -> dict[str, Any]:
    """Parse QGIS 3.x .model3 XML into a validated GeoSpace ModelGraph + warnings."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ToolError('QGIS .model3 文件内容为空。', 400)
    _assert_safe_xml_header(xml_text)
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as exc:
        raise ToolError(f'QGIS .model3 XML 格式无效：{exc}', 400) from exc
    if root.tag != 'Option' or root.attrib.get('type') != 'Map':
        raise ToolError('QGIS .model3 根节点必须为 <Option type="Map">。', 400)

    data = _decode_qgis_option(root)
    if not isinstance(data, dict):
        raise ToolError('QGIS .model3 解析结果无效。', 400)

    warnings: list[str] = []
    alloc = _IdAllocator()
    raw_positions: dict[str, tuple[float, float]] = {}
    nodes: list[Any] = []
    edges: list[Edge] = []
    groups: list[ModelGroup] = []
    notes: list[ModelNote] = []

    param_defs = data.get('parameterDefinitions') if isinstance(data.get('parameterDefinitions'), dict) else {}
    param_canvas = data.get('parameters') if isinstance(data.get('parameters'), dict) else {}
    param_node_ids: dict[str, str] = {}

    for pkey in dict.fromkeys([*param_defs.keys(), *param_canvas.keys()]):
        pdef = param_defs.get(pkey) if isinstance(param_defs.get(pkey), dict) else {}
        ppos = param_canvas.get(pkey) if isinstance(param_canvas.get(pkey), dict) else {}
        ptype = str(pdef.get('parameter_type') or ppos.get('component_description') or '').strip()
        if ptype in _QGIS_OUTPUT_PARAM_TYPES:
            continue
        label = str(pdef.get('description') or pdef.get('name') or pkey)[:200]
        x = _float_val(ppos.get('component_pos_x') if 'component_pos_x' in ppos else pdef.get('component_pos_x'), 80.0 + len(nodes) * 40.0)
        y = _float_val(ppos.get('component_pos_y') if 'component_pos_y' in ppos else pdef.get('component_pos_y'), 80.0)
        nid = alloc.alloc(f'in-{pkey}' if (not ptype or ptype in _QGIS_LAYER_PARAM_TYPES) else f'param-{pkey}', 'in')
        param_node_ids[pkey] = nid
        raw_positions[nid] = (x, y)

        if not ptype or ptype in _QGIS_LAYER_PARAM_TYPES:
            if ptype == 'extent':
                warnings.append(f'输入参数 "{label}" 在 QGIS 中为范围 (extent)，已导入为图层输入节点，请注意调整。')
            nodes.append(InputNode(id=nid, label=label or '输入图层', layer_id=None, kind='input'))
        elif ptype == 'boolean':
            default_val = bool(pdef.get('default')) if pdef.get('default') is not None else False
            nodes.append(ParamNode(id=nid, label=label or '布尔参数', value_type='boolean', value=default_val, kind='param'))
        elif ptype in ('number', 'distance', 'scale', 'range'):
            is_int = pdef.get('data_type') == 0 and 'number' == ptype
            default_raw = pdef.get('default')
            if is_int:
                val: Any = int(round(_float_val(default_raw, 0)))
                nodes.append(ParamNode(id=nid, label=label or '整数参数', value_type='integer', value=val, kind='param'))
            else:
                val = _float_val(default_raw, 0.0)
                nodes.append(ParamNode(id=nid, label=label or '数值参数', value_type='number', value=val, kind='param'))
        else:
            default_str = '' if pdef.get('default') is None else str(pdef.get('default'))[:4000]
            nodes.append(ParamNode(id=nid, label=label or '文本参数', value_type='string', value=default_str, kind='param'))

    children = data.get('children') if isinstance(data.get('children'), dict) else {}
    child_node_ids: dict[str, str] = {}
    unmapped_children: set[str] = set()
    pending_edges: list[tuple[int, str, str, str]] = []
    mapped_tools = 0
    unmapped_tools = 0

    for ckey, child in children.items():
        if not isinstance(child, dict):
            continue
        alg_id = str(child.get('alg_id') or child.get('algorithm_id') or '').strip()
        desc = str(child.get('description') or alg_id or ckey)[:200]
        cx = _float_val(child.get('component_pos_x'), 320.0 + len(nodes) * 60.0)
        cy = _float_val(child.get('component_pos_y'), 140.0)
        if child.get('active') is False:
            warnings.append(f'QGIS 算法节点 "{desc}" ({alg_id}) 在原模型中处于禁用状态。')

        spec = _BY_QGIS_ALG.get(alg_id.casefold())
        processing = child.get('geospace_processing')
        if processing is None and alg_id in ('native:fixgeometries','native:zonalstatisticsfb'):
            processing = {'bindings': {'INPUT':'vector:0'}}
            if alg_id == 'native:zonalstatisticsfb':
                processing['bindings']['INPUT_RASTER'] = 'raster:0'
        if isinstance(processing,dict) and re.fullmatch('native:[a-z][a-z0-9_]*',alg_id):
            spec = ToolMappingSpec(geospace_id='qgis.run')
        if spec is None:
            unmapped_tools += 1
            unmapped_children.add(ckey)
            warnings.append(f'未映射的 QGIS 算法：{alg_id or ckey}（{desc}），已在画板中生成说明备注。')
            raw_param_keys = ', '.join(sorted((child.get('params') or {}).keys())[:10]) if isinstance(child.get('params'), dict) else ''
            note_text = f'原 QGIS 算法：{alg_id or "未知"}\n节点名称：{desc}' + (f'\n原参数字段：{raw_param_keys}' if raw_param_keys else '')
            _append_note(notes, alloc, warnings, f'未映射算法：{desc}', note_text, cx, cy, 'rose')
            continue

        mapped_tools += 1
        nid = alloc.alloc(f'tool-{ckey}', 'tool')
        child_node_ids[ckey] = nid
        raw_positions[nid] = (cx, cy)

        raw_params: dict[str, Any] = {}
        child_edges_meta: list[tuple[int, dict[str, Any], str]] = []
        wired_param_ports: set[str] = set()
        params_dict = child.get('params') if isinstance(child.get('params'), dict) else {}

        if spec.geospace_id == 'qgis.run':
            from ..qgis_processing.models import QgisRunInput
            links = processing.get('bindings')
            if not isinstance(links,dict):
                raise ToolError('QGIS 模型缺少资源端口定义')
            output = processing.get('output_parameter','OUTPUT')
            raw_params = dict(algorithm_id=alg_id,bindings=links,parameters={},sources=[],rasters=[],output_parameter=output)
            if processing.get('calculation_crs'):
                raw_params['calculation_crs'] = processing['calculation_crs']
            for key, binding in links.items():
                refs = binding if isinstance(binding,list) else [binding]
                items = params_dict.get(key,[])
                if not isinstance(items,list):
                    items = [items]
                for i, ref in enumerate(refs):
                    if not isinstance(ref,str) or not re.fullmatch('(raster|vector):[0-7]',ref):
                        raise ToolError('QGIS 模型资源端口无效')
                    kind, index = ref.split(':')
                    slot = 'rasters' if kind=='raster' else 'sources'
                    while len(raw_params[slot]) <= int(index):
                        raw_params[slot].append({})
                    item = items[i] if i < len(items) else None
                    if isinstance(item,dict) and item.get('source') in (1,2):
                        child_edges_meta.append((item['source'], item, slot+':'+index))
                    else:
                        warnings.append(f'{desc} · {key} 需要重新绑定工程图层')
            for key, items in params_dict.items():
                if key in links or key == output:
                    continue
                for entry in items if isinstance(items,list) else [items]:
                    if isinstance(entry,dict) and entry.get('source') == 0 and 'static_value' in entry:
                        raw_params['parameters'][key] = entry['static_value']
                    else:
                        warnings.append(f'{desc} · {key} 动态参数需要手动配置')
            try:
                QgisRunInput.model_validate({**raw_params, **{k:[{'kind':'artifact','id':'preview'} for _ in raw_params[k]] for k in ('sources','rasters')}})
            except ValueError as exc:
                raise ToolError('无效的 Processing 模型参数') from exc
            params_dict = {}
        for qparam, entries_list in params_dict.items():
            if not isinstance(entries_list, list):
                entries_list = [entries_list] if isinstance(entries_list, dict) else []
            multi_calc = (
                spec.geospace_id == 'raster.calculator'
                and qparam == 'LAYERS'
                and len([e for e in entries_list if isinstance(e, dict) and e.get('source') in (1, 2)]) > 1
            )
            if multi_calc:
                calc_entries = [e for e in entries_list if isinstance(e, dict) and e.get('source') in (1, 2)][:8]
                raw_params['rasters'] = [{'alias': f'r{i + 1}', 'band': 1} for i in range(len(calc_entries))]
                for i, item in enumerate(calc_entries):
                    wired_param_ports.add(f'rasters:{i}')
                    child_edges_meta.append((int(item['source']), item, f'rasters:{i}'))
                continue
            for idx_item, item in enumerate(entries_list):
                if not isinstance(item, dict):
                    continue
                src_kind = item.get('source', 0)
                if qparam == 'LAYERS' and spec.geospace_id == 'vector.merge':
                    target_port = 'source' if idx_item == 0 else ('overlay' if idx_item == 1 else '')
                    if not target_port:
                        warnings.append(f'合并图层节点 "{desc}" 包含超过 2 个输入，已忽略第 {idx_item + 1} 个输入。')
                        continue
                elif qparam in spec.qgis_ports:
                    target_port = spec.qgis_ports[qparam]
                else:
                    target_port = spec.qgis_params.get(qparam, '')

                if src_kind == 0:
                    static_val = item.get('static_value')
                    if static_val is not None and qparam in spec.qgis_params:
                        raw_params[spec.qgis_params[qparam]] = static_val
                elif src_kind in (1, 2):
                    if not target_port:
                        kind_lbl = '上游连线参数' if src_kind == 1 else '模型参数'
                        warnings.append(f'QGIS 节点 "{desc}" 的{kind_lbl} "{qparam}" 暂不支持，已忽略。')
                        continue
                    wired_param_ports.add(target_port)
                    child_edges_meta.append((src_kind, item, target_port))
                elif src_kind == 3:
                    expr = str(item.get('expression') or '').strip()
                    warnings.append(f'QGIS 节点 "{desc}" 参数 "{qparam}" 使用了动态表达式 ({expr or "expression"})，请改为共享参数或固定值。')
                    _append_note(notes, alloc, warnings, f'动态表达式提示：{desc}', f'参数 {qparam} 原为 QGIS 动态表达式：\n{expr}', cx + 30.0, cy + 120.0, 'amber')

        final_tool_id = _apply_postprocess(spec, raw_params, warnings, 'qgis', wired_param_ports)
        nodes.append(ToolNode(id=nid, label=desc, tool_id=final_tool_id, parameters=raw_params, kind='tool', implementation_id='qgis' if final_tool_id=='qgis.run' else None))

        # Defer Edge construction until all child_node_ids are known so NodeId regex holds
        for src_kind, item, target_port in child_edges_meta:
            ref_key = str(item.get('child_id') or '') if src_kind == 1 else str(item.get('parameter_name') or '')
            pending_edges.append((src_kind, ref_key, nid, target_port))

        # Instantiate OutputNodes for declared child outputs
        outputs_dict = child.get('outputs') if isinstance(child.get('outputs'), dict) else {}
        for oidx, (okey, odef) in enumerate(outputs_dict.items()):
            if not isinstance(odef, dict):
                continue
            oid = alloc.alloc(f'out-{ckey}-{okey}', 'out')
            olabel = str(odef.get('name') or odef.get('description') or f'{desc} 成果')[:200]
            ox = _float_val(odef.get('component_pos_x'), cx + 280.0)
            oy = _float_val(odef.get('component_pos_y'), cy + oidx * 120.0)
            if abs(ox - cx) < 10.0 and abs(oy - cy) < 10.0:
                ox = cx + 280.0
            raw_positions[oid] = (ox, oy)
            nodes.append(OutputNode(id=oid, label=olabel, kind='output'))
            edges.append(Edge(id=alloc.alloc('e', 'e'), source=nid, target=oid, target_port='source'))

    # Resolve symbolic pending edges now that all ToolNodes exist
    resolved_edges: list[Edge] = list(edges)
    for src_kind, ref, target_id, target_port in pending_edges:
        if src_kind == 1:
            if ref in unmapped_children:
                warnings.append('涉及未映射 QGIS 算法的上游连线已断开。')
                continue
            real_src = child_node_ids.get(ref)
        else:
            real_src = param_node_ids.get(ref)
        if real_src:
            resolved_edges.append(Edge(id=alloc.alloc('e', 'e'), source=real_src, target=target_id, target_port=target_port))

    # Parse groupBoxes -> ModelGroup
    raw_groups = data.get('groupBoxes') if isinstance(data.get('groupBoxes'), dict) else {}
    for gidx, (gkey, gdef) in enumerate(raw_groups.items()):
        if not isinstance(gdef, dict):
            continue
        if len(groups) >= MAX_GRAPH_GROUPS:
            warnings.append(f'QGIS 分组框数量超过上限 ({MAX_GRAPH_GROUPS})，多余分组框已省略。')
            break
        gid = alloc.alloc(f'grp-{gkey}', 'grp')
        gx = _float_val(gdef.get('component_pos_x'), 40.0 + gidx * 60.0)
        gy = _float_val(gdef.get('component_pos_y'), 40.0)
        gw = max(120.0, _float_val(gdef.get('component_width'), 420.0))
        gh = max(80.0, _float_val(gdef.get('component_height'), 280.0))
        raw_positions[gid] = (gx - gw / 2.0, gy - gh / 2.0)
        groups.append(ModelGroup(
            id=gid,
            title=str(gdef.get('description') or '分组')[:120],
            color=_qgis_color_to_group(gdef.get('color')),
            size=Size(width=_clamp(gw, 120.0, 6000.0), height=_clamp(gh, 80.0, 6000.0)),
        ))

    # Ensure there is at least one OutputNode if mapped tools exist without outputs
    if nodes and any(isinstance(n, ToolNode) for n in nodes) and not any(isinstance(n, OutputNode) for n in nodes):
        outgoing_sources = {e.source for e in resolved_edges}
        leaf_tools = [n for n in nodes if isinstance(n, ToolNode) and n.id not in outgoing_sources]
        if leaf_tools:
            tail = leaf_tools[-1]
            oid = alloc.alloc('out-final', 'out')
            tx, ty = raw_positions.get(tail.id, (400.0, 140.0))
            raw_positions[oid] = (tx + 280.0, ty)
            nodes.append(OutputNode(id=oid, label=f'{tail.label} 成果'[:200], kind='output'))
            resolved_edges.append(Edge(id=alloc.alloc('e', 'e'), source=tail.id, target=oid, target_port='source'))

    model_title = str(data.get('model_name') or '').strip() or _safe_filename_stem(Path(filename).stem, 'QGIS 模型')
    graph = _finalize_graph(model_title, nodes, resolved_edges, groups, notes, raw_positions, warnings)

    return {
        'format': 'qgis_model3',
        'graph': graph.model_dump(mode='json'),
        'summary': {
            'mapped_tools': mapped_tools,
            'unmapped_tools': unmapped_tools,
            'inputs': sum(1 for n in graph.nodes if isinstance(n, InputNode)),
            'params': sum(1 for n in graph.nodes if isinstance(n, ParamNode)),
            'outputs': sum(1 for n in graph.nodes if isinstance(n, OutputNode)),
        },
        'warnings': warnings,
        'available_models': [],
    }


def _infer_input_qgis_type(node_id: str, graph: ModelGraph) -> str:
    for edge in graph.edges:
        if edge.source != node_id:
            continue
        target = next((n for n in graph.nodes if n.id == edge.target), None)
        if isinstance(target, ToolNode):
            reg = get_registration(target.tool_id)
            if reg and reg.reference_types.get(edge.target_port.split(':')[0]) == 'raster':
                return 'raster'
    return 'vector'


def export_qgis_model3(graph: ModelGraph, *, resolve_processing=False) -> dict[str, Any]:
    """Export GeoSpace ModelGraph to a QGIS 3.x .model3 XML document."""
    _topological_nodes(graph)
    warnings: list[str] = []
    node_map = {n.id: n for n in graph.nodes}
    outgoing_by_node: dict[str, list[Edge]] = {}
    incoming_by_node: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        outgoing_by_node.setdefault(edge.source, []).append(edge)
        incoming_by_node.setdefault(edge.target, []).append(edge)

    param_defs: dict[str, Any] = {}
    param_canvas: dict[str, Any] = {}
    children: dict[str, Any] = {}
    group_boxes: dict[str, Any] = {}

    for node in graph.nodes:
        if isinstance(node, InputNode):
            qtype = _infer_input_qgis_type(node.id, graph)
            param_defs[node.id] = {
                'description': node.label or '输入图层',
                'name': node.id,
                'parameter_type': qtype,
            }
            param_canvas[node.id] = {
                'component_description': node.label or '输入图层',
                'component_pos_x': float(node.position.x),
                'component_pos_y': float(node.position.y),
                'name': node.id,
            }
        elif isinstance(node, ParamNode):
            qtype = 'boolean' if node.value_type == 'boolean' else ('number' if node.value_type in ('number', 'integer') else 'string')
            pdef: dict[str, Any] = {
                'description': node.label or '共享参数',
                'name': node.id,
                'parameter_type': qtype,
                'default': node.value,
            }
            if node.value_type == 'integer':
                pdef['data_type'] = 0
            elif node.value_type == 'number':
                pdef['data_type'] = 1
            param_defs[node.id] = pdef
            param_canvas[node.id] = {
                'component_description': node.label or '共享参数',
                'component_pos_x': float(node.position.x),
                'component_pos_y': float(node.position.y),
                'name': node.id,
            }
        elif isinstance(node, ToolNode):
            spec = _BY_GEOSPACE.get(node.tool_id)
            processing = node.tool_id == 'qgis.run'
            if processing:
                alg_id = node.parameters.get('algorithm_id')
                if not isinstance(alg_id,str) or not re.fullmatch('native:[a-z][a-z0-9_]*',alg_id):
                    raise ToolError('无效的 Processing 算法标识')
                rev_params, rev_ports = {}, {}
                bindings = node.parameters.get('bindings',{})
                if not isinstance(bindings,dict) or not isinstance(node.parameters.get('parameters',{}),dict):
                    raise ToolError('Processing 节点参数结构无效')
                for key, binding in bindings.items():
                    for ref in binding if isinstance(binding,list) else [binding]:
                        if not isinstance(ref,str) or not re.fullmatch('(raster|vector):[0-7]',ref):
                            raise ToolError('Processing 输入端口无效')
                        rev_ports[ref.replace('vector:', 'sources:').replace('raster:', 'rasters:')] = key
                out_socket = node.parameters.get('output_parameter','OUTPUT')
                if not isinstance(out_socket,str) or not re.fullmatch('[A-Z][A-Z0-9_]*',out_socket):
                    raise ToolError('Processing 输出端口无效')
                if node.parameters.get('calculation_crs'):
                    warnings.append(f'{node.label} 在 QGIS 桌面运行前需核对计算坐标系 {node.parameters["calculation_crs"]}')
            elif spec is not None and spec.qgis_algs:
                alg_id = spec.qgis_algs[0]
                rev_ports = {v: k for k, v in spec.qgis_ports.items()}
                rev_params = {v: k for k, v in spec.qgis_params.items()}
                out_socket = spec.qgis_output_socket
            else:
                alg_id = f'geospace:{node.tool_id}'
                rev_ports = {}
                rev_params = {}
                out_socket = 'OUTPUT'
                warnings.append(f'工具 "{node.label or node.tool_id}" ({node.tool_id}) 在 QGIS 中无直接对应算法，已按占位算法导出。')

            qparams: dict[str, Any] = {}
            in_edges = incoming_by_node.get(node.id, [])
            if processing:
                order = list(rev_ports)
                in_edges = sorted(in_edges,key=lambda e: order.index(e.target_port) if e.target_port in order else 100)
                for key, value in node.parameters.get('parameters',{}).items():
                    qparams[key] = [{'source':0, 'static_value':value}]
                if set(order)-{e.target_port for e in in_edges}:
                    warnings.append(f'{node.label} 的固定工程输入需重新绑定')
            for edge in in_edges:
                src = node_map.get(edge.source)
                if src is None:
                    continue
                if not processing and edge.target_port.startswith('rasters:'):
                    qkey = 'LAYERS'
                else:
                    qkey = rev_ports.get(edge.target_port) or rev_params.get(edge.target_port) or edge.target_port.upper()
                if isinstance(src, ToolNode):
                    src_spec = _BY_GEOSPACE.get(src.tool_id)
                    src_socket = src_spec.qgis_output_socket if src_spec else src.parameters.get('output_parameter','OUTPUT')
                    entry = {'source': 1, 'child_id': src.id, 'output_name': src_socket}
                else:
                    entry = {'source': 2, 'parameter_name': src.id}
                qparams.setdefault(qkey, []).append(entry)

            # Static parameters
            for gkey, gval in (node.parameters or {}).items():
                if gval is None:
                    continue
                qkey = rev_params.get(gkey)
                if qkey == '_table' and node.tool_id == 'raster.reclassify':
                    continue
                if qkey:
                    mapped_val = gval
                    if node.tool_id in ('vector.spatial_join', 'vector.select_location') and gkey == 'predicate':
                        mapped_val = [_GEOSPACE_TO_QGIS_PREDICATE.get(str(gval), 0)]
                    elif node.tool_id == 'vector.query' and gkey == 'operator':
                        mapped_val = _GEOSPACE_TO_QGIS_OP.get(str(gval), 0)
                    elif qkey == '_as_percent' and node.tool_id == 'terrain.slope':
                        mapped_val = (gval == 'percent')
                    elif qkey == '_eight_connected' and node.tool_id == 'raster.polygonize':
                        mapped_val = (int(gval) == 8)
                    elif qkey == 'DISCARD_NONMATCHING' and gkey == 'join_type':
                        mapped_val = (gval == 'inner')
                    elif qkey == 'METHOD' and gkey == 'match_mode':
                        mapped_val = 1 if gval == 'first' else 0
                    qparams.setdefault(qkey, []).append({'source': 0, 'static_value': mapped_val})

            if node.tool_id == 'raster.reclassify':
                breaks = node.parameters.get('breaks') or []
                nvals = node.parameters.get('new_values') or []
                flat_table = []
                for i, val in enumerate(nvals):
                    if i + 1 < len(breaks):
                        flat_table.extend([float(breaks[i]), float(breaks[i + 1]), float(val)])
                if flat_table:
                    qparams['TABLE'] = [{'source': 0, 'static_value': flat_table}]
            if node.tool_id == 'vector.multiple_ring_buffer':
                dists = node.parameters.get('distances') or []
                if dists:
                    qparams['RINGS'] = [{'source': 0, 'static_value': len(dists)}]
                    qparams['DISTANCE'] = [{'source': 0, 'static_value': float(dists[0])}]
            if node.tool_id == 'vector.buffer' and node.parameters.get('unit') == 'km' and 'DISTANCE' in qparams:
                for entry in qparams['DISTANCE']:
                    if entry.get('source') == 0 and isinstance(entry.get('static_value'), (int, float)):
                        entry['static_value'] = float(entry['static_value']) * 1000.0
                        warnings.append('缓冲区工具使用千米 (km) 单位，导出到 QGIS 已换算为 1000 倍米制数值。')

            child_outputs: dict[str, Any] = {}
            for edge in outgoing_by_node.get(node.id, []):
                tgt = node_map.get(edge.target)
                if isinstance(tgt, OutputNode):
                    sink_name = tgt.label or f'{node.label}_output'
                    child_outputs[out_socket] = {
                        'name': sink_name,
                        'component_pos_x': float(tgt.position.x),
                        'component_pos_y': float(tgt.position.y),
                    }
                    reg = get_registration(node.tool_id)
                    sink_type = 'rasterDestination' if (reg and reg.spec.output_kind == 'RasterResult') else 'vectorDestination'
                    if processing and resolve_processing:
                        from .processing import describe
                        try:
                            _, result_type = describe(node.parameters)
                            if result_type == 'RasterResult':
                                sink_type = 'rasterDestination'
                        except ToolError:
                            warnings.append(f'{node.label} 无法核验输出类型，请在 QGIS 中检查 {out_socket}')
                    param_defs[tgt.id] = {
                        'description': sink_name,
                        'name': tgt.id,
                        'parameter_type': sink_type,
                    }

            children[node.id] = {
                **({'geospace_processing':{k:node.parameters[k] for k in ('calculation_crs','bindings','output_parameter') if k in node.parameters}} if processing else {}),
                'active': True,
                'alg_id': alg_id,
                'alg_config': {},
                'component_description': node.label or node.tool_id,
                'component_pos_x': float(node.position.x),
                'component_pos_y': float(node.position.y),
                'description': node.label or node.tool_id,
                'id': node.id,
                'outputs': child_outputs,
                'params': qparams,
            }

    for group in graph.groups:
        group_boxes[group.id] = {
            'component_pos_x': float(group.position.x + group.size.width / 2.0),
            'component_pos_y': float(group.position.y + group.size.height / 2.0),
            'component_width': float(group.size.width),
            'component_height': float(group.size.height),
            'description': group.title,
            'uuid': group.id,
        }

    doc_map = {
        'children': children,
        'groupBoxes': group_boxes,
        'internal_version': '2',
        'model_group': 'GeoSpace',
        'model_name': graph.name,
        'parameterDefinitions': param_defs,
        'parameters': param_canvas,
    }
    root_elem = _encode_qgis_option(None, doc_map)
    ElementTree.indent(root_elem, space='  ')
    xml_body = ElementTree.tostring(root_elem, encoding='unicode')
    xml_text = '<!DOCTYPE model>\n' + xml_body + '\n'
    return {
        'format': 'qgis_model3',
        'filename': f'{_safe_filename_stem(graph.name)}.model3',
        'media_type': 'application/xml; charset=utf-8',
        'content_text': xml_text,
        'warnings': warnings,
    }


# ---------------------------------------------------------------------------
# ArcGIS Pro .atbx (ZIP + JSON) Safe Scanner, Parser & Exporter
# ---------------------------------------------------------------------------

def _scan_safe_atbx(zip_bytes: bytes) -> dict[str, bytes]:
    if len(zip_bytes) > MAX_ATBX_BYTES:
        raise ToolError('ArcGIS .atbx 工具箱文件不能超过 4 MiB。', 413)
    try:
        archive = zipfile.ZipFile(BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ToolError('无效的 .atbx 文件：无法识别为有效 ZIP 工具箱存档。', 400) from exc

    with archive:
        members = archive.infolist()
        if not 1 <= len(members) <= MAX_ATBX_MEMBERS:
            raise ToolError(f'.atbx 文件成员数量不合法 ({len(members)})。', 413 if len(members) > MAX_ATBX_MEMBERS else 400)
        if sum(m.file_size for m in members) > MAX_ATBX_UNCOMPRESSED:
            raise ToolError('.atbx 解压后总大小超过 16 MiB 上限。', 413)
        extracted: dict[str, bytes] = {}
        total_read = 0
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
                raise ToolError('.atbx 工具箱包含不安全路径、符号链接或加密成员，已被拒绝。', 400)
            if member.is_dir():
                continue
            if member.file_size > MAX_ATBX_MEMBER_BYTES:
                raise ToolError(f'.atbx 成员 {name} 大小超过 4 MiB 上限。', 413)
            buf = bytearray()
            with archive.open(member) as src:
                while chunk := src.read(65536):
                    total_read += len(chunk)
                    if len(buf) + len(chunk) > MAX_ATBX_MEMBER_BYTES or total_read > MAX_ATBX_UNCOMPRESSED:
                        raise ToolError('.atbx 成员实际解压大小超出安全限制。', 413)
                    buf.extend(chunk)
            extracted[name] = bytes(buf)
        return extracted


def _resolve_rc(value: Any, rc_map: dict[str, Any]) -> str:
    text = str(value or '').strip()
    if text.startswith('$rc:') and isinstance(rc_map, dict):
        key = text[4:]
        resolved = rc_map.get(key)
        if isinstance(resolved, str) and resolved.strip():
            return resolved.strip()
    return text


def _normalize_arcgis_tool_key(raw: Any) -> str:
    if isinstance(raw, dict):
        tb = str(raw.get('toolbox') or raw.get('toolboxAlias') or '').strip()
        nm = str(raw.get('name') or raw.get('tool') or raw.get('toolname') or '').strip()
        if tb and nm and '.' not in nm:
            return f'{tb}.{nm}'
        raw = nm or raw.get('source') or ''
    text = str(raw or '').strip()
    if text.startswith('arcpy.'):
        text = text[len('arcpy.'):]
    return text


def _atbx_param_lookup(mapping: dict[str, str], key: str) -> str | None:
    if key in mapping:
        return mapping[key]
    low = key.casefold()
    for mk, mv in mapping.items():
        if mk.casefold() == low:
            return mv
    return None


def _extract_atbx_models(files: dict[str, bytes]) -> list[dict[str, Any]]:
    folded = {k.casefold(): v for k, v in files.items()}
    # Respect tool order declared inside toolbox.content toolsets when present
    declared_order: list[str] = []
    tb_raw = folded.get('toolbox.content')
    if tb_raw:
        try:
            tb_obj = json.loads(tb_raw.decode('utf-8'))
            toolsets = tb_obj.get('toolsets') if isinstance(tb_obj, dict) else None
            if isinstance(toolsets, dict):
                for ts in toolsets.values():
                    if isinstance(ts, dict) and isinstance(ts.get('tools'), list):
                        for tname in ts['tools']:
                            if isinstance(tname, str) and tname.strip():
                                declared_order.append(tname.strip().casefold())
        except (UnicodeDecodeError, ValueError):
            pass
    order_rank = {name: i for i, name in enumerate(declared_order)}

    models: list[dict[str, Any]] = []
    skipped_scripts = 0
    for path in sorted(files.keys()):
        low = path.casefold()
        if not low.endswith('.tool/tool.content'):
            continue
        folder = path[:-len('/tool.content')]
        tool_slug = Path(folder).stem
        try:
            content = json.loads(files[path].decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(content, dict):
            continue
        rc_raw = folded.get((folder + '/tool.content.rc').casefold())
        rc_map: dict[str, Any] = {}
        if rc_raw:
            try:
                rc_obj = json.loads(rc_raw.decode('utf-8'))
                rc_map = rc_obj.get('map') if isinstance(rc_obj, dict) and isinstance(rc_obj.get('map'), dict) else (rc_obj if isinstance(rc_obj, dict) else {})
            except (UnicodeDecodeError, ValueError):
                rc_map = {}

        is_model = (
            str(content.get('type') or '').lower() in ('model', 'modeltool')
            or 'nodes' in content
            or 'processes' in content
            or 'edges' in content
            or 'links' in content
        )
        if not is_model:
            skipped_scripts += 1
            continue
        display_name = _resolve_rc(content.get('displayname') or content.get('displayName') or content.get('label') or tool_slug, rc_map) or tool_slug
        models.append({
            'id': tool_slug,
            'name': str(content.get('name') or tool_slug),
            'display_name': display_name,
            'content': content,
            'rc_map': rc_map,
            'skipped_scripts': skipped_scripts,
        })
    models.sort(key=lambda m: (order_rank.get(m['id'].casefold(), 10_000), m['id'].casefold()))
    return models


def parse_arcgis_atbx(
    zip_bytes: bytes,
    filename: str = 'toolbox.atbx',
    model_name: str | None = None,
) -> dict[str, Any]:
    """Parse an ArcGIS Pro .atbx ZIP archive and convert the selected ModelBuilder model to GeoSpace ModelGraph."""
    files = _scan_safe_atbx(zip_bytes)
    models = _extract_atbx_models(files)
    if not models:
        raise ToolError('该 .atbx 工具箱中未找到 ModelBuilder 模型（仅含脚本工具或空工具箱）。', 400)

    available = [{'id': m['id'], 'name': m['name'], 'display_name': m['display_name']} for m in models]
    selected = models[0]
    warnings: list[str] = []
    if model_name:
        target_low = model_name.strip().casefold()
        match = next(
            (m for m in models if target_low in (m['id'].casefold(), m['name'].casefold(), m['display_name'].casefold())),
            None,
        )
        if match is None:
            raise ToolError(f'在 .atbx 工具箱中未找到名为 "{model_name}" 的模型。', 400)
        selected = match
    elif len(models) > 1:
        others = '、'.join(m['display_name'] for m in models)
        warnings.append(f'检测到工具箱内包含 {len(models)} 个模型（{others}），默认导入第一个：{selected["display_name"]}。')

    content = selected['content']
    rc_map = selected['rc_map']

    # Normalize heterogeneous .atbx model layouts into unified (raw_nodes, raw_edges)
    raw_nodes: dict[str, dict[str, Any]] = {}
    if isinstance(content.get('nodes'), dict):
        for nid, ndata in content['nodes'].items():
            if isinstance(ndata, dict):
                raw_nodes[str(nid)] = {'id': str(ndata.get('id') or nid), **ndata}
    elif isinstance(content.get('nodes'), list):
        for idx, ndata in enumerate(content['nodes']):
            if isinstance(ndata, dict):
                nid = str(ndata.get('id') or ndata.get('name') or f'n-{idx}')
                raw_nodes[nid] = {'id': nid, **ndata}
    if isinstance(content.get('processes'), (dict, list)):
        items = content['processes'].items() if isinstance(content['processes'], dict) else [(str(p.get('id') or p.get('name') or f'p-{i}'), p) for i, p in enumerate(content['processes']) if isinstance(p, dict)]
        for nid, ndata in items:
            if isinstance(ndata, dict):
                raw_nodes[str(nid)] = {'id': str(nid), '_kind': 'process', **ndata}
    if isinstance(content.get('variables'), (dict, list)):
        items = content['variables'].items() if isinstance(content['variables'], dict) else [(str(v.get('id') or v.get('name') or f'v-{i}'), v) for i, v in enumerate(content['variables']) if isinstance(v, dict)]
        for nid, ndata in items:
            if isinstance(ndata, dict):
                raw_nodes[str(nid)] = {'id': str(nid), '_kind': 'variable', **ndata}

    raw_edges_list: list[dict[str, Any]] = []
    for key in ('edges', 'links'):
        if isinstance(content.get(key), list):
            for e in content[key]:
                if isinstance(e, dict):
                    raw_edges_list.append(e)

    def _node_pos(nd: dict[str, Any], default_idx: int) -> tuple[float, float]:
        pos = nd.get('position') if isinstance(nd.get('position'), dict) else (nd.get('ui') if isinstance(nd.get('ui'), dict) else nd)
        return (
            _float_val(pos.get('x') if pos else None, 100.0 + default_idx * 180.0),
            _float_val(pos.get('y') if pos else None, 140.0),
        )

    def _is_process(nd: dict[str, Any]) -> bool:
        if nd.get('_kind') == 'process':
            return True
        if nd.get('_kind') == 'variable':
            return False
        t = str(nd.get('type') or nd.get('nodeType') or '').strip().lower()
        return t in ('process', 'tool', 'modeltool') or bool(nd.get('tool') or nd.get('toolname'))

    process_ids = {nid for nid, nd in raw_nodes.items() if _is_process(nd)}
    incoming_from_proc: dict[str, list[dict[str, Any]]] = {}
    outgoing_to_proc: dict[str, list[dict[str, Any]]] = {}
    for edge in raw_edges_list:
        src = str(edge.get('source') or edge.get('from') or edge.get('start') or '')
        tgt = str(edge.get('target') or edge.get('to') or edge.get('end') or '')
        role = str(edge.get('role') or edge.get('type') or edge.get('kind') or '').strip().lower()
        if not src or not tgt:
            continue
        if role == 'precondition':
            warnings.append('原模型包含前置条件连线 (precondition)，GeoSpace 仅保留数据依赖顺序。')
            continue
        if src in process_ids and tgt not in process_ids:
            incoming_from_proc.setdefault(tgt, []).append(edge)
        elif src not in process_ids and tgt in process_ids:
            outgoing_to_proc.setdefault(src, []).append(edge)

    alloc = _IdAllocator()
    raw_positions: dict[str, tuple[float, float]] = {}
    nodes: list[Any] = []
    edges: list[Edge] = []
    notes: list[ModelNote] = []

    proc_geospace_ids: dict[str, str] = {}
    proc_specs: dict[str, ToolMappingSpec] = {}
    skipped_procs: set[str] = set()
    mapped_tools = 0
    unmapped_tools = 0

    # Pass 1: instantiate ToolNodes & collect unmapped / iterator / logic notes
    for idx, (pid, pdata) in enumerate(raw_nodes.items()):
        if pid not in process_ids:
            continue
        tool_key = _normalize_arcgis_tool_key(pdata.get('tool') or pdata.get('toolname') or pdata.get('name'))
        label = _resolve_rc(pdata.get('label') or pdata.get('displayname') or pdata.get('displayName') or tool_key or pid, rc_map)[:200]
        px, py = _node_pos(pdata, idx)
        low_key = tool_key.casefold()

        if any(hint in low_key for hint in _ARCGIS_ITERATOR_HINTS) or 'iterator' in str(pdata.get('type') or '').lower():
            unmapped_tools += 1
            skipped_procs.add(pid)
            warnings.append(f'ArcGIS ModelBuilder 迭代器 "{label}" ({tool_key}) 暂不支持自动运行，已转为画板说明备注。')
            _append_note(notes, alloc, warnings, f'迭代器未映射：{label}', f'原 ArcGIS 迭代器：{tool_key}\nGeoSpace 暂不支持循环迭代器，请按单次输入运行或拆分为批量任务。', px, py, 'amber')
            continue
        if any(hint in low_key for hint in _ARCGIS_LOGIC_HINTS):
            unmapped_tools += 1
            skipped_procs.add(pid)
            warnings.append(f'ArcGIS ModelBuilder 逻辑工具 "{label}" ({tool_key}) 暂不支持自动转换，已转为备注。')
            _append_note(notes, alloc, warnings, f'逻辑节点：{label}', f'原 ArcGIS 逻辑节点：{tool_key}\n条件分支/求值节点未直接映射。', px, py, 'violet')
            continue

        spec = _BY_ARCGIS_ALG.get(low_key)
        if spec is None:
            unmapped_tools += 1
            skipped_procs.add(pid)
            warnings.append(f'未映射的 ArcGIS 工具：{tool_key or pid}（{label}），已在画板中生成说明备注。')
            _append_note(notes, alloc, warnings, f'未映射工具：{label}', f'原 ArcGIS 工具：{tool_key or "未知"}\n参数：{json.dumps(pdata.get("params") or {}, ensure_ascii=False)[:600]}', px, py, 'rose')
            continue

        mapped_tools += 1
        gid = alloc.alloc(f'tool-{pid}', 'tool')
        proc_geospace_ids[pid] = gid
        proc_specs[pid] = spec
        raw_positions[gid] = (px, py)

        raw_params: dict[str, Any] = {}
        pparams = pdata.get('params') if isinstance(pdata.get('params'), dict) else {}
        for apkey, apval in pparams.items():
            if isinstance(apval, dict) and 'value' in apval:
                apval = apval['value']
            if isinstance(apval, str) and re.search(r'%[^%]+%', apval):
                warnings.append(f'工具 "{label}" 参数 "{apkey}" 包含行内变量置换 ({apval})，请手动核对参数值。')
                continue
            gkey = _atbx_param_lookup(spec.arcgis_params, apkey)
            if gkey and apval is not None:
                raw_params[gkey] = apval

        wired_proc_ports: set[str] = set()
        for edge in raw_edges_list:
            tgt = str(edge.get('target') or edge.get('to') or edge.get('end') or '')
            if tgt == pid:
                ap = str(edge.get('param') or edge.get('to_param') or edge.get('parameter') or '')
                gp = _atbx_param_lookup(spec.arcgis_params, ap)
                if gp:
                    wired_proc_ports.add(gp)

        final_tid = _apply_postprocess(spec, raw_params, warnings, 'arcgis', wired_proc_ports)
        nodes.append(ToolNode(id=gid, label=label, tool_id=final_tid, parameters=raw_params, kind='tool'))

    # Pass 2: convert variable nodes (inputs, scalar params, derived intermediates, terminal outputs)
    used_multi_ports: set[tuple[str, str]] = set()

    def _pick_atbx_port(tgt_id: str, tgt_spec: ToolMappingSpec, raw_port: str, *, allow_param: bool) -> str:
        port = _atbx_param_lookup(tgt_spec.arcgis_ports, raw_port)
        if not port and allow_param:
            port = _atbx_param_lookup(tgt_spec.arcgis_params, raw_port)
        if not port and not allow_param and 'source' in tgt_spec.arcgis_ports.values():
            port = 'source'
        if port == 'source' and tgt_spec.geospace_id in ('vector.overlay_intersection', 'vector.union', 'vector.merge') and (tgt_id, 'source') in used_multi_ports:
            if (tgt_id, 'overlay') not in used_multi_ports:
                port = 'overlay'
            else:
                warnings.append(f'节点 "{tgt_id}" 的多输入端口超过 2 个，多余连线已跳过。')
                return ''
        if port:
            used_multi_ports.add((tgt_id, port))
        return port or ''

    var_input_param_ids: dict[str, str] = {}
    for idx, (vid, vdata) in enumerate(raw_nodes.items()):
        if vid in process_ids:
            continue
        vlabel = _resolve_rc(vdata.get('label') or vdata.get('displayname') or vdata.get('displayName') or vdata.get('name') or vid, rc_map)[:200]
        vx, vy = _node_pos(vdata, idx)
        inc = incoming_from_proc.get(vid, [])
        outg = outgoing_to_proc.get(vid, [])
        derived = bool(vdata.get('derived')) or len(inc) > 0
        is_output_flag = bool(vdata.get('is_output') or vdata.get('parameter') or str(vdata.get('direction') or '').lower() == 'output')

        if derived:
            src_proc = str(inc[0].get('source') or inc[0].get('from') or inc[0].get('start') or '')
            if src_proc in skipped_procs or src_proc not in proc_geospace_ids:
                if outg:
                    warnings.append(f'中间变量 "{vlabel}" 的上游工具未映射，后续依赖连线已跳过。')
                continue
            src_geo = proc_geospace_ids[src_proc]
            # Bridge directly to downstream processes
            for edge in outg:
                tgt_proc = str(edge.get('target') or edge.get('to') or edge.get('end') or '')
                if tgt_proc in skipped_procs or tgt_proc not in proc_geospace_ids:
                    continue
                tgt_spec = proc_specs[tgt_proc]
                aparam = str(edge.get('param') or edge.get('to_param') or edge.get('parameter') or '')
                tgt_geo = proc_geospace_ids[tgt_proc]
                gport = _pick_atbx_port(tgt_geo, tgt_spec, aparam, allow_param=False)
                if gport:
                    edges.append(Edge(id=alloc.alloc('e', 'e'), source=src_geo, target=tgt_geo, target_port=gport))
            # Create OutputNode if terminal or explicitly flagged as model output parameter
            if not outg or is_output_flag:
                oid = alloc.alloc(f'out-{vid}', 'out')
                raw_positions[oid] = (vx, vy)
                nodes.append(OutputNode(id=oid, label=vlabel or '模型输出', kind='output'))
                edges.append(Edge(id=alloc.alloc('e', 'e'), source=src_geo, target=oid, target_port='source'))
            continue

        # Upstream variable (either InputNode or scalar ParamNode)
        dtype = str(vdata.get('datatype') or vdata.get('dataType') or '').strip().lower()
        val = vdata.get('value')
        connects_to_data_port = any(
            (_atbx_param_lookup(proc_specs[str(e.get('target') or e.get('to') or e.get('end'))].arcgis_ports, str(e.get('param') or e.get('to_param') or e.get('parameter') or '')) is not None)
            for e in outg
            if str(e.get('target') or e.get('to') or e.get('end')) in proc_specs
        )
        is_scalar_param = (
            not connects_to_data_port
            and dtype not in _ARCGIS_DATA_TYPES
            and ('value' in vdata or dtype in ('gpdouble', 'gplong', 'gpboolean', 'gpstring', 'gplinearunit', 'double', 'long', 'boolean', 'string'))
            and bool(outg)
        )

        if is_scalar_param:
            pid_geo = alloc.alloc(f'param-{vid}', 'param')
            var_input_param_ids[vid] = pid_geo
            raw_positions[pid_geo] = (vx, vy)
            if isinstance(val, bool) or dtype in ('gpboolean', 'boolean'):
                nodes.append(ParamNode(id=pid_geo, label=vlabel, value_type='boolean', value=bool(val) if val is not None else False, kind='param'))
            elif isinstance(val, int) and not isinstance(val, bool) or dtype in ('gplong', 'long'):
                iv = int(round(_float_val(val, 0)))
                nodes.append(ParamNode(id=pid_geo, label=vlabel, value_type='integer', value=iv, kind='param'))
            elif isinstance(val, float) or dtype in ('gpdouble', 'double', 'gplinearunit', 'linear unit'):
                num = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else (_parse_arcgis_distance(str(val or '0'))[0] or 0.0)
                nodes.append(ParamNode(id=pid_geo, label=vlabel, value_type='number', value=float(num), kind='param'))
            else:
                nodes.append(ParamNode(id=pid_geo, label=vlabel, value_type='string', value='' if val is None else str(val)[:4000], kind='param'))
        else:
            iid = alloc.alloc(f'in-{vid}', 'in')
            var_input_param_ids[vid] = iid
            raw_positions[iid] = (vx, vy)
            nodes.append(InputNode(id=iid, label=vlabel or '输入图层', layer_id=None, kind='input'))

        src_geo = var_input_param_ids[vid]
        for edge in outg:
            tgt_proc = str(edge.get('target') or edge.get('to') or edge.get('end') or '')
            if tgt_proc in skipped_procs or tgt_proc not in proc_geospace_ids:
                continue
            tgt_spec = proc_specs[tgt_proc]
            aparam = str(edge.get('param') or edge.get('to_param') or edge.get('parameter') or '')
            tgt_geo = proc_geospace_ids[tgt_proc]
            gport = _pick_atbx_port(tgt_geo, tgt_spec, aparam, allow_param=is_scalar_param)
            if not gport:
                warnings.append(f'无法映射参数 "{aparam or vlabel}" 到目标工具端口，已跳过连线。')
                continue
            edges.append(Edge(id=alloc.alloc('e', 'e'), source=src_geo, target=tgt_geo, target_port=gport))

    # Direct process -> process edges (if present in simplified .atbx schemas)
    for edge in raw_edges_list:
        src = str(edge.get('source') or edge.get('from') or edge.get('start') or '')
        tgt = str(edge.get('target') or edge.get('to') or edge.get('end') or '')
        role = str(edge.get('role') or edge.get('type') or '').strip().lower()
        if role == 'precondition' or not (src in proc_geospace_ids and tgt in proc_geospace_ids):
            continue
        tgt_spec = proc_specs[tgt]
        aparam = str(edge.get('param') or edge.get('to_param') or edge.get('parameter') or '')
        gport = _atbx_param_lookup(tgt_spec.arcgis_ports, aparam) or next(iter(tgt_spec.arcgis_ports.values()), 'source')
        edges.append(Edge(id=alloc.alloc('e', 'e'), source=proc_geospace_ids[src], target=proc_geospace_ids[tgt], target_port=gport))

    if nodes and any(isinstance(n, ToolNode) for n in nodes) and not any(isinstance(n, OutputNode) for n in nodes):
        outgoing_srcs = {e.source for e in edges}
        leaf_tools = [n for n in nodes if isinstance(n, ToolNode) and n.id not in outgoing_srcs]
        if leaf_tools:
            tail = leaf_tools[-1]
            oid = alloc.alloc('out-final', 'out')
            tx, ty = raw_positions.get(tail.id, (420.0, 140.0))
            raw_positions[oid] = (tx + 280.0, ty)
            nodes.append(OutputNode(id=oid, label=f'{tail.label} 成果'[:200], kind='output'))
            edges.append(Edge(id=alloc.alloc('e', 'e'), source=tail.id, target=oid, target_port='source'))

    title = selected['display_name'] or _safe_filename_stem(Path(filename).stem, 'ArcGIS 模型')
    graph = _finalize_graph(title, nodes, edges, [], notes, raw_positions, warnings)

    return {
        'format': 'arcgis_atbx',
        'graph': graph.model_dump(mode='json'),
        'summary': {
            'mapped_tools': mapped_tools,
            'unmapped_tools': unmapped_tools,
            'inputs': sum(1 for n in graph.nodes if isinstance(n, InputNode)),
            'params': sum(1 for n in graph.nodes if isinstance(n, ParamNode)),
            'outputs': sum(1 for n in graph.nodes if isinstance(n, OutputNode)),
        },
        'warnings': warnings,
        'available_models': available,
        'selected_model': selected['id'],
    }


def _arcgis_param_dict(
    node: ToolNode,
    spec: ToolMappingSpec | None,
) -> dict[str, Any]:
    if spec is None:
        return dict(node.parameters or {})
    rev_params = {v: k for k, v in spec.arcgis_params.items()}
    out: dict[str, Any] = {}
    for gk, gv in (node.parameters or {}).items():
        if gv is None:
            continue
        ak = rev_params.get(gk)
        if not ak:
            continue
        if node.tool_id == 'vector.buffer' and gk == 'distance':
            unit = 'Kilometers' if node.parameters.get('unit') == 'km' else 'Meters'
            out[ak] = f'{gv} {unit}'
        elif node.tool_id == 'vector.buffer' and gk == 'dissolve':
            out[ak] = 'ALL' if gv else 'NONE'
        elif node.tool_id == 'terrain.slope' and gk == 'unit':
            out[ak] = 'PERCENT_RISE' if gv == 'percent' else 'DEGREE'
        elif node.tool_id in ('vector.spatial_join', 'vector.select_location') and gk == 'predicate':
            out[ak] = _GEOSPACE_TO_ARCGIS_PREDICATE.get(str(gv), 'INTERSECT')
        elif node.tool_id == 'raster.resample' and gk == 'resampling':
            out[ak] = _ARCGIS_RESAMPLING.get(str(gv), 'NEAREST')
        else:
            out[ak] = gv
    return out


def export_arcgis_atbx(graph: ModelGraph) -> dict[str, Any]:
    """Export GeoSpace ModelGraph into a standards-compliant ArcGIS Pro .atbx ZIP archive."""
    _topological_nodes(graph)
    warnings: list[str] = []
    node_map = {n.id: n for n in graph.nodes}
    outgoing: dict[str, list[Edge]] = {}
    incoming: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        outgoing.setdefault(edge.source, []).append(edge)
        incoming.setdefault(edge.target, []).append(edge)

    safe_tool = re.sub(r'[^A-Za-z0-9_]+', '_', graph.name).strip('_') or 'GeoSpaceModel'
    safe_tool = safe_tool[:64]

    atbx_nodes: dict[str, Any] = {}
    atbx_edges: list[dict[str, Any]] = []
    rc_strings: dict[str, str] = {'title': graph.name}

    for node in graph.nodes:
        if isinstance(node, InputNode):
            atbx_nodes[node.id] = {
                'type': 'variable',
                'name': node.label or node.id,
                'displayname': node.label or 'Input Layer',
                'datatype': 'DEFeatureLayer',
                'parameter': True,
                'direction': 'input',
                'x': float(node.position.x),
                'y': float(node.position.y),
            }
        elif isinstance(node, ParamNode):
            dt_map = {'boolean': 'GPBoolean', 'integer': 'GPLong', 'number': 'GPDouble', 'string': 'GPString'}
            atbx_nodes[node.id] = {
                'type': 'variable',
                'name': node.label or node.id,
                'displayname': node.label or 'Parameter',
                'datatype': dt_map.get(node.value_type, 'GPString'),
                'value': node.value,
                'parameter': True,
                'direction': 'input',
                'x': float(node.position.x),
                'y': float(node.position.y),
            }
        elif isinstance(node, OutputNode):
            atbx_nodes[node.id] = {
                'type': 'variable',
                'name': node.label or node.id,
                'displayname': node.label or 'Output',
                'datatype': 'DEFeatureClass',
                'derived': True,
                'parameter': True,
                'direction': 'output',
                'x': float(node.position.x),
                'y': float(node.position.y),
            }
        elif isinstance(node, ToolNode):
            spec = _BY_GEOSPACE.get(node.tool_id)
            if spec is not None and spec.arcgis_algs:
                atool = spec.arcgis_algs[0]
                rev_ports = {v: k for k, v in spec.arcgis_ports.items()}
                rev_params = {v: k for k, v in spec.arcgis_params.items()}
                out_param = spec.arcgis_output_param
            else:
                atool = f'geospace.{node.tool_id}'
                rev_ports = {}
                rev_params = {}
                out_param = 'output'
                warnings.append(f'工具 "{node.label or node.tool_id}" ({node.tool_id}) 无对应 ArcGIS 标准工具，已按占位工具写入 .atbx。')

            atbx_nodes[node.id] = {
                'type': 'process',
                'tool': atool,
                'displayname': node.label or node.tool_id,
                'params': _arcgis_param_dict(node, spec),
                'x': float(node.position.x),
                'y': float(node.position.y),
            }

            # Wire incoming edges: inputs/params directly, ToolNode->ToolNode via derived variable
            for edge in incoming.get(node.id, []):
                src = node_map.get(edge.source)
                if src is None:
                    continue
                if edge.target_port.startswith('rasters:'):
                    aparam = 'rasters'
                else:
                    aparam = rev_ports.get(edge.target_port) or rev_params.get(edge.target_port) or edge.target_port
                if isinstance(src, ToolNode):
                    var_id = f'{src.id}_out'
                    if var_id not in atbx_nodes:
                        atbx_nodes[var_id] = {
                            'type': 'variable',
                            'name': var_id,
                            'displayname': f'{src.label or src.id} Output',
                            'datatype': 'DEFeatureClass',
                            'derived': True,
                            'x': round((src.position.x + node.position.x) / 2.0, 2),
                            'y': round((src.position.y + node.position.y) / 2.0, 2),
                        }
                        src_spec = _BY_GEOSPACE.get(src.tool_id)
                        atbx_edges.append({
                            'source': src.id,
                            'target': var_id,
                            'role': 'output',
                            'param': src_spec.arcgis_output_param if src_spec else 'output',
                        })
                    atbx_edges.append({'source': var_id, 'target': node.id, 'role': 'input', 'param': aparam})
                else:
                    atbx_edges.append({'source': src.id, 'target': node.id, 'role': 'input', 'param': aparam})

            # Wire ToolNode -> OutputNode
            for edge in outgoing.get(node.id, []):
                tgt = node_map.get(edge.target)
                if isinstance(tgt, OutputNode):
                    atbx_edges.append({'source': node.id, 'target': tgt.id, 'role': 'output', 'param': out_param})

    toolbox_content = {
        'version': '1.0',
        'displayname': '$rc:title',
        'alias': 'geospace',
        'toolsets': {'': {'tools': [safe_tool]}},
    }
    tool_content = {
        'type': 'ModelTool',
        'name': safe_tool,
        'displayname': '$rc:title',
        'nodes': atbx_nodes,
        'edges': atbx_edges,
    }
    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('toolbox.content', json.dumps(toolbox_content, ensure_ascii=False, indent=2))
        zf.writestr('toolbox.content.rc', json.dumps({'map': rc_strings}, ensure_ascii=False, indent=2))
        zf.writestr(f'{safe_tool}.tool/tool.content', json.dumps(tool_content, ensure_ascii=False, indent=2))
        zf.writestr(f'{safe_tool}.tool/tool.content.rc', json.dumps({'map': rc_strings}, ensure_ascii=False, indent=2))

    return {
        'format': 'arcgis_atbx',
        'filename': f'{_safe_filename_stem(graph.name)}.atbx',
        'media_type': 'application/zip',
        'content_base64': base64.b64encode(buf.getvalue()).decode('ascii'),
        'warnings': warnings,
    }


# ---------------------------------------------------------------------------
# Standalone ArcPy .py Script Exporter (Syntax-Safe, Quoting-Hardened)
# ---------------------------------------------------------------------------

def _arcpy_call_name(arcgis_alg: str) -> str:
    if '.' in arcgis_alg:
        return f'arcpy.{arcgis_alg}'
    return f'arcpy.{arcgis_alg}'


def export_arcpy_script(graph: ModelGraph) -> dict[str, Any]:
    """Generate a syntactically valid, injection-safe standalone ArcPy Python script."""
    ordered = _topological_nodes(graph)
    warnings: list[str] = []
    node_map = {n.id: n for n in ordered}
    incoming: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        incoming.setdefault(edge.target, []).append(edge)

    var_names: dict[str, str] = {}
    used_py_names: set[str] = {'arcpy', 'os', 'out_gdb', 'run_model'}

    def _py_var(node: Any, prefix: str) -> str:
        raw = re.sub(r'[^A-Za-z0-9_]+', '_', f'{prefix}_{node.id}').strip('_')
        if not raw or raw[0].isdigit():
            raw = f'{prefix}_{raw}'
        cand = raw
        idx = 2
        while cand in used_py_names:
            cand = f'{raw}_{idx}'
            idx += 1
        used_py_names.add(cand)
        var_names[node.id] = cand
        return cand

    uses_sa = any(
        isinstance(n, ToolNode)
        and (_BY_GEOSPACE.get(n.tool_id) is not None)
        and any(a.startswith('sa.') for a in _BY_GEOSPACE[n.tool_id].arcgis_algs)
        for n in ordered
    )

    lines: list[str] = [
        '#!/usr/bin/env python3',
        f'# GeoSpace -> ArcPy exported model: {graph.name!r}',
        '# Review input dataset paths and workspace GDB before executing in ArcGIS Pro Python.',
        '',
        'import os',
        'import arcpy',
    ]
    if uses_sa:
        lines.append('from arcpy.sa import *')
    lines.extend([
        '',
        'arcpy.env.overwriteOutput = True',
        'out_gdb = os.environ.get("ARCPY_OUT_GDB", r".\\Default.gdb")',
        '',
    ])
    if uses_sa:
        lines.append('arcpy.CheckOutExtension("Spatial")')
        lines.append('')

    lines.append('def run_model():')
    body_lines: list[str] = []

    for node in ordered:
        if isinstance(node, InputNode):
            vname = _py_var(node, 'in')
            hint = f'{_safe_filename_stem(node.label or node.id)}'
            body_lines.append(f'    # Input layer: {repr(node.label or node.id)}')
            body_lines.append(f'    {vname} = os.environ.get({json.dumps("INPUT_" + vname.upper())}, {repr(hint)})')
        elif isinstance(node, ParamNode):
            vname = _py_var(node, 'param')
            body_lines.append(f'    # Shared parameter: {repr(node.label or node.id)}')
            body_lines.append(f'    {vname} = {repr(node.value)}')
        elif isinstance(node, ToolNode):
            vname = _py_var(node, 'step')
            out_fc_expr = f'os.path.join(out_gdb, {repr(vname)})'
            spec = _BY_GEOSPACE.get(node.tool_id)
            if spec is None or not spec.arcgis_algs:
                warnings.append(f'工具 "{node.label or node.tool_id}" ({node.tool_id}) 无对应 ArcPy 函数，已生成 TODO 注释。')
                body_lines.append(f'    # TODO: Unmapped GeoSpace tool {repr(node.tool_id)} ({repr(node.label)})')
                body_lines.append(f'    {vname} = {out_fc_expr}')
                continue

            call_fn = _arcpy_call_name(spec.arcgis_algs[0])
            rev_ports = {v: k for k, v in spec.arcgis_ports.items()}
            rev_params = {v: k for k, v in spec.arcgis_params.items()}
            kwargs_strs: list[str] = []
            wired_ports: set[str] = set()
            for edge in incoming.get(node.id, []):
                src_var = var_names.get(edge.source)
                if not src_var:
                    continue
                wired_ports.add(edge.target_port)
                aparam = rev_ports.get(edge.target_port) or rev_params.get(edge.target_port)
                if aparam and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', aparam):
                    if node.tool_id == 'vector.buffer' and edge.target_port == 'distance':
                        unit_label = 'Kilometers' if node.parameters.get('unit') == 'km' else 'Meters'
                        kwargs_strs.append(f'{aparam}=f"{{{src_var}}} {unit_label}"')
                    else:
                        kwargs_strs.append(f'{aparam}={src_var}')

            ap_params = _arcgis_param_dict(node, spec)
            for ak, av in ap_params.items():
                gk = _atbx_param_lookup(spec.arcgis_params, ak)
                if gk and gk in wired_ports:
                    continue
                if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', ak):
                    kwargs_strs.append(f'{ak}={repr(av)}')

            body_lines.append(f'    # Step: {repr(node.label or node.tool_id)}')
            if spec.arcgis_algs[0].startswith('sa.') and spec.arcgis_output_param == 'out_raster':
                args_joined = ', '.join(kwargs_strs)
                body_lines.append(f'    {vname} = {out_fc_expr}')
                body_lines.append(f'    {vname}_res = {call_fn}({args_joined})')
                body_lines.append(f'    {vname}_res.save({vname})')
            else:
                body_lines.append(f'    {vname} = {out_fc_expr}')
                if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', spec.arcgis_output_param):
                    kwargs_strs.insert(min(1, len(kwargs_strs)), f'{spec.arcgis_output_param}={vname}')
                args_joined = ', '.join(kwargs_strs)
                body_lines.append(f'    {call_fn}({args_joined})')
        elif isinstance(node, OutputNode):
            src_edges = incoming.get(node.id, [])
            src_var = var_names.get(src_edges[0].source) if src_edges else None
            vname = _py_var(node, 'out')
            body_lines.append(f'    # Output: {repr(node.label or node.id)}')
            body_lines.append(f'    {vname} = {src_var if src_var else repr(node.label or node.id)}')

    outputs_vars = [var_names[n.id] for n in ordered if isinstance(n, OutputNode) and n.id in var_names]
    if not body_lines:
        body_lines.append('    pass')
    body_lines.append('    return {' + ', '.join(f'{repr(v)}: {v}' for v in outputs_vars) + '}')
    lines.extend(body_lines)
    lines.extend([
        '',
        'if __name__ == "__main__":',
        '    results = run_model()',
        '    print("Completed:", list(results.keys()))',
        '',
    ])

    return {
        'format': 'arcpy_py',
        'filename': f'{_safe_filename_stem(graph.name)}_arcpy.py',
        'media_type': 'text/x-python; charset=utf-8',
        'content_text': '\n'.join(lines),
        'warnings': warnings,
    }
