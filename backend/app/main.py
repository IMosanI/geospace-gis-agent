"""Runnable GIS tools, restricted GeoJSON ingestion and persistent local records."""

import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .data import MAX_DATASET_BYTES, describe_collection, query_collection
from .geometry import create_point_buffer
from .jev import JevUnavailable, api_key, choose_tool
from .registry import INPUT_MODELS, get_tool, list_tools
from .schemas import DatasetDescriptor, DatasetUpload, GeoToolSpec, RunRecord, RunRequest, ToolDecision, ToolRouteRequest
from .store import Store, get_store

app = FastAPI(title="Cross-platform GIS Agent", version="0.2.0")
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
    candidates = [{"id": tool.id, "description": tool.description} for tool in list_tools()
                  if descriptor is not None or tool.id == "vector.buffer"]
    try:
        if descriptor is None:
            decision = choose_tool(request.goal.strip(), candidates)
        else:
            # Only compact derived metadata is sent: no features/property values.
            summary = descriptor.model_dump(mode="json", exclude={"created_at", "byte_size"})
            all_fields = summary["fields"]
            summary["fields"] = [{"name": field["name"][:120], "type": field["type"]} for field in all_fields[:100]]
            summary["fields_omitted"] = max(0, len(all_fields) - 100)
            summary["field_names_truncated"] = any(len(field["name"]) > 120 for field in all_fields[:100])
            decision = choose_tool(request.goal.strip(), candidates, dataset=summary)
    except JevUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if decision["choice"] not in {item["id"] for item in candidates} | {"unsupported"}:
        raise HTTPException(status_code=503, detail="decision selected an unavailable tool")
    return ToolDecision(**decision)


@app.post("/v1/runs", response_model=RunRecord, status_code=201)
def create_run(request: RunRequest, store: Store = Depends(get_store)) -> RunRecord:
    tool = get_tool(request.tool_id)
    if tool is None:
        raise HTTPException(status_code=404, detail="unknown tool_id")
    try:
        data = INPUT_MODELS[request.tool_id].model_validate(request.input)
    except ValidationError as error:
        raise invalid_input(error) from error
    if request.tool_id == "vector.buffer":
        artifact = create_point_buffer(data)
    else:
        descriptor, collection = required_dataset(store, data.dataset_id)
        if request.tool_id == "data.describe":
            artifact = {"type": "DatasetSummary", "dataset": descriptor.model_dump(mode="json")}
        else:
            try:
                artifact = query_collection(descriptor, collection, data)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
    record = RunRecord(
        id=str(uuid4()), status="succeeded", tool_id=request.tool_id, prompt=request.prompt,
        artifact_id=str(uuid4()), created_at=datetime.now(timezone.utc), context=request.context, input=request.input,
    )
    if request.tool_id == "vector.buffer":
        artifact["id"] = record.artifact_id
    store.save_run(record, artifact, tool.output_media_type)
    return record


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
