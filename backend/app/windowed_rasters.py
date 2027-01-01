"""Full grid operations with bounded working sets and file-backed results."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from uuid import uuid4
import math
import shutil

import numpy as np
import rasterio
from rasterio.windows import Window

from .large_rasters import ManagedRasterFile
from .raster_core import (MAX_PIXELS, MAX_CELLS, MAX_RASTER_BYTES, NODATA, analysis_tags,
                          band_values, clean_band_name, describe)
from .registry import StagedResult

TILE = 512


def needs_windows(desc):
    n = desc.width * desc.height
    return n > MAX_PIXELS or n * desc.count > MAX_CELLS or desc.byte_size > MAX_RASTER_BYTES


def windows(width, height):
    for y in range(0, height, TILE):
        for x in range(0, width, TILE):
            yield Window(x, y, min(TILE, width-x), min(TILE, height-y))


def padded(ds, win, radius):
    """Return a window including real neighbours and a slice back to its core."""
    x, y, w, h = win.flatten()
    outer = Window(x-radius, y-radius, w+2*radius, h+2*radius).intersection(
        Window(0, 0, ds.width, ds.height))
    i, j = int(y-outer.row_off), int(x-outer.col_off)
    return outer, (slice(i, i+int(h)), slice(j, j+int(w)))


class Moments:
    """Combine per-window moments without cancellation at large offsets."""
    def __init__(self):
        self.n = 0
        self.mean = self.m2 = self.total = 0.
        self.minimum, self.maximum = math.inf, -math.inf

    def add(self, values, valid):
        part = values[valid]
        if part.size:
            self.total += float(np.sum(part, dtype='float64'))
            mu = float(np.mean(part, dtype='float64'))
            total = self.n + part.size
            delta = mu - self.mean
            self.m2 += float(np.var(part, dtype='float64'))*part.size + delta**2*self.n*part.size/total
            self.mean += delta*(part.size/total)
            self.n = total
            self.minimum = min(self.minimum, float(part.min()))
            self.maximum = max(self.maximum, float(part.max()))

    def stats(self):
        return dict(valid_count=self.n, minimum=self.minimum if self.n else None,
                    maximum=self.maximum if self.n else None, mean=self.mean if self.n else None)


def band_stats(ds, band):
    totals = Moments()
    for win in windows(ds.width, ds.height):
        totals.add(*band_values(ds, band, window=win))
    return totals.stats()


class OutputFile(ManagedRasterFile):
    """Owned by the dispatcher until the artifact transaction commits."""

    def discard(self):
        self.path.unlink(missing_ok=True)


def check_space(store, width, height, bytes_per_cell=4):
    # Reject impossible output grids before GDAL allocation or creating a file.
    size = width * height
    if width < 1 or height < 1 or width >= 2**31 or height >= 2**31:
        raise ValueError('目标网格超出支持的 GeoTIFF 尺寸，请核对坐标单位和像元大小')
    if size * bytes_per_cell > shutil.disk_usage(store.path.parent).free:
        raise ValueError('磁盘空间不足以保存完整分辨率的栅格，请释放空间后重试')


def output(store, name, role, parent, metadata, width, height, transform, crs, blocks,
           *, include_stats=False, dtype='float32', names=None, units=None):
    """Consume each output block exactly once. Do not publish a partial file."""
    from .raster_tools import result
    width, height = int(width), int(height)
    labels = names or [name]
    check_space(store, width, height, np.dtype(dtype).itemsize * len(labels))
    root = store.path.parent / 'rasters'
    root.mkdir(exist_ok=True)
    path = root / (str(uuid4()) + '.tif')
    name = name[:200]
    totals = Moments()
    metadata.update(processing='windowed', window_size=TILE)
    path.touch(mode=0o600, exist_ok=False)
    try:
        with rasterio.Env(GDAL_CACHEMAX=32*1024**2, GDAL_PAM_ENABLED='NO'):
            with rasterio.open(path, 'w', driver='GTiff', width=width, height=height, count=len(labels),
                               tiled=True, blockxsize=256, blockysize=256, compress='deflate', BIGTIFF='IF_SAFER',
                               dtype=dtype, nodata=NODATA, transform=transform, crs=crs) as dst:
                for i,label in enumerate(labels,1):
                    dst.set_band_description(i, clean_band_name(label))
                if units is not None:
                    dst.units = tuple(units)
                written = 0
                for win, values, valid in blocks:
                    expected = (win.height, win.width)
                    if values.ndim == 3:
                        expected = (len(labels), *expected)
                        valid = np.broadcast_to(valid, expected)
                    if values.shape != expected or valid.shape != expected or values.ndim == 2 and len(labels) != 1:
                        raise ValueError('输出窗口与像元网格不一致')
                    with np.errstate(over='ignore', invalid='ignore'):
                        data = np.where(valid, values, NODATA).astype(dtype)
                    if not np.isfinite(data[valid]).all():
                        raise ValueError('output cannot be represented as finite '+dtype)
                    if data.ndim == 3:
                        dst.write(data, window=win)
                    else:
                        dst.write(data, 1, window=win)
                    written += win.width * win.height
                    if include_stats:
                        totals.add(values, valid)
                if written != width*height:
                    raise ValueError('栅格输出未覆盖完整网格')
                if include_stats:
                    metadata.update(totals.stats())
                if metadata.get('output_unit'):
                    dst.units = (metadata['output_unit'],)
                tags = analysis_tags(metadata)
                if tags:
                    dst.update_tags(**tags)
        handle = OutputFile(path, path.stat().st_size, str(crs))
        parents = parent if isinstance(parent,list) else [parent]
        desc = describe(handle, name, role, {'parents':parents, 'operation':metadata})
        desc = desc.model_copy(update={'id': path.stem})
        artifact, _ = result(desc, parents[0], metadata)
        if metadata.get('warnings'):
            artifact['warnings'] = metadata['warnings']
        return StagedResult(artifact, parents, (desc, handle))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def crop(store, ds, win, band, name, role, parent, metadata, *, masks=None):
    from rasterio.features import geometry_mask
    from .raster_grid import check_discrete_output
    def blocks():
        for local in windows(int(win.width), int(win.height)):
            src = Window(local.col_off+win.col_off, local.row_off+win.row_off, local.width, local.height)
            values, valid = band_values(ds, band, window=src)
            if masks is not None:
                valid &= geometry_mask(masks, out_shape=values.shape, transform=ds.window_transform(src),
                                       invert=True, all_touched=metadata['all_touched'])
            check_discrete_output(values, valid, role in ('classification','mask'))
            yield local, values, valid
    return output(store, name, role, parent, metadata, win.width, win.height,
                  ds.window_transform(win), ds.crs, blocks(), include_stats=True)


@contextmanager
def warped_band(store, ds, band, target, method, coverage=0, *, pad_average=False):
    """Warp a globally aligned grid. GDAL handles kernel overlap and chunking."""
    from tempfile import TemporaryDirectory
    from rasterio.warp import reproject, Resampling
    from affine import Affine
    width, height = target.width, target.height
    pad = int(pad_average and method == 'average')
    sw, sh = ds.width+2*pad, ds.height+2*pad
    check_space(store, width, height, 12)
    check_space(store, sw, sh, 8)
    if (sw*sh+width*height)*(12 if coverage else 8) > shutil.disk_usage(store.path.parent).free:
        raise ValueError('磁盘空间不足以存放重投影中间结果')
    # Respect effective CRS, finite-value checks and GDAL masks. The optional
    # one-pixel border prevents extrapolation in area-average alignment.
    with TemporaryDirectory(dir=store.path.parent, prefix='warp-') as tmp, ExitStack() as stack:
        def dataset(name, src, dtype, nodata):
            return stack.enter_context(rasterio.open(
                Path(tmp)/name, 'w+', driver='GTiff', count=1, dtype=dtype, nodata=nodata,
                width=sw if src else width, height=sh if src else height,
                transform=ds.transform @ Affine.translation(-pad,-pad) if src else target.transform,
                crs=ds.crs if src else target.crs, tiled=True, blockxsize=256, blockysize=256,
                BIGTIFF='IF_SAFER'))
        src = dataset('src.tif', True, 'float64', NODATA)
        dst = dataset('dst.tif', False, 'float64', NODATA)
        if coverage:
            valid_src = dataset('mask.tif', True, 'uint8', None)
            valid_dst = dataset('coverage.tif', False, 'float32', None)
        for win in windows(ds.width, ds.height):
            values, valid = band_values(ds, band, window=win)
            shifted = Window(win.col_off+pad, win.row_off+pad, win.width, win.height)
            src.write(np.where(valid, values, NODATA), 1, window=shifted)
            if coverage:
                valid_src.write(valid.astype('uint8'), 1, window=shifted)
        reproject(rasterio.band(src, 1), rasterio.band(dst, 1), src_nodata=NODATA, dst_nodata=NODATA,
                  warp_mem_limit=64, OPTIMIZE_SIZE='FALSE', resampling=Resampling[method])
        if coverage:
            reproject(rasterio.band(valid_src, 1), rasterio.band(valid_dst, 1),
                      dst_nodata=0, resampling=Resampling.average, OPTIMIZE_SIZE='FALSE')
        def read(window):
            values = dst.read(1, window=window)
            valid = np.isfinite(values)
            if coverage:
                valid &= valid_dst.read(1, window=window) >= coverage
            return values, valid
        yield read


def warp(store, ds, band, name, role, parent, metadata, width, height, transform, crs, method):
    from .raster_grid import Grid, check_discrete_output
    with warped_band(store, ds, band, Grid(crs,transform,width,height), method) as read:
        def blocks():
            for win in windows(width, height):
                values, valid = read(win)
                check_discrete_output(values, valid, role in ('classification','mask'))
                yield win, values, valid
        return output(store, name, role, parent, metadata, width, height, transform,
                      crs, blocks(), include_stats=True)


class Coverage:
    def __init__(self):
        self.count = 0
        self.area = 0.
        self.method = None

    def add(self, mask, ds, win):
        from .raster_core import area
        self.count += int(mask.sum())
        value, self.method = area(mask, ds.window_transform(win), ds.crs)
        self.area = None if value is None else self.area + value


def summarize(ds, band, role):
    total, footprint, foreground = Moments(), Coverage(), Coverage()
    groups = {} if role == 'classification' else None
    for win in windows(ds.width, ds.height):
        values, valid = band_values(ds, band, window=win)
        total.add(values, valid)
        footprint.add(valid, ds, win)
        if role == 'mask':
            foreground.add(valid & (values != 0), ds, win)
        if groups is not None:
            codes = np.unique(values[valid])
            if len(codes) > 32 or not np.all(codes == np.rint(codes)) or len(set(groups).union(codes)) > 32:
                groups = None
                continue
            for code in codes:
                groups.setdefault(int(code), Coverage()).add(valid & (values == code), ds, win)
    return total, footprint, foreground, groups

def scratch(store, shape, dtype):
    """Allocate anonymous disk-backed state released on worker exit."""
    from tempfile import TemporaryFile
    size = math.prod(shape)*np.dtype(dtype).itemsize
    if size + 128*1024**2 > shutil.disk_usage(store.path.parent).free:
        raise ValueError('计算完整网格所需的临时磁盘空间不足')
    with TemporaryFile(dir=store.path.parent) as f:
        return np.asarray(np.memmap(f, mode='w+', dtype=dtype, shape=shape))


def band_grid(store, ds, band, mask=None):
    values = scratch(store, ds.shape, 'float64')
    valid = scratch(store, ds.shape, bool)
    for win in windows(ds.width, ds.height):
        a, v = band_values(ds, band, window=win)
        if mask is not None:
            v &= band_values(mask, 1, window=win)[1]
        values[win.toslices()] = a
        valid[win.toslices()] = v
    return values, valid


def ordered_samples(store, ds, band, mask=None):
    # Sort in place on disk. Keep the same global quantiles across tile sizes.
    values = scratch(store, (ds.width*ds.height,), 'float64')
    n = 0
    for win in windows(ds.width, ds.height):
        x, good = band_values(ds, band, window=win)
        if mask is not None:
            good &= band_values(mask, 1, window=win)[1]
        valid = x[good]
        values[n:n+len(valid)] = valid
        n += len(valid)
    values[:n].sort()
    return values[:n]


def from_grid(store, grid, parents, name, role, metadata, values, valid, **kwargs):
    blocks = ((w, values[w.toslices()], valid[w.toslices()]) for w in windows(grid.width,grid.height))
    return output(store, name, role, parents, metadata, grid.width, grid.height,
                  grid.transform, grid.crs, blocks, **kwargs)


def classify_area(groups, values, valid, win, transform, crs):
    from .raster_core import area
    from affine import Affine
    t = transform @ Affine.translation(win.col_off, win.row_off)
    for code in np.unique(values[valid]):
        mask = valid & (values == code)
        coverage = groups.setdefault(int(code), Coverage())
        coverage.count += int(mask.sum())
        amount, coverage.method = area(mask, t, crs)
        coverage.area = None if amount is None else coverage.area + amount


def write_calibrated(ds, path, bands):
    """Private, self-contained Float64 interchange file for desktop engines."""
    if ds.width * ds.height * len(bands) * 8 > shutil.disk_usage(path.parent).free:
        raise ValueError('可用空间不足以生成全分辨率的桌面引擎输入')
    with rasterio.open(path, 'w', driver='GTiff', height=ds.height, width=ds.width,
                       count=len(bands), dtype='float64', crs=ds.crs, transform=ds.transform,
                       tiled=True, blockxsize=256, blockysize=256, BIGTIFF='IF_SAFER',
                       nodata=NODATA, compress='deflate') as dst:
        for i, band in enumerate(bands, 1):
            for win in windows(ds.width, ds.height):
                values, valid = band_values(ds, band, window=win)
                dst.write(np.where(valid, values, NODATA), i, window=win)
            if ds.descriptions[band-1]:
                dst.set_band_description(i, ds.descriptions[band-1])
            if ds.units[band-1]:
                dst.set_band_unit(i, ds.units[band-1])


def external_tiff(path):
    """Validate a private engine output before opening it or copying any pixels."""
    from .large_rasters import checked_managed_tiff
    if not path.is_file() or path.is_symlink():
        raise ValueError('外部引擎没有生成有效的 GeoTIFF 文件')
    checked = checked_managed_tiff(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_PAM_ENABLED='NO'):
        with rasterio.open(checked, driver='GTiff') as ds:
            if not ds.crs:
                raise ValueError('外部引擎输出缺少坐标系')
            return ManagedRasterFile(checked, checked.stat().st_size, ds.crs.to_string())


def stage_external_tiff(store, handle, name, role, parents, metadata):
    """Move validated raster bytes out of an engine's temporary directory."""
    from .raster_core import opened
    with opened(handle, allow_large=True) as ds:
        metadata['output_crs'] = ds.crs.to_string()
        small = (ds.width * ds.height <= MAX_PIXELS and ds.width * ds.height * ds.count <= MAX_CELLS
                 and handle.byte_size <= MAX_RASTER_BYTES)
    provenance = {'parents': parents, 'operation': metadata}
    if small:
        blob = handle.path.read_bytes()
        desc = describe(blob, name, role, provenance)
    else:
        root = store.path.parent / 'rasters'
        root.mkdir(exist_ok=True)
        path = root / (str(uuid4()) + '.tif')
        blob = OutputFile(path, handle.byte_size, handle.effective_crs)
        try:
            shutil.move(handle.path, path)
            path.chmod(0o600)
            desc = describe(blob, name, role, provenance).model_copy(update={'id':path.stem})
        except BaseException:
            blob.discard()
            raise
    body = {'type':'RasterResult', 'raster':desc.model_dump(mode='json'), 'metadata':metadata}
    return StagedResult(body, parents, (desc, blob))
