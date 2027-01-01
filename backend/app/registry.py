"""Controlled registration couples version, contracts, output and handler.

Only application code can register handlers. Python scripts use one explicit
reviewed task capability; input cannot register handlers. All tools use dispatch().
"""

import platform

from dataclasses import dataclass, replace, field
from typing import Any
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4

from pydantic import BaseModel

from .data import describe_collection, query_collection
from .geometry import checked_collection
from .schemas import DataRef, GeoToolSpec, RunRecord


class ToolError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class SourceState:
    """Compile-only metadata; collection is present only for cheap exact results."""
    descriptor: Any
    collection: dict | None = None
    fields_known: bool = True

    def __iter__(self):
        return iter((self.descriptor, self.collection))


@dataclass(frozen=True)
class Registration:
    spec: GeoToolSpec
    model: type[BaseModel]
    handler: Callable
    reference_slots: tuple[str, ...]
    preflight: Callable | None = None
    eligibility: Callable | None = None
    feature_id: bool = False
    reference_types: dict[str,str] = field(default_factory=dict)
    eligibility_context: Callable | None = None
    reference_lists: tuple[str, ...] = ()
    provider: str = "python"
    raster_panel: Callable | None = None


def iter_references(registration,data):
    """Declared single and repeated resources; query values are never inferred refs."""
    for slot in registration.reference_slots:
        reference=getattr(data,slot,None)
        if reference is not None:yield slot,reference
    for slot in registration.reference_lists:
        for reference in getattr(data,slot,[]) or []:yield slot,reference


@dataclass
class StagedResult:
    artifact: dict
    sources: list
    raster: tuple | None = None
    assets: dict = field(default_factory=dict)

    def discard_output(self):
        if self.raster is not None:
            from .windowed_rasters import OutputFile
            if isinstance(self.raster[1], OutputFile):
                self.raster[1].discard()


def resolve_raster(store,reference):
    if reference.kind=='artifact':
        stored=store.get_artifact(reference.id)
        if stored is None: raise ToolError('artifact not found',404)
        if stored[0].get('type')!='RasterResult': raise ToolError('reference must be a RasterResult')
        id=stored[0]['raster']['id']
    elif reference.kind=='raster': id=reference.id
    else: raise ToolError('reference must be a raster or raster artifact')
    saved=store.get_raster(id)
    if saved is None: raise ToolError('raster not found',404)
    descriptor,blob=saved
    return descriptor,blob,{**reference.model_dump(),'version':descriptor.version,'raster_id':id}


def resolve_reference(store,reference,kind='geometry'):
    if kind=='resource':
        from .workspace_store import WorkspaceStore
        repo=getattr(store,'repository',None) or WorkspaceStore(store)
        info=repo.resource_info(reference,metadata_only=True)
        return info['descriptor'],None,reference.model_dump(mode='json')
    if kind=='connection':
        from .database.storage import get
        if reference.kind!='connection':raise ToolError('reference must be a database connection')
        record=get(store,reference.id,getattr(store,'project_id',None))
        return record,None,{'kind':'connection','id':record['id'],'version':record['version'],'provider':'postgis'}
    return resolve_raster(store,reference) if kind=='raster' else resolve_source(store,reference)


_REGISTRY: dict[str, Registration] = {}
INPUT_MODELS: dict[str, type[BaseModel]] = {}


def register_tool(spec, model, handler, reference_slots=(), *, preflight=None, eligibility=None, feature_id=False):
    if spec.id in _REGISTRY:
        raise ValueError("tool is already registered")
    _REGISTRY[spec.id] = Registration(spec, model, handler, reference_slots, preflight, eligibility, feature_id)
    INPUT_MODELS[spec.id] = model


def get_registration(tool_id: str):
    from .modules import bootstrap
    bootstrap()
    return _REGISTRY.get(tool_id)


def list_tools(store=None) -> list[GeoToolSpec]:
    from .modules import bootstrap
    from .extensions import disabled_extensions
    bootstrap()
    disabled = disabled_extensions(store)
    return [registration.spec for registration in _REGISTRY.values() if registration.spec.module_id not in disabled]


