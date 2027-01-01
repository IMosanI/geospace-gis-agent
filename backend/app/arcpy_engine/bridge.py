"""Map registered GeoSpace contracts to fixed ArcPy operations."""
import json,os,subprocess,tempfile,uuid
from pathlib import Path
from copy import deepcopy
import rasterio
from rasterio.windows import Window
from rasterio.warp import calculate_default_transform
from pyproj import CRS
from ..registry import ToolError,resolve_source,resolve_raster
from ..geometry import checked_collection,regional_crs,polygon_mask
from ..raster_core import opened,band_values
from .. import windowed_rasters as tiled

TOOLS=('vector.buffer','vector.intersection','raster.stats','raster.reproject')

def executable():
    value=os.environ.get('GEOSPACE_ARCPY_PYTHON')
    return Path(value) if value and Path(value).is_file() else None

def external(path):
    if os.name=='nt':return str(path)
    return subprocess.check_output(['wslpath','-w',str(path.resolve())],text=True,timeout=5).strip()

def invoke(request,timeout=90):
    python=executable()
    if python is None:raise ToolError('请配置已许可ArcGIS Pro的GEOSPACE_ARCPY_PYTHON。',503)
    bridge=os.name!='nt'
    if bridge and (not str(python).startswith('/mnt/') or python.suffix.lower()!='.exe'):raise ToolError('ArcPy requires Windows or an explicitly configured WSL Windows bridge',503)
    worker=Path(__file__).with_name('worker.py')
    env=os.environ.copy()
    for key in ['PYTHONHOME','PYTHONPATH','GDAL_DATA','GDAL_DRIVER_PATH','PROJ_LIB','PROJ_DATA']:env.pop(key,None)
    try:r=subprocess.run([str(python),'-X','utf8',external(worker) if bridge else str(worker)],input=json.dumps(request),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,env=env,cwd='/mnt/c/Windows' if bridge else None)
    except subprocess.TimeoutExpired:raise ToolError('ArcPy exceeded its execution timeout',504) from None
    except OSError:raise ToolError('ArcGIS Pro Python could not start',503) from None
    marker='GEOSPACE_ARCPY_RESULT:'
    line=next((line[len(marker):] for line in reversed(r.stdout.splitlines()) if line.startswith(marker)),None)
    if r.returncode or line is None:raise ToolError('ArcPy worker failed to start; verify the configured Pro installation and license',503)
    try:value=json.loads(line)
    except ValueError:raise ToolError('Invalid ArcPy worker response',503) from None
    if not value.get('ok'):raise ToolError('ArcPy执行失败（'+str(value.get('error_type'))+'，GP代码 '+','.join(value.get('gp_error_codes',[]))+'），请核对Pro许可和数据。',422)
    return value['result']

def probe():return invoke({'operation':'status'},timeout=30)

def inspect_aprx(aprx_path: Path, timeout=60):
    return invoke({'operation':'inspect_aprx','aprx':path_for(aprx_path)},timeout=timeout)

def path_for(path):return external(path) if os.name!='nt' else str(path)

