"""Local map linkage is an explicit opt-in, independent of Agent context."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .desktop_session_api import session_key
from .map_links import MAX_BODY, CloseLink, ClosedLink, MapLinkList, MapLinkRecord, MapLinkUpdate
from .workspace_api import Repo, call


class _LimitedRequest(Request):
    """Keep FastAPI's typed body contract while capping even chunked uploads."""
    async def body(self):
        if not hasattr(self, "_body"):
            limit = 512 if self.url.path.endswith("/close") else MAX_BODY
            parts = bytearray()
            async for chunk in self.stream():
                if len(parts) + len(chunk) > limit:
                    raise HTTPException(413, "map-link body exceeds the size limit")
                parts.extend(chunk)
            self._body = bytes(parts)
        return self._body


class _MapLinkRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def limited(request):
            if request.scope["query_string"]:
                raise HTTPException(422, "map links do not take query parameters")
            try:
                result = await handle(_LimitedRequest(request.scope, request.receive))
            except RequestValidationError:
                # Rejected content might include a private field or a geometry;
                # do not echo its value, even though FastAPI normally would.
                raise HTTPException(422, "invalid map-link body: check event, CRS, envelope and count") from None
            result.headers["Cache-Control"] = "no-store"
            return result
        return limited


router = APIRouter(prefix="/v1/projects/{project_id}/map-links", tags=["Map linkage"], route_class=_MapLinkRoute)


@router.get("", response_model=MapLinkList, response_model_exclude_none=True)
def list_links(project_id: str, repo: Repo):
    call(repo.require_project_id, project_id)
    return {"links": repo.map_links.list(project_id)}


@router.post("/{session_id}", response_model=MapLinkRecord, response_model_exclude_none=True)
def update_link(project_id: str, session_id: str, update: MapLinkUpdate, repo: Repo):
    sid = session_key(session_id)
    call(repo.require_project_id, project_id)
    return call(repo.map_links.put, project_id, sid, update)


@router.post("/{session_id}/close", response_model=ClosedLink)
def close_link(project_id: str, session_id: str, close: CloseLink, repo: Repo):
    sid = session_key(session_id)
    call(repo.require_project_id, project_id)
    return call(repo.map_links.close, project_id, sid)
