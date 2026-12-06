"""Pure open-source desktop layer style import/export: QGIS (.qml) & ArcGIS Pro (.lyrx / CIM v3)."""

from __future__ import annotations

import colorsys
import json
import math
import re
from typing import Any, Literal
from xml.etree import ElementTree

from pydantic import Field

from .qgis_projects import _clamp, _float_or, _parse_qgis_color, _parse_raster_style, _parse_vector_style
from .raster_display import PALETTES as RASTER_PALETTES, validate_display
from .registry import ToolError
from .schemas import StrictModel
from .vector_style import validate_classification
from .workspace_models import LayerStyle, LayerUpdate, RasterDisplay, VectorClassification

MAX_STYLE_FILE_BYTES = 2 * 1024 * 1024

_VECTOR_PALETTE_HEX = {
    'blues': ('#eff3ff', '#bdd7e7', '#6baed6', '#3182bd', '#08519c'),
    'warm': ('#ffffb2', '#fecc5c', '#fd8d3c', '#f03b20', '#bd0026'),
    'viridis': ('#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'),
}


class StyleFileImport(StrictModel):
    revision: int = Field(ge=1, strict=True)
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_STYLE_FILE_BYTES)


class StyleFileExport(StrictModel):
    format: Literal['qml', 'lyrx']


def _hex_to_rgb(hex_color: str | None, default: tuple[int, int, int] = (74, 144, 217)) -> tuple[int, int, int]:
    if not isinstance(hex_color, str):
        return default
    m = re.fullmatch(r'#([0-9a-fA-F]{6})', hex_color.strip())
    if not m:
        return default
    raw = m.group(1)
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def _qgis_rgba(hex_color: str | None, opacity: float = 1.0) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    a = max(0, min(255, int(round(_clamp(opacity, 0.0, 1.0) * 255))))
    return f'{r},{g},{b},{a}'


def _cim_rgb(hex_color: str | None, opacity: float = 1.0) -> dict[str, Any]:
    r, g, b = _hex_to_rgb(hex_color)
    a = round(_clamp(opacity, 0.0, 1.0) * 100.0, 1)
    return {'type': 'CIMRGBColor', 'values': [r, g, b, a]}


def _cim_color_to_hex(obj: Any, default: str = '#4a90d9') -> tuple[str, float]:
    if not isinstance(obj, dict):
        return default, 1.0
    ctype = obj.get('type', '')
    vals = obj.get('values')
    if not isinstance(vals, list):
        return default, 1.0
    try:
        if ctype == 'CIMRGBColor' and len(vals) >= 3:
            r = max(0, min(255, int(round(float(vals[0])))))
            g = max(0, min(255, int(round(float(vals[1])))))
            b = max(0, min(255, int(round(float(vals[2])))))
            a = _clamp(float(vals[3]) / 100.0, 0.0, 1.0) if len(vals) >= 4 else 1.0
            return f'#{r:02x}{g:02x}{b:02x}', a
        if ctype == 'CIMHSVColor' and len(vals) >= 3:
            h = (float(vals[0]) % 360.0) / 360.0
            s = _clamp(float(vals[1]) / 100.0, 0.0, 1.0)
            v = _clamp(float(vals[2]) / 100.0, 0.0, 1.0)
            rf, gf, bf = colorsys.hsv_to_rgb(h, s, v)
            r, g, b = int(round(rf * 255)), int(round(gf * 255)), int(round(bf * 255))
            a = _clamp(float(vals[3]) / 100.0, 0.0, 1.0) if len(vals) >= 4 else 1.0
            return f'#{r:02x}{g:02x}{b:02x}', a
        if ctype == 'CIMGrayColor' and len(vals) >= 1:
            g = max(0, min(255, int(round(float(vals[0])))))
            a = _clamp(float(vals[1]) / 100.0, 0.0, 1.0) if len(vals) >= 2 else 1.0
            return f'#{g:02x}{g:02x}{g:02x}', a
        if ctype == 'CIMCMYKColor' and len(vals) >= 4:
            c, m, y, k = [_clamp(float(v) / 100.0, 0.0, 1.0) for v in vals[:4]]
            r = int(round(255 * (1.0 - c) * (1.0 - k)))
            g = int(round(255 * (1.0 - m) * (1.0 - k)))
            b = int(round(255 * (1.0 - y) * (1.0 - k)))
            a = _clamp(float(vals[4]) / 100.0, 0.0, 1.0) if len(vals) >= 5 else 1.0
            return f'#{r:02x}{g:02x}{b:02x}', a
    except (ValueError, TypeError):
        return default, 1.0
    return default, 1.0


def _geometry_family(geometry_type: str | None) -> Literal['point', 'line', 'polygon']:
    gt = (geometry_type or 'Polygon').lower()
    if 'point' in gt:
        return 'point'
    if 'line' in gt:
        return 'line'
    return 'polygon'


