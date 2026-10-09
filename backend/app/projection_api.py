"""Local EPSG definitions for display; never a remote CRS lookup or data relabelling."""
import re
import warnings
from functools import lru_cache
from fastapi import APIRouter, HTTPException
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
        return {'code': code, 'name': crs.name, 'proj4': definition,
                'units': crs.axis_info[0].unit_name, 'geographic': crs.is_geographic,
                'area': [area.west, area.south, area.east, area.north] if area else None}
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('无法识别该 EPSG 坐标系') from error

@router.get('/{code}')
def definition(code: str):
    try:
        return projection_info(code)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
