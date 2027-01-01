"""Runnable GIS tools, restricted GeoJSON ingestion and persistent local records."""

import json
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .data import MAX_DATASET_BYTES, describe_collection
from .jev import JevUnavailable, api_key, choose_tool
from .registry import ToolError, dispatch, list_tools, get_registration
from .modules import bootstrap, list_modules
from .schemas import DatasetDescriptor, DatasetUpload, GeoToolSpec, RunRecord, RunRequest, ToolDecision, ToolRouteRequest, WorkflowRecord, WorkflowRequest
from .store import Store, get_store
from .schemas import SourceCreate, SourceImport, SourceRecord
from .sources import OnlineSources, SourceError, get_online_sources
from .workflows import MAX_WORKFLOW_BYTES, compile_workflow, execute_workflow

bootstrap()

from .task_runtime import runner_for, stop_all
from .workspace_api import router as workspace_router, tool_validation_response


@asynccontextmanager
async def lifespan(_app):
    # Resume persisted work even if no client opens the project after startup.
    store = _app.dependency_overrides.get(get_store, get_store)()
    with store._connect() as connection:
        for table in ('gis_tasks','gis_model_runs','gis_pipeline_runs'):
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                if connection.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone():
                    runner_for(store)
                    break
    try:
        yield
    finally:
        stop_all()


from .service_contract import SERVICE_VERSION
app = FastAPI(title="Cross-platform GIS Agent", version=SERVICE_VERSION, lifespan=lifespan)
from .extension_api import router as extension_router
app.include_router(extension_router)


@app.middleware('http')
async def extension_admission(request: Request, call_next):
    from .extensions import request_extension, require_extension
    identifier = request_extension(request.method, request.url.path)
    if identifier:
        provider = app.dependency_overrides.get(get_store, get_store)
        from starlette.concurrency import run_in_threadpool
        try:
            await run_in_threadpool(require_extension, identifier, provider())
            if request.url.path.endswith('/publish-postgis'):
                await run_in_threadpool(require_extension, 'data.postgis', provider())
        except ToolError as error:
            return JSONResponse({'detail': str(error)}, status_code=error.status_code)
    return await call_next(request)


app.include_router(workspace_router)
from .project_library import router as project_library_router
app.include_router(project_library_router)
from .desktop_session_api import router as desktop_session_router
app.include_router(desktop_session_router)
from .map_link_api import router as map_link_router
app.include_router(map_link_router)
from .assistant_results_api import router as assistant_results_router
app.include_router(assistant_results_router)
from .project_package_api import router as project_package_router
app.include_router(project_package_router)
from .project_sources import router as project_sources_router
from .project_references import router as project_references_router
from .layer_resource_api import router as layer_resource_router
app.include_router(layer_resource_router)
from .project_stac_api import router as project_stac_router
app.include_router(project_stac_router)
from .earthengine.api import router as earthengine_router
app.include_router(earthengine_router)
from .wms_api import router as wms_router
app.include_router(wms_router)
from .geoserver.api import router as geoserver_router
app.include_router(geoserver_router)
app.include_router(project_sources_router)
from .public_vector_api import router as public_vector_router
app.include_router(public_vector_router)
app.include_router(project_references_router)
from .browser_results import router as browser_results_router
app.include_router(browser_results_router)
from .browser_rasters import router as browser_rasters_router
app.include_router(browser_rasters_router)
from .catalog_api import router as catalog_router
app.include_router(catalog_router)
from .system_api import router as system_router
app.include_router(system_router)
from .cartography_engine.studio import router as figure_router
app.include_router(figure_router)
from .model_builder.api import router as model_router
app.include_router(model_router)
from .pipeline_api import router as pipeline_router
app.include_router(pipeline_router)
from .provider_api import router as provider_router
app.include_router(provider_router)
from .file_api import router as file_router
app.include_router(file_router)
from .export_api import router as export_router
app.include_router(export_router)
from .projection_api import router as projection_router
app.include_router(projection_router)
from .database.api import router as database_router
app.include_router(database_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False, allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type"],
)


def invalid_input(error: ValidationError):
    return HTTPException(status_code=422, detail=error.errors(include_context=False, include_input=False))


def required_dataset(store: Store, dataset_id: str):
    dataset = store.get_dataset(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="dataset not found")
    return dataset


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/v1/tools")
def tools(store: Store = Depends(get_store)) -> dict[str, list[GeoToolSpec]]:
    return {"tools": list_tools(store if isinstance(store, Store) else None)}


