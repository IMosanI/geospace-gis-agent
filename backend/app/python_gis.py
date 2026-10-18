"""User-reviewed GIS scripts run only in the existing disposable task worker.

Process isolation, bounded logs and task leases are not an operating-system sandbox.
"""
from contextlib import redirect_stdout, redirect_stderr
import importlib.metadata
import io
import json
import os
from pathlib import Path
import shutil
import sys
import traceback
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator
from .schemas import StrictModel, GeoModuleSpec, GeoToolSpec, DataRef
from .workspace_models import ResourceRef
from .registry import Registration, StagedResult, ToolError, resolve_source, resolve_raster
from .modules import ModuleDefinition
from .workspace_store import version

LOG_LIMIT=32*1024
MAX_INPUT_BYTES=128*1024*1024


class EnvironmentInput(StrictModel):
    pass


class PythonRef(DataRef):
    kind: Literal["dataset","raster","artifact"]
    version: str = Field(min_length=1,max_length=128)


class PythonInput(StrictModel):
    code: str = Field(min_length=1,max_length=64*1024)
    inputs: list[PythonRef] = Field(default_factory=list,max_length=8)
    output_kind: Literal['report','vector','raster'] = 'report'
    timeout: int = Field(default=30,ge=1,le=120,strict=True)

    @field_validator('code')
    @classmethod
    def source_code(cls,value):
        if not value.strip() or chr(0) in value:
            raise ValueError('Python代码不能为空或包含NUL')
        return value

    @field_validator('inputs')
    @classmethod
    def spatial_inputs(cls,value):
        if any(ref.kind=='wms' for ref in value):
            raise ValueError('WMS仅供显示，不能作为Python空间数据输入')
        return value


