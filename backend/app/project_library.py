"""Project-owned snapshots. Paths are relative database keys, never host filenames."""
import base64
import json
import unicodedata
from pathlib import PurePosixPath
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter
from pydantic import Field
from . import file_resources, project_tables
from .data import describe_collection
from .file_api import FileUpload
from .geometry import checked_collection
from .map_commands import MapCommand, apply_command, load
from .registry import ToolError
from .schemas import StrictModel
from .workspace_api import Repo, call
from .workspace_models import LayerRecord, LayerCreate
from .workspace_store import now, fit_first_layer, next_vector_style

router=APIRouter(prefix='/v1/projects')
TABLE={'.xls','.xlsx','.csv'}
TEXT={'.txt','.md','.csv','.geojson','.json'}
PARTS={'.shp','.shx','.prj','.dbf','.cpg'}
PRINT={'.svg','.png','.pdf','.jpg'}
FORMATS=TABLE|TEXT|PARTS|file_resources.VECTOR|file_resources.RASTER|PRINT


class LibraryRequest(StrictModel):
    action: Literal['list','history','preview','read','write','trash','restore','rollback',
                    'import','xy','join_preview','join','restore_layer','batch','save_result']
    path: str | None=Field(None,max_length=512)
    version: int | None=Field(None,ge=0)
    previous: int | None=Field(None,ge=1)
    text: str | None=Field(None,max_length=1_000_000)
    content_base64: str | None=Field(None,max_length=22_400_000)
    revision: int | None=None
    bin_id: int | None=None
    task_id: str | None=None
    confirm: bool=False
    layer_id: str | None=None
    layer: str | None=None
    name: str | None=Field(None,max_length=200)
    layer_ids: list[str]=Field(default_factory=list,max_length=100)
    operation: Literal['show','hide','rename','remove'] | None=None
    sheet: str | None=None
    encoding: Literal['utf-8-sig','gb18030']='utf-8-sig'
    delimiter: Literal[',',';','\t']=','
    x: str | None=None
    y: str | None=None
    left_key: str | None=None
    right_key: str | None=None
    duplicates: Literal['error','first','expand']='error'
    prefix: str=Field('tbl_',max_length=40)
    source_crs: str | None=Field(None,pattern=r'^EPSG:[0-9]{4,6}$')
    repair_geometry: bool=False


def path_key(raw):
    raw=unicodedata.normalize('NFC',raw or '')
    parts=raw.split('/')
    if any(not p or p.startswith('.') or p.strip()!=p or len(p)>200 for p in parts) or any(
            c in '\\:' or not c.isprintable() for c in raw):
        raise ToolError('请使用工程内相对路径，不能包含隐藏目录或上级路径')
    if PurePosixPath(raw).suffix.lower() not in FORMATS:
        raise ToolError('不支持此文件格式')
    return raw


def entries(c,pid):
    return c.execute("""SELECT path,max(version),length(data),created,trashed FROM gis_files
                        WHERE project_id=? GROUP BY path ORDER BY path""",(pid,)).fetchall()


def inventory(c,p):
    files=[dict(path=k,version=v,bytes=b,created=t,trashed=bool(d)) for k,v,b,t,d in entries(c,p.id)]
    removed=[]
    for i,raw,t in c.execute('SELECT id,layer,removed FROM gis_layer_bin WHERE project_id=? ORDER BY id DESC',(p.id,)):
        l=json.loads(raw)
        removed.append(dict(bin_id=i,name=l['name'],resource=l['resource'],removed=t))
    sql="""SELECT id,json_extract(record,'$.request.tool_id'),json_extract(record,'$.request.output_name'),
           json_extract(record,'$.artifact_id'),json_extract(record,'$.output_kind')
           FROM gis_tasks WHERE project_id=? AND status='succeeded' ORDER BY rowid DESC"""
    results=[dict(task_id=i,tool=tool,name=name or tool,artifact_id=a,kind=k)
             for i,tool,name,a,k in c.execute(sql,(p.id,)) if a]
    return dict(revision=p.revision,files=files,removed=removed,results=results,
                layers=[dict(id=l.id,name=l.name,resource=l.resource.model_dump()) for l in p.layers],
                storage_bytes=c.execute('SELECT coalesce(sum(length(data)),0) FROM gis_files WHERE project_id=?',(p.id,)).fetchone()[0])


