"""Optional interactive raster segmentation for GeoSpace."""
import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
import runpy
from typing import Annotated

import numpy as np
from PIL import Image
from pydantic import ConfigDict, Field, StrictBool, model_validator
from pyproj import Transformer
from rasterio import Affine
from rasterio.features import shapes
from rasterio.windows import Window
from rasterio.warp import transform_bounds
import shapely
from shapely.geometry import mapping, shape

from app.coordinates import transform as project_geometry
from app.data import describe_collection
from app.modules import ModuleDefinition
from app.raster_core import band_values, opened
from app.raster_tools import generated
from app.registry import Registration, SourceState, resolve_raster
from app.resource_models import RasterRef
from app.schemas import GeoModuleSpec, GeoToolSpec, StrictModel, ToolLocalization

ROOT = Path(__file__).resolve().parent
ENGINE = runpy.run_path(str(ROOT / "engine.py"))
VERSION = "0.1.0"
Pixel = Annotated[int, Field(strict=True, ge=0, le=1023)]
Band = Annotated[int, Field(strict=True, ge=1, le=16)]
Offset = Annotated[int, Field(strict=True, ge=0)]
Length = Annotated[int, Field(strict=True, ge=1, le=1024)]


class Patch(StrictModel):
    source: RasterRef
    bands: tuple[Band, Band, Band] | None = None
    window: tuple[Offset, Offset, Length, Length] | None = None

    def grid(self, descriptor):
        bands = self.bands or ((1, 2, 3) if descriptor.count >= 3 else (1, 1, 1))
        if max(bands) > descriptor.count:
            raise ValueError("波段超出影像范围")
        x, y, w, h = self.window or (0, 0, descriptor.width, descriptor.height)
        if max(w, h) > 1024 or x + w > descriptor.width or y + h > descriptor.height:
            raise ValueError("窗口必须在影像范围内，单边最多 1024 像素")
        return bands, Window(x, y, w, h)


class Segment(Patch):
    model_config = ConfigDict(json_schema_extra={"x-geospace-panel": "raster"})
    positive: list[tuple[Pixel, Pixel]] = Field(default_factory=list, max_length=32)
    negative: list[tuple[Pixel, Pixel]] = Field(default_factory=list, max_length=32)
    box: tuple[Pixel, Pixel, Pixel, Pixel] | None = None
    clip_box: StrictBool = True
    clicked_only: StrictBool = True
    candidate: int = Field(default=0, strict=True, ge=0, le=3)
    min_pixels: int = Field(default=16, strict=True, ge=1, le=1024 * 1024)
    preview_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_prompts(self):
        if not self.positive and not self.box:
            raise ValueError("请在目标上加一个正点或框选目标")
        if set(self.positive).intersection(self.negative):
            raise ValueError("同一像素不能同时设为正点和负点")
        if self.box:
            x1, y1, x2, y2 = self.box
            if x1 >= x2 or y1 >= y2:
                raise ValueError("请拖动绘制一个有效矩形")
            if self.clip_box and any(not (x1 <= x <= x2 and y1 <= y <= y2) for x, y in self.positive):
                raise ValueError("正点在框外，请调整矩形或关闭框内裁剪")
        return self

    def grid(self, descriptor):
        bands, window = super().grid(descriptor)
        corners = [self.box[2:]] if self.box else []
        if any(x >= window.width or y >= window.height for x, y in self.positive + self.negative + corners):
            raise ValueError("提示超出当前影像窗口")
        return bands, window


def read_rgb(ds, bands, window):
    channels = {}
    valid = np.ones((window.height, window.width), dtype=bool)
    for index in dict.fromkeys(bands):
        values, usable = band_values(ds, index, window=window)
        valid &= usable
        if not valid.any():
            raise ValueError("所选窗口和波段没有共同有效的像素")
        if ds.dtypes[index - 1] != "uint8" or ds.scales[index - 1] != 1 or ds.offsets[index - 1] != 0:
            low, high = np.percentile(values[usable], [2, 98])
            if low == high:
                low, high = values[usable].min(), values[usable].max()
            if high > low:
                values = (values - low) * (255 / (high - low))
        channels[index] = np.where(usable, values.clip(0, 255), 0).astype("uint8")
    rgb = np.stack([channels[index] for index in bands], axis=-1)
    rgb[~valid] = 0
    return rgb, valid


def png(array):
    buf = BytesIO()
    Image.fromarray(array).save(buf, format="PNG", compress_level=2)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def polygons(mask, transform, crs, metadata, provenance):
    project = Transformer.from_crs(crs, 4326, always_xy=True).transform
    features = []
    for raw, _ in shapes(mask.astype("uint8"), mask=mask, transform=transform, connectivity=4):
        if len(features) >= 10000:
            raise ValueError("区域数量过多，请增大最小像素数或缩小窗口")
        geometry = shapely.make_valid(shape(raw))
        parts = [g for g in shapely.get_parts(geometry) if g.geom_type == "Polygon" and g.area > 0]
        for part in parts:
            features.append({"type": "Feature", "geometry": mapping(project_geometry(project, part)),
                             "properties": {"region": len(features) + 1, "model": "SlimSAM",
                                            "candidate": metadata["candidate"]}})
    return {"type": "FeatureCollection", "features": features, "metadata": metadata}, [provenance]


