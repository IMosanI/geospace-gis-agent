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
    from .arcpy_engine.bridge import executable as arcpy_executable
    return {"providers": [{"id":'arcpy',"available":arcpy_executable() is not None,"status_path":'/v1/providers/arcpy/status',"license_required":True},{"id": "python", "available": True}, {"id": "qgis", "available": qgis.executable() is not None,
        "catalog_path": "/v1/providers/qgis/algorithms", "catalog_is_execution_proof": False}]}

@router.get("/providers/qgis/algorithms")
def algorithms(store: Store = Depends(get_store), refresh: bool = False):
    try:
        require_tool('qgis.run', store)
        return qgis.catalog(refresh=True) if refresh else qgis.catalog()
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
        if help['geospace_execution']['supported']:
            from .model_builder.processing import model_node
            help['geospace_execution']['model_node'] = model_node(identifier, help['geospace_execution'])
        return help
    except ToolError as error:
        raise HTTPException(error.status_code, str(error)) from error

@router.get('/providers/arcpy/status')
def arcpy_status(store: Store = Depends(get_store)):
    from .extensions import require_extension
    from .arcpy_engine.bridge import probe,executable,TOOLS
    try:
        require_extension('arcpy.processing',store)
        if executable() is None:return {'available':False,'configured':False,'message':'请配置已许可ArcGIS Pro的GEOSPACE_ARCPY_PYTHON。','tools':list(TOOLS)}
        return {'available':True,'configured':True,'execution_verified':False,'installation':probe(),'tools':list(TOOLS)}
    except ToolError as error:raise HTTPException(error.status_code,str(error)) from None


@router.get('/providers/qgis/status')
def qgis_environment_status(store: Store = Depends(get_store)):
    from .providers.qgis_environment import status
    return status(store)


from pydantic import BaseModel, ConfigDict, Field

class QgisEnvironmentSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str | None = Field(default=None, max_length=4096)


@router.post('/providers/qgis/environment')
def qgis_environment_select(value: QgisEnvironmentSelection, store: Store = Depends(get_store)):
    from .providers.qgis_environment import select
    try:
        return select(store,value.path)
    except ToolError as error:
        raise HTTPException(error.status_code,str(error)) from None