def layer_action(repo,c,p,r):
    if r.revision!=p.revision:
        raise ToolError('工程已变化，请刷新',409)
    if r.action=='restore_layer':
        rec=c.execute('SELECT layer,position FROM gis_layer_bin WHERE project_id=? AND id=?',(p.id,r.bin_id)).fetchone()
        if not rec:
            raise ToolError('已恢复或不存在的图层',404)
        layer=LayerRecord.model_validate_json(rec[0])
        if len(p.layers)>=100 or any(l.id==layer.id for l in p.layers):
            raise ToolError('图层已存在或图层数量已满',409)
        repo.resource_info(layer.resource,metadata_only=True)
        p.layers.insert(rec[1],layer)
        c.execute('DELETE FROM gis_layer_bin WHERE project_id=? AND id=?',(p.id,r.bin_id))
        repo._save_project(c,p)
    else:
        selected=set(r.layer_ids)
        if not r.operation or not selected or not selected.issubset({l.id for l in p.layers}):
            raise ToolError('请选择当前工程的有效图层和操作')
        if r.operation=='remove':
            if not r.confirm:
                raise ToolError('移除图层需要确认',409)
            p.layers=[l for l in p.layers if l.id not in selected]
            if p.view.terrain_source in selected:
                p.view.terrain_source='auto'
            repo._save_project(c,p)
        else:
            journal=load(c,p.id)
            for i,key in enumerate(dict.fromkeys(r.layer_ids),1):
                patch={'visible':r.operation=='show'}
                if r.operation=='rename':
                    if not r.name:
                        raise ToolError('请指定名称')
                    patch={'name':r.name+(f' {i}' if len(selected)>1 else '')}
                apply_command(repo,p,journal,MapCommand(action='layer',revision=p.revision,layer_id=key,**patch))
            repo._save_project(c,p,command=(journal,'batch','workbench'))
    return dict(revision=p.revision,changed=len(r.layer_ids) or 1)


def result_data(repo,pid,r,ext):
    t=repo.get_task(pid,r.task_id or '')
    if t.status!='succeeded' or not t.artifact_id:
        raise ToolError('请选择当前工程内的成功任务')
    a=repo.store.get_artifact(t.artifact_id)[0]
    if ext in ('.json','.geojson') and (ext=='.json' or a['type'] in ('Feature','FeatureCollection')):
        return json.dumps(a,ensure_ascii=False,allow_nan=False).encode()
    if a['type']=='MapLayout' and ext in PRINT|{'.tiff'}:
        asset=repo.store.get_asset(t.artifact_id,'map'+ext)
        if asset:
            return asset[0]
    if a['type']=='RasterResult' and ext in ('.tif','.tiff'):
        blob=repo.store.get_raster(a['raster']['id'])[1]
        if isinstance(blob,bytes):
            return blob
    raise ToolError('成果和目标格式不匹配，请使用 JSON、GeoJSON 或分析栅格 TIFF')


