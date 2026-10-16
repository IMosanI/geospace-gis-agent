"""Host-only state synchronization; selection is owned by DSH's plugin page."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from .schemas import StrictModel
from .store import Store, get_store
from .extensions import snapshot, synchronize
from .registry import ToolError

router = APIRouter()


class ComponentState(StrictModel):
    disabled: list[str] = Field(max_length=64)


@router.get('/v1/extensions')
def extensions(store: Store = Depends(get_store)):
    return snapshot(store)


@router.post('/v1/system/extensions')
def sync(payload: ComponentState, store: Store = Depends(get_store)):
    try:
        return synchronize(store, payload.disabled)
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from None
