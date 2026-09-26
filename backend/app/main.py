"""Small runnable GIS Agent service, with one deterministic tool."""

from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .geometry import create_point_buffer
from .jev import JevUnavailable, api_key, choose_tool
from .registry import get_tool, list_tools
from .schemas import GeoToolSpec, RunRecord, RunRequest, ToolDecision, ToolRouteRequest

app = FastAPI(title="Cross-platform GIS Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

_runs: dict[str, RunRecord] = {}
_artifacts: dict[str, dict] = {}
_lock = Lock()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/v1/tools")
def tools() -> dict[str, list[GeoToolSpec]]:
    return {"tools": list_tools()}


@app.get("/v1/decisions/status")
def decision_status() -> dict[str, bool]:
    return {"configured": bool(api_key())}


@app.post("/v1/decisions/tool", response_model=ToolDecision)
def route_tool(request: ToolRouteRequest) -> ToolDecision:
    candidates = [
        {"id": tool.id, "description": tool.description}
        for tool in list_tools()
    ]
    try:
        decision = choose_tool(request.goal.strip(), candidates)
    except JevUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return ToolDecision(**decision)


@app.post("/v1/runs", response_model=RunRecord, status_code=201)
def create_run(request: RunRequest) -> RunRecord:
    if get_tool(request.tool_id) is None:
        raise HTTPException(status_code=404, detail="unknown tool_id")
    # The registry contains only this implemented tool. No LLM or Jev decision
    # is claimed in this first milestone.
    artifact = create_point_buffer(request.input)
    run_id, artifact_id = str(uuid4()), str(uuid4())
    record = RunRecord(
        id=run_id,
        status="succeeded",
        tool_id=request.tool_id,
        prompt=request.prompt,
        artifact_id=artifact_id,
        created_at=datetime.now(timezone.utc),
        context=request.context,
    )
    artifact["id"] = artifact_id
    with _lock:
        _runs[run_id] = record
        _artifacts[artifact_id] = artifact
    return record


@app.get("/v1/runs/{run_id}", response_model=RunRecord)
def get_run(run_id: str) -> RunRecord:
    with _lock:
        record = _runs.get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="run not found")
    return record


@app.get("/v1/artifacts/{artifact_id}")
def get_artifact(artifact_id: str) -> JSONResponse:
    with _lock:
        artifact = _artifacts.get(artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="artifact not found")
    return JSONResponse(content=artifact, media_type="application/geo+json")
