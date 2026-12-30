"""Original-grid change statistics. Only one pair of windows and a thumbnail stay resident."""
from collections import Counter
from contextlib import ExitStack
import csv
import hashlib
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
import zipfile

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import Window
from rasterio.warp import transform_geom
from shapely.geometry import mapping

from .raster_core import opened
from .registry import ToolError

BLOCK = 512
_slots = BoundedSemaphore(2)


def check(ok, message):
    if not ok:
        raise ToolError(message, 422)


def calibrated(ds, band, window):
    a = ds.read(band, window=window, masked=True, out_dtype='float64').filled(np.nan)
    return a * ds.scales[band-1] + ds.offsets[band-1]


def scan(repo, pid, req, report, polygon, target=None):
    from .agent_spatial import pictures
    rows = report['layers']
    with ExitStack() as stack:
        if not _slots.acquire(blocking=False):
            raise ToolError('原始网格计算繁忙，请稍后重试', 429)
        stack.callback(_slots.release)
        sources = []
        for row in rows:
            item = repo.store.get_raster(row['raster_id'])
            check(item and item[0].version == row['version'], '原始栅格版本不匹配')
            sources.append(stack.enter_context(opened(item[1], allow_large=True)))
        a, b = sources
        check(a.crs == b.crs and a.transform == b.transform and a.shape == b.shape,
              '原始网格要求坐标系、仿射变换和尺寸一致，请先对齐两期栅格')
        check(all(np.dtype(ds.dtypes[band-1]).itemsize < 8 or np.dtype(ds.dtypes[band-1]).kind == 'f'
                  for ds, band in zip(sources, req.bands)), '请先转换 64 位整数以避免精度损失')
        roi = transform_geom('OGC:CRS84', a.crs, mapping(polygon)) if polygon is not None else None
        width, height = a.width, a.height
        scale = max(1, math.ceil(max(width, height)/512))
        shape = (math.ceil(height/scale), math.ceil(width/scale))
        thumbnails = np.full((2, *shape), np.nan)
        if target:
            out = stack.enter_context(rasterio.open(target, 'w', driver='GTiff', count=3, dtype='float64',
                width=width, height=height, crs=a.crs, transform=a.transform, nodata=np.nan, tiled=True,
                blockxsize=BLOCK, blockysize=BLOCK, compress='deflate', BIGTIFF='IF_SAFER'))
            for i, label in enumerate(('A', 'B', 'changed'), 1):
                out.set_band_description(i, label)
        counts = Counter()
        classes = req.mode == 'classes'
        total = correction = 0.0
        valid = excluded = increased = decreased = blocks = 0
        for y in range(0, height, BLOCK):
            for x in range(0, width, BLOCK):
                win = Window(x, y, min(BLOCK, width-x), min(BLOCK, height-y))
                blocks += 1
                left, right = [calibrated(ds, band, win) for ds, band in zip(sources, req.bands)]
                inside = geometry_mask([roi], left.shape, a.window_transform(win), invert=True) if roi else True
                mask = inside & np.isfinite(left) & np.isfinite(right)
                n = int(mask.sum())
                excluded += (int(inside.sum()) if roi else mask.size) - n
                valid += n
                if classes:
                    change = left != right
                    pairs, freq = np.unique(np.stack((left[mask], right[mask]), axis=1), axis=0, return_counts=True)
                    check(len(freq) <= 1024, '分类转移超过 1024 项，请使用连续值模式')
                    counts.update({(float(i), float(j)): int(k) for (i, j), k in zip(pairs, freq)})
                    check(len(counts) <= 1024, '分类转移超过 1024 项，请使用连续值模式')
                    increased += int((mask & change).sum())
                else:
                    delta = right - left
                    change = np.abs(delta) > req.tolerance
                    increased += int((mask & (delta > req.tolerance)).sum())
                    decreased += int((mask & (delta < -req.tolerance)).sum())
                    part = float(delta[mask].sum()) - correction
                    value = total + part
                    correction = (value - total) - part
                    total = value
                    check(math.isfinite(total), '有效像元差值溢出')
                if target:
                    for i, z in enumerate((left, right, change), 1):
                        out.write(np.where(mask, z, np.nan), i, window=win)
                # A common representative pixel for both previews, including sparse AOIs.
                if n:
                    yy, xx = np.nonzero(mask)
                    dest = ((yy+y)//scale, (xx+x)//scale)
                    thumbnails[0][dest] = left[mask]
                    thumbnails[1][dest] = right[mask]
        check(valid, '共同范围没有有效像元')
        current = {l.id:l.resource.version for l in repo.get_project(pid).layers}
        check(report['versions'].items() <= current.items(), '计算期间输入发生变化')
        changed = increased + decreased
        metrics = dict(valid=valid, excluded=excluded, changed=changed, changed_pct=100*changed/valid)
        if classes:
            report['transitions'] = [[i,j,n] for (i,j),n in sorted(counts.items())]
        else:
            metrics.update(mean_delta=total/valid, increased=increased, decreased=decreased)
        report.update(metrics=metrics, grid=dict(crs=str(a.crs), width=width, height=height,
            transform=list(a.transform)[:6], blocks=blocks, block_size=BLOCK, native=True))
        report['issues'].append('统计逐像元读取原始网格，缩略图只展示代表像元，不参与统计')
        l, r = thumbnails
        ok = np.isfinite(l)
        plus = ok & ((l != r) if classes else (r-l > req.tolerance))
        minus = np.zeros_like(ok) if classes else ok & (l-r > req.tolerance)
        report['images'] = pictures(l, r, ok, plus, minus)
        return report


def write_archive(repo, pid, req, report, polygon, stream):
    def table(rows):
        text = io.StringIO()
        csv.writer(text).writerows(rows)
        return text.getvalue().encode('utf-8-sig')

    with TemporaryDirectory() as directory, zipfile.ZipFile(stream, 'w', allowZip64=True) as archive:
        path = Path(directory)/'comparison.tif'
        scan(repo, pid, req, report, polygon, path)
        report.pop('images')
        digest = hashlib.sha256()
        with path.open('rb') as src, archive.open(path.name, 'w', force_zip64=True) as dst:
            while chunk := src.read(1024*1024):
                digest.update(chunk)
                dst.write(chunk)
        sums = [digest.hexdigest()+'  '+path.name]
        files = {'study.json':json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2).encode(),
                 'statistics.csv':table([report['metrics'].keys(), report['metrics'].values()]),
                 'methods.md':('同一原始网格逐块读取，无重采样。应用波段比例和偏移，排除任一期无效值。'
                               '面选区按像元中心判断。comparison.tif 三波段依次是 A、B、变化标记，范围外为 NaN。'
                               '连续值按绝对差严格大于容差判变化，分类按编码不等判变化。参数与版本见 study.json。').encode()}
        if 'transitions' in report:
            files['transitions.csv'] = table([['from','to','cells'], *report['transitions']])
        for name, content in files.items():
            archive.writestr(name, content)
            sums.append(hashlib.sha256(content).hexdigest()+'  '+name)
        archive.writestr('SHA256SUMS', '\n'.join(sums)+'\n')
    stream.seek(0)
