"""Pixel transforms for image enhancement and categorical smoothing."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def percentile_stretch(samples, tail_percent):
    """Map the selected quantiles to digital levels 0 and 255."""
    if not samples.size:
        return samples, {"lower": None, "upper": None}
    lower, upper = np.percentile(samples, [tail_percent, 100 - tail_percent])
    if lower == upper:
        # A flat quantile interval can occur in a mostly uniform band.
        lower, upper = samples.min(), samples.max()
    if lower == upper:
        levels = np.zeros(samples.shape)
    else:
        clipped = np.clip(samples, lower, upper)
        levels = np.rint(255 * ((clipped - lower) / (upper - lower)))
    return levels, {"lower": float(lower), "upper": float(upper)}


def histogram_equalize(samples):
    """Use the exact empirical CDF, including ties, over one band."""
    unique, inverse, counts = np.unique(samples, return_inverse=True, return_counts=True)
    if unique.size < 2:
        return np.zeros(samples.shape), {"distinct_levels": int(unique.size)}
    cdf = np.cumsum(counts) - counts[0]
    levels = np.rint(255 * cdf / cdf[-1])
    return levels[inverse], {"distinct_levels": int(unique.size)}


def majority_filter(values, valid, size):
    """Replace a valid center only when one label has over half the valid votes."""
    samples = values[valid]
    with np.errstate(over="ignore"):
        if not np.all((samples == np.trunc(samples)) & (samples == samples.astype("float32").astype("float64"))):
            raise ValueError("分类波段须使用能由 Float32 精确保存的整数类别编号")
    before = np.where(valid, values, np.nan).astype("float32")
    result = before.copy()
    padding = size // 2
    windows = sliding_window_view(np.pad(before, padding, constant_values=np.nan), (size, size))
    # Limit the sorted scratch array even for wide rasters. All votes use the original image.
    height, width = values.shape
    for y in range(0, height, 128):
        for x in range(0, width, 128):
            tile = np.s_[y:y + 128, x:x + 128]
            neighborhoods = windows[tile].reshape(*result[tile].shape, size * size)
            votes = np.isfinite(neighborhoods).sum(axis=-1)
            # A strict majority must occupy the middle rank. NaNs sort last.
            ordered = np.sort(neighborhoods, axis=-1)
            candidate = np.take_along_axis(ordered, (votes // 2)[..., None], axis=-1)
            matches = (ordered == candidate).sum(axis=-1)
            replace = valid[tile] & (2 * matches > votes)
            np.copyto(result[tile], candidate[..., 0], where=replace)
    return result, int(np.count_nonzero(valid & (result != before)))