def file_action(repo,c,p,r,path):
    suffix=PurePosixPath(path).suffix.lower()
    row=c.execute('SELECT version,trashed FROM gis_files WHERE project_id=? AND path=? ORDER BY version DESC LIMIT 1',
                  (p.id,path)).fetchone()
    head,removed=row or (0,False)
    if r.action=='history':
        return dict(versions=[dict(version=v,bytes=b,created=t) for v,b,t in c.execute(
            'SELECT version,length(data),created FROM gis_files WHERE project_id=? AND path=? ORDER BY version DESC',(p.id,path))])
    if r.action in ('trash','restore','rollback','write','save_result'):
        if (r.version or 0)!=head:
            raise ToolError('文件版本已变化，请刷新并确认后重试' if head else '新建工程文件请使用版本 0 或省略 version',409)
        if r.action in ('trash','restore'):
            if not row or not r.confirm:
                raise ToolError('请选择已有文件并确认',409)
            c.execute('UPDATE gis_files SET trashed=? WHERE project_id=? AND path=?',(int(r.action=='trash'),p.id,path))
            return dict(path=path,version=head,trashed=r.action=='trash')
        if removed:
            raise ToolError('请先从回收站还原此文件',409)
        if r.action=='rollback':
            blob=read_blob(c,p.id,path,r.previous)
        elif r.action=='save_result':
            blob=result_data(repo,p.id,r,suffix)
        elif r.text is not None and suffix in TEXT:
            blob=r.text.encode()
        elif r.content_base64 and suffix not in PRINT:
            blob=base64.b64decode(r.content_base64,validate=True)
        else:
            raise ToolError('缺少有效文件内容')
        if not 0<len(blob)<=file_resources.MAX_FILE_BYTES:
            raise ToolError('工作目录单文件支持 16 MiB，大型影像请使用地图分块导入',413)
        c.execute('INSERT INTO gis_files VALUES(?,?,?,?,?,0)',(p.id,path,head+1,blob,now().isoformat()))
        return dict(path=path,bytes=len(blob),version=head+1)
    if not row or removed:
        raise ToolError('工程文件不存在或已移入回收站',404)
    ver=r.version or head
    blob=read_blob(c,p.id,path,ver)
    if r.action=='read':
        return dict(path=path,version=ver,content_base64=base64.b64encode(blob).decode())
    data=dict(path=path,version=ver,bytes=len(blob))
    if suffix in PRINT and r.action=='preview':
        return dict(**data,kind='publication',format=suffix[1:])
    if suffix in TABLE:
        info,rows=project_tables.table(path,blob,r)
        if r.action=='preview':
            return dict(**data,kind='table',**info)
        if r.action=='xy':
            features=project_tables.points(rows,r)
        elif r.action in ('join','join_preview'):
            if r.revision!=p.revision:
                raise ToolError('请刷新工程并重新预览连接',409)
            source=repo.layer_content(p.id,r.layer_id)
            if source['kind']!='vector':
                raise ToolError('连接目标应为矢量图层')
            report,features=project_tables.join(rows,source['geojson'],r)
            if r.action=='join_preview':
                return report
            data.update(report=report,source=source['resource'])
        else:
            raise ToolError('普通表请明确选择 XY 转点或属性连接')
        name=r.name or PurePosixPath(path).stem
        fc=checked_collection(dict(type='FeatureCollection',features=features))
        desc=describe_collection(name,fc).model_copy(update={'provenance':dict(
            **data,operation=r.action,options=r.model_dump(exclude={'text','content_base64'},exclude_none=True))})
        repo.store._save_dataset_in(c,desc,fc)
        ref=dict(kind='dataset',id=desc.id,version=desc.version)
        if len(p.layers)>=100:
            raise ToolError('图层数量已满',413)
        layer=LayerRecord(project_id=p.id,id=str(uuid4()),name=name,resource=ref,
                          style=next_vector_style(p.layers),created_at=now())
        fit_first_layer(p,desc.bbox)
        p.layers.append(layer)
        repo._save_project(c,p)
        return dict(**data,resource=ref,layer_id=layer.id,count=len(features),revision=p.revision)
    if suffix in ('.md','.txt') and r.action=='preview':
        return dict(**data,kind='text',text=blob.decode('utf-8-sig')[:20000])
    if r.action not in ('import','preview'):
        raise ToolError('此操作需要普通表')
    kwargs=dict(filename=PurePosixPath(path).name,content_base64=base64.b64encode(blob).decode())
    if suffix=='.shp':
        components=[]
        for part,v,size,_,deleted in entries(c,p.id):
            sub=PurePosixPath(part)
            if not deleted and sub.suffix.lower() in PARTS and str(sub.with_suffix('')).casefold()==str(PurePosixPath(path).with_suffix('')).casefold():
                components.append(dict(filename=sub.name,content_base64=base64.b64encode(read_blob(c,p.id,part,ver if part==path else v)).decode()))
        kwargs=dict(filename='shape.zip',components=components)
    upload=FileUpload(**kwargs,name=r.name,layer=r.layer,source_crs=r.source_crs,repair_geometry=r.repair_geometry)
    if r.action=='preview':
        return dict(**data,**file_resources.inspect(upload))
    return upload


def read_blob(c,pid,key,v):
    row=c.execute('SELECT data FROM gis_files WHERE project_id=? AND path=? AND version=? AND trashed=0',
                  (pid,key,v)).fetchone()
    if row is None:
        raise ToolError('找不到该版本',404)
    return row[0]


def operate(repo,pid,r):
    try:
        with repo.store._connect() as c:
            c.execute('BEGIN' if r.action in ('preview','history','list','read','join_preview','import') else 'BEGIN IMMEDIATE')
            p=repo._project(c,pid)
            if r.action=='list':
                return inventory(c,p)
            if r.action in ('batch','restore_layer'):
                return layer_action(repo,c,p,r)
            result=file_action(repo,c,p,r,path_key(r.path))
            if not isinstance(result,FileUpload):
                return result
        resource=file_resources.imported(result,repo.store)['resource']
        p=repo.add_layer(pid,LayerCreate(resource=resource,name=r.name or r.layer or PurePosixPath(r.path).stem))
        return dict(layer_id=p.layers[-1].id,resource=resource,revision=p.revision)
    except (ValueError,UnicodeError,RuntimeError) as exc:
        if isinstance(exc,ToolError):
            raise
        raise ToolError('请检查文件内容、字段和坐标系') from exc


@router.post('/{project_id}/library')
def library(project_id:str, request:LibraryRequest,repo:Repo):
    return call(operate,repo,project_id,request)