def _option_map(parent: ElementTree.Element, items: dict[str, str]) -> ElementTree.Element:
    opt = ElementTree.SubElement(parent, 'Option', type='Map')
    for key, val in items.items():
        ElementTree.SubElement(opt, 'Option', type='QString', name=key, value=str(val))
    return opt


def _qgis_symbol_element(
    name: str,
    family: Literal['point', 'line', 'polygon'],
    fill_hex: str,
    style: LayerStyle,
) -> ElementTree.Element:
    sym_type = {'point': 'marker', 'line': 'line', 'polygon': 'fill'}[family]
    cls_name = {'point': 'SimpleMarker', 'line': 'SimpleLine', 'polygon': 'SimpleFill'}[family]
    sym = ElementTree.Element('symbol', name=name, type=sym_type, alpha='1', clip_to_extent='1')
    layer = ElementTree.SubElement(sym, 'layer', {'class': cls_name, 'enabled': '1', 'locked': '0'})
    if family == 'point':
        _option_map(
            layer,
            {
                'color': _qgis_rgba(fill_hex),
                'outline_color': _qgis_rgba(style.outline),
                'outline_width': str(style.width),
                'size': str(style.point_radius),
                'name': 'circle',
            },
        )
    elif family == 'line':
        _option_map(
            layer,
            {
                'line_color': _qgis_rgba(fill_hex),
                'line_width': str(style.width),
                'line_style': 'solid',
            },
        )
    else:
        _option_map(
            layer,
            {
                'color': _qgis_rgba(fill_hex),
                'outline_color': _qgis_rgba(style.outline),
                'outline_width': str(style.width),
                'style': 'solid',
                'outline_style': 'solid',
            },
        )
    return sym


def _numeric_field_bounds(collection: dict | None, field: str) -> tuple[float, float]:
    if not isinstance(collection, dict):
        return 0.0, 100.0
    features = collection.get('features', []) if collection.get('type') == 'FeatureCollection' else [collection]
    vals = []
    for feat in features:
        props = feat.get('properties') if isinstance(feat, dict) else None
        val = props.get(field) if isinstance(props, dict) else None
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
            vals.append(float(val))
    if not vals:
        return 0.0, 100.0
    lo, hi = min(vals), max(vals)
    if lo == hi:
        return lo, lo + 1.0
    return lo, hi


def _sample_hex_palette(palette_hex: tuple[str, ...], count: int) -> list[str]:
    if count <= 1:
        return [palette_hex[0]]
    rgbs = [_hex_to_rgb(c) for c in palette_hex]
    out = []
    for i in range(count):
        pos = i / (count - 1) * (len(rgbs) - 1)
        idx = min(int(pos), len(rgbs) - 2)
        frac = pos - idx
        c0, c1 = rgbs[idx], rgbs[idx + 1]
        r = int(round(c0[0] * (1 - frac) + c1[0] * frac))
        g = int(round(c0[1] * (1 - frac) + c1[1] * frac))
        b = int(round(c0[2] * (1 - frac) + c1[2] * frac))
        out.append(f'#{r:02x}{g:02x}{b:02x}')
    return out


def build_qgis_vector_renderer(
    style: LayerStyle,
    *,
    geometry_type: str | None = 'Polygon',
    collection: dict | None = None,
) -> ElementTree.Element:
    family = _geometry_family(geometry_type)
    primary = (
        style.point_color or style.color
        if family == 'point'
        else style.line_color or style.color
        if family == 'line'
        else style.color
    )
    if style.classification is not None:
        cls = style.classification
        renderer = ElementTree.Element('renderer-v2', type='graduatedSymbol', attr=cls.field, graduatedMethod='GraduatedColor')
        method_id = 'Quantile' if cls.method == 'quantile' else 'EqualInterval'
        ElementTree.SubElement(renderer, 'classificationMethod', id=method_id)
        palette_stops = _VECTOR_PALETTE_HEX.get(cls.palette, _VECTOR_PALETTE_HEX['blues'])
        ramp_name = {'blues': 'Blues', 'warm': 'YlOrRd', 'viridis': 'Viridis'}[cls.palette]
        ramp = ElementTree.SubElement(renderer, 'colorramp', type='gradient', name=ramp_name)
        _option_map(
            ramp,
            {
                'color1': _qgis_rgba(palette_stops[0]),
                'color2': _qgis_rgba(palette_stops[-1]),
            },
        )
        lo, hi = _numeric_field_bounds(collection, cls.field)
        step = (hi - lo) / cls.classes
        colors = _sample_hex_palette(palette_stops, cls.classes)
        ranges_el = ElementTree.SubElement(renderer, 'ranges')
        symbols_el = ElementTree.SubElement(renderer, 'symbols')
        for idx in range(cls.classes):
            r_lo = lo + idx * step
            r_hi = hi if idx == cls.classes - 1 else lo + (idx + 1) * step
            ElementTree.SubElement(
                ranges_el,
                'range',
                lower=f'{r_lo:.6g}',
                upper=f'{r_hi:.6g}',
                symbol=str(idx),
                label=f'{r_lo:.4g} - {r_hi:.4g}',
            )
            symbols_el.append(_qgis_symbol_element(str(idx), family, colors[idx], style))
        return renderer

    renderer = ElementTree.Element('renderer-v2', type='singleSymbol')
    symbols_el = ElementTree.SubElement(renderer, 'symbols')
    symbols_el.append(_qgis_symbol_element('0', family, primary, style))
    return renderer


def build_qgis_raster_pipe(style: LayerStyle, descriptor: Any | None = None) -> ElementTree.Element:
    pipe = ElementTree.Element('pipe')
    raster = style.raster or RasterDisplay()
    if raster.mode == 'rgb':
        ElementTree.SubElement(
            pipe,
            'rasterrenderer',
            type='multibandcolor',
            redBand=str(raster.red),
            greenBand=str(raster.green),
            blueBand=str(raster.blue),
            opacity='1',
        )
        return pipe

    min_v = raster.minimum
    max_v = raster.maximum
    if (min_v is None or max_v is None) and descriptor is not None:
        bands = descriptor.get('bands', []) if isinstance(descriptor, dict) else getattr(descriptor, 'bands', [])
        if 1 <= raster.band <= len(bands):
            b = bands[raster.band - 1]
            bmin = b.get('minimum') if isinstance(b, dict) else getattr(b, 'minimum', None)
            bmax = b.get('maximum') if isinstance(b, dict) else getattr(b, 'maximum', None)
            if isinstance(bmin, (int, float)) and isinstance(bmax, (int, float)) and math.isfinite(bmin) and math.isfinite(bmax) and bmin < bmax:
                min_v, max_v = float(bmin), float(bmax)

    if raster.palette == 'gray':
        rr = ElementTree.SubElement(pipe, 'rasterrenderer', type='singlebandgray', grayBand=str(raster.band), opacity='1')
        if min_v is not None and max_v is not None and min_v < max_v:
            ce = ElementTree.SubElement(rr, 'contrastEnhancement')
            ElementTree.SubElement(ce, 'minValue').text = f'{min_v:.6g}'
            ElementTree.SubElement(ce, 'maxValue').text = f'{max_v:.6g}'
        return pipe

    cmin = 0.0 if min_v is None else min_v
    cmax = 1.0 if max_v is None else max_v
    if cmin >= cmax:
        cmin, cmax = 0.0, 1.0
    rr = ElementTree.SubElement(
        pipe,
        'rasterrenderer',
        type='singlebandpseudocolor',
        band=str(raster.band),
        classificationMin=f'{cmin:.6g}',
        classificationMax=f'{cmax:.6g}',
        opacity='1',
    )
    shader = ElementTree.SubElement(rr, 'rastershader')
    crs_shader = ElementTree.SubElement(
        shader,
        'colorrampshader',
        colorRampType='INTERPOLATED',
        minimumValue=f'{cmin:.6g}',
        maximumValue=f'{cmax:.6g}',
    )
    ramp_name = {'viridis': 'Viridis', 'terrain': 'Terrain', 'blue-red': 'RdBu', 'heat': 'Reds'}[raster.palette]
    stops = RASTER_PALETTES[raster.palette]
    ramp = ElementTree.SubElement(crs_shader, 'colorramp', type='gradient', name=ramp_name)
    _option_map(
        ramp,
        {
            'color1': f'{stops[0][0]},{stops[0][1]},{stops[0][2]},255',
            'color2': f'{stops[-1][0]},{stops[-1][1]},{stops[-1][2]},255',
        },
    )
    for idx, rgb in enumerate(stops):
        val = cmin + (cmax - cmin) * (idx / max(1, len(stops) - 1))
        ElementTree.SubElement(
            crs_shader,
            'item',
            alpha='255',
            value=f'{val:.6g}',
            color=f'#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}',
            label=f'{val:.4g}',
        )
    return pipe


def export_qml_style(
    style: LayerStyle,
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    *,
    geometry_type: str | None = 'Polygon',
    collection: dict | None = None,
    descriptor: Any | None = None,
) -> str:
    root = ElementTree.Element('qgis', version='3.36.0', styleCategories='Symbology')
    ElementTree.SubElement(root, 'layerOpacity').text = str(round(_clamp(style.opacity, 0.0, 1.0), 3))
    if layer_kind == 'vector':
        root.append(build_qgis_vector_renderer(style, geometry_type=geometry_type, collection=collection))
    else:
        root.append(build_qgis_raster_pipe(style, descriptor=descriptor))
    ElementTree.indent(root, space='  ')
    return ElementTree.tostring(root, encoding='unicode')


