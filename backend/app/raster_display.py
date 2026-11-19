"""Layer-local display only: bounded calibrated samples, transparent NoData, EPSG:3857."""
import math
import numpy as np
from affine import Affine
from rasterio.warp import reproject, transform_bounds, Resampling
from rasterio.transform import from_bounds
from .raster_core import opened, png

PALETTES = {
    "heat": ((0,0,0),(180,0,0),(255,200,0),(255,255,255)),
    "gray": ((0, 0, 0), (255, 255, 255)),
    "viridis": ((68, 1, 84), (59, 82, 139), (33, 145, 140), (94, 201, 98), (253, 231, 37)),
    "terrain": ((32, 102, 59), (141, 182, 93), (218, 201, 142), (144, 108, 79), (250, 250, 250)),
    "blue-red": ((33, 102, 172), (247, 247, 247), (178, 24, 43)),
}
MAX_PREVIEW_EDGE = 512


def validate_display(display, count):
    if display is None:
        return
    if display.mode == "rgb" and count < 3:
        raise ValueError("RGB display requires at least three source bands")
    indices = [display.band] if display.mode == "single" else [display.red, display.green, display.blue]
    if any(index > count for index in indices):
        raise ValueError("display band index exceeds actual source band count")


def stretch_values(values, valid, display, legend=None):
    selected = values[valid]
    if not selected.size:
        return np.zeros(values.shape, dtype="float64")
    if display.stretch == "manual":
        low, high = display.minimum, display.maximum
    elif display.stretch == "percentile":
        low, high = np.percentile(selected, [2, 98])
    else:
        low, high = selected.min(), selected.max()
    if legend is not None:
        legend.update(minimum=float(low), maximum=float(high), gamma=display.gamma,
                      colors=PALETTES[display.palette])
    if high == low:
        result = np.full(values.shape, 0.5, dtype="float64")
    else:
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            scale = max(abs(float(low)), abs(float(high)), 1.)
            result = np.clip((values / scale - low / scale) / (high / scale - low / scale), 0, 1)
    return np.where(valid, np.power(result, 1 / display.gamma), 0)


def palette_rgb(values, name):
    stops = np.asarray(PALETTES[name], dtype="float64")
    position = values * (len(stops) - 1)
    lower = np.minimum(position.astype("int32"), len(stops) - 2)
    fraction = position - lower
    colors = stops[lower] * (1 - fraction[..., None]) + stops[lower + 1] * fraction[..., None]
    return np.rint(colors).astype("uint8")


def rgba_samples(values, masks, display, legend=None):
    """Testable display mapping; calibration has already been applied to values."""
    valid = np.logical_and.reduce(masks)
    channels = [stretch_values(value, valid, display, legend if display.mode == "single" else None) for value in values]
    rgba = np.zeros((*valid.shape, 4), dtype="uint8")
    if display.mode == "rgb":
        rgba[:, :, :3] = np.rint(np.stack(channels, axis=-1) * 255).astype("uint8")
    else:
        rgba[:, :, :3] = palette_rgb(channels[0], display.palette)
    rgba[:, :, 3] = valid.astype("uint8") * 255
    rgba[~valid, :3] = 0
    return rgba


def render_preview(handle, descriptor, display, *, legend=None):
    """Never read the entire raster; at most 3 x 512 x 512 source samples."""
    validate_display(display, descriptor.count)
    with opened(handle, allow_large=True) as ds:
        validate_display(display, ds.count)
        indices = [display.band] if display.mode == "single" else [display.red, display.green, display.blue]
        ratio = ds.width / ds.height
        sample_width = max(1, min(ds.width, round(MAX_PREVIEW_EDGE * min(1, ratio))))
        sample_height = max(1, min(ds.height, round(MAX_PREVIEW_EDGE * min(1, 1 / ratio))))
        sampled_transform = ds.transform * Affine.scale(ds.width / sample_width, ds.height / sample_height)
        bounds = transform_bounds("EPSG:4326", "EPSG:3857", *descriptor.bounds, densify_pts=21)
        ratio = (bounds[2] - bounds[0]) / (bounds[3] - bounds[1])
        width = max(1, round(MAX_PREVIEW_EDGE * min(1, ratio)))
        height = max(1, round(MAX_PREVIEW_EDGE * min(1, 1 / ratio)))
        destination = from_bounds(*bounds, width, height)
        values, masks = [], []
        for index in indices:
            raw = ds.read(index, out_shape=(sample_height, sample_width), masked=True, resampling=Resampling.nearest).astype("float64")
            scale, offset = ds.scales[index - 1], ds.offsets[index - 1]
            if not math.isfinite(scale) or not math.isfinite(offset):
                raise ValueError("nonfinite source band calibration")
            with np.errstate(over="ignore", invalid="ignore"):
                calibrated = raw.data * scale + offset
            valid = ~np.ma.getmaskarray(raw) & np.isfinite(calibrated)
            warped = np.full((height, width), np.nan, dtype="float64")
            reproject(np.where(valid, calibrated, np.nan), warped,
                      src_transform=sampled_transform, src_crs=descriptor.crs, src_nodata=np.nan,
                      dst_transform=destination, dst_crs="EPSG:3857", dst_nodata=np.nan,
                      resampling=Resampling.nearest, num_threads=1)
            values.append(warped)
            masks.append(np.isfinite(warped))
        return png(rgba_samples(values, masks, display, legend))
