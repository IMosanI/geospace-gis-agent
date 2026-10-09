"""Human-only credential entry, separated from model-facing tool/task contracts."""
import json
from fastapi import APIRouter,Request,HTTPException
from fastapi.concurrency import run_in_threadpool
from ..workspace_api import Repo,call
from .models import DatabaseConnect,ConnectionInput,TableInput
from .manager import manager_for
from . import storage

router=APIRouter(prefix='/v1/projects/{project_id}/connections',tags=['Project databases'])

async def credentials_body(request):
    blob=bytearray()
    async for chunk in request.stream():
        if len(blob)+len(chunk)>8192:raise HTTPException(413,'connection request exceeds 8 KiB')
        blob.extend(chunk)
    try:return DatabaseConnect.model_validate(json.loads(blob))
    except (ValueError,UnicodeDecodeError):raise HTTPException(422,'invalid connection settings; check required fields, port and SSL mode') from None

@router.get('')
def connections(project_id:str,repo:Repo):
    call(repo.get_project,project_id)
    manager=manager_for(repo.store)
    return {'connections':[{**item,'connected':manager.connected(item['id'])} for item in storage.list_connections(repo.store,project_id)]}

@router.post('',status_code=201)
async def connect(project_id:str,request:Request,repo:Repo):
    call(repo.get_project,project_id);model=await credentials_body(request)
    return await run_in_threadpool(call,manager_for(repo.store).connect,repo.store,project_id,model)

@router.post('/{connection_id}/reconnect')
async def reconnect(project_id:str,connection_id:str,request:Request,repo:Repo):
    call(repo.get_project,project_id);call(storage.get,repo.store,connection_id,project_id)
    model=await credentials_body(request)
    return await run_in_threadpool(call,manager_for(repo.store).connect,repo.store,project_id,model,connection_id=connection_id)

@router.post('/{connection_id}/disconnect')
def disconnect(project_id:str,connection_id:str,repo:Repo):
    call(storage.get,repo.store,connection_id,project_id);manager_for(repo.store).disconnect(connection_id)
    return {'id':connection_id,'connected':False}

@router.get('/{connection_id}/tables')
def tables(project_id:str,connection_id:str,repo:Repo):
    data=ConnectionInput(connection={'kind':'connection','id':connection_id})
    artifact,_=call(manager_for(repo.store).operate,repo.store,project_id,'db.tables',data)
    return artifact

@router.post('/{connection_id}/table-info')
async def table_info(project_id:str,connection_id:str,request:Request,repo:Repo):
    blob=bytearray()
    async for chunk in request.stream():
        if len(blob)+len(chunk)>8192:raise HTTPException(413,"table metadata request exceeds 8 KiB")
        blob.extend(chunk)
    try:
        fields=json.loads(blob)
        if not isinstance(fields,dict) or set(fields)-{'schema_name','table'}:raise ValueError()
        data=TableInput(connection={'kind':'connection','id':connection_id},**fields)
    except (ValueError,UnicodeDecodeError):raise HTTPException(422,'invalid table selection') from None
    artifact,_=await run_in_threadpool(call,manager_for(repo.store).operate,repo.store,project_id,'db.table_info',data)
    return artifact
