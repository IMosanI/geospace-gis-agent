"""Read-only, bounded result presentation endpoints shared by all hosts."""
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from .assistant_results import catalog, exact_result, map_asset
from .workspace_api import Repo, call

router = APIRouter(prefix="/v1/projects/{project_id}/assistant-results", tags=["Assistant results"])


@router.get("")
def list_results(project_id: str, repo: Repo):
    return JSONResponse(call(catalog, repo, project_id), headers={"Cache-Control": "no-store"})


@router.get("/{task_id}")
def get_result(project_id: str, task_id: str, repo: Repo):
    return JSONResponse(call(exact_result, repo, project_id, task_id), headers={"Cache-Control": "no-store"})


@router.get("/{task_id}/preview.png")
def preview(project_id: str, task_id: str, repo: Repo):
    blob, media = call(map_asset, repo, project_id, task_id, "png", preview=True)
    return Response(blob, media_type=media, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{task_id}/asset/{format_name}")
def download(project_id: str, task_id: str, format_name: Literal["png", "pdf", "svg", "jpg", "tiff"], repo: Repo):
    blob, media = call(map_asset, repo, project_id, task_id, format_name)
    return Response(blob, media_type=media, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": 'attachment; filename="geospace-map.' + format_name + '"',
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })
