"""Runnable GIS tools, restricted GeoJSON ingestion and persistent local records."""

import json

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

app = FastAPI(title="Cross-platform GIS Agent", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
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
def tools() -> dict[str, list[GeoToolSpec]]:
    return {"tools": list_tools()}


@app.get("/v1/modules")
def modules():
    return {"modules": list_modules()}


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
    candidates = []
    for tool in list_tools():
        registration = get_registration(tool.id)
        # Extensions must explicitly opt into model selection. Their execution
        # and workflow availability remain independent of semantic routing.
        if registration.eligibility is not None and registration.eligibility(descriptor, secondary):
            candidates.append({"id": tool.id, "description": tool.description})
    if not candidates:
        raise HTTPException(status_code=503, detail="no eligible registered tools")
    try:
        if descriptor is None:
            decision = choose_tool(request.goal.strip(), candidates)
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
            decision = choose_tool(request.goal.strip(), candidates, **metadata)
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
        raise invalid_input(error) from error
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