def parse_qml_style(
    blob: bytes,
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    warnings: list[str],
) -> LayerStyle:
    if len(blob) > MAX_STYLE_FILE_BYTES:
        raise ToolError('QML 样式文件超过 2 MiB 限制', 413)
    upper = blob.replace(b'\x00', b'').upper()
    if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ToolError('QML 样式 XML 不支持 DOCTYPE 或实体声明', 422)
    try:
        root = ElementTree.fromstring(blob.decode('utf-8-sig'))
    except (UnicodeDecodeError, ElementTree.ParseError):
        raise ToolError('QML 样式 XML 解析失败，请确认格式有效', 422) from None
    if root.tag.split('}')[-1] != 'qgis':
        raise ToolError('不是有效的 QGIS QML 样式文件（根节点必须为 <qgis>）', 422)
    if layer_kind == 'vector':
        if root.find('./renderer-v2') is None:
            raise ToolError('QML 文件中缺少矢量符号定义（<renderer-v2>）', 422)
        return _parse_vector_style(root, layer_name, warnings)
    if root.find('./pipe/rasterrenderer') is None:
        raise ToolError('QML 文件中缺少栅格渲染定义（<pipe><rasterrenderer>）', 422)
    return _parse_raster_style(root, layer_name, warnings)


def _cim_color_ramp(stops_hex: list[str]) -> dict[str, Any]:
    return {
        'type': 'CIMMultipartColorRamp',
        'colorRamps': [
            {
                'type': 'CIMLinearContinuousColorRamp',
                'fromColor': _cim_rgb(stops_hex[i]),
                'toColor': _cim_rgb(stops_hex[i + 1]),
            }
            for i in range(max(1, len(stops_hex) - 1))
        ],
    }


def _cim_vector_symbol(family: Literal['point', 'line', 'polygon'], fill_hex: str, style: LayerStyle) -> dict[str, Any]:
    if family == 'point':
        return {
            'type': 'CIMSymbolReference',
            'symbol': {
                'type': 'CIMPointSymbol',
                'symbolLayers': [
                    {
                        'type': 'CIMVectorMarker',
                        'enable': True,
                        'size': style.point_radius,
                        'markerGraphics': [
                            {
                                'type': 'CIMMarkerGraphic',
                                'symbol': {
                                    'type': 'CIMPolygonSymbol',
                                    'symbolLayers': [
                                        {'type': 'CIMSolidStroke', 'enable': True, 'width': style.width, 'color': _cim_rgb(style.outline)},
                                        {'type': 'CIMSolidFill', 'enable': True, 'color': _cim_rgb(fill_hex)},
                                    ],
                                },
                            }
                        ],
                    }
                ],
            },
        }
    if family == 'line':
        return {
            'type': 'CIMSymbolReference',
            'symbol': {
                'type': 'CIMLineSymbol',
                'symbolLayers': [
                    {'type': 'CIMSolidStroke', 'enable': True, 'width': style.width, 'color': _cim_rgb(fill_hex)},
                ],
            },
        }
    return {
        'type': 'CIMSymbolReference',
        'symbol': {
            'type': 'CIMPolygonSymbol',
            'symbolLayers': [
                {'type': 'CIMSolidStroke', 'enable': True, 'width': style.width, 'color': _cim_rgb(style.outline)},
                {'type': 'CIMSolidFill', 'enable': True, 'color': _cim_rgb(fill_hex)},
            ],
        },
    }


