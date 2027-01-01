"""Local multispectral transforms on the source pixel grid."""
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, field_validator
from scipy.spatial.distance import cdist

from . import windowed_rasters as tiled
from .image_enhancement import histogram_equalize, majority_filter, percentile_stretch
from .raster_core import area, band_values, describe, encode, opened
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


class EnhancementInput(ImageInput):
    """Select bands to enhance independently, in output order."""


class PercentStretchInput(EnhancementInput):
    tail_percent: float = Field(2, ge=0, lt=50, allow_inf_nan=False, title="每端裁剪百分比",
                                description="默认两端各裁剪 2%，填 0 使用最小值和最大值。")


class MajorityInput(StrictModel):
    source: RasterRef
    band: Band = Field(1, title="分类波段")
    window_size: Literal[3, 5, 7] = Field(3, title="方形窗口边长（像元）")


def band_plan(data, descriptor):
    bands = [data.band] if isinstance(data, MajorityInput) else data.bands or list(range(1, descriptor.count + 1))
    if max(bands) > descriptor.count:
        raise ValueError("所选波段超过影像波段数")
    if isinstance(data, PCAInput):
        if len(bands) < 2 or data.components > len(bands):
            raise ValueError("PCA 至少需要两个输入波段，输出主成分数不能超过输入波段数")
        names = [f"PC{index + 1}" for index in range(data.components)]
        return bands, names, "pca"
    if isinstance(data, KMeansInput):
        return bands, ["Class"], "classification"
    if isinstance(data, MajorityInput):
        return bands, [descriptor.bands[data.band - 1].name], ("mask" if descriptor.role == "mask" else "classification")
    role = "enhanced" if isinstance(data, EnhancementInput) else "generic"
    return bands, [descriptor.bands[index - 1].name for index in bands], role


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
    axes,details = axes_for(covariance,means,count)
    return centered @ axes, details


def axes_for(covariance,means,count):
    eigenvalues, axes = np.linalg.eigh(covariance)
    eigenvalues = np.maximum(eigenvalues[::-1], 0)
    if eigenvalues[0] == 0:
        raise ValueError("所选波段没有光谱变异，无法进行主成分分析")
    axes = axes[:, ::-1][:, :count].copy()
    pivots = np.argmax(np.abs(axes), axis=0)
    axes *= np.sign(axes[pivots, np.arange(count)])
    return axes, {
        "method": "covariance", "means": means.tolist(), "loadings": axes.T.tolist(),
        "eigenvalues": eigenvalues.tolist(),
        "explained_variance_ratio": (eigenvalues / eigenvalues.sum()).tolist(),
    }


def classify(pixels, classes, max_iterations, *, training_only=False, rng=None):
    if len(pixels) < classes:
        raise ValueError("共同有效像元数少于类别数")
    if rng is None: rng = np.random.default_rng(0)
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
    if training_only:
        return centers, len(training), iteration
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
    with opened(blob,allow_large=True) as dataset:
        if tiled.needs_windows(parent):
            return large_image(data,store,dataset,parent,provenance,selected,names,role)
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
    return stage_image(output, title, parent, role, provenance, metadata)


def stage_image(output, title, parent, role, provenance, metadata):
    descriptor = describe(output, f"{title} / {parent.name}"[:200], role,
                          {"parents": [provenance], "operation": metadata})
    artifact, sources = result(descriptor, provenance, metadata)
    return StagedResult(artifact, sources, (descriptor, output))


def enhance(data, store):
    parent, blob, provenance = get(data, store)
    selected, names, role = band_plan(data, parent)
    stretch = isinstance(data, PercentStretchInput)
    title = "线性百分比拉伸" if stretch else "直方图均衡化"
    metadata = {"operation": "percent_stretch" if stretch else "histogram_equalization",
                "source_bands": selected, "calibrated_once": True, "bands": []}
    if stretch:
        metadata["tail_percent"] = data.tail_percent
    with opened(blob,allow_large=True) as dataset:
        if tiled.needs_windows(parent):
            return large_enhancement(data,store,dataset,parent,provenance,selected,names,role,metadata,title)
        shape = (len(selected), dataset.height, dataset.width)
        output = np.zeros(shape, dtype="float32")
        masks = np.empty(shape, dtype=bool)
        for i, band in enumerate(selected):
            values, valid = band_values(dataset, band)
            samples = values[valid]
            levels, details = percentile_stretch(samples, data.tail_percent) if stretch else histogram_equalize(samples)
            masks[i] = valid
            output[i, valid] = levels
            metadata["bands"].append({"source_band": band, "valid_count": int(samples.size), **details})
        encoded = encode(output, masks, dataset.transform, dataset.crs, names)
    return stage_image(encoded, title, parent, role, provenance, metadata)


