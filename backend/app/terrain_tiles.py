"""Render project DEM samples on the MapLibre XYZ grid, in metres."""
from contextlib import ExitStack
from io import BytesIO

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT

from .raster_core import opened
from .registry import ToolError
from .terrain_tools import UNIT_METERS, UNIT_NAMES

HALF_WORLD = 20037508.342789244
TILE_SIZE = 256


def terrain_tile(handle, z, x, y, *, base_elevation=0.0, clamp_below_base=False):
    if not 0 <= z <= 22 or not (0 <= x < 2**z and 0 <= y < 2**z):
        raise ValueError("invalid DEM tile coordinates")
    if not np.isfinite(base_elevation) or abs(float(base_elevation)) > 12000.0:
        raise ValueError("基准平面高程需在 -12000 至 12000 米之间")
    span = 2 * HALF_WORLD / 2**z
    resolution = span / TILE_SIZE
    grid = from_origin(-HALF_WORLD + x * span, HALF_WORLD - y * span, resolution, resolution)
    with opened(handle, allow_large=True) as ds, ExitStack() as stack:
        if ds.count != 1:
            raise ValueError("三维地形需要单波段 DEM")
        unit = (ds.units[0] or 'm').strip().lower()
        if unit not in UNIT_NAMES:
            raise ValueError("DEM 波段需要长度单位")
        # opened() can expose a managed raster with an explicitly assigned source CRS.
        source = ds if isinstance(ds, rasterio.io.DatasetReaderBase) else stack.enter_context(rasterio.open(ds.name))
        with WarpedVRT(source, src_crs=ds.crs, crs='EPSG:3857', transform=grid,
                       width=TILE_SIZE, height=TILE_SIZE, dtype='float64',
                       src_nodata=ds.nodata, nodata=np.nan,
                       resampling=Resampling.bilinear, warp_mem_limit=16) as vrt:
            raw = vrt.read(1, masked=True).filled(np.nan)
        heights = (raw * ds.scales[0] + ds.offsets[0]) * UNIT_METERS[UNIT_NAMES[unit]]
    valid = np.isfinite(heights)
    if np.any(valid & (np.abs(heights) > 32768.0)):
        raise ValueError("高程超出 Terrarium 瓦片支持范围（约 ±32768 米）")
    # Terrarium has no missing-value code. Shift valid pixels relative to the configured
    # base plane while keeping uncovered/NoData pixels at 0 m (flush with the reference plane).
    shifted = np.where(valid, heights - float(base_elevation), 0.0)
    if clamp_below_base:
        shifted = np.where(valid, np.maximum(shifted, 0.0), 0.0)
    encoded = np.clip(np.rint((shifted + 32768.0) * 256.0), 0, 0xffffff)
    words = encoded.astype(np.uint32)
    rgb = np.stack([words >> 16, words >> 8, words], axis=-1).astype(np.uint8)
    out = BytesIO()
    Image.fromarray(rgb).save(out, format='PNG')
    return out.getvalue()


def project_tile(repo, project_id, layer_id, raster_id, z, x, y, *, base_elevation=0.0, clamp_below_base=False):
    layer = next((item for item in repo.get_project(project_id).layers if item.id == layer_id), None)
    if layer is None:
        raise ToolError("layer not found in project", 404)
    info = repo.resource_info(layer.resource, metadata_only=True)
    if info['kind'] != 'raster' or info['descriptor']['id'] != raster_id:
        raise ToolError("DEM 图层资源已变更", 409)
    try:
        item = repo.store.get_raster(raster_id)
        if not item:
            raise ToolError("DEM 资源不存在", 404)
        return terrain_tile(item[1], z, x, y, base_elevation=base_elevation, clamp_below_base=clamp_below_base)
    except ValueError as error:
        raise ToolError(str(error)) from error