def process(data, store, output):
    descriptor, blob, provenance = resolve_raster(store, data.source)
    bands, window = data.grid(descriptor)
    with opened(blob, allow_large=True) as ds:
        rgb, valid = read_rgb(ds, bands, window)
        if output == "image":
            return {"image": png(np.dstack((rgb, valid.astype("uint8") * 255)))}
        if any(not valid[y, x] for x, y in data.positive + data.negative):
            raise ValueError("提示位于无数据区域，请撤销后重新标记")
        mask, info = ENGINE["predict"](rgb, valid, data)
        identity = {"request": data.model_dump(mode="json", exclude={"preview_digest"}),
                    "version": descriptor.version, "model": ENGINE["REVISION"]}
        checksum = hashlib.sha256(json.dumps(identity, sort_keys=True).encode())
        checksum.update(mask.tobytes())
        checksum.update(valid.tobytes())
        digest = checksum.hexdigest()
        if data.preview_digest and data.preview_digest != digest:
            raise ValueError("分割与预览不一致，请重新预览再保存")
        if output == "preview":
            overlay = np.zeros((*mask.shape, 4), dtype="uint8")
            overlay[mask] = [25, 242, 196, 255]
            return {"overlay": png(overlay), **info,
                    "input": {**data.model_dump(mode="json"), "preview_digest": digest}}
        metadata = {**info, "model": "Xenova/slimsam-77-uniform", "revision": ENGINE["REVISION"],
                    "weights_sha256": {k: v[1] for k, v in ENGINE["setup"]["WEIGHTS"].items()},
                    "window": list(window.flatten()), "bands": list(bands), "preview_digest": digest,
                    "prompts": data.model_dump(mode="json", exclude={"source", "window", "bands", "preview_digest"})}
        transform = ds.window_transform(window)
        if output == "mask":
            return generated(mask.astype("uint8"), valid, ds, descriptor, provenance, "SlimSAM", "mask",
                             metadata, transform=transform)
        return polygons(mask, transform, ds.crs, metadata, provenance)


def panel(action, params, source, store):
    if action == "open":
        return {"html": (ROOT / "panel.html").read_text(encoding="utf-8")}
    model = Patch if action == "image" else Segment
    return process(model.model_validate({**params, "source": source}), store, action)


def registration(output):
    vector = output == "segment"
    name = "SlimSAM · 提取面图层" if vector else "SlimSAM · 生成掩膜"
    description = "在本机用正负点和矩形提示分割影像，预览候选后保存" + ("矢量面。" if vector else "二值栅格。")
    spec = GeoToolSpec(
        id=f"ai.slimsam.{output}", name=name, description=description, version=VERSION,
        input_schema=Segment.model_json_schema(), output_kind="FeatureCollection" if vector else "RasterResult",
        output_media_type="application/geo+json" if vector else "application/json",
        localizations={"zh-CN": ToolLocalization(name=name, description=description,
                                                 aliases=["影像分割", "AI", "SAM", "交互式提取"])},
    )

    def preflight(data, sources):
        desc = sources["source"].descriptor
        _, window = data.grid(desc)
        if vector:
            empty = describe_collection(name, {"type": "FeatureCollection", "features": []})
            return SourceState(empty.model_copy(update={"geometry_types": ["Polygon", "MultiPolygon"]}),
                               fields_known=False)
        transform = Affine(*desc.transform) @ Affine.translation(window.col_off, window.row_off)
        corners = [transform @ (x, y) for x in (0, window.width) for y in (0, window.height)]
        xs, ys = zip(*corners)
        bounds = transform_bounds(desc.crs, "EPSG:4326", min(xs), min(ys), max(xs), max(ys), densify_pts=21)
        band = desc.bands[0].model_copy(update={"name": "SlimSAM", "scale": 1., "offset": 0., "unit": None,
                                               "minimum": 0., "maximum": 1., "mean": None, "dtype": "float32",
                                               "nodata": None, "nodata_is_nan": True})
        return SourceState(desc.model_copy(update={"role": "mask", "count": 1, "bands": [band],
                           "width": window.width, "height": window.height, "bounds": bounds,
                           "transform": list(transform)[:6]}), fields_known=False)

    return Registration(spec, Segment, lambda data, store: process(data, store, output), ("source",),
                        preflight, reference_types={"source": "raster"}, raster_panel=panel,
                        eligibility_context=lambda ctx: ctx.get("raster") is not None)


def module_definition():
    tools = (registration("segment"), registration("mask"))
    return ModuleDefinition(GeoModuleSpec(
        id="ai.slimsam", name="SlimSAM 影像分割", version=VERSION, source="external",
        description="可选的本地 CPU 交互式分割工具", tool_ids=[tool.spec.id for tool in tools]), tools)
