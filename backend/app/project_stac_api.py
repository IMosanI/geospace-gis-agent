"""Project-owned STAC search and atomic, retryable local pixel imports."""
import json
import sqlite3
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, field_validator
from .schemas import StrictModel
from .resource_models import StacSearch
from .stac_resources import StacResources
from .stac_pixels import StacPixels, get_stac_pixels
from .project_sources import body, saved_import
from .source_support import SourceError
from .workspace_api import Repo, call
from .workspace_models import LayerRecord, ResourceRef
from .workspace_store import canonical, now, version
from .registry import ToolError

router=APIRouter(prefix='/v1/projects',tags=['Project STAC pixels'])

class StacPixelImport(StrictModel):
    request_key: str=Field(min_length=1,max_length=128,pattern=r'^[A-Za-z0-9-]+$')
    name: str=Field(min_length=1,max_length=200)
    asset_keys: list[str]=Field(min_length=1,max_length=4)
    bbox: tuple[float,float,float,float] | None = None

    @field_validator("bbox", mode='before')
    @classmethod
    def valid_bbox(cls, value):
        if value is not None:
            from .json_values import finite_web_number
            if not isinstance(value,(tuple,list)) or len(value)!=4 or any(not finite_web_number(x) for x in value):
                raise ValueError('AOI must contain four finite numbers')
            w,s,e,n=value
            if not -180<=w<e<=180 or not -85<=s<n<=85: raise ValueError("invalid WGS84 AOI bbox")
        return value

    @field_validator('name')
    @classmethod
    def nonblank(cls,value):
        if not value.strip():raise ValueError('layer name must not be blank')
        return value.strip()

    @field_validator('asset_keys')
    @classmethod
    def unique(cls, keys):
        if len(set(keys))!=len(keys) or any(not key or len(key)>128 for key in keys):
            raise ValueError('select one to four distinct asset keys')
        return keys


def owned_item(repo,project_id,record_id):
    repo.get_project(project_id)
    with repo.store._connect() as c:
        row=c.execute('SELECT r.record FROM resources r JOIN gis_project_stac p ON p.record_id=r.id WHERE p.project_id=? AND r.id=?',(project_id,record_id)).fetchone()
    if not row: raise ToolError('STAC item not found in this project',404)
    return json.loads(row[0])


def get_stac_resources(): return StacResources()

@router.post('/{project_id}/stac/search')
async def search(project_id:str,request:Request,repo:Repo,connector:StacResources=Depends(get_stac_resources)):
    call(repo.get_project,project_id)
    data=await body(request,StacSearch)
    try:
        result=await run_in_threadpool(connector.search,data)
        with repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE'); repo._project(c,project_id)
            for item in result['items']:
                c.execute('INSERT INTO resources VALUES (?,?,?)',(item['id'],canonical(item),item['created_at']))
                c.execute('INSERT INTO gis_project_stac VALUES (?,?)',(project_id,item['id']))
        return result
    except SourceError as error: raise HTTPException(error.status_code,str(error)) from None
    except sqlite3.Error: raise HTTPException(503,'STAC storage unavailable') from None

@router.get('/{project_id}/stac/items')
def items(project_id:str,repo:Repo):
    call(repo.get_project,project_id)
    with repo.store._connect() as c:
        rows=c.execute('SELECT r.record FROM resources r JOIN gis_project_stac p ON p.record_id=r.id WHERE p.project_id=? ORDER BY r.created_at DESC,r.id LIMIT 100',(project_id,)).fetchall()
    return {'items':[json.loads(row[0]) for row in rows]}


def publish(repo,project_id,record_id,data,fingerprint,descriptor,blob):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE'); project=repo._project(c,project_id)
        if not c.execute('SELECT 1 FROM gis_project_stac WHERE project_id=? AND record_id=?',(project_id,record_id)).fetchone():
            raise ToolError('STAC item not found in this project',404)
        previous=saved_import(repo,project_id,data.request_key,fingerprint,c)
        if previous is not None: return previous
        if len(project.layers)>=100: raise ToolError('project supports at most 100 layers',413)
        resource=ResourceRef(kind='raster',id=descriptor.id,version=descriptor.version)
        layer=LayerRecord(id=str(uuid4()),project_id=project_id,name=data.name,resource=resource,created_at=now())
        from .raster_display import default_display
        from .workspace_store import fit_first_layer
        layer.style.raster = default_display(descriptor, blob)
        fit_first_layer(project, descriptor.bounds)
        c.execute('INSERT INTO raster_datasets VALUES (?,?,?,?)',(descriptor.id,descriptor.model_dump_json(),blob,descriptor.created_at.isoformat()))
        project.layers.append(layer); repo._save_project(c,project)
        receipt={'project_id':project_id,'layer_id':layer.id,'source_id':record_id,'resource':resource.model_dump(mode='json'),'descriptor':descriptor.model_dump(mode='json')}
        c.execute('INSERT INTO gis_source_imports VALUES (?,?,?,?)',(project_id,data.request_key,fingerprint,canonical(receipt)))
        return receipt

@router.post('/{project_id}/stac/{record_id}/import',status_code=201)
async def import_pixels(project_id:str,record_id:str,request:Request,repo:Repo,connector:StacPixels=Depends(get_stac_pixels)):
    item=call(owned_item,repo,project_id,record_id)
    data=await body(request,StacPixelImport)
    fingerprint=version({'stac_record_id':record_id,'record_version':item['version'],**data.model_dump(mode='json',exclude={'request_key'})})
    previous=call(saved_import,repo,project_id,data.request_key,fingerprint)
    if previous is not None:return previous
    try:
        descriptor,blob=await run_in_threadpool(connector.fetch,item,data)
        return await run_in_threadpool(call,publish,repo,project_id,record_id,data,fingerprint,descriptor,blob)
    except SourceError as error: raise HTTPException(error.status_code,str(error)) from None
    except sqlite3.Error: raise HTTPException(503,'STAC import storage unavailable') from None
