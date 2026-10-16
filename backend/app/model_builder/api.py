"""Public processing-model API shared by DSH, web and future desktop clients."""
import json
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import ValidationError
from ..workspace_api import Repo, call
from .models import ModelGraph, ModelSave, ModelRunCreate
from .compiler import compile_model, model_catalog, GraphError
from .store import ModelRepository
from ..store import Store, get_store

router=APIRouter(tags=['Processing models'])

async def body(request, model):
    payload=bytearray()
    async for chunk in request.stream():
        if len(payload)+len(chunk)>256*1024:raise HTTPException(413,'模型请求不能超过 256 KiB')
        payload.extend(chunk)
    try:return model.model_validate(json.loads(payload))
    except ValidationError as error:raise HTTPException(422,error.errors(include_context=False,include_input=False)) from error
    except (ValueError,UnicodeDecodeError):raise HTTPException(422,'模型请求必须为有效 JSON') from None

@router.get('/v1/model-tools')
def catalog(store: Store = Depends(get_store)):return model_catalog(store)

@router.get('/v1/projects/{project_id}/models')
def models(project_id:str,repo:Repo):return {'models':call(ModelRepository(repo).list_models,project_id)}

@router.post('/v1/projects/{project_id}/models/validate')
async def validate(project_id:str,request:Request,repo:Repo):
    graph=await body(request,ModelGraph)
    try:return {'valid':True,'issues':[],**compile_model(repo,project_id,graph)}
    except GraphError as error:return {'valid':False,'issues':[{'node_id':error.node_id,'message':str(error)}]}
    except (ValueError,ToolError) as error:return {'valid':False,'issues':[{'message':str(error)}]}

from ..registry import ToolError

@router.post('/v1/projects/{project_id}/models',status_code=201)
async def save(project_id:str,request:Request,repo:Repo):return call(ModelRepository(repo).save_model,project_id,await body(request,ModelSave))

@router.get('/v1/projects/{project_id}/models/{model_id}')
def model(project_id:str,model_id:str,repo:Repo):return call(ModelRepository(repo).get_model,project_id,model_id)

@router.patch('/v1/projects/{project_id}/models/{model_id}')
async def update(project_id:str,model_id:str,request:Request,repo:Repo):return call(ModelRepository(repo).save_model,project_id,await body(request,ModelSave),model_id)

@router.delete('/v1/projects/{project_id}/models/{model_id}')
def delete(project_id:str,model_id:str,repo:Repo,revision:int=Query(ge=1)):return call(ModelRepository(repo).delete_model,project_id,model_id,revision)

@router.post('/v1/projects/{project_id}/model-runs',status_code=202)
async def run(project_id:str,request:Request,repo:Repo):return call(ModelRepository(repo).create_run,project_id,await body(request,ModelRunCreate))

@router.get('/v1/projects/{project_id}/model-runs')
def runs(project_id:str,repo:Repo):return {'runs':call(ModelRepository(repo).list_runs,project_id)}

@router.get('/v1/projects/{project_id}/model-runs/{run_id}')
def get_run(project_id:str,run_id:str,repo:Repo):return call(ModelRepository(repo).get_run,project_id,run_id)

@router.post('/v1/projects/{project_id}/model-runs/{run_id}/cancel')
def cancel(project_id:str,run_id:str,repo:Repo):return call(ModelRepository(repo).cancel_run,project_id,run_id)