def build_cim_layer_definition(
    style: LayerStyle,
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    *,
    geometry_type: str | None = 'Polygon',
    collection: dict | None = None,
    descriptor: Any | None = None,
    data_connection: dict[str, Any] | None = None,
    visible: bool = True,
    uri: str = 'CIMPATH=map/layer.json',
) -> dict[str, Any]:
    transparency = round((1.0 - _clamp(style.opacity, 0.0, 1.0)) * 100.0, 1)
    if layer_kind == 'vector':
        family = _geometry_family(geometry_type)
        primary = (
            style.point_color or style.color
            if family == 'point'
            else style.line_color or style.color
            if family == 'line'
            else style.color
        )
        if style.classification is not None:
            cls = style.classification
            stops_hex = list(_VECTOR_PALETTE_HEX.get(cls.palette, _VECTOR_PALETTE_HEX['blues']))
            colors = _sample_hex_palette(tuple(stops_hex), cls.classes)
            lo, hi = _numeric_field_bounds(collection, cls.field)
            step = (hi - lo) / cls.classes
            breaks = [
                {
                    'type': 'CIMClassBreak',
                    'label': f'{lo + idx * step:.4g} - {(hi if idx == cls.classes - 1 else lo + (idx + 1) * step):.4g}',
                    'upperBound': hi if idx == cls.classes - 1 else lo + (idx + 1) * step,
                    'symbol': _cim_vector_symbol(family, colors[idx], style),
                }
                for idx in range(cls.classes)
            ]
            renderer: dict[str, Any] = {
                'type': 'CIMClassBreaksRenderer',
                'field': cls.field,
                'classificationMethod': 'Quantile' if cls.method == 'quantile' else 'EqualInterval',
                'colorRamp': {**_cim_color_ramp(stops_hex), 'name': cls.palette},
                'breaks': breaks,
            }
        else:
            renderer = {
                'type': 'CIMSimpleRenderer',
                'symbol': _cim_vector_symbol(family, primary, style),
            }
        layer_def: dict[str, Any] = {
            'type': 'CIMFeatureLayer',
            'uRI': uri,
            'name': layer_name,
            'visibility': visible,
            'transparency': transparency,
            'renderer': renderer,
        }
        if data_connection is not None:
            layer_def['featureTable'] = {'type': 'CIMFeatureTable', 'dataConnection': data_connection}
        return layer_def

    raster = style.raster or RasterDisplay()
    if raster.mode == 'rgb':
        colorizer: dict[str, Any] = {
            'type': 'CIMRasterRGBColorizer',
            'redBandIndex': raster.red - 1,
            'greenBandIndex': raster.green - 1,
            'blueBandIndex': raster.blue - 1,
            'stretchType': 'PercentMinimumMaximum' if raster.stretch == 'percentile' else 'MinimumMaximum',
        }
    else:
        stops = RASTER_PALETTES[raster.palette]
        stops_hex = [f'#{r:02x}{g:02x}{b:02x}' for r, g, b in stops]
        colorizer = {
            'type': 'CIMRasterStretchColorizer',
            'bandIndex': raster.band - 1,
            'colorRamp': {**_cim_color_ramp(stops_hex), 'name': raster.palette},
            'stretchType': 'PercentMinimumMaximum' if raster.stretch == 'percentile' else 'MinimumMaximum',
        }
        if raster.stretch == 'manual' and raster.minimum is not None and raster.maximum is not None:
            colorizer['statsType'] = 'GlobalStats'
            colorizer['stretchStats'] = {'type': 'CIMRasterStretchStats', 'min': raster.minimum, 'max': raster.maximum}
    raster_def: dict[str, Any] = {
        'type': 'CIMRasterLayer',
        'uRI': uri,
        'name': layer_name,
        'visibility': visible,
        'transparency': transparency,
        'colorizer': colorizer,
    }
    if data_connection is not None:
        raster_def['dataConnection'] = data_connection
    return raster_def


def export_lyrx_style(
    style: LayerStyle,
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    *,
    geometry_type: str | None = 'Polygon',
    collection: dict | None = None,
    descriptor: Any | None = None,
) -> str:
    uri = 'CIMPATH=map/layer.json'
    doc = {
        'type': 'CIMLayerDocument',
        'version': '3.3.0',
        'build': 52636,
        'layers': [uri],
        'layerDefinitions': [
            build_cim_layer_definition(
                style,
                layer_kind,
                layer_name,
                geometry_type=geometry_type,
                collection=collection,
                descriptor=descriptor,
                uri=uri,
            )
        ],
    }
    return json.dumps(doc, ensure_ascii=False, indent=2)


def _extract_cim_symbol_props(sym_ref: Any) -> tuple[str, str, float, float, float]:
    fill_hex = '#4a90d9'
    outline_hex = '#e2c8a8'
    width = 1.2
    size = 5.0
    alpha = 1.0
    sym = sym_ref.get('symbol') if isinstance(sym_ref, dict) else None
    if not isinstance(sym, dict):
        return fill_hex, outline_hex, width, size, alpha
    sym_type = sym.get('type', '')
    layers = sym.get('symbolLayers') if isinstance(sym.get('symbolLayers'), list) else []
    got_fill = False
    for sl in layers:
        if not isinstance(sl, dict) or sl.get('enable') is False:
            continue
        sl_type = sl.get('type', '')
        if sl_type == 'CIMSolidFill':
            fill_hex, alpha = _cim_color_to_hex(sl.get('color'), fill_hex)
            got_fill = True
        elif sl_type == 'CIMSolidStroke':
            scolor, salpha = _cim_color_to_hex(sl.get('color'), outline_hex)
            if sym_type == 'CIMLineSymbol':
                fill_hex, outline_hex, alpha = scolor, scolor, salpha
                got_fill = True
            else:
                outline_hex = scolor
            width = _clamp(_float_or(str(sl.get('width', width)), width), 0.0, 20.0)
        elif sl_type in ('CIMVectorMarker', 'CIMCharacterMarker'):
            size = _clamp(_float_or(str(sl.get('size', size)), size), 1.0, 30.0)
            if sl_type == 'CIMCharacterMarker':
                fill_hex, alpha = _cim_color_to_hex(sl.get('color'), fill_hex)
                got_fill = True
            for mg in sl.get('markerGraphics') or []:
                nested = mg.get('symbol') if isinstance(mg, dict) else None
                if isinstance(nested, dict):
                    nf, no, nw, _, na = _extract_cim_symbol_props({'symbol': nested})
                    if not got_fill:
                        fill_hex, alpha = nf, na
                    outline_hex, width = no, nw
                    break
    return fill_hex, outline_hex, width, size, alpha


