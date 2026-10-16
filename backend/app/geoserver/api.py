import json
from fastapi import APIRouter,HTTPException,Request
from fastapi.concurrency import run_in_threadpool
from ..workspace_api import Repo,call
from ..registry import ToolError
from .models import Connect,WorkspaceCreate,Catalog,ShapefilePublish,PostgisPublish,RemoveLayer,MapLayer,LayerSelection
from .manager import manager_for
from . import maps

router=APIRouter(prefix='/v1/projects/{project_id}/geoserver/connections',tags=['GeoServer publishing'])


async def body(request,model,limit=8192):
    blob=bytearray()
    async for chunk in request.stream():
        blob.extend(chunk)
        if len(blob)>limit:raise HTTPException(413,'GeoServer请求超过大小限制')
    try:return model.model_validate(json.loads(blob))
    except ToolError as error:raise HTTPException(error.status_code,str(error)) from None
    except (ValueError,UnicodeDecodeError):raise HTTPException(422,'GeoServer参数无效，请检查必填项、名称与文件格式') from None


@router.get('')
def connections(project_id:str,repo:Repo):
    call(repo.get_project,project_id)
    return {'connections':manager_for(repo.store).connections(repo.store,project_id)}


@router.post('',status_code=201)
async def connect(project_id:str,request:Request,repo:Repo):
    data=await body(request,Connect)
    return await run_in_threadpool(call,manager_for(repo.store).connect,repo,project_id,data)


@router.post('/{connection_id}/reconnect')
async def reconnect(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,Connect)
    return await run_in_threadpool(call,manager_for(repo.store).connect,repo,project_id,data,connection_id)


@router.post('/{connection_id}/disconnect')
def disconnect(project_id:str,connection_id:str,repo:Repo):
    return call(manager_for(repo.store).disconnect,repo,project_id,connection_id)


@router.get('/{connection_id}/workspaces')
def workspaces(project_id:str,connection_id:str,repo:Repo):
    return call(manager_for(repo.store).workspaces,repo,project_id,connection_id)


@router.post('/{connection_id}/workspaces')
async def create_workspace(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,WorkspaceCreate)
    return await run_in_threadpool(call,manager_for(repo.store).create_workspace,repo,project_id,connection_id,data)


@router.post('/{connection_id}/catalog')
async def catalog(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,Catalog)
    return await run_in_threadpool(call,manager_for(repo.store).catalog,repo,project_id,connection_id,data.workspace)


@router.post('/{connection_id}/publish-shapefile')
async def publish_shapefile(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,ShapefilePublish,24*1024*1024)
    return await run_in_threadpool(call,manager_for(repo.store).publish_shapefile,repo,project_id,connection_id,data)


@router.post('/{connection_id}/publish-postgis')
async def publish_postgis(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,PostgisPublish)
    return await run_in_threadpool(call,manager_for(repo.store).publish_postgis,repo,project_id,connection_id,data)


@router.post('/{connection_id}/remove-layer')
async def remove_layer(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,RemoveLayer)
    return await run_in_threadpool(call,manager_for(repo.store).remove_layer,repo,project_id,connection_id,data)


@router.post('/{connection_id}/map-layers')
async def map_layer(project_id:str,connection_id:str,request:Request,repo:Repo):
    data=await body(request,MapLayer)
    return await run_in_threadpool(call,maps.add,repo,project_id,connection_id,data)


@router.post('/{connection_id}/wms-info')
async def wms_info(project_id:str,connection_id:str,request:Request,repo:Repo):
    from .manager import layer_path
    data=await body(request,LayerSelection)
    client=call(manager_for(repo.store).client,repo.store,project_id,connection_id)
    await run_in_threadpool(call,client.request,'GET',layer_path(data.workspace,data.layer_name)+'.json')
    return {'endpoint':client.base+'/wms','qualified_name':data.workspace+':'+data.layer_name,'version':'1.3.0','display_only':True,'connection_id':connection_id}