def get_tool(tool_id: str) -> GeoToolSpec | None:
    registration = get_registration(tool_id)
    return registration.spec if registration else None


def resolve_source(store, reference: DataRef):
    if reference.kind == "dataset":
        dataset = store.get_dataset(reference.id)
        if dataset is None:
            raise ToolError("dataset not found", 404)
        descriptor, collection = dataset
        provenance = {**reference.model_dump(), "version": descriptor.version}
        if descriptor.source is not None:
            provenance["origin"] = descriptor.source.model_dump(mode="json")
        elif descriptor.provenance:
            provenance["origin"] = descriptor.provenance
        return descriptor, collection, provenance
    artifact = store.get_artifact(reference.id)
    if artifact is None:
        raise ToolError("artifact not found", 404)
    body = artifact[0]
    if body.get("type") == "Feature":
        collection = {"type": "FeatureCollection", "features": [body]}
    elif body.get("type") == "FeatureCollection":
        collection = body
    else:
        raise ToolError("artifact must be a geometry Feature or FeatureCollection; DatasetSummary is not geometry")
    descriptor = describe_collection("Artifact " + reference.id, collection)
    # This descriptor is transient validation metadata, never a new dataset ID.
    return descriptor, collection, {**reference.model_dump(), "version": descriptor.version}