def write_vector(collection,path,index_field):
    body=deepcopy(collection)
    for index,feature in enumerate(body['features']):feature['properties']={index_field:index}
    path.write_text(json.dumps(body,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    kinds={f['geometry']['type'] for f in body['features']}
    if kinds<={'Point'}:return 'POINT'
    if kinds<={'Point','MultiPoint'}:return 'MULTIPOINT'
    if kinds<={'LineString','MultiLineString'}:return 'POLYLINE'
    if kinds<={'Polygon','MultiPolygon'}:return 'POLYGON'
    raise ToolError('ArcPy input requires one homogeneous non-empty geometry family')

def execute_vector(tool_id,data,store):
    refs=[data.source] if tool_id=='vector.buffer' else [data.left,data.right]
    resolved=[resolve_source(store,ref) for ref in refs]
    source=resolved[0][1]
    if not source['features']:return {'type':'FeatureCollection','features':[],'metadata':{'provider':'arcpy','empty_source':True}},[v[2] for v in resolved]
    if tool_id=='vector.intersection':
        polygon_mask(resolved[1][1])
        if not resolved[1][1]['features']:return {'type':'FeatureCollection','features':[],'metadata':{'provider':'arcpy','empty_mask':True}},[v[2] for v in resolved]
    crs=regional_crs(source,data.distance*(1000 if data.unit=='km' else 1) if tool_id=='vector.buffer' else 0)
    field='gs'+uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix='geospace-arcpy-') as scratch:
        root=Path(scratch);payload={'operation':'buffer' if tool_id=='vector.buffer' else 'clip','scratch':path_for(root),'calculation_epsg':crs.to_epsg(),'output':path_for(root/'result.geojson')}
        for name,(_,collection,_) in zip(['source','mask'],resolved):
            geometry=write_vector(collection,root/(name+'.geojson'),field)
            payload.update({name:path_for(root/(name+'.geojson')),name+'_geometry':geometry})
        if tool_id=='vector.buffer':payload.update(distance_m=data.distance*(1000 if data.unit=='km' else 1),dissolve=data.dissolve)
        details=invoke(payload)
        output=root/'result.geojson'
        if not output.is_file() or output.stat().st_size>16*1024*1024:raise ToolError('ArcPy output missing or excessive')
        result=json.loads(output.read_text(encoding='utf-8-sig'));result.pop('crs',None)
        for feature in result['features']:
            if tool_id=='vector.buffer' and data.dissolve:feature['properties']={};feature.pop('id',None)
            else:
                index=feature['properties'].get(field)
                if type(index) not in (int,float) or int(index)!=index or not 0<=index<len(source['features']):raise ToolError('ArcPy lost the source identity binding')
                original=source['features'][int(index)];feature['properties']=deepcopy(original['properties'])
                if 'id' in original:feature['id']=original['id']
        result['metadata']={'provider':'arcpy','arcpy':details,'calculation_crs':crs.to_string(),'output_crs':'EPSG:4326','identity_policy':'service index binding restores original attributes and IDs',**({'distance_m':payload['distance_m'],'dissolve':data.dissolve} if tool_id=='vector.buffer' else {})}
        return checked_collection(result),[v[2] for v in resolved]

def execute_raster(tool_id,data,store):
    descriptor,blob,source=resolve_raster(store,data.source)
    with opened(blob, allow_large=True) as ds, tempfile.TemporaryDirectory(prefix='geospace-arcpy-raster-') as scratch:
        root = Path(scratch)
        tiled.write_calibrated(ds, root/'source.tif', [data.band])
        payload={'operation':'stats' if tool_id=='raster.stats' else 'reproject','source':path_for(root/'source.tif'),'scratch':path_for(root)}
        if tool_id=='raster.stats':
            totals, footprint, selected, _ = tiled.summarize(ds, data.band, descriptor.role)
            details = invoke({**payload, 'has_valid':bool(totals.n)})
            if descriptor.role=='mask':
                footprint = selected
                details['selected_count'] = selected.count
            details.update(selected_band=data.band,provider='arcpy',area_m2=footprint.area,area_method=footprint.method,
                           calibrated_once=True,valid_count=totals.n,invalid_count=ds.width*ds.height-totals.n)
            return {'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':details},[source]
        crs=CRS.from_user_input(data.target_crs)
        transform,width,height=calculate_default_transform(ds.crs,crs,ds.width,ds.height,*ds.bounds)
        tiled.check_space(store,width,height,8)
        with rasterio.open(root/'template.tif','w',driver='GTiff',width=width,height=height,count=1,
                           transform=transform,crs=crs,dtype='uint8',nodata=0,tiled=True,
                           BIGTIFF='IF_SAFER',compress='deflate'):
            pass
        payload.update(template=path_for(root/'template.tif'),output=path_for(root/'result.tif'),target_epsg=crs.to_epsg(),cell_size=str(abs(transform.a))+' '+str(abs(transform.e)))
        if not payload['target_epsg']:raise ToolError('ArcPy target must have an EPSG identifier')
        details=invoke(payload)
        metadata={'provider':'arcpy','arcpy':details,'target_crs':data.target_crs,'resampling':'nearest','calibrated_once':True}
        with opened(tiled.external_tiff(root/'result.tif'), allow_large=True) as target:
            x,y = (~target.transform) @ (transform.c,transform.f)
            col,row = round(x),round(y)
            aligned = target.window_transform(Window(col,row,width,height))
            if (target.count!=1 or col<0 or row<0 or col+width>target.width or row+height>target.height
                    or CRS.from_user_input(target.crs)!=crs or not aligned.almost_equals(transform,precision=1e-7)):
                raise ToolError('ArcPy did not produce the explicit target grid')
            def blocks():
                for win in tiled.windows(width,height):
                    src = Window(win.col_off+col,win.row_off+row,win.width,win.height)
                    yield win, *band_values(target,1,window=src)
            return tiled.output(store,'ArcPy reproject / '+descriptor.name,descriptor.role,source,metadata,
                                width,height,transform,crs,blocks(),dtype='float64',names=[descriptor.name])

def handler(tool_id):
    return (lambda data,store:execute_vector(tool_id,data,store)) if tool_id.startswith('vector.') else (lambda data,store:execute_raster(tool_id,data,store))
