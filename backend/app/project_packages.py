"""Self-contained layer snapshots; no host paths, live connections or task history."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
from typing import BinaryIO, Literal
from uuid import UUID, uuid4
import zipfile
import zlib

from pydantic import Field, ValidationError, field_validator

from .data import MAX_DATASET_BYTES, describe_collection
from .json_values import validate_web_json_numbers
from .large_rasters import MAX_UPLOAD_BYTES, checked_managed_tiff
from .registry import ToolError
from . import model_research_package as model_research
from .research_package import WaterRecipe, recovered_model, validate_recipe, water_source
from .source_support import SourceError
from .resource_models import RasterDescriptor
from .schemas import DatasetDescriptor, StrictModel
from .workspace_models import MapWorkspace, LayerRecord, LayerStyle, MapView, ProjectCreate, ProjectRecord, ResourceRef
from .portable_maps import History, export_history, import_history
from .workspace_store import canonical, now, spatial_artifact, version

MAX_PACKAGE_BYTES = 2 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
CHUNK_BYTES = 256 * 1024


class PackageResource(StrictModel):
    key: str = Field(pattern=r'^r[0-9]{3}$')
    kind: Literal['vector', 'raster', 'wms']
    name: str = Field(min_length=1, max_length=200)
    origin: ResourceRef
    path: str
    byte_size: int = Field(ge=0, le=MAX_UPLOAD_BYTES, strict=True)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    descriptor: dict


class PackageLayer(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    visible: bool = Field(strict=True)
    style: LayerStyle
    resource_key: str = Field(pattern=r'^r[0-9]{3}$')

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        return ProjectCreate.nonblank(value)


class PackageProject(ProjectCreate):
    workspace: MapWorkspace | None = None
    view: MapView
    layers: list[PackageLayer] = Field(max_length=100)


class OriginProject(StrictModel):
    id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=1, strict=True)


class PackageManifest(StrictModel):
    map_history: History | None = None
    format: Literal['geospace-project']
    version: Literal['1.0.0', '1.1.0','1.2.0','1.3.0']
    scope: Literal['layer-snapshot']
    created_at: datetime
    origin_project: OriginProject
    project: PackageProject
    resources: list[PackageResource] = Field(max_length=100)


class ResearchManifest(PackageManifest):
    version: Literal['2.0.0','2.2.0']
    scope: Literal['water-research']
    recipe: WaterRecipe
    recipe_sha256: str = Field(pattern='^[0-9a-f]{64}$')


class ModelResearchManifest(PackageManifest):
    version: Literal['2.1.0','2.2.0']
    scope: Literal['model-research']
    recipe: model_research.ModelRecipe
    recipe_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


@dataclass
class ExportedPackage:
    stream: BinaryIO
    size: int
    name: str


def _raster(connection, store, identifier):
    row = connection.execute('SELECT descriptor,blob FROM raster_datasets WHERE id=?', (identifier,)).fetchone()
    if row:
        return RasterDescriptor.model_validate_json(row[0]), io.BytesIO(row[1])
    row = connection.execute('SELECT descriptor FROM managed_rasters WHERE id=?', (identifier,)).fetchone()
    if row is None:
        raise ToolError('工程图层的栅格资源缺失，无法保存完整工程包', 404)
    descriptor = RasterDescriptor.model_validate_json(row[0])
    UUID(descriptor.id)
    path = store.path.parent / 'rasters' / (descriptor.id + '.tif')
    if path.resolve().parent != (store.path.parent / 'rasters').resolve() or not path.is_file():
        raise ToolError('工程图层的原始TIFF文件缺失，无法保存完整工程包', 404)
    return descriptor, path.open('rb')


def _snapshot_resource(connection, store, ref):
    if ref.kind == 'wms':
        from .wms import WmsResource
        row = connection.execute('SELECT record FROM gis_wms_resources WHERE id=?', (ref.id,)).fetchone()
        if row is None:
            raise ToolError('工程WMS连接定义缺失', 404)
        descriptor = WmsResource.model_validate_json(row[0])
        if descriptor.version != ref.version:
            raise ToolError('工程WMS资源版本已变化', 409)
        return 'wms', descriptor, io.BytesIO(canonical(descriptor.model_dump(mode='json')).encode())
    if ref.kind == 'dataset':
        row = connection.execute('SELECT descriptor,geojson FROM datasets WHERE id=?', (ref.id,)).fetchone()
        if row is None:
            raise ToolError('工程图层的矢量资源缺失，无法保存完整工程包', 404)
        descriptor = DatasetDescriptor.model_validate_json(row[0])
        if descriptor.version != ref.version:
            raise ToolError('工程图层资源版本已变化，请刷新后保存工程包', 409)
        body = json.loads(row[1])
        fresh = describe_collection(descriptor.name, body)
        if fresh.version != descriptor.version:
            raise ToolError('工程矢量内容与版本不一致', 409)
        return 'vector', descriptor, io.BytesIO(canonical(body).encode())
    if ref.kind == 'raster':
        descriptor, source = _raster(connection, store, ref.id)
        if descriptor.version != ref.version:
            source.close()
            raise ToolError('工程图层资源版本已变化，请刷新后保存工程包', 409)
        return 'raster', descriptor, source
    row = connection.execute('SELECT body FROM artifacts WHERE id=?', (ref.id,)).fetchone()
    if row is None:
        raise ToolError('工程图层的分析成果缺失，无法保存完整工程包', 404)
    body = json.loads(row[0])
    if version(body) != ref.version:
        raise ToolError('工程分析成果版本不一致', 409)
    kind = spatial_artifact(body)
    if kind == 'raster':
        descriptor, source = _raster(connection, store, body['raster']['id'])
        if descriptor.version != body['raster']['version']:
            source.close()
            raise ToolError('栅格分析成果的像元版本不一致', 409)
        return kind, descriptor, source
    collection = body if body['type'] == 'FeatureCollection' else {'type':'FeatureCollection', 'features':[body]}
    descriptor = describe_collection('分析成果', collection)
    return kind, descriptor, io.BytesIO(canonical(collection).encode())


def export_package(repo, project_id, research_task=None, research_model=None, include_inputs=False, model_revision=None, input_digest=None):
    if research_model:
        from .model_builder.store import ModelRepository
        ModelRepository(repo)
    output = tempfile.TemporaryFile(mode='w+b')
    try:
        resources, layers, keys = [], [], {}
        total = 0
        with repo.store._connect() as connection:
            connection.execute('BEGIN')
            project = repo._project(connection, project_id)
            recipe, model_recipe = None, None
            if research_task:
                layer, recipe = water_source(repo, connection, project, research_task)
                # Only the exact source of the selected analysis belongs in this archive.
                project.name = '水体研究复算'
                project.layers = [layer.model_copy(update={'name':'研究源影像','style':LayerStyle(),'visible':True})]
                project.workspace = None
                project.view = MapView()
            elif research_model:
                layers_for_model, model_recipe = model_research.model_source(repo, connection, project, research_model, approved=include_inputs, revision=model_revision, input_digest=input_digest)
                project.name = '本地模型研究复算'
                project.layers = layers_for_model
                project.view, project.workspace = MapView(), None
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for layer in project.layers:
                    identity = (layer.resource.kind, layer.resource.id, layer.resource.version)
                    key = keys.get(identity)
                    if key is None:
                        index = len(resources)
                        key = 'r' + str(index).zfill(3)
                        keys[identity] = key
                        kind, descriptor, source = _snapshot_resource(connection, repo.store, layer.resource)
                        if model_recipe:
                            try:
                                if kind == 'wms':
                                    raise ToolError('研究包不支持在线图层。', 422)
                                descriptor = model_research.sanitized_descriptor(descriptor, kind, layer.name)
                                if kind == 'vector':
                                    model_research.check_portable_strings(json.load(source))
                                    source.seek(0)
                                else:
                                    from .raster_core import opened
                                    from .large_rasters import ManagedRasterFile
                                    blob = source.getvalue() if isinstance(source, io.BytesIO) else ManagedRasterFile(Path(source.name), descriptor.byte_size, descriptor.crs)
                                    with opened(blob, allow_large=True) as raster:
                                        model_research.check_raster_metadata(raster, descriptor)
                            except BaseException:
                                source.close()
                                raise
                        if recipe:
                            descriptor = descriptor.model_copy(update={
                                'name':'研究源影像',
                                'provenance':{'source_crs_override':descriptor.provenance.get('source_crs_override') is True},
                                'bands':[b.model_copy(update={'name':f'波段 {b.index}'}) for b in descriptor.bands]})
                        path = 'resources/' + str(index).zfill(3) + _suffix(kind)
                        digest, size = hashlib.sha256(), 0
                        with source, archive.open(path, 'w', force_zip64=True) as target:
                            while chunk := source.read(CHUNK_BYTES):
                                size += len(chunk)
                                total += len(chunk)
                                limit = MAX_MANIFEST_BYTES if kind == 'wms' else MAX_DATASET_BYTES if kind == 'vector' else MAX_UPLOAD_BYTES
                                if size > limit or total > MAX_PACKAGE_BYTES:
                                    raise ToolError('工程包资源超过大小预算，请分成较小工程后保存', 413)
                                target.write(chunk)
                                digest.update(chunk)
                        if kind != 'wms' and (size != descriptor.byte_size or descriptor.version != 'sha256:' + digest.hexdigest()):
                            raise ToolError('工程资源内容与描述不一致，无法保存完整工程包', 409)
                        resources.append(PackageResource(key=key, kind=kind, name=descriptor.name, origin=layer.resource,
                            path=path, byte_size=size, sha256=digest.hexdigest(), descriptor=descriptor.model_dump(mode='json')))
                    layers.append(PackageLayer(name=layer.name, visible=layer.visible, style=layer.style, resource_key=key))
                view = project.view.model_copy()
                if view.terrain_source not in ('auto', 'none'):
                    view.terrain_source = next((f'layer:{i}' for i, layer in enumerate(project.layers)
                                                if layer.id == view.terrain_source), 'auto')
                manifest = PackageManifest(format='geospace-project', version='1.2.0' if project.workspace else '1.1.0' if any(r.kind == 'wms' for r in resources) else '1.0.0', scope='layer-snapshot', created_at=now(),
                    origin_project=OriginProject(id=project.id, revision=project.revision),
                    project=PackageProject(name=project.name, view=view, layers=layers,
                        workspace=project.workspace.remap({l.id:f'layer:{i}' for i,l in enumerate(project.layers)}) if project.workspace else None), resources=resources)
                payload = manifest.model_dump(mode='json')
                payload.pop('map_history',None)
                if not recipe and not model_recipe:
                    history=export_history(connection,project)
                    if history:
                        payload.update(version='1.3.0',map_history=history)
                if not project.workspace:
                    payload['project'].pop('workspace')
                if recipe:
                    recipe.source_sha256 = resources[0].sha256
                    validate_recipe(recipe, resources[0])
                    payload.update(version='2.2.0',scope='water-research',recipe=recipe.model_dump(mode='json'))
                    payload['recipe_sha256'] = version(payload['recipe'])
                elif model_recipe:
                    model_research.validate_recipe(model_recipe, manifest, store=repo.store, populate=True)
                    spatial = any(o.mask_signature for o in model_recipe.reference_outputs)
                    # Version 2.1 readers reject unknown keys, even when their value is null.
                    content = model_recipe.model_dump(
                        mode='json',
                        exclude=None if spatial else {'reference_outputs': {'__all__': {'mask_signature'}}},
                    )
                    payload.update(version='2.2.0' if spatial else '2.1.0', scope='model-research', recipe=content)
                    payload['recipe_sha256'] = version(payload['recipe'])
                    model_research.check_portable_strings(payload)
                encoded = canonical(payload).encode()
                if len(encoded) > MAX_MANIFEST_BYTES:
                    raise ToolError('工程包清单超过2MiB，无法保存', 413)
                archive.writestr('manifest.json', encoded)
        size = output.tell()
        if size > MAX_PACKAGE_BYTES:
            raise ToolError('工程包超过2GiB，请分成较小工程后保存', 413)
        output.seek(0)
        return ExportedPackage(output, size, project.name)
    except BaseException:
        output.close()
        raise


def _suffix(kind):
    return {'vector': '.geojson', 'raster': '.tif', 'wms': '.wms.json'}[kind]


def _manifest(archive):
    members = archive.infolist()
    if len(members) > 101:
        raise ToolError('工程包包含过多文件', 413)
    names = [item.filename for item in members]
    if len(set(names)) != len(names) or 'manifest.json' not in names:
        raise ToolError('工程包清单缺失或包含重复成员', 422)
    for item in members:
        if item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ToolError('工程包压缩方式不支持', 422)
    entry = archive.getinfo('manifest.json')
    if entry.file_size > MAX_MANIFEST_BYTES:
        raise ToolError('工程包清单超过2MiB', 413)
    raw = archive.read(entry)
    value = json.loads(raw)
    validate_web_json_numbers(value)
    if isinstance(value, dict) and value.get('scope') == 'water-research':
        manifest = ResearchManifest.model_validate(value)
        if (manifest.version == '2.2.0') != bool(manifest.recipe.mask_signature):
            raise ToolError('研究包版本与掩膜核验信息不符。', 422)
        if (len(manifest.resources) != 1 or len(manifest.project.layers) != 1 or manifest.project.workspace
                or version(value['recipe']) != manifest.recipe_sha256):
            raise ToolError('研究包的参数校验失败或输入数量不正确', 422)
        validate_recipe(manifest.recipe, manifest.resources[0])
    elif isinstance(value, dict) and value.get('scope') == 'model-research':
        manifest = ModelResearchManifest.model_validate(value)
        if (manifest.version == '2.2.0') != any(o.mask_signature for o in manifest.recipe.reference_outputs):
            raise ToolError('模型研究包版本与掩膜核验信息不符。', 422)
        if version(value['recipe']) != manifest.recipe_sha256:
            raise ToolError('研究模型及参数校验失败。', 422)
        model_research.check_portable_strings(value)
        model_research.validate_recipe(manifest.recipe, manifest)
    else:
        manifest = PackageManifest.model_validate(value)
    if (manifest.map_history is not None)!=(manifest.version=='1.3.0'):
        raise ToolError('地图历史与工程包版本不一致',422)
    resources = {resource.key:resource for resource in manifest.resources}
    if len(resources) != len(manifest.resources):
        raise ToolError('工程包资源标识重复', 422)
    origins = {(r.origin.kind,r.origin.id,r.origin.version) for r in manifest.resources}
    if len(origins) != len(resources):
        raise ToolError('工程包重复声明同一来源资源', 422)
    used = {layer.resource_key for layer in manifest.project.layers}
    if used != set(resources):
        raise ToolError('工程包图层与资源引用不完整', 422)
    for resource in resources.values():
        expected = 'resources/' + resource.key[1:] + _suffix(resource.kind)
        if resource.path != expected:
            raise ToolError('工程包包含不支持的资源路径', 422)
        if resource.kind == 'vector' and resource.byte_size > MAX_DATASET_BYTES:
            raise ToolError('工程包矢量资源超过大小预算', 413)
        if resource.kind == 'wms' and (manifest.version == '1.0.0' or resource.byte_size > MAX_MANIFEST_BYTES):
            raise ToolError('WMS引用需要工程包1.1.0且小于2MiB', 422)
    if set(names) != {'manifest.json', *(resource.path for resource in resources.values())}:
        raise ToolError('工程包存在缺失或未声明的文件', 422)
    if sum(item.file_size for item in members) > MAX_PACKAGE_BYTES:
        raise ToolError('工程包展开后超过2GiB', 413)
    for resource in resources.values():
        if archive.getinfo(resource.path).file_size != resource.byte_size:
            raise ToolError('工程包资源大小与清单不一致', 422)
    return manifest


def _copy_member(archive, resource, target):
    digest, size = hashlib.sha256(), 0
    with archive.open(resource.path) as source, target.open('wb') as output:
        while chunk := source.read(CHUNK_BYTES):
            size += len(chunk)
            if size > resource.byte_size:
                raise ToolError('工程包资源超过声明大小', 422)
            digest.update(chunk)
            output.write(chunk)
    if size != resource.byte_size or digest.hexdigest() != resource.sha256:
        raise ToolError('工程包资源SHA-256或大小校验失败', 422)


def _validate_raster(path, resource):
    import rasterio
    from rasterio.warp import transform_bounds
    from .raster_core import MAX_BANDS
    descriptor = RasterDescriptor.model_validate(resource.descriptor)
    if descriptor.version != 'sha256:' + resource.sha256 or descriptor.byte_size != resource.byte_size:
        raise ToolError('工程包栅格版本与内容不一致', 422)
    checked_managed_tiff(path)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO', GDAL_CACHEMAX=16*1024*1024):
        with rasterio.open(path, driver='GTiff') as ds:
            effective_crs = rasterio.crs.CRS.from_user_input(descriptor.crs)
            if ds.crs and ds.crs != effective_crs and descriptor.provenance.get('source_crs_override') is not True:
                raise ToolError('工程包栅格CRS与文件声明不同，且未记录源CRS纠正', 422)
            if (descriptor.width,descriptor.height,descriptor.count) != (ds.width,ds.height,ds.count) or not 1 <= ds.count <= MAX_BANDS:
                raise ToolError('工程包栅格网格与文件不一致', 422)
            if len(descriptor.transform) != 6 or tuple(descriptor.transform) != tuple(ds.transform)[:6]:
                raise ToolError('工程包栅格变换与文件不一致', 422)
            bounds = transform_bounds(descriptor.crs, 'EPSG:4326', *ds.bounds, densify_pts=21)
            if not all(math.isfinite(x) for x in bounds) or any(not math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-10) for a,b in zip(bounds,descriptor.bounds)):
                raise ToolError('工程包栅格坐标系与范围不一致', 422)
            if not (-180 <= bounds[0] < bounds[2] <= 180 and -85 <= bounds[1] < bounds[3] <= 85):
                raise ToolError('工程包栅格超出支持的地图范围', 422)
            if len(descriptor.bands) != ds.count:
                raise ToolError('工程包栅格波段信息不完整', 422)
            for index, band in enumerate(descriptor.bands):
                nodata = ds.nodatavals[index]
                is_nan = nodata is not None and math.isnan(nodata)
                expected_nodata = None if is_nan else nodata
                if (band.index,band.dtype,band.scale,band.offset,band.unit,band.nodata,band.nodata_is_nan) != (index+1,ds.dtypes[index],ds.scales[index],ds.offsets[index],ds.units[index],expected_nodata,is_nan):
                    raise ToolError('工程包波段类型、NoData或标定与文件不一致', 422)
                if not -1 <= band.valid_count <= ds.width*ds.height:
                    raise ToolError('工程包波段有效像元统计不正确', 422)
    return descriptor


def _receipt(connection, request_key, fingerprint):
    row = connection.execute('SELECT fingerprint,receipt FROM gis_package_imports WHERE request_key=?', (request_key,)).fetchone()
    if row:
        if row[0] != fingerprint:
            raise ToolError('工程包重试标识已用于不同的包或工程名称', 409)
        return {**json.loads(row[1]), 'reused':True}


def import_package(repo, stream, archive_sha256, request_key, name=None):
    fingerprint = version({'archive_sha256':archive_sha256, 'name':name})
    with repo.store._connect() as connection:
        previous = _receipt(connection, request_key, fingerprint)
        if previous:
            return previous
    linked = []
    try:
        with tempfile.TemporaryDirectory(prefix='.package-import-', dir=repo.store.path.parent) as directory:
            prepared, wms_connections = {}, {}
            with zipfile.ZipFile(stream) as archive:
                if 'manifest.json' not in archive.namelist():
                    from . import arcgis_projects, qgis_projects
                    if qgis_projects.is_qgis_archive(archive):
                        return qgis_projects.import_qgis_archive(repo, archive, archive_sha256, request_key, name=name)
                    if arcgis_projects.is_arcgis_archive(archive):
                        return arcgis_projects.import_arcgis_archive(repo, archive, archive_sha256, request_key, name=name)
                manifest = _manifest(archive)
                if isinstance(manifest, ModelResearchManifest):
                    model_research.validate_recipe(manifest.recipe, manifest, store=repo.store)
                package_origin = {'sha256':archive_sha256, 'origin_project':manifest.origin_project.model_dump(mode='json')}
                for resource in manifest.resources:
                    path = Path(directory) / (resource.key + _suffix(resource.kind))
                    _copy_member(archive, resource, path)
                    if resource.kind == 'wms':
                        from urllib.parse import urlsplit
                        from .sources import checked_url
                        from .wms import WmsResource, WmsConnection, WmsLayer
                        body = json.loads(path.read_bytes())
                        validate_web_json_numbers(body)
                        descriptor = WmsResource.model_validate(body)
                        if canonical(body) != canonical(resource.descriptor):
                            raise ToolError('工程包WMS定义与清单不一致', 422)
                        # Validate syntax without DNS or current deployment policy.
                        # Connections restore inactive, so a disallowed/unreachable
                        # service never prevents local snapshots from opening.
                        try:
                            if descriptor.provenance.get('managed_geoserver') is True:
                                from .geoserver.models import endpoint as management_endpoint
                                if not descriptor.endpoint.endswith('/wms'):raise SourceError('invalid managed WMS endpoint')
                                management_endpoint(descriptor.endpoint[:-4],policy=False)
                            else:checked_url(descriptor.endpoint, endpoint=True, hosts={urlsplit(descriptor.endpoint).hostname})
                        except (SourceError,ToolError):
                            raise ToolError('工程包WMS地址必须是无凭据的公共HTTPS地址', 422) from None
                        definition = descriptor.model_dump(mode='json', exclude={'id','name','version','created_at','connection_id','provenance'})
                        if descriptor.version != 'sha256:' + version(definition):
                            raise ToolError('工程包WMS资源定义版本不一致', 422)
                        identity = (descriptor.connection_id, descriptor.endpoint, descriptor.wms_version)
                        if identity not in wms_connections:
                            if len(wms_connections) >= 20:
                                raise ToolError('工程包超过20个WMS连接', 413)
                            wms_connections[identity] = WmsConnection(id=str(uuid4()),project_id='pending',name='工程包WMS',endpoint=descriptor.endpoint,
                                version=descriptor.wms_version,created_at=now(),active=False,layers=[],managed=descriptor.provenance.get('managed_geoserver') is True)
                        linked_connection = wms_connections[identity]
                        selected = WmsLayer(name=descriptor.layer_name,title=descriptor.title,crs=descriptor.crs,styles=descriptor.styles,bounds=descriptor.bounds)
                        same = next((item for item in linked_connection.layers if item.name == selected.name), None)
                        if same is not None and same != selected:
                            raise ToolError('工程包WMS同名图层定义冲突', 422)
                        if same is None:
                            linked_connection.layers.append(selected)
                        descriptor = descriptor.model_copy(update={'id':str(uuid4()),'name':resource.name,'created_at':now(),'connection_id':linked_connection.id})
                        prepared[resource.key] = (resource, descriptor, None)
                    elif resource.kind == 'vector':
                        body = json.loads(path.read_bytes())
                        if isinstance(manifest, ModelResearchManifest):
                            model_research.check_portable_strings(body)
                        descriptor = describe_collection(resource.name, body)
                        old = DatasetDescriptor.model_validate(resource.descriptor)
                        if descriptor.version != old.version or descriptor.version != 'sha256:'+resource.sha256:
                            raise ToolError('工程包矢量内容与版本不一致', 422)
                        descriptor.source = old.source
                        descriptor.provenance = {**old.provenance, 'package_import':{**package_origin, 'origin':resource.origin.model_dump(mode='json')}}
                        prepared[resource.key] = (resource, descriptor, body)
                    else:
                        descriptor = _validate_raster(path, resource)
                        if isinstance(manifest, ModelResearchManifest):
                            import rasterio
                            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_VRT_ENABLE_PYTHON='NO'), rasterio.open(path,driver='GTiff') as ds:
                                model_research.check_raster_metadata(ds, descriptor)
                        descriptor = descriptor.model_copy(update={'id':str(uuid4()), 'created_at':now(), 'name':resource.name,
                            'provenance':{**descriptor.provenance, 'package_import':{**package_origin, 'origin':resource.origin.model_dump(mode='json')}}})
                        prepared[resource.key] = (resource, descriptor, path)
            refs = {key:ResourceRef(kind='dataset' if resource.kind == 'vector' else resource.kind,id=descriptor.id,version=descriptor.version)
                    for key,(resource,descriptor,_) in prepared.items()}
            project = ProjectRecord(id=str(uuid4()),name=ProjectCreate(name=name or manifest.project.name).name,
                created_at=now(),updated_at=now(),view=manifest.project.view)
            if isinstance(manifest, ResearchManifest):
                from .workspace_store import fit_first_layer
                fit_first_layer(project, prepared['r000'][1].bounds)
            if isinstance(manifest, ModelResearchManifest):
                from .workspace_store import fit_first_layer
                first = next(iter(prepared.values()))[1]
                bounds = getattr(first, 'bounds', None) or getattr(first, 'bbox', None)
                if bounds:
                    fit_first_layer(project, bounds)
            for layer in manifest.project.layers:
                resource, descriptor, content = prepared[layer.resource_key]
                if layer.style.classification is not None:
                    if resource.kind != 'vector':
                        raise ToolError('数值分级仅适用于矢量图层', 422)
                    from .vector_style import validate_classification
                    validate_classification(content, layer.style.classification)
                if layer.style.raster is not None:
                    if resource.kind != 'raster':
                        raise ToolError('矢量图层不能使用栅格样式', 422)
                    from .raster_display import validate_display
                    validate_display(layer.style.raster, descriptor.count)
                if layer.style.wms is not None:
                    if resource.kind != 'wms' or layer.style.wms.style and layer.style.wms.style not in descriptor.styles:
                        raise ToolError('工程包WMS样式不属于该服务图层', 422)
                project.layers.append(LayerRecord(id=str(uuid4()),project_id=project.id,created_at=now(),
                    name=layer.name,visible=layer.visible,style=layer.style,resource=refs[layer.resource_key]))
            if manifest.project.workspace:
                if manifest.version not in ('1.2.0','1.3.0'):
                    raise ToolError('多图面需要工程包 1.2.0',422)
                layers={f'layer:{i}':layer for i,layer in enumerate(manifest.project.layers)}
                for pane in manifest.project.workspace.panes:
                    for row in pane.layers:
                        style=row.style_override
                        if not style:
                            continue
                        resource,descriptor,content=prepared[layers[row.layer_id].resource_key]
                        if style.raster:
                            if resource.kind!='raster':
                                raise ToolError('图面样式与资源类型不匹配',422)
                            from .raster_display import validate_display
                            validate_display(style.raster,descriptor.count)
                        if style.classification:
                            if resource.kind!='vector':
                                raise ToolError('图面分级需要矢量资源',422)
                            from .vector_style import validate_classification
                            validate_classification(content,style.classification)
                        if style.wms and (resource.kind!='wms' or style.wms.style and style.wms.style not in descriptor.styles):
                            raise ToolError('图面 WMS 样式无效',422)
                project.workspace = manifest.project.workspace.remap({f'layer:{i}':l.id for i,l in enumerate(project.layers)})
            if project.view.terrain_source not in ('auto', 'none'):
                project.view.terrain_source = next((layer.id for i, layer in enumerate(project.layers)
                                                    if project.view.terrain_source == f'layer:{i}'), 'auto')
            journal=import_history(manifest.map_history,project,manifest,prepared) if manifest.map_history else None
            result = {'project':project.model_dump(mode='json'), 'summary':{'layers':len(project.layers),'resources':len(prepared)},
                'resource_map':[{'source':resource.origin.model_dump(mode='json'),'resource':refs[key].model_dump(mode='json')}
                                for key,(resource,_,_) in prepared.items()], 'reused':False}
            model = None
            if isinstance(manifest, ResearchManifest):
                from .model_builder.store import ModelRepository
                ModelRepository(repo)  # Ensure schema exists before the import transaction.
                model = recovered_model(project, manifest.recipe)
                result['project'] = project.model_dump(mode='json')
                result['summary']['research_model_id'] = model.id
                result['warnings'] = ['研究模型已绑定到新工程。请在地理建模中打开“研究复算 · MNDWI → Otsu”，检查后运行。']
            elif isinstance(manifest, ModelResearchManifest):
                from .model_builder.store import ModelRepository
                ModelRepository(repo)
                model = model_research.recovered_model(project, manifest.recipe, prepared, directory)
                result['summary']['research_model_id'] = model.id
                result['warnings'] = ['本地研究模型已绑定到新工程，尚未执行。请在地理建模中打开“'+model.graph.name+'”，核对输入与参数后手动运行。']
            if model is not None:
                from .model_builder.models import input_snapshot
                model.saved_inputs = input_snapshot(project, model.graph)
            external = sum(resource.kind == 'wms' for resource, _, _ in prepared.values())
            if external:
                result['summary']['external_resources'] = external
            with repo.store._connect() as connection:
                connection.execute('BEGIN IMMEDIATE')
                previous = _receipt(connection, request_key, fingerprint)
                if previous:
                    return previous
                root = repo.store.path.parent / 'rasters'
                root.mkdir(exist_ok=True)
                for linked_connection in wms_connections.values():
                    linked_connection.project_id = project.id
                    connection.execute('INSERT INTO gis_wms_connections VALUES (?,?,?)', (linked_connection.id,project.id,linked_connection.model_dump_json()))
                for resource, descriptor, content in prepared.values():
                    if resource.kind == 'wms':
                        connection.execute('INSERT INTO gis_wms_resources VALUES (?,?,?,?)',(descriptor.id,project.id,descriptor.connection_id,descriptor.model_dump_json()))
                    elif resource.kind == 'vector':
                        repo.store._save_dataset_in(connection, descriptor, content)
                    else:
                        target = root / (descriptor.id + '.tif')
                        os.link(content, target)
                        linked.append(target)
                        connection.execute('INSERT INTO managed_rasters VALUES (?,?,?)', (descriptor.id,descriptor.model_dump_json(),descriptor.created_at.isoformat()))
                connection.execute('INSERT INTO gis_projects VALUES (?,?)', (project.id,project.model_dump_json()))
                if journal:
                    from .map_commands import store as save_history
                    save_history(connection,project.id,journal)
                if model:
                    connection.execute('INSERT INTO gis_models VALUES (?,?,?)', (model.id,project.id,model.model_dump_json()))
                connection.execute('INSERT INTO gis_package_imports VALUES (?,?,?)', (request_key,fingerprint,canonical(result)))
            return result
    except model_research.ModelVersionError:
        for path in linked:
            path.unlink(missing_ok=True)
        raise
    except (zipfile.BadZipFile, zlib.error, ValueError, KeyError, TypeError, ValidationError) as error:
        for path in linked:
            path.unlink(missing_ok=True)
        raise ToolError('工程包无效：'+str(error).splitlines()[0][:180], 422) from None
    except BaseException:
        for path in linked:
            path.unlink(missing_ok=True)
        raise