def dispatch(tool_id, raw_input, store, context, prompt=None, *, persist_failure=False, implementation_id=None, admitted=False):
    """One validated handler path shared by runs and workflows."""
    from shapely.errors import GEOSException
    from pyproj.exceptions import ProjError
    registration = get_registration(tool_id)
    if registration is None:
        raise ToolError("unknown tool_id", 404)
    if not admitted:
        from .extensions import require_tool
        require_tool(tool_id, store, implementation_id=implementation_id)
    data = registration.model.model_validate(raw_input)
    from .implementations import choose
    handler, selected_implementation = choose(tool_id, implementation_id, registration.handler, data)
    record = RunRecord(id=str(uuid4()), status="succeeded", tool_id=tool_id,
                       tool_version=registration.spec.version, implementation_id=selected_implementation, prompt=prompt,
                       created_at=datetime.now(timezone.utc), context=context, input=raw_input)
    staged = None
    try:
        # Capture resolved sources even if a later calculation fails.
        for slot,reference in iter_references(registration,data):
            origin=resolve_reference(store,reference,registration.reference_types.get(slot,'geometry'))[2]
            if getattr(reference,'version',None):
                actual=origin.get('version')
                if reference.kind=='artifact':
                    from .workspace_store import version
                    actual=version(store.get_artifact(reference.id)[0])
                if reference.version!=actual:
                    raise ToolError(f'{slot} resource version changed; refresh and run preflight again',409)
            record.sources.append(origin)
        if getattr(data,'dataset_id',None) is not None:
            record.sources.append(resolve_source(store,DataRef(kind='dataset',id=data.dataset_id))[2])
        result = handler(data, store)
        staged = result if isinstance(result,StagedResult) else StagedResult(*result)
        artifact, sources = staged.artifact, staged.sources
        record.sources = sources
        if not isinstance(artifact, dict) or artifact.get("type") not in registration.spec.output_kind.split("|"):
            raise ValueError("handler output type does not match the registered contract")
        artifact_id = str(uuid4())
        record.artifact_id = artifact_id
        if registration.feature_id and artifact["type"] == "Feature":
            artifact["id"] = artifact_id
        if artifact['type']=='RasterResult':
            raster_id=artifact.get('raster',{}).get('id')
            saved=staged.raster if staged.raster is not None else store.get_raster(raster_id)
            if staged.raster is not None:
                from .raster_core import describe as describe_raster
                verified=describe_raster(saved[1],saved[0].name,saved[0].role,saved[0].provenance)
                if verified.model_dump(exclude={'id','created_at'})!=saved[0].model_dump(exclude={'id','created_at'}):
                    raise ValueError('staged raster descriptor does not match its bytes')
            if saved is None or saved[0].id!=raster_id or saved[0].version!=artifact['raster'].get('version'):
                raise ValueError('RasterResult must reference an atomically saved raster')
            artifact['raster']=saved[0].model_dump(mode='json')
            preview_url = f'/v1/rasters/{raster_id}/preview.png'
            metadata = artifact.get('metadata', {})
            if saved[0].bands and all(b.valid_count == 0 for b in saved[0].bands):
                artifact.setdefault('metadata', {})['empty_result'] = True
                artifact.setdefault('warnings', []).append('结果为全 NoData，0 个有效像元。请检查除数、掩膜、网格范围和数据有效区。')
            if 'selected_band' in metadata:
                selected_band = metadata['selected_band']
                if type(selected_band) is not int or not 1 <= selected_band <= saved[0].count:
                    raise ValueError('invalid selected preview band')
                preview_url += f'?band={selected_band}'
            artifact['preview'] = {'url': preview_url, 'bounds': list(saved[0].bounds)}
            artifact['download_url']='/v1/rasters/'+raster_id+'/download.tif'
        allowed_assets={'map.svg':'image/svg+xml','map.png':'image/png','map.pdf':'application/pdf','map.jpg':'image/jpeg','map.tiff':'image/tiff','recipe.json':'application/json'}
        if sum(len(blob) for blob,media in staged.assets.values())>32*1024*1024:raise ValueError('artifact assets exceed 32 MiB')
        for name,(blob,media) in staged.assets.items():
            if name not in allowed_assets or media!=allowed_assets[name] or len(blob)>20*1024*1024:raise ValueError('invalid or oversized artifact asset')
        if artifact['type']=='MapLayout':
            primary='map.'+artifact.get('format','svg')
            if primary not in staged.assets:raise ValueError('map layout requires its declared generated asset')
            artifact['download_url']='/v1/artifacts/'+artifact_id+'/assets/'+primary
            artifact['downloads']={name:'/v1/artifacts/'+artifact_id+'/assets/'+name for name in staged.assets}
            if 'map.png' in staged.assets:artifact['preview_url']=artifact['downloads']['map.png']
        metadata = artifact.setdefault("metadata", {})
        metadata.update(tool_id=tool_id, tool_version=registration.spec.version, sources=sources, implementation_id=selected_implementation)
        if selected_implementation == 'python' and tool_id not in ('python.run', 'python.env'):
            metadata['engine_version'] = platform.python_version()
        import json
        from .data import MAX_DATASET_BYTES
        from .json_values import validate_web_json_numbers
        validate_web_json_numbers(artifact)
        encoded = json.dumps(artifact, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_DATASET_BYTES:
            raise ValueError("artifact exceeds the " + str(MAX_DATASET_BYTES) + " byte limit")
        # Validate full output after provenance metadata is attached, including
        # legacy point buffers that may become unrepresentable at tiny radii.
        if artifact["type"] == "FeatureCollection":
            artifact = checked_collection(artifact)
        elif artifact["type"] == "Feature":
            artifact = checked_collection({"type": "FeatureCollection", "features": [artifact]})["features"][0]
    except Exception as error:
        if staged is not None:
            staged.discard_output()
        if getattr(store, 'task_id', None) is not None:
            from .task_diagnostics import report_exception
            report_exception(error)
        controlled = isinstance(error, (ValueError, GEOSException, ProjError))
        message = str(error) if controlled else "tool execution failed (" + type(error).__name__ + ")"
        if not persist_failure:
            raise ToolError(message, getattr(error, "status_code", 422) if controlled else 500) from error
        record.status, record.artifact_id, record.error = "failed", None, message
        artifact = None
    # Storage failures are not disguised as geometry failures or retried with
    # a second write. A run and its artifact commit in one transaction.
    if record.status=='succeeded' and staged is not None and (staged.raster is not None or staged.assets):
        try:
            store.save_run(record, artifact, registration.spec.output_media_type,raster=staged.raster,assets=staged.assets)
        except BaseException:
            staged.discard_output()
            raise
    else:
        store.save_run(record, artifact, registration.spec.output_media_type)
    return record
