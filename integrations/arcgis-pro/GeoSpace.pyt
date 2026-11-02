"""GeoSpace thin toolbox for ArcGIS Pro 3.0+. ArcPy is host licensed."""
import sys
import json
import tempfile
import webbrowser
from pathlib import Path
import arcpy
# Pro loads Python toolboxes by absolute path, without adding their directory.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from geospace_desktop import Client,DesktopError

class Toolbox:
    def __init__(self):self.label='GeoSpace GIS Assistant';self.alias='geospace';self.tools=[Connect,SendLayer,Ask,FetchResults,OpenWorkbench]

def parameter(name,label,datatype='GPString',required=True):
    return arcpy.Parameter(displayName=label,name=name,datatype=datatype,parameterType='Required' if required else 'Optional',direction='Input')

def common():
    endpoint=parameter('endpoint','GeoSpace 服务地址');endpoint.value='http://127.0.0.1:18780'
    project=parameter('project_id','GeoSpace 工程ID')
    return [endpoint,project]

def current_project():
    try:return arcpy.mp.ArcGISProject('CURRENT')
    except (OSError,RuntimeError):return None

def export_layer(layer,selected,root):
    desc=arcpy.Describe(layer)
    if hasattr(desc,'shapeType'):
        if selected and not getattr(desc,'FIDSet',''):raise DesktopError('选择集为空；没有发送整层')
        if desc.spatialReference.name=='Unknown':raise DesktopError('请先核实源坐标系')
        target=root/'snapshot.gpkg';arcpy.management.CreateSQLiteDatabase(str(target),'GEOPACKAGE')
        # CopyFeatures respects an existing layer selection. For whole layer,
        # make a private view of its catalog path, preserving user selections.
        source=layer
        temporary=None
        if not selected:
            import uuid
            temporary='geospace_'+uuid.uuid4().hex
            source=arcpy.management.MakeFeatureLayer(desc.catalogPath,temporary,getattr(layer,'definitionQuery',''))[0]
        try:arcpy.management.CopyFeatures(source,str(target/'snapshot'))
        finally:
            if temporary:arcpy.management.Delete(temporary)
        return target
    source=Path(desc.catalogPath)
    if selected:raise DesktopError('栅格没有矢量选择集')
    if source.suffix.lower() not in ('.tif','.tiff') or not source.is_file():raise DesktopError('请先导出真实GeoTIFF；不使用服务预览作为像元')
    return source

class Base:
    canRunInBackground=False
    def isLicensed(self):return arcpy.ProductInfo()!='NotInitialized'

class Connect(Base):
    label='1. 连接 / 新建GeoSpace工程';description='列出工程及ID，或显式新建工程。'
    def getParameterInfo(self):
        endpoint=common()[0];name=parameter('new_name','新工程名（留空只列出）',required=False);return [endpoint,name]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText)
        if p[1].valueAsText:arcpy.AddMessage(json.dumps(client.create_project(p[1].valueAsText),ensure_ascii=False))
        else:
            for project in client.projects():arcpy.AddMessage(project['name']+' · '+project['id'])

class SendLayer(Base):
    label='2. 发送图层快照';description='发送已保存的源数据。未保存编辑请先保存；不替用户保存/丢弃。只读原图，TIFF分片传输。'
    def getParameterInfo(self):
        values=common();layer=parameter('layer','输入矢量/栅格图层',['GPFeatureLayer','GPRasterLayer'])
        mode=parameter('selected','仅选择集','GPBoolean');mode.value=False
        saved=parameter('saved','已核实编辑已保存（必选）','GPBoolean');saved.value=False
        name=parameter('name','快照名称',required=False);return values+[layer,mode,saved,name]
    def execute(self,p,messages):
        if not p[4].value:raise DesktopError('先保存所需编辑，再勾选已核实；工具不会静默保存或丢弃编辑')
        client=Client(p[0].valueAsText);root=Path(tempfile.mkdtemp(prefix='geospace-pro-'))
        try:
            file=export_layer(p[2].value,bool(p[3].value),root)
            result=client.import_file(p[1].valueAsText,file,p[5].valueAsText or arcpy.Describe(p[2].value).name+'（Pro快照）')
            arcpy.AddMessage(json.dumps(result,ensure_ascii=False))
        finally:
            import shutil
            arcpy.management.ClearWorkspaceCache();shutil.rmtree(root,ignore_errors=True)

