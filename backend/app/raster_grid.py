"""Exact analysis grids shared by alignment and raster algebra."""
from dataclasses import dataclass
import math
from typing import Annotated, Literal

import numpy as np
from affine import Affine
from pydantic import Field, field_validator, model_validator
from pyproj import CRS
from rasterio.warp import reproject, Resampling

from .band_roles import categorical_band_role
from .schemas import StrictModel
from .raster_core import MAX_PIXELS, band_values

Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
ResamplingMethod = Literal['nearest', 'bilinear', 'cubic', 'average']


class RasterGrid(StrictModel):
    crs: str = Field(min_length=1, max_length=200, description='目标网格坐标系，例如 EPSG:32650。')
    bounds: tuple[Finite, Finite, Finite, Finite] = Field(description='目标坐标系单位的西、南、东、北；西、北确定网格原点。')
    cell_size: Finite = Field(gt=0, description='目标坐标系单位的正方形像元边长；范围宽高必须为它的整数倍。')

    @field_validator('crs')
    @classmethod
    def spatial_crs(cls, value):
        try:
            crs = CRS.from_user_input(value)
        except Exception:
            raise ValueError('目标网格坐标系无效') from None
        if not (crs.is_projected or crs.is_geographic) or len(crs.axis_info) != 2:
            raise ValueError('目标网格需要二维投影或地理坐标系')
        return crs.to_string()

    @model_validator(mode='after')
    def exact_grid(self):
        west, south, east, north = self.bounds
        if west >= east or south >= north:
            raise ValueError('目标范围需要西 < 东、南 < 北')
        dimensions = [(east-west)/self.cell_size, (north-south)/self.cell_size]
        if any(not math.isfinite(v) or v < 1 or v > MAX_PIXELS or not math.isclose(v, round(v), abs_tol=1e-7, rel_tol=0) for v in dimensions):
            raise ValueError('目标范围宽高必须为像元大小的正整数倍')
        width, height = map(round, dimensions)
        if width*height > MAX_PIXELS:
            raise ValueError('目标网格超过像元上限，请增大像元或缩小范围')
        crs = CRS.from_user_input(self.crs)
        if crs.is_geographic and not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError('地理坐标网格范围超出经纬度界限')
        return self


@dataclass(frozen=True)
class Grid:
    crs: object
    transform: Affine
    width: int
    height: int

    def metadata(self):
        return {'crs': CRS.from_user_input(self.crs).to_string(), 'transform': list(self.transform)[:6],
                'width': self.width, 'height': self.height}


def grid_from(source):
    """A live raster or its descriptor; preserve reference origins and rotations."""
    transform = source.transform if isinstance(source.transform, Affine) else Affine(*source.transform[:6])
    if source.width*source.height > MAX_PIXELS:
        raise ValueError('参考网格超过像元上限，请先裁剪')
    if source.width < 1 or source.height < 1 or not all(math.isfinite(v) for v in transform[:6]) or transform.determinant == 0:
        raise ValueError('参考网格无效')
    return Grid(source.crs, transform, source.width, source.height)


def target_grid(grid=None, reference=None, fallback=None):
    if grid is not None and reference is not None:
        raise ValueError('目标网格与参考栅格只能选择一种')
    if reference is not None:
        return grid_from(reference)
    if grid is not None:
        west, south, east, north = grid.bounds
        return Grid(grid.crs, Affine(grid.cell_size, 0, west, 0, -grid.cell_size, north),
                    round((east-west)/grid.cell_size), round((north-south)/grid.cell_size))
    if fallback is not None:
        return grid_from(fallback)
    raise ValueError('请填写目标网格或选择参考栅格')


def same_grid(left, right):
    return (CRS.from_user_input(left.crs) == CRS.from_user_input(right.crs) and
            left.width == right.width and left.height == right.height and left.transform == right.transform)


class CategoricalResamplingError(ValueError):
    """Discrete source values cannot be interpolated into new class codes."""


def class_preserving_resampling(descriptor, data):
    """Choose a safe default and keep explicit incompatible requests visible."""
    if not 1 <= data.band <= descriptor.count:
        raise ValueError('波段编号超出来源范围')
    role = categorical_band_role(descriptor, data.band)
    if role and data.resampling != 'nearest':
        coverage = getattr(data, 'minimum_valid_coverage', 0)
        if 'resampling' in data.model_fields_set or coverage:
            hint = ' 分类网格的有效源覆盖比例请设为 0。' if coverage else ''
            raise CategoricalResamplingError('分类、掩膜或 QA 波段只支持最邻近（nearest）重采样。' + hint)
        return 'nearest', role
    return data.resampling, role


def check_discrete_output(values, valid, role):
    # These tools store Float32 results. Nearest selects a source class but
    # an unsafe cast (e.g. a uint32 QA bit field) can still invent another.
    if role:
        selected = values[valid]
        with np.errstate(over='ignore', invalid='ignore'):
            if not np.array_equal(selected, selected.astype('float32').astype('float64')):
                raise ValueError('类别编码不能无损表示为 Float32，请保留原始整型或使用无损 GeoTIFF 导出。')


def aligned_band(ds, band, target, method, minimum_valid_coverage=0):
    """Apply calibration once, then warp valid physical values only."""
    values, valid = band_values(ds, band)
    if same_grid(grid_from(ds), target):
        return values, valid
    output = np.full((target.height, target.width), np.nan, dtype='float64')
    source = np.where(valid, values, np.nan)
    source_transform = ds.transform
    if method == 'average':
        # GDAL's array average kernel can extend edge values beyond the source
        # footprint. An explicit NoData border prevents that extrapolation.
        source = np.pad(source, 1, constant_values=np.nan)
        source_transform = ds.transform @ Affine.translation(-1, -1)
    reproject(source, output, src_transform=source_transform, src_crs=ds.crs,
              src_nodata=np.nan, dst_transform=target.transform, dst_crs=target.crs,
              dst_nodata=np.nan, resampling=getattr(Resampling, method))
    selected = np.isfinite(output)
    if minimum_valid_coverage > 0:
        coverage = np.zeros(output.shape, dtype='float32')
        reproject(np.pad(valid.astype('float32'), 1), coverage, src_transform=ds.transform @ Affine.translation(-1, -1), src_crs=ds.crs,
                  src_nodata=None, dst_transform=target.transform, dst_crs=target.crs,
                  dst_nodata=0, resampling=Resampling.average)
        selected &= coverage >= minimum_valid_coverage
    return output, selected