@app.get("/v1/modules")
def modules(store: Store = Depends(get_store)):
    from .extensions import disabled_extensions
    disabled = disabled_extensions(store if isinstance(store, Store) else None)
    return {"modules": [value.model_copy(update={'enabled': value.enabled and value.id not in disabled}) for value in list_modules()]}


@app.post("/v1/datasets", response_model=DatasetDescriptor, status_code=201)
async def import_dataset(request: Request, store: Store = Depends(get_store)):
    # Read a bounded stream before JSON decoding, including chunked uploads.
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_DATASET_BYTES:
            raise HTTPException(status_code=413, detail=f"upload exceeds the {MAX_DATASET_BYTES} byte limit")
        body.extend(chunk)
    try:
        upload = DatasetUpload.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=422, detail="request must contain valid JSON") from error
    except ValidationError as error:
        raise invalid_input(error) from error
    try:
        descriptor = describe_collection(upload.name, upload.geojson)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    store.save_dataset(descriptor, upload.geojson)
    return descriptor


@app.get("/v1/datasets")
def datasets(store: Store = Depends(get_store)):
    return {"datasets": store.list_datasets()}


@app.get("/v1/datasets/{dataset_id}", response_model=DatasetDescriptor)
def get_dataset(dataset_id: str, store: Store = Depends(get_store)):
    return required_dataset(store, dataset_id)[0]


@app.get("/v1/datasets/{dataset_id}/features")
def get_features(dataset_id: str, store: Store = Depends(get_store)):
    return JSONResponse(content=required_dataset(store, dataset_id)[1], media_type="application/geo+json")


@app.get("/v1/decisions/status")
def decision_status() -> dict[str, bool]:
    return {"configured": bool(api_key())}


@app.post("/v1/decisions/tool", response_model=ToolDecision)
def route_tool(request: ToolRouteRequest, store: Store = Depends(get_store)) -> ToolDecision:
    descriptor = required_dataset(store, request.dataset_id)[0] if request.dataset_id else None
    secondary = required_dataset(store, request.secondary_dataset_id)[0] if request.secondary_dataset_id else None
    raster = None
    if request.raster_id is not None:
        saved=store.get_raster(request.raster_id)
        if saved is None:raise HTTPException(404,'raster not found')
        raster=saved[0]
    context={'dataset':descriptor,'secondary_dataset':secondary,'raster':raster}
    candidates = []
    for tool in list_tools(store):
        registration = get_registration(tool.id)
        # Extensions must explicitly opt into model selection. Their execution
        # and workflow availability remain independent of semantic routing.
        if (registration.eligibility is not None and registration.eligibility(descriptor, secondary)) or (registration.eligibility_context is not None and registration.eligibility_context(context)):
            candidates.append({"id": tool.id, "description": tool.description})
    if not candidates:
        raise HTTPException(status_code=503, detail="no eligible registered tools")
    try:
        raster_metadata = None if raster is None else {'id':raster.id,'name':raster.name[:200],'version':raster.version,'width':raster.width,'height':raster.height,
            'count':raster.count,'crs':raster.crs,'bounds':raster.bounds,'role':raster.role,
            'bands':[{'index':band.index,'name':band.name[:128],'dtype':band.dtype,'scale':band.scale,'offset':band.offset,'unit':band.unit} for band in raster.bands]}
        extra = {'raster':raster_metadata} if raster_metadata is not None else {}
        if descriptor is None:
            decision = choose_tool(request.goal.strip(), candidates,**extra)
        else:
            # Only compact derived metadata is sent: no features/property values.
            def compact(value):
                summary = value.model_dump(mode="json", exclude={"created_at", "byte_size", "source"})
                summary["name"] = summary["name"][:200]
                all_fields = summary["fields"]
                summary["fields"] = [{"name": field["name"][:120], "type": field["type"]} for field in all_fields[:100]]
                summary["fields_omitted"] = max(0, len(all_fields) - 100)
                summary["field_names_truncated"] = any(len(field["name"]) > 120 for field in all_fields[:100])
                return summary
            metadata = {"dataset": compact(descriptor)}
            if secondary is not None:
                metadata["secondary_dataset"] = compact(secondary)
            decision = choose_tool(request.goal.strip(), candidates, **metadata, **extra)
    except JevUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if decision["choice"] not in {item["id"] for item in candidates} | {"unsupported"}:
        raise HTTPException(status_code=503, detail="decision selected an unavailable tool")
    return ToolDecision(**decision)