class Ask(Base):
    label='3. 对话分析 / 生成模型';description='复用GeoSpace Agent。生成模型时仅保存草稿，审查后在工作台运行。'
    def getParameterInfo(self):
        text=parameter('request','分析请求');model=parameter('model','仅生成可审查模型','GPBoolean');model.value=False
        return common()+[text,model]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText);pid=p[1].valueAsText;text=p[2].valueAsText
        if p[3].value:text='生成分析模型：核对相关输入、CRS、分辨率与单位，校验后保存草稿，不运行。目标：'+text
        client.send(pid,text)
        state=client.wait(pid,cancelled=lambda:bool(getattr(arcpy.env,'isCancelled',False)))
        for item in state['messages'][-8:]:
            if item['role']=='assistant':arcpy.AddMessage(item.get('text',''))
        if state.get('error'):raise DesktopError(state['error'])

class FetchResults(Base):
    label='4. 回载工程成果';description='按工程所属图层ID下载真实GeoJSON/GeoTIFF并加入当前地图；不回载WMS预览。'
    def getParameterInfo(self):return common()+[parameter('layer_id','成果图层ID'),parameter('directory','本地成果目录','DEFolder')]
    def execute(self,p,messages):
        client=Client(p[0].valueAsText);pid=p[1].valueAsText
        layer=next((layer for layer in client.project(pid)['layers'] if layer['id']==p[2].valueAsText),None)
        if not layer:raise DesktopError('该工程中没有此图层ID')
        file=client.download_layer(pid,layer,p[3].valueAsText);project=current_project()
        if project and project.activeMap:
            if file.suffix=='.geojson':
                # Shapefile field names are lossy: use a file GDB for native result.
                gdb=file.parent/'geospace-results.gdb'
                if not gdb.exists():arcpy.management.CreateFileGDB(str(file.parent),gdb.name)
                target=str(gdb/('r_'+file.stem.replace('-','')))
                if not arcpy.Exists(target):
                    geo=json.loads(file.read_text(encoding='utf-8'));features=geo['features']
                    if not features:arcpy.AddMessage('成果为空，已下载原文件，不生成空地图图层');return
                    kinds={feature['geometry']['type'] for feature in features}
                    family='POINT' if kinds<={'Point'} else 'MULTIPOINT' if kinds<={'Point','MultiPoint'} else 'POLYLINE' if kinds<={'LineString','MultiLineString'} else 'POLYGON' if kinds<={'Polygon','MultiPolygon'} else None
                    if not family:raise DesktopError('混合几何成果请在Web或QGIS查看，Pro回载需要同类几何')
                    arcpy.conversion.JSONToFeatures(str(file),target,family)
                path=target
            else:path=str(file)
            import os
            normalize=lambda value:os.path.normcase(os.path.normpath(value))
            loaded=next((item for item in project.activeMap.listLayers() if item.supports('DATASOURCE') and normalize(item.dataSource)==normalize(path)),None)
            if loaded is None:loaded=project.activeMap.addDataFromPath(path)
            loaded.name=layer['name'];loaded.visible=True
            first=project.activeMap.listLayers()[0]
            if first!=loaded:project.activeMap.moveLayer(first,loaded,'BEFORE')
            view=project.activeView
            if view is not None and hasattr(view,'getLayerExtent') and view.map.URI==project.activeMap.URI and view.camera.mode=='MAP':
                try:
                    view.camera.setExtent(view.getLayerExtent(loaded,False,True));view.camera.scale*=1.15
                except (RuntimeError,ValueError):arcpy.AddWarning('成果已加入地图，自动定位失败；请使用缩放至图层')
        arcpy.AddMessage(str(file))

class OpenWorkbench(Base):
    label='5. 打开工作台 / 模型审查';description='打开同一工程的独立Web；不做原生模型格式无损转换。'
    def getParameterInfo(self):
        view=parameter('model','打开模型构建器','GPBoolean');view.value=True;return common()+[view]
    def execute(self,p,messages):webbrowser.open(Client(p[0].valueAsText).link(p[1].valueAsText,'model' if p[2].value else None))
