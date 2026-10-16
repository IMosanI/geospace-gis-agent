"""Provider catalog is distinct from validated executable logical tools."""
from fastapi import APIRouter, Depends, HTTPException
from .registry import ToolError
from .implementations import list_implementations
from .providers import qgis
from .store import Store, get_store
from .extensions import require_tool

router = APIRouter(prefix="/v1")

@router.get("/implementations")
def implementations(store: Store = Depends(get_store)):
    return {"implementations": list_implementations(store)}

@router.get("/providers")
def providers():
    return {"providers": [{"id": "python", "available": True}, {"id": "qgis", "available": qgis.executable() is not None,
        "catalog_path": "/v1/providers/qgis/algorithms", "catalog_is_execution_proof": False}]}

@router.get("/providers/qgis/algorithms")
def algorithms(store: Store = Depends(get_store)):
    try:
        require_tool('qgis.run', store)
        return qgis.catalog()
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error

@router.get("/providers/qgis/algorithms/{identifier}")
def algorithm(identifier: str, store: Store = Depends(get_store)):
    try:
        require_tool('qgis.run', store)
        help=qgis.algorithm_help(identifier)
        from .qgis_processing.contract import compile_contract
        help={**help,'geospace_execution':compile_contract(help)}
        from .registry import get_registration
        if get_registration('qgis.run') is None:
            help['geospace_execution'].update(supported=False,status='catalog_only')
            help['geospace_execution']['reasons'].append('QGIS execution module is disabled')
        return help
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error