@app.post("/v1/runs", response_model=RunRecord, status_code=201)
def create_run(request: RunRequest, store: Store = Depends(get_store)) -> RunRecord:
    try:
        return dispatch(request.tool_id, request.input, store, request.context, request.prompt)
    except ValidationError as error:
        return tool_validation_response(error, request.tool_id)
    except ToolError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


@app.get("/v1/runs")
def runs(store: Store = Depends(get_store)):
    return {"runs": store.list_runs()}


@app.get("/v1/runs/{run_id}", response_model=RunRecord)
def get_run(run_id: str, store: Store = Depends(get_store)) -> RunRecord:
    record = store.get_run(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="run not found")
    return record


@app.get("/v1/artifacts/{artifact_id}")
def get_artifact(artifact_id: str, store: Store = Depends(get_store)) -> JSONResponse:
    artifact = store.get_artifact(artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="artifact not found")
    return JSONResponse(content=artifact[0], media_type=artifact[1])


@app.post("/v1/workflows", response_model=WorkflowRecord, status_code=201)
async def create_workflow(request: Request, store: Store = Depends(get_store)):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WORKFLOW_BYTES:
            raise HTTPException(status_code=413, detail="workflow exceeds the 128 KiB byte limit")
        body.extend(chunk)
    try:
        graph = WorkflowRequest.model_validate(json.loads(body))
        compiled = compile_workflow(graph, store)
    except ValidationError as error:
        raise invalid_input(error) from error
    except ToolError as error:
        raise HTTPException(409 if error.status_code == 409 else 422, str(error)) from None
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    # Compilation makes no writes. The synchronous GIS execution runs in a
    # worker thread, keeping health/history requests responsive while it works.
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(execute_workflow, graph, store, compiled)


@app.get("/v1/workflows")
def workflows(store: Store = Depends(get_store)):
    return {"workflows": store.list_workflows()}


@app.get("/v1/workflows/{workflow_id}", response_model=WorkflowRecord)
def get_workflow(workflow_id: str, store: Store = Depends(get_store)):
    record = store.get_workflow(workflow_id)
    if record is None:
        raise HTTPException(status_code=404, detail="workflow not found")
    return record


MAX_SOURCE_REQUEST_BYTES = 16 * 1024


async def source_body(request, model):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SOURCE_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="source request exceeds the 16 KiB limit")
        body.extend(chunk)
    try:
        return model.model_validate(json.loads(body))
    except ValidationError as error:
        raise invalid_input(error) from error
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="request must contain valid JSON") from None


@app.get("/v1/source-adapters")
def list_source_adapters(connector: OnlineSources = Depends(get_online_sources)):
    return {"adapters": connector.registry.descriptors()}


@app.post("/v1/sources", response_model=SourceRecord, status_code=201)
async def create_source(request: Request, store: Store = Depends(get_store),
                        connector: OnlineSources = Depends(get_online_sources)):
    from starlette.concurrency import run_in_threadpool
    data = await source_body(request, SourceCreate)
    try:
        record = await run_in_threadpool(connector.discover, data)
    except SourceError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from None
    store.save_source(record)
    return record


@app.get("/v1/sources")
def list_sources(store: Store = Depends(get_store)):
    return {"sources": store.list_sources()}


@app.get("/v1/sources/{source_id}", response_model=SourceRecord)
def get_source(source_id: str, store: Store = Depends(get_store)):
    record = store.get_source(source_id)
    if record is None:
        raise HTTPException(status_code=404, detail="source not found")
    return record


@app.post("/v1/sources/{source_id}/import", response_model=DatasetDescriptor, status_code=201)
async def import_source(source_id: str, request: Request, store: Store = Depends(get_store),
                        connector: OnlineSources = Depends(get_online_sources)):
    from starlette.concurrency import run_in_threadpool
    source = get_source(source_id, store)
    data = await source_body(request, SourceImport)
    try:
        descriptor, collection = await run_in_threadpool(connector.fetch, source, data)
    except SourceError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from None
    # Entire response and final geometry validation have succeeded before this
    # single SQLite transaction. Failed fetches never leave a dataset snapshot.
    store.save_dataset(descriptor, collection)
    return descriptor

# Raster resources and STAC metadata are independent of vector datasets.
from fastapi import Query
from fastapi.responses import Response
from .resource_models import StacSearch
from .raster_core import describe as describe_raster, preview as raster_preview, MAX_RASTER_BYTES
from .resource_demo import demo_rasters
from .stac_resources import StacResources

@app.get('/v1/rasters')
def rasters(store: Store = Depends(get_store)):
    return {'rasters':store.list_rasters()}