def environment(_data, _store):
    packages={}
    for name in ('numpy','rasterio','pyogrio','pyproj','shapely','scipy','scikit-learn','matplotlib'):
        try:packages[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:packages[name]=None
    return {'type':'PythonEnvironment','python_version':sys.version.split()[0],
        'packages':packages,'execution':'dedicated-gis-task-worker','os_sandbox':False,
        'input_contract':'inputs: ordered local GeoJSON (EPSG:4326) or original GeoTIFF paths; input_metadata: resource descriptors',
        'output_contract':'output_path: result.geojson or result.tif; report may assign JSON value to result; print() is captured',
        'limits':{'input_bytes':MAX_INPUT_BYTES,'inputs':8,'code_characters':65536,'timeout_seconds':120,'log_characters_per_stream':LOG_LIMIT},
        'review_required':True},[]


def freeze(repo,c,project,request,data):
    bindings={}
    for index,ref in enumerate(data.inputs):
        layer=next((item for item in project.layers if item.resource.model_dump()==ref.model_dump()),None)
        if layer is None:
            raise ToolError('Python输入必须是本工程当前版本的图层',422)
        info=repo.resource_info(ResourceRef.model_validate(ref.model_dump()),metadata_only=True)
        if info['kind'] not in ('vector','raster'):
            raise ToolError('Python输入需要矢量或像元资源')
        bindings[str(index)]={'layer_id':layer.id,'resource':ref.model_dump(mode='json')}
    return {'location':'gis-service','implementation_id':'python','review_required':True,'confirmed':False,
        'review_hash':version(request.model_dump(mode='json')),'sources':bindings}


def confirm(repo,project_id,task_id,review_hash):
    from .extensions import require_tool
    from .browser_tasks import validate_task_sources
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        task=repo._task(c,project_id,task_id)
        if task.request.tool_id!='python.run' or not task.execution:
            raise ToolError('该任务不是待确认的Python任务',409)
        if task.execution.get('review_hash')!=review_hash or review_hash!=version(task.request.model_dump(mode='json')):
            raise ToolError('代码或输入已变化，请重新查看后确认',409)
        if task.status!='queued' or task.execution.get('confirmed'):
            return task
        require_tool('python.run',repo.store,connection=c)
        validate_task_sources(c,repo,task)
        task.execution['confirmed']=True
        repo._save_task(c,task,'Python source and resource inputs confirmed in workbench')
    return task


class BoundedText(io.TextIOBase):
    def __init__(self):self.parts=[];self.size=0;self.truncated=False
    def writable(self):return True
    def write(self,value):
        value=str(value);remaining=LOG_LIMIT-self.size
        if remaining:self.parts.append(value[:remaining])
        self.size+=min(len(value),remaining)
        self.truncated=self.truncated or len(value)>remaining
        return len(value)
    def text(self):return ''.join(self.parts)+ ('\n[日志已截断]' if self.truncated else '')


def cleanup(store,task_id):
    UUID(task_id)
    directory=store.path.parent/'python-tasks'/task_id
    if directory.parent.resolve()!=(store.path.parent/'python-tasks').resolve():
        return
    shutil.rmtree(directory,ignore_errors=True)


def run(data,store):
    from .workspace_store import TaskOutputStore
    if not isinstance(store,TaskOutputStore):
        raise ToolError('Python代码仅可通过工程任务提交并由人工确认执行',409)
    task=store.repository.get_task(store.project_id,store.task_id)
    if task.status!='running' or not task.execution or not task.execution.get('confirmed'):
        raise ToolError('Python任务尚未确认',409)
    if task.execution['review_hash']!=version(task.request.model_dump(mode='json')):
        raise ToolError('Python任务确认已失效',409)
    from .browser_tasks import validate_task_sources
    with store._connect() as c:validate_task_sources(c,store.repository,task)
    directory=store.path.parent/'python-tasks'/task.id
    directory.mkdir(parents=True,exist_ok=False)
    directory=directory.resolve()
    inputs=[];metadata=[];sources=[];total=0
    stdout,stderr=BoundedText(),BoundedText()
    previous=os.getcwd();saved_env=os.environ.copy()
    try:
        for index,ref in enumerate(data.inputs):
            info=store.repository.resource_info(ResourceRef.model_validate(ref.model_dump()),metadata_only=True)
            descriptor=info['descriptor'];metadata.append(descriptor)
            if info['kind']=='vector':
                _,body,source=resolve_source(store,ref)
                blob=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
                target=directory/(str(index)+'.geojson')
            else:
                _,content,source=resolve_raster(store,ref)
                from .large_rasters import ManagedRasterFile
                size=content.byte_size if isinstance(content,ManagedRasterFile) else len(content)
                if total+size>MAX_INPUT_BYTES:raise ToolError('Python输入超过128MiB，请先裁剪影像')
                if isinstance(content,ManagedRasterFile):
                    from .raster_core import opened
                    # Materialize a user-corrected CRS without changing original pixels.
                    with opened(content,allow_large=True) as ds:
                        import rasterio.shutil
                        target=directory/(str(index)+'.tif')
                        rasterio.shutil.copy(ds,target,driver='GTiff')
                    blob=None
                else:blob=content;target=directory/(str(index)+'.tif')
            if blob is not None:
                if total+len(blob)>MAX_INPUT_BYTES:raise ToolError('Python输入超过128MiB，请先裁剪影像')
                target.write_bytes(blob)
            total+=target.stat().st_size
            inputs.append(str(target));sources.append(source)
        output=directory/('result.geojson' if data.output_kind=='vector' else 'result.tif')
        (directory/'gis-script.py').write_text(data.code,encoding='utf-8')
        scope={'__name__':'__main__','__file__':str(directory/'gis-script.py'),'inputs':inputs,'input_metadata':metadata,'output_path':str(output),'result':None}
        os.chdir(directory)
        os.environ.clear()
        for key in ('PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','LD_LIBRARY_PATH','DYLD_LIBRARY_PATH'):
            if key in saved_env:os.environ[key]=saved_env[key]
        os.environ.update(HOME=str(directory),TMPDIR=str(directory),TEMP=str(directory),TMP=str(directory),MPLCONFIGDIR=str(directory/'mpl'),PYTHONNOUSERSITE='1')
        try:
            with redirect_stdout(stdout),redirect_stderr(stderr):
                exec(compile(data.code,'gis-script.py','exec'),scope)
        except SystemExit as error:
            if error.code not in (None,0):raise ToolError('Python退出码：'+str(error.code)+'\n'+stdout.text()[-800:]+'\n'+stderr.text()[-800:]) from None
        except Exception:
            detail=traceback.format_exc(limit=3).replace(str(directory),'[任务目录]')
            raise ToolError('Python执行失败：'+detail[-1600:]+'\n'+stdout.text()[-300:]) from None
        finally:
            os.chdir(previous);os.environ.clear();os.environ.update(saved_env)
        report={'stdout':stdout.text(),'stderr':stderr.text(),'exit_code':0,'python_version':sys.version.split()[0],'input_count':len(inputs)}
        if data.output_kind=='report':
            return {'type':'PythonReport','result':scope.get('result'),'metadata':{'python':report}},sources
        if output.is_symlink() or not output.is_file() or output.stat().st_size>32*1024*1024:
            raise ToolError('请将不超过32MiB的实际GeoJSON/GeoTIFF写入output_path，不能使用链接')
        blob=output.read_bytes()
        if data.output_kind=='vector':
            from .geometry import checked_collection
            try:body=checked_collection(json.loads(blob))
            except (ValueError,UnicodeDecodeError):raise ToolError('Python矢量输出必须是有效的EPSG:4326 GeoJSON FeatureCollection') from None
            body['metadata']={'python':report}
            return body,sources
        from .raster_core import describe
        descriptor=describe(blob,'Python栅格成果','generic',{'parents':sources,'operation':'python.run'})
        return StagedResult({'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':{'python':report}},sources,(descriptor,blob))
    finally:
        os.chdir(previous);os.environ.clear();os.environ.update(saved_env)
        cleanup(store,task.id)


def module_definition():
    items=[]
    for identifier,name,description,model,output,handler in [
        ('python.env','Python GIS环境','查看包内Python版本、可用GIS库和执行契约。',EnvironmentInput,'PythonEnvironment',environment),
        ('python.run','Python GIS脚本','提交Python GIS代码，需在工作台查看代码和输入后确认；输出报告、GeoJSON或GeoTIFF。',PythonInput,'PythonReport|FeatureCollection|RasterResult',run)]:
        spec=GeoToolSpec(id=identifier,name=name,description=description,version='1.0.0',input_schema=model.model_json_schema(),output_kind=output,output_media_type='application/json')
        items.append(Registration(spec,model,handler,(),reference_lists=('inputs',) if identifier=='python.run' else (),reference_types={'inputs':'resource'} if identifier=='python.run' else {}))
    return ModuleDefinition(GeoModuleSpec(id='python.gis',name='Python GIS',version='1.0.0',description='包内Python环境、人工确认的空间脚本与工程成果。',tool_ids=[item.spec.id for item in items]),tuple(items))
