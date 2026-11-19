"""Local multispectral transforms on the source pixel grid."""
from typing import Annotated

import numpy as np
from pydantic import Field, field_validator
from scipy.spatial.distance import cdist

from .raster_core import band_values, describe, encode, opened
from .raster_tools import get, result
from .registry import Registration, SourceState, StagedResult
from .resource_models import RasterRef
from .schemas import GeoToolSpec, StrictModel


Band = Annotated[int, Field(strict=True, ge=1, le=16)]
BandList = Annotated[list[Band], Field(min_length=1, max_length=16)]


class ImageInput(StrictModel):
    source: RasterRef
    bands: BandList | None = Field(None, title="输入波段（按顺序）",
                                    description="波段从 1 开始，留空使用全部波段。")

    @field_validator("bands")
    @classmethod
    def unique_bands(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("输入波段不能重复")
        return value


class PCAInput(ImageInput):
    components: int = Field(1, strict=True, ge=1, le=16, title="输出主成分数")


class KMeansInput(ImageInput):
    classes: int = Field(5, strict=True, ge=2, le=16, title="类别数")
    max_iterations: int = Field(30, strict=True, ge=1, le=100, title="最大迭代次数")


def band_plan(data, descriptor):
    bands = data.bands or list(range(1, descriptor.count + 1))
    if max(bands) > descriptor.count:
        raise ValueError("所选波段超过影像波段数")
    if isinstance(data, PCAInput):
        if len(bands) < 2 or data.components > len(bands):
            raise ValueError("PCA 至少需要两个输入波段，输出主成分数不能超过输入波段数")
        names = [f"PC{index + 1}" for index in range(data.components)]
        return bands, names, "pca"
    if isinstance(data, KMeansInput):
        return bands, ["Class"], "classification"
    return bands, [descriptor.bands[index - 1].name for index in bands], "generic"


def preflight(data, sources):
    descriptor = sources["source"].descriptor
    selected, names, role = band_plan(data, descriptor)
    bands = []
    for number, name in enumerate(names):
        original = descriptor.bands[selected[number] - 1]
        bands.append(original.model_copy(update={
            "index": number + 1, "name": name, "dtype": "float32", "scale": 1.0,
            "offset": 0.0, "unit": original.unit if role == "generic" else None,
            "minimum": None, "maximum": None, "mean": None, "nodata": None, "nodata_is_nan": True,
        }))
    return SourceState(descriptor.model_copy(update={"bands": bands, "count": len(bands), "role": role}), fields_known=False)


def principal_components(pixels, count):
    if len(pixels) < 2:
        raise ValueError("PCA 至少需要两个共同有效像元")
    means = pixels.mean(axis=0)
    centered = pixels - means
    covariance = centered.T @ centered / (len(pixels) - 1)
    eigenvalues, axes = np.linalg.eigh(covariance)
    eigenvalues = np.maximum(eigenvalues[::-1], 0)
    if eigenvalues[0] == 0:
        raise ValueError("所选波段没有光谱变异，无法进行主成分分析")
    axes = axes[:, ::-1][:, :count].copy()
    pivots = np.argmax(np.abs(axes), axis=0)
    axes *= np.sign(axes[pivots, np.arange(count)])
    return centered @ axes, {
        "method": "covariance", "means": means.tolist(), "loadings": axes.T.tolist(),
        "eigenvalues": eigenvalues.tolist(),
        "explained_variance_ratio": (eigenvalues / eigenvalues.sum()).tolist(),
    }


def classify(pixels, classes, max_iterations):
    if len(pixels) < classes:
        raise ValueError("共同有效像元数少于类别数")
    rng = np.random.default_rng(0)
    training = pixels if len(pixels) <= 8192 else pixels[rng.choice(len(pixels), 8192, replace=False)]
    centers = [training[rng.integers(len(training))]]
    nearest = np.full(len(training), np.inf)
    for _ in range(1, classes):
        distances = cdist(training, centers[-1:], "sqeuclidean")[:, 0]
        np.minimum(nearest, distances, out=nearest)
        if nearest.max() == 0:
            raise ValueError("训练样本中的不同光谱数少于类别数，请降低类别数")
        centers.append(training[nearest.argmax()])
    centers = np.stack(centers)
    previous_labels = None
    for iteration in range(1, max_iterations + 1):
        labels = cdist(training, centers, "sqeuclidean").argmin(axis=1)
        if np.array_equal(previous_labels, labels):
            break
        previous_labels = labels
        for index in range(classes):
            members = training[labels == index]
            if len(members):
                centers[index] = members.mean(axis=0)
    centers = centers[np.lexsort(centers.T[::-1])]
    labels = np.empty(len(pixels), dtype="uint8")
    for start in range(0, len(pixels), 8192):
        chunk = pixels[start:start + 8192]
        labels[start:start + len(chunk)] = cdist(chunk, centers, "sqeuclidean").argmin(axis=1) + 1
    counts = np.bincount(labels, minlength=classes + 1)[1:]
    return labels[:, None], {
        "method": "kmeans", "training_count": len(training), "iterations": iteration,
        "seed": 0, "centers": centers.tolist(), "class_counts": counts.tolist(),
    }


def handler(data, store):
    parent, blob, provenance = get(data, store)
    selected, names, role = band_plan(data, parent)
    with opened(blob) as dataset:
        readings = [band_values(dataset, index) for index in selected]
        metadata = {"source_bands": selected, "calibrated_once": True}
        units = None
        if role == "generic":
            values = np.stack([values for values, _ in readings])
            valid = np.stack([mask for _, mask in readings])
            units = tuple(dataset.units[index - 1] or "" for index in selected)
            title = "波段组合"
        else:
            valid = np.logical_and.reduce([mask for _, mask in readings])
            pixels = np.column_stack([values[valid] for values, _ in readings])
            if isinstance(data, PCAInput):
                transformed, details = principal_components(pixels, data.components)
                title = "主成分"
            else:
                transformed, details = classify(pixels, data.classes, data.max_iterations)
                title = "光谱分类"
            values = np.zeros((len(names), dataset.height, dataset.width), dtype="float64")
            values[:, valid] = transformed.T
            metadata.update(details, valid_count=len(pixels))
        output = encode(values, valid, dataset.transform, dataset.crs, names, band_units=units)
    descriptor = describe(output, f"{title} / {parent.name}"[:200], role,
                          {"parents": [provenance], "operation": metadata})
    artifact, sources = result(descriptor, provenance, metadata)
    return StagedResult(artifact, sources, (descriptor, output))


def definitions():
    tools = (
        ("raster.band_subset", "Spectral band subset", "Extract and reorder calibrated bands.", ImageInput, 1),
        ("raster.pca", "Forward PCA rotation", "Covariance principal components of valid spectra.", PCAInput, 2),
        ("raster.kmeans", "K-Means classification", "Unsupervised spectral clusters, numbered from one.", KMeansInput, 1),
    )
    return tuple(Registration(
        GeoToolSpec(id=tool_id, name=name, description=description, version="1.0.0",
                    input_schema=model.model_json_schema(), output_kind="RasterResult", output_media_type="application/json"),
        model, handler, ("source",), preflight, reference_types={"source": "raster"},
        eligibility_context=lambda context, minimum=minimum: context.get("raster") is not None and context["raster"].count >= minimum,
    ) for tool_id, name, description, model, minimum in tools)