@app.post('/v1/rasters',status_code=201)
async def upload_raster(request: Request,name: str = Query(default='Uploaded raster',min_length=1,max_length=200),store: Store = Depends(get_store)):
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>MAX_RASTER_BYTES:raise HTTPException(413,'GeoTIFF exceeds 32 MiB upload limit')
        body.extend(chunk)
    def save():
        descriptor=describe_raster(bytes(body),name,provenance={'kind':'uploaded_geotiff'})
        store.save_raster(descriptor,bytes(body));return descriptor
    try:
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(save)
    except ValueError as error:raise HTTPException(422,str(error)) from error
    except Exception as error:
        import rasterio
        if isinstance(error,rasterio.errors.RasterioError):raise HTTPException(422,'GeoTIFF could not be decoded') from None
        raise

@app.post('/v1/rasters/demo',status_code=201)
def create_raster_demo(store: Store = Depends(get_store)):
    result=[]
    for descriptor,blob in demo_rasters():
        store.save_raster(descriptor,blob);result.append(descriptor)
    from pathlib import Path
    collection=json.loads((Path(__file__).resolve().parents[2]/'examples/demo-insar-facilities.geojson').read_text())
    facilities=describe_collection('合成InSAR邻近设施 / 非真实研究数据',collection)
    store.save_dataset(facilities,collection)
    return {'rasters':result,'datasets':[facilities]}

def required_raster(store,id):
    raster=store.get_raster(id)
    if raster is None:raise HTTPException(404,'raster not found')
    return raster

@app.get('/v1/rasters/{id}')
def raster_info(id:str,store:Store=Depends(get_store)):
    return required_raster(store,id)[0]

@app.get('/v1/rasters/{id}/original.tif')
def raster_original(id:str,store:Store=Depends(get_store)):
    from .large_rasters import ManagedRasterFile
    from fastapi.responses import FileResponse
    blob=required_raster(store,id)[1]
    if not isinstance(blob,ManagedRasterFile):
        raise HTTPException(404,'managed original unavailable')
    return FileResponse(blob.path,media_type='image/tiff',filename='original.tif')

@app.get('/v1/rasters/{id}/download.tif')
def raster_download(id:str,store:Store=Depends(get_store)):
    from .large_rasters import ManagedRasterFile
    from fastapi.responses import FileResponse
    blob=required_raster(store,id)[1]
    if isinstance(blob,ManagedRasterFile):
        from .large_rasters import export_geotiff
        return export_geotiff(blob)
    return Response(blob,media_type='image/tiff',headers={'Content-Disposition':'attachment; filename="geospace-raster.tif"'})

@app.get('/v1/rasters/{id}/preview.png')
def preview_raster(id:str,band:int|None=Query(default=None,ge=1,le=16),store:Store=Depends(get_store)):
    descriptor,blob=required_raster(store,id)
    try:return Response(raster_preview(blob,descriptor,band),media_type='image/png')
    except ValueError as error:raise HTTPException(422,str(error)) from error

@app.get('/v1/resources')
def resources(store:Store=Depends(get_store)):
    return {'resources':store.list_resources()}

@app.post('/v1/resources/stac/search',status_code=201)
def search_stac(request:StacSearch,store:Store=Depends(get_store)):
    try:
        result=StacResources().search(request);store.save_resources(result['items']);return result
    except SourceError as error:raise HTTPException(error.status_code,str(error)) from error
    except ValueError:raise HTTPException(502,'STAC metadata is invalid') from None

@app.get('/v1/artifacts/{id}/assets/{name}')
def artifact_asset(id:str,name:str,store:Store=Depends(get_store)):
    asset=store.get_asset(id,name)
    if asset is None:raise HTTPException(404,'artifact asset not found')
    return Response(asset[0],media_type=asset[1],headers={'Content-Disposition':'inline; filename="geospace-'+name+'"','X-Content-Type-Options':'nosniff'})


from .planning import PlanRequest,make_plan
@app.post('/v1/plans',status_code=201)
def create_plan(request:PlanRequest,store:Store=Depends(get_store)):
    try:
        plan=make_plan(request,store);store.save_plan(plan);return plan
    except JevUnavailable as error:raise HTTPException(503,str(error)) from error
    except ValueError as error:raise HTTPException(422,str(error)) from error

@app.get('/v1/plans')
def plans(store:Store=Depends(get_store)):
    return {'plans':store.list_plans()}

from .browser_tasks import router as browser_tasks_router
app.include_router(browser_tasks_router)
