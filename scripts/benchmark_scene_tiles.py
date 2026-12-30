"""Measure one low-zoom DEM tile on synthetic raw and pyramidal rasters."""
from io import BytesIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_bounds

from app.imagery_tiles import render
from app.large_rasters import ManagedRasterFile
from app.scene_cache import build
from app.workspace_models import RasterDisplay


def handle(path):
    return ManagedRasterFile(path, path.stat().st_size, "EPSG:4326")


def benchmark(directory):
    source = directory / "gb.tif"
    dest = directory / "gb.cog.tif"
    size = 16000
    with rasterio.open(
        source, "w", driver="GTiff", width=size, height=size, count=1,
        dtype="float32", crs="EPSG:4326", transform=from_bounds(-2, -2, 2, 2, size, size),
    ) as dataset:
        x = np.arange(size) / 300
        for row in range(0, size, 100):
            y = np.arange(row, row + 100)[:, None] / 300
            z = 500 + 200 * np.sin(x) + 180 * np.cos(y) + 50 * np.cos(x + y)
            dataset.write(z.astype("float32"), 1, window=((row, row + 100), (0, size)))

    start = perf_counter()
    if not build(handle(source), dest):
        raise RuntimeError("COG build failed")
    print("Build seconds", perf_counter() - start)
    with rasterio.open(dest) as dataset:
        print("Overviews", dataset.overviews(1))
    layer = SimpleNamespace(role="dem", provenance={})
    display = RasterDisplay(stretch="manual", minimum=0, maximum=1000, palette="terrain")
    for path in (source, dest):
        times = []
        for _ in range(6):
            start = perf_counter()
            png = render(handle(path), layer, display, "bench", (7, 64, 63))
            times.append(round(1000 * (perf_counter() - start), 1))
            if not np.array(Image.open(BytesIO(png)))[:, :, 3].max():
                raise RuntimeError("Empty tile")
        print(path.name, path.stat().st_size, times, "warm median ms", median(times[1:]))


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        benchmark(Path(tmp))
