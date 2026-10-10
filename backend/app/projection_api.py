"""Local EPSG definitions for display; never a remote CRS lookup or data relabelling."""
import re
import warnings
from functools import lru_cache
from fastapi import APIRouter, HTTPException, Query
from typing import Literal
from pyproj.database import query_crs_info
from pyproj.enums import PJType
from pyproj import CRS

router = APIRouter(prefix='/v1/crs', tags=['Map projections'])

@lru_cache(maxsize=256)
def projection_info(code: str):
    if not isinstance(code, str) or not re.fullmatch(r'EPSG:[0-9]{4,6}', code):
        raise ValueError('请输入有效的 EPSG 编码，例如 EPSG:4326 或 EPSG:32648')
    try:
        crs = CRS.from_user_input(code)
        if not (crs.is_geographic or crs.is_projected) or len(crs.axis_info) != 2:
            raise ValueError('地图显示需要二维地理或投影坐标系')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            definition = crs.to_proj4()
        # Grid-dependent transforms require local grid installation in a future provider.
        if not definition or re.search(r'\+nadgrids=(?!@?null(?:\s|$))', definition) or '+geoidgrids=' in definition:
            raise ValueError('此坐标系需要额外转换网格，当前地图显示暂不支持')
        area = crs.area_of_use
        method = re.search(r'(?:^|\s)\+proj=([^\s]+)', definition)
        return {**crs_metadata(crs, code), 'code': code, 'name': crs.name, 'proj4': definition, 'proj4Method': method.group(1) if method else None,
                'units': crs.axis_info[0].unit_name, 'geographic': crs.is_geographic,
                'area': [area.west, area.south, area.east, area.north] if area else None}
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('无法识别该 EPSG 坐标系') from error

COMMON_CODES = ('EPSG:4326', 'EPSG:4490', 'EPSG:4269', 'EPSG:3857', 'EPSG:32648', 'EPSG:32649', 'EPSG:4547', 'EPSG:2263')


def crs_metadata(crs, code):
    area = crs.area_of_use
    base = crs.geodetic_crs
    authority = base.to_authority() if base else None
    return {'code': code, 'name': crs.name, 'units': crs.axis_info[0].unit_name,
            'axisUnits': [axis.unit_name for axis in crs.axis_info], 'geographic': crs.is_geographic,
            'baseGeographicCrs': {'code': ':'.join(authority) if authority else None, 'name': base.name} if base else None,
            'area': [area.west, area.south, area.east, area.north] if area else None,
            'areaName': area.name if area else None, 'common': code in COMMON_CODES}


@lru_cache(maxsize=2)
def catalog_index(kind):
    pj_type = PJType.GEOGRAPHIC_2D_CRS if kind == 'geographic' else PJType.PROJECTED_CRS
    entries = query_crs_info(auth_name='EPSG', pj_types=[pj_type], allow_deprecated=False)
    # Projected CRS type also includes rare three-axis definitions (e.g. EPSG:9895).
    entries = [item for item in entries if len(CRS.from_epsg(item.code).axis_info) == 2]
    return tuple(sorted(entries, key=lambda item: (('EPSG:' + item.code) not in COMMON_CODES, int(item.code))))


@lru_cache(maxsize=1024)
def catalog_entry(code):
    value = crs_metadata(CRS.from_user_input(code), code)
    value['proj4Method'] = None
    try:
        info = projection_info(code)
        value['proj4Method'] = info['proj4Method']
        if value['geographic'] and any(unit != 'degree' for unit in value['axisUnits']):
            raise ValueError('浏览器地图暂不支持使用非度角度单位的地理坐标系')
        value.update(supported=True, unsupportedReason=None)
    except ValueError as error:
        value.update(supported=False, unsupportedReason=str(error))
    return value


@router.get('/catalog')
def catalog(kind: Literal['geographic', 'projected'] = 'geographic', search: str = Query('', max_length=200),
            limit: int = Query(40, ge=1, le=100), offset: int = Query(0, ge=0)):
    terms = search.strip().casefold().split()
    exact = re.fullmatch(r'(?:epsg:)?([0-9]{4,6})', search.strip(), re.IGNORECASE)
    entries = [item for item in catalog_index(kind)
               if (item.code == exact.group(1) if exact else
                   all(term in (item.name + ' EPSG:' + item.code).casefold() for term in terms))]
    return {'kind': kind, 'total': len(entries), 'offset': offset, 'limit': limit,
            'items': [catalog_entry('EPSG:' + item.code) for item in entries[offset:offset + limit]]}


@router.get('/{code}')
def definition(code: str):
    try:
        return projection_info(code)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
