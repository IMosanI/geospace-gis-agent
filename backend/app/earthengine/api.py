from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi import Request
from ..workspace_api import Repo,call
from ..project_sources import body
from . import engine,storage
from .models import Search

router=APIRouter(tags=['Earth Engine'])

@router.get('/v1/earthengine/catalog')
def catalog():return {'datasets':engine.CATALOG,'status':engine.configuration(),'note':'Only registered datasets and operations are supported; imagery must be searched in a project before analysis.'}

@router.get('/v1/projects/{project_id}/gee/scenes')
def scenes(project_id:str,repo:Repo):return {'scenes':call(storage.list_scenes,repo,project_id)}

@router.post('/v1/projects/{project_id}/gee/search')
async def search(project_id:str,request:Request,repo:Repo):
    call(repo.get_project,project_id);data=await body(request,Search)
    records=await run_in_threadpool(call,engine.search,data)
    return {'scenes':call(storage.save,repo,project_id,records),'returned_count':len(records),'sorted_by':'scene_cloud_percent ascending; verify AOI quality during compute','empty':not records}