def _cim_ramp_colors(ramp: Any) -> list[str]:
    if not isinstance(ramp, dict):
        return []
    tokens = []
    if isinstance(ramp.get('name'), str):
        tokens.append(ramp['name'])
    if ramp.get('type') == 'CIMLinearContinuousColorRamp':
        for key in ('fromColor', 'toColor'):
            if key in ramp:
                c, _ = _cim_color_to_hex(ramp[key], '')
                if c:
                    tokens.append(c)
    for sub in ramp.get('colorRamps') or []:
        tokens.extend(_cim_ramp_colors(sub))
    return tokens


def _cim_ramp_to_vector_palette(ramp: Any) -> str:
    tokens = _cim_ramp_colors(ramp)
    joined = ' '.join(tokens).casefold()
    if any(w in joined for w in ('viridis', 'plasma', '#440154', '#21918c', '#fde725')):
        return 'viridis'
    if any(w in joined for w in ('warm', 'red', 'orange', 'ylor', 'heat', '#ffffb2', '#bd0026', '#f03b20')):
        return 'warm'
    return 'blues'


def _cim_ramp_to_raster_palette(ramp: Any) -> str:
    tokens = _cim_ramp_colors(ramp)
    joined = ' '.join(tokens).casefold()
    if any(w in joined for w in ('terrain', 'elevation', 'topo', '#20663b', '#dac98e')):
        return 'terrain'
    if any(w in joined for w in ('blue-red', 'bluered', 'rdbu', 'coolwarm', '#2166ac', '#b2182b')):
        return 'blue-red'
    if any(w in joined for w in ('heat', 'red', 'hot', '#b40000', '#ffc800')):
        return 'heat'
    if any(w in joined for w in ('viridis', '#440154', '#21918c')):
        return 'viridis'
    return 'gray' if not tokens or any(w in joined for w in ('gray', 'grey', '#000000')) else 'viridis'