def smooth_classes(data, store):
    parent, blob, provenance = get(data, store)
    selected, names, _ = band_plan(data, parent)
    with opened(blob,allow_large=True) as dataset:
        large=tiled.needs_windows(parent)
        if large:
            output=tiled.scratch(store,dataset.shape,'float32')
            valid=tiled.scratch(store,dataset.shape,bool)
            groups={}
            changed=0
            for win in tiled.windows(dataset.width,dataset.height):
                outer,core=tiled.padded(dataset,win,data.window_size//2)
                x,v=band_values(dataset,data.band,window=outer)
                y=majority_filter(x,v,data.window_size)[0][core]
                changed+=int(np.count_nonzero(v[core] & (x[core]!=y)))
                output[win.toslices()],valid[win.toslices()]=y,v[core]
                if groups is not None:
                    codes=np.unique(y[v[core]])
                    if len(codes)>32 or len(set(groups).union(codes))>32:
                        groups=None
                    else:tiled.classify_area(groups,y,v[core],win,dataset.transform,dataset.crs)
            unique_vals=np.array(sorted(groups)) if groups is not None else np.arange(33)
        else:
            values, valid = band_values(dataset, data.band)
            output, changed = majority_filter(values, valid, data.window_size)
            valid_vals = output[valid]
            unique_vals = np.unique(valid_vals) if valid_vals.size else np.array([])
        is_binary = parent.role == "mask" or (unique_vals.size > 0 and set(unique_vals.tolist()) <= {0.0, 1.0})
        role = "mask" if is_binary else "classification"
        metadata = {"operation": "class_majority", "source_bands": selected, "window_size": data.window_size,
                    "changed_count": changed, "valid_count": int(valid.sum()), "calibrated_once": True}
        if role == "mask":
            if large:
                selected_mask=tiled.scratch(store,dataset.shape,bool)
                for win in tiled.windows(dataset.width,dataset.height):
                    sl=win.toslices()
                    selected_mask[sl]=valid[sl] & (output[sl]!=0)
            else:
                selected_mask = valid & (output != 0)
            sel_area_m2, area_method = area(selected_mask, dataset.transform, dataset.crs)
            val_area_m2, _ = area(valid, dataset.transform, dataset.crs)
            sel_count = int(selected_mask.sum())
            val_count = int(valid.sum())
            sel_km2 = (sel_area_m2 / 1e6) if sel_area_m2 is not None else None
            val_km2 = (val_area_m2 / 1e6) if val_area_m2 is not None else None
            bg_km2 = ((val_area_m2 - sel_area_m2) / 1e6) if (val_area_m2 is not None and sel_area_m2 is not None) else None
            metadata.update(
                selected_count=sel_count,
                selected_fraction=(sel_count / val_count) if val_count else 0.0,
                area_m2=sel_area_m2,
                area_km2=sel_km2,
                valid_area_m2=val_area_m2,
                valid_area_km2=val_km2,
                area_method=area_method,
                output_semantics="binary mask: 1 selected after majority filter, 0 unselected within valid source pixels",
                report={
                    "columns": ["category", "label", "pixel_count", "area_km2", "share_pct"],
                    "rows": [
                        {"category": 1, "label": "目标提取区 (1)", "pixel_count": sel_count, "area_km2": sel_km2, "share_pct": (100.0 * sel_count / val_count) if val_count else 0.0},
                        {"category": 0, "label": "背景非目标 (0)", "pixel_count": val_count - sel_count, "area_km2": bg_km2, "share_pct": (100.0 * (val_count - sel_count) / val_count) if val_count else 0.0},
                    ],
                    "metadata": {"notes": f"{data.window_size}×{data.window_size} 多数滤波（变更 {changed} 像元），保留二值掩膜语义与 NoData。"},
                },
            )
        elif 0 < unique_vals.size <= 32:
            if large:
                uniq_ints,counts=unique_vals,np.array([groups[k].count for k in unique_vals])
            else:
                rounded = np.rint(np.where(valid, output, 0)).astype("int64")
                uniq_ints, counts = np.unique(rounded[valid], return_counts=True)
            rows = []
            area_method = None
            val_count = int(valid.sum())
            for cls_val, cnt in zip(uniq_ints.tolist(), counts.tolist()):
                cls_area_m2, area_method = (groups[cls_val].area,groups[cls_val].method) if large else area(valid & (rounded == cls_val), dataset.transform, dataset.crs)
                cls_km2 = (cls_area_m2 / 1e6) if cls_area_m2 is not None else None
                rows.append({
                    "class_value": int(cls_val),
                    "pixel_count": int(cnt),
                    "area_km2": cls_km2,
                    "share_pct": (100.0 * int(cnt) / val_count) if val_count else 0.0,
                })
            metadata.update(
                area_method=area_method,
                report={
                    "columns": ["class_value", "pixel_count", "area_km2", "share_pct"],
                    "rows": rows,
                    "metadata": {"notes": f"{data.window_size}×{data.window_size} 多数滤波（变更 {changed} 像元），按离散类别汇总有效像元面积。"},
                },
            )
        if large:
            return tiled.from_grid(store,dataset,provenance,'分类多数滤波 / '+parent.name,role,metadata,output,valid,names=names)
        from .raster_core import analysis_tags
        encoded = encode(output, valid, dataset.transform, dataset.crs, names, tags=analysis_tags(metadata))
    return stage_image(encoded, "分类多数滤波", parent, role, provenance, metadata)


def definitions():
    tools = (
        ("raster.band_subset", "Spectral band subset", "Extract and reorder calibrated bands.", ImageInput, handler, 1),
        ("raster.pca", "Forward PCA rotation", "Covariance principal components of valid spectra.", PCAInput, handler, 2),
        ("raster.kmeans", "K-Means classification", "Unsupervised spectral clusters, numbered from one.", KMeansInput, handler, 1),
        ("raster.percent_stretch", "Linear percent stretch", "Stretch each selected band to levels 0–255.", PercentStretchInput, enhance, 1),
        ("raster.histogram_equalization", "Histogram equalization", "Equalize the valid pixels of each selected band.", EnhancementInput, enhance, 1),
        ("raster.class_majority", "Classification majority filter", "Replace a class only with a strict local majority.", MajorityInput, smooth_classes, 1),
    )
    return tuple(Registration(
        GeoToolSpec(id=tool_id, name=name, description=description, version="1.0.0",
                    input_schema=model.model_json_schema(), output_kind="RasterResult", output_media_type="application/json"),
        model, execute, ("source",), preflight, reference_types={"source": "raster"},
        eligibility_context=lambda context, minimum=minimum: context.get("raster") is not None and context["raster"].count >= minimum,
    ) for tool_id, name, description, model, execute, minimum in tools)


def large_image(data,store,ds,parent,source,bands,names,role):
    """Two global passes. Training order is global row-major, not tile order."""
    from rasterio.windows import Window
    meta=dict(source_bands=bands,calibrated_once=True)
    units=None
    def readings():
        step=65536
        rows=max(1,step//ds.width)
        for row in range(0,ds.height,rows):
            for col in range(0,ds.width,step):
                win=Window(col,row,min(step,ds.width-col),min(rows,ds.height-row))
                samples=[band_values(ds,i,window=win) for i in bands]
                x=np.stack([s[0] for s in samples])
                good=np.stack([s[1] for s in samples])
                yield win,x,good

    if role=='generic':
        title='波段组合'
        units=[ds.units[b-1] or '' for b in bands]
        blocks=readings()
    else:
        def pixels():
            for win,x,m in readings():
                ok=m.all(axis=0)
                yield win,x[:,ok].T,ok
        n=0
        if isinstance(data,PCAInput):
            title='主成分'
            means=np.zeros(len(bands))
            scatter=np.zeros((len(bands),len(bands)))
            for _,x,_ in pixels():
                if not len(x):continue
                local=x.mean(axis=0)
                centered=x-local
                delta=local-means
                scatter+=centered.T@centered+np.outer(delta,delta)*(n*len(x)/(n+len(x)))
                means+=delta*(len(x)/(n+len(x)))
                n+=len(x)
            if n<2:raise ValueError('PCA 至少需要两个共同有效像元')
            axes,details=axes_for(scatter/(n-1),means,data.components)
            meta.update(details)
            def transform(x):
                return (x-means)@axes
        else:
            title='光谱分类'
            # Keep the same seeded training subset used by small rasters.
            n=sum(len(x) for _,x,_ in pixels())
            rng=np.random.default_rng(0)
            indexes=np.arange(n) if n<=8192 else rng.choice(n,8192,replace=False)
            training=np.empty((len(indexes),len(bands)))
            offset=0
            for _,x,_ in pixels():
                selected=(indexes>=offset)&(indexes<offset+len(x))
                training[selected]=x[indexes[selected]-offset]
                offset+=len(x)
            centers,samples,iterations=classify(training,data.classes,data.max_iterations,training_only=True,rng=rng)
            counts=np.zeros(data.classes,dtype='int64')
            meta.update(method='kmeans',training_count=samples,iterations=iterations,seed=0,centers=centers.tolist())
            def transform(x):
                labels=cdist(x,centers,'sqeuclidean').argmin(axis=1)+1
                counts[:]+=np.bincount(labels,minlength=data.classes+1)[1:]
                return labels[:,None]
        meta['valid_count']=n
        def forecast():
            for win,x,ok in pixels():
                out=np.zeros((len(names),win.height,win.width))
                if len(x):
                    out[:,ok]=transform(x).T
                yield win,out,ok
            if isinstance(data,KMeansInput):
                meta['class_counts']=counts.tolist()
        blocks=forecast()
    return tiled.output(store,title+' / '+parent.name,role,source,meta,ds.width,ds.height,ds.transform,
                        ds.crs,blocks,names=names,units=units)


def large_enhancement(data,store,ds,parent,source,bands,names,role,meta,title):
    """Apply exact global quantiles or empirical CDF, including tied levels."""
    stretch=isinstance(data,PercentStretchInput)
    plans=[]
    for band in bands:
        ordered=tiled.ordered_samples(store,ds,band)
        n=len(ordered)
        settings=dict(source_band=band,valid_count=n)
        if stretch:
            lo=hi=None
            if n:
                q=[data.tail_percent/100,1-data.tail_percent/100]
                lo,hi=np.quantile(ordered,q,overwrite_input=True).tolist()
                if lo==hi:lo,hi=float(ordered.min()),float(ordered.max())
            plans.append((lo,hi))
            settings.update(lower=lo,upper=hi)
        else:
            distinct=int(n>0)
            for start in range(1,n,262144):
                end=min(n,start+262144)
                distinct+=int((ordered[start:end]!=ordered[start-1:end-1]).sum())
            plans.append((ordered,int(ordered.searchsorted(ordered[0],side='right')) if n else 0))
            settings.update(distinct_levels=distinct)
        meta['bands'].append(settings)
        del ordered
    def blocks():
        for win in tiled.windows(ds.width,ds.height):
            out=np.zeros((len(bands),win.height,win.width),dtype='float32')
            valid=np.empty(out.shape,bool)
            for i,(band,(a,b)) in enumerate(zip(bands,plans)):
                x,v=band_values(ds,band,window=win)
                valid[i]=v
                if not v.any():continue
                if stretch:
                    if a!=b:out[i,v]=np.rint(255*((np.clip(x[v],a,b)-a)/(b-a)))
                elif b!=len(a):
                    out[i,v]=np.rint(255*(a.searchsorted(x[v],side='right')-b)/(len(a)-b))
            yield win,out,valid
    return tiled.output(store,title+' / '+parent.name,role,source,meta,ds.width,ds.height,
                        ds.transform,ds.crs,blocks(),names=names)