def parse_cim_layer_style(
    layer_def: dict[str, Any],
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    warnings: list[str],
) -> LayerStyle:
    transparency = _clamp(_float_or(str(layer_def.get('transparency', 0.0)), 0.0), 0.0, 100.0)
    layer_opacity = 1.0 - transparency / 100.0

    if layer_kind == 'vector':
        renderer = layer_def.get('renderer') if isinstance(layer_def.get('renderer'), dict) else {}
        rtype = renderer.get('type', 'CIMSimpleRenderer')
        if rtype == 'CIMSimpleRenderer':
            fill_hex, outline_hex, width, size, alpha = _extract_cim_symbol_props(renderer.get('symbol'))
            return LayerStyle(
                color=fill_hex,
                outline=outline_hex,
                line_color=fill_hex,
                point_color=fill_hex,
                point_radius=size,
                width=width,
                opacity=round(_clamp(layer_opacity * alpha, 0.0, 1.0), 3),
            )
        if rtype == 'CIMClassBreaksRenderer':
            field = str(renderer.get('field') or '').strip()
            breaks = renderer.get('breaks') if isinstance(renderer.get('breaks'), list) else []
            first_sym = breaks[0].get('symbol') if breaks and isinstance(breaks[0], dict) else renderer.get('defaultSymbol')
            fill_hex, outline_hex, width, size, alpha = _extract_cim_symbol_props(first_sym)
            base = LayerStyle(
                color=fill_hex,
                outline=outline_hex,
                line_color=fill_hex,
                point_color=fill_hex,
                point_radius=size,
                width=width,
                opacity=round(_clamp(layer_opacity * alpha, 0.0, 1.0), 3),
            )
            if not field or len(field) > 200:
                warnings.append(f'图层“{layer_name}”分级渲染缺少有效字段，已简化为单色样式。')
                return base
            method_raw = str(renderer.get('classificationMethod') or 'EqualInterval')
            method = 'quantile' if 'quantile' in method_raw.casefold() else 'equal_interval'
            if 'quantile' not in method_raw.casefold() and 'equal' not in method_raw.casefold():
                warnings.append(f'图层“{layer_name}”的分级方法“{method_raw}”已近似映射为等间距分级。')
            classes = max(2, min(9, len(breaks) if len(breaks) >= 2 else 5))
            palette = _cim_ramp_to_vector_palette(renderer.get('colorRamp'))
            base.classification = VectorClassification(field=field, method=method, classes=classes, palette=palette)
            return base
        # UniqueValue / other CIM renderers -> preserve first symbol color cleanly with warning
        groups = renderer.get('groups') if isinstance(renderer.get('groups'), list) else []
        first_sym = None
        if groups and isinstance(groups[0], dict) and isinstance(groups[0].get('classes'), list) and groups[0]['classes']:
            c0 = groups[0]['classes'][0]
            first_sym = c0.get('symbol') if isinstance(c0, dict) else None
        if first_sym is None:
            first_sym = renderer.get('defaultSymbol')
        fill_hex, outline_hex, width, size, alpha = _extract_cim_symbol_props(first_sym)
        warnings.append(f'图层“{layer_name}”使用 ArcGIS Pro {rtype} 渲染器，已简化为单色渲染。')
        return LayerStyle(
            color=fill_hex,
            outline=outline_hex,
            line_color=fill_hex,
            point_color=fill_hex,
            point_radius=size,
            width=width,
            opacity=round(_clamp(layer_opacity * alpha, 0.0, 1.0), 3),
        )

    colorizer = layer_def.get('colorizer') if isinstance(layer_def.get('colorizer'), dict) else {}
    ctype = colorizer.get('type', 'CIMRasterStretchColorizer')
    opacity = round(_clamp(layer_opacity, 0.0, 1.0), 3)
    if ctype == 'CIMRasterRGBColorizer':
        red = max(1, min(16, int(colorizer.get('redBandIndex', 0)) + 1))
        green = max(1, min(16, int(colorizer.get('greenBandIndex', 1)) + 1))
        blue = max(1, min(16, int(colorizer.get('blueBandIndex', 2)) + 1))
        stretch = 'percentile' if 'percent' in str(colorizer.get('stretchType', '')).casefold() else 'minmax'
        return LayerStyle(opacity=opacity, raster=RasterDisplay(mode='rgb', red=red, green=green, blue=blue, stretch=stretch))

    if ctype == 'CIMRasterStretchColorizer':
        band = max(1, min(16, int(colorizer.get('bandIndex', 0)) + 1))
        palette = _cim_ramp_to_raster_palette(colorizer.get('colorRamp'))
        stats = colorizer.get('stretchStats') if isinstance(colorizer.get('stretchStats'), dict) else None
        smin = stats.get('min') if stats else None
        smax = stats.get('max') if stats else None
        if isinstance(smin, (int, float)) and isinstance(smax, (int, float)) and math.isfinite(smin) and math.isfinite(smax) and smin < smax:
            rdisp = RasterDisplay(mode='single', band=band, palette=palette, stretch='manual', minimum=float(smin), maximum=float(smax))
        else:
            stretch = 'percentile' if 'percent' in str(colorizer.get('stretchType', '')).casefold() else 'minmax'
            rdisp = RasterDisplay(mode='single', band=band, palette=palette, stretch=stretch)
        return LayerStyle(opacity=opacity, raster=rdisp)

    warnings.append(f'栅格图层“{layer_name}”的 {ctype} 着色器已简化为渐变拉伸显示。')
    return LayerStyle(opacity=opacity, raster=RasterDisplay(mode='single', band=1, palette='viridis'))


def parse_lyrx_style(
    blob: bytes,
    layer_kind: Literal['vector', 'raster'],
    layer_name: str,
    warnings: list[str],
) -> LayerStyle:
    if len(blob) > MAX_STYLE_FILE_BYTES:
        raise ToolError('LYRX 样式文件超过 2 MiB 限制', 413)
    try:
        doc = json.loads(blob.decode('utf-8-sig'))
    except (ValueError, UnicodeDecodeError):
        raise ToolError('LYRX 样式 JSON 解析失败，请确认格式有效', 422) from None
    if not isinstance(doc, dict):
        raise ToolError('LYRX 样式文档必须为 JSON 对象', 422)
    if doc.get('type') == 'CIMLayerDocument':
        defs = doc.get('layerDefinitions')
        if not isinstance(defs, list) or not defs or not isinstance(defs[0], dict):
            raise ToolError('LYRX 文档缺少有效的 layerDefinitions 定义', 422)
        layer_def = defs[0]
    else:
        layer_def = doc
    expected_cim = 'CIMFeatureLayer' if layer_kind == 'vector' else 'CIMRasterLayer'
    actual_cim = layer_def.get('type', '')
    if actual_cim and actual_cim != expected_cim:
        raise ToolError(f'LYRX 样式图层类型（{actual_cim}）与当前{"矢量" if layer_kind == "vector" else "栅格"}图层不匹配', 422)
    return parse_cim_layer_style(layer_def, layer_kind, layer_name, warnings)


def _layer_context(repo, project_id: str, layer_id: str, *, require_ready: bool) -> tuple[Any, Any, Literal['vector', 'raster'], str, dict | None, Any | None]:
    project = repo.get_project(project_id)
    layer = next((item for item in project.layers if item.id == layer_id), None)
    if layer is None:
        raise ToolError('layer not found in project', 404)
    if layer.resource.kind == 'wms':
        raise ToolError('WMS 图层不支持导入或导出 .qml/.lyrx 样式文件', 422)
    layer_kind: Literal['vector', 'raster'] = 'raster' if layer.resource.kind == 'raster' else 'vector'
    geometry_type = 'Polygon'
    collection = None
    descriptor = None
    try:
        info = repo.resource_info(layer.resource, metadata_only=not require_ready)
        layer_kind = 'raster' if info['kind'] == 'raster' else 'vector'
        descriptor = info.get('descriptor')
        if layer_kind == 'vector':
            gtypes = (descriptor or {}).get('geometry_types') or []
            if gtypes:
                geometry_type = gtypes[0]
            if layer.resource.kind == 'dataset':
                stored = repo.store.get_dataset(layer.resource.id)
                collection = stored[1] if stored else None
            elif layer.resource.kind == 'artifact':
                art = repo.store.get_artifact(layer.resource.id)
                collection = art[0] if art else None
    except ToolError as error:
        if require_ready or error.status_code not in (404, 409):
            raise
        if layer.legacy_source and layer.legacy_source.kind == 'raster':
            layer_kind = 'raster'
    return project, layer, layer_kind, geometry_type, collection, descriptor


def import_layer_style_file(repo, project_id: str, layer_id: str, request: StyleFileImport) -> dict[str, Any]:
    project, layer, layer_kind, _, collection, descriptor = _layer_context(repo, project_id, layer_id, require_ready=True)
    if project.revision != request.revision:
        raise ToolError('project changed; reload before editing', 409)
    lower = request.filename.strip().lower()
    blob = request.content.encode('utf-8')
    warnings: list[str] = []
    if lower.endswith('.qml'):
        fmt = 'qml'
        style = parse_qml_style(blob, layer_kind, layer.name, warnings)
    elif lower.endswith('.lyrx'):
        fmt = 'lyrx'
        style = parse_lyrx_style(blob, layer_kind, layer.name, warnings)
    else:
        raise ToolError('请选择 QGIS .qml 或 ArcGIS Pro .lyrx 样式文件', 422)

    if style.classification is not None and collection is not None:
        try:
            validate_classification(collection, style.classification)
        except ToolError:
            style.classification = None
            warnings.append(f'样式分级字段在当前图层中无可用数值，已应用其余单色/透明度样式。')
    if style.raster is not None and descriptor is not None:
        try:
            validate_display(style.raster, int(descriptor['count']))
        except ValueError:
            style.raster = RasterDisplay()
            warnings.append('样式波段索引超出当前栅格波段数，已重置为第 1 波段灰度显示。')

    updated = repo.update_layer(project_id, layer_id, LayerUpdate(revision=request.revision, style=style))
    updated_layer = next(item for item in updated.layers if item.id == layer_id)
    return {
        'project': updated.model_dump(mode='json'),
        'layer': updated_layer.model_dump(mode='json'),
        'format': fmt,
        'warnings': warnings,
    }


def export_layer_style_file(repo, project_id: str, layer_id: str, fmt: Literal['qml', 'lyrx']) -> dict[str, str]:
    _, layer, layer_kind, geometry_type, collection, descriptor = _layer_context(repo, project_id, layer_id, require_ready=False)
    clean_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', layer.name).strip('. ')[:80] or 'layer_style'
    if fmt == 'qml':
        content = export_qml_style(
            layer.style,
            layer_kind,
            layer.name,
            geometry_type=geometry_type,
            collection=collection,
            descriptor=descriptor,
        )
        media_type = 'application/xml; charset=utf-8'
    else:
        content = export_lyrx_style(
            layer.style,
            layer_kind,
            layer.name,
            geometry_type=geometry_type,
            collection=collection,
            descriptor=descriptor,
        )
        media_type = 'application/json; charset=utf-8'
    return {
        'format': fmt,
        'filename': f'{clean_stem}.{fmt}',
        'media_type': media_type,
        'content': content,
    }
