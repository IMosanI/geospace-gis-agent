"""Bounded raster algebra, neighborhoods, extraction and zone statistics."""
import ast
import math
import re
from functools import partial
from typing import Annotated, Literal
import numpy as np
from affine import Affine
from pydantic import Field, model_validator
from pyproj import Transformer
from rasterio.errors import WindowError
from rasterio.features import geometry_mask, geometry_window, shapes
from rasterio.windows import Window
from rasterio.warp import reproject, Resampling
from scipy import ndimage
from shapely import make_valid
from shapely.geometry import mapping, shape
from shapely.ops import transform as transform_geometry

from .schemas import StrictModel, DataRef, GeoToolSpec
from .resource_models import RasterRef
from .registry import Registration, SourceState, resolve_source
from .raster_tools import get, generated
from .raster_core import opened, band_values, stats, MAX_PIXELS, MAX_CELLS
from .data import describe_collection, MAX_FEATURES
from .geometry import checked_collection
from .builtin_modules.basic_analysis import geometries, extra_fields
from .raster_algebra import Align, Calculator

Finite=Annotated[float,Field(strict=True,allow_inf_nan=False)]

class RasterInput(StrictModel):
    source: RasterRef
    band: int=Field(default=1,ge=1,le=16,strict=True)

class Reclassify(RasterInput):
    breaks: list[Finite]=Field(min_length=2,max_length=257)
    new_values: list[Finite]=Field(min_length=1,max_length=256)
    unmatched: Literal['nodata','keep']='nodata'
    @model_validator(mode='after')
    def rules(self):
        if self.breaks!=sorted(set(self.breaks)) or len(self.new_values)!=len(self.breaks)-1:raise ValueError('分界值必须严格递增，新值数量必须比分界值少一项')
        return self

class Focal(RasterInput):
    window_size: int=Field(default=3,ge=3,le=31,strict=True)
    statistic: Literal['mean','sum','min','max','std','range','count']='mean'
    ignore_nodata: bool=Field(default=True,strict=True)
    @model_validator(mode='after')
    def odd_window(self):
        if self.window_size%2!=1:raise ValueError('邻域窗口必须是 3–31 之间的奇数')
        return self

class ClipMask(RasterInput):
    mask: DataRef
    crop: bool=Field(default=True,strict=True)
    all_touched: bool=Field(default=False,strict=True)

class Zonal(RasterInput):
    zones: DataRef
    all_touched: bool=Field(default=False,strict=True)

class Polygonize(RasterInput):
    connectivity: Literal[4,8]=4

class Resample(RasterInput):
    cell_size: float=Field(gt=0,strict=True,description='使用输入栅格坐标系的地图单位；经纬度栅格为度，投影栅格通常为米。')
    resampling: Literal['nearest','bilinear','cubic','average']='nearest'

FUNCTIONS={'abs':np.abs,'sqrt':np.sqrt,'log':np.log,'exp':np.exp,'minimum':np.minimum,'maximum':np.maximum,'where':np.where,'clip':np.clip,'sin':np.sin,'cos':np.cos}
BINARY={ast.Add:np.add,ast.Sub:np.subtract,ast.Mult:np.multiply,ast.Div:np.divide,ast.Pow:np.power,ast.Mod:np.mod}
COMPARE={ast.Lt:np.less,ast.LtE:np.less_equal,ast.Gt:np.greater,ast.GtE:np.greater_equal,ast.Eq:np.equal,ast.NotEq:np.not_equal}

def parse_expression(expression,count):
    try:tree=ast.parse(expression,mode='eval')
    except (SyntaxError,RecursionError) as error:raise ValueError('栅格表达式语法错误') from error
    if len(list(ast.walk(tree)))>128:raise ValueError('栅格表达式过于复杂')
    bands=set()
    def check(node,depth=0):
        if depth>20:raise ValueError('栅格表达式嵌套过深')
        if isinstance(node,ast.Expression):check(node.body,depth+1)
        elif isinstance(node,ast.Constant):
            try:finite=type(node.value) in (int,float,bool) and math.isfinite(node.value)
            except OverflowError:finite=False
            if not finite:raise ValueError('表达式只允许有限数值常量')
        elif isinstance(node,ast.Name):
            if isinstance(count,int):
                match=re.fullmatch(r'B([1-9][0-9]?)',node.id)
                if not match or int(match[1])>count:raise ValueError('未知波段：'+node.id)
                bands.add(int(match[1]))
            else:
                if node.id not in count:raise ValueError('未知图层变量：'+node.id)
                bands.add(node.id)
        elif isinstance(node,ast.BinOp) and type(node.op) in BINARY:check(node.left,depth+1);check(node.right,depth+1)
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub,ast.Not)):check(node.operand,depth+1)
        elif isinstance(node,ast.Compare) and all(type(op) in COMPARE for op in node.ops):
            for item in [node.left,*node.comparators]:check(item,depth+1)
        elif isinstance(node,ast.BoolOp) and isinstance(node.op,(ast.And,ast.Or)):
            for item in node.values:check(item,depth+1)
        elif isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in FUNCTIONS and not node.keywords and len(node.args)<=3:
            for item in node.args:check(item,depth+1)
        else:raise ValueError('表达式包含不支持的操作；不能访问 Python 对象、文件或任意函数')
    check(tree)
    if not bands:raise ValueError('表达式至少需要引用一个波段，例如 B1')
    return tree,bands

def evaluate(tree,bands):
    def run(node):
        if isinstance(node,ast.Expression):return run(node.body)
        if isinstance(node,ast.Constant):return np.float64(node.value)
        if isinstance(node,ast.Name):return bands[node.id]
        if isinstance(node,ast.BinOp):return BINARY[type(node.op)](run(node.left),run(node.right))
        if isinstance(node,ast.UnaryOp):
            value=run(node.operand);return np.negative(value) if isinstance(node.op,ast.USub) else np.logical_not(value) if isinstance(node.op,ast.Not) else value
        if isinstance(node,ast.Call):return FUNCTIONS[node.func.id](*[run(item) for item in node.args])
        if isinstance(node,ast.BoolOp):
            values=[run(item) for item in node.values];op=np.logical_and if isinstance(node.op,ast.And) else np.logical_or
            value=values[0]
            for other in values[1:]:value=op(value,other)
            return value
        values=[run(item) for item in [node.left,*node.comparators]];result=True
        for op,left,right in zip(node.ops,values,values[1:]):result=np.logical_and(result,COMPARE[type(op)](left,right))
        return result
    with np.errstate(all='ignore'):
        try:return run(tree)
        except (TypeError,ValueError,OverflowError) as error:raise ValueError('表达式的函数参数或运算类型无效：'+str(error)) from error

def focal_values(values,valid,size,statistic,ignore_nodata=True):
    area=size*size
    count=np.rint(ndimage.uniform_filter(valid.astype('float64'),size,mode='constant',cval=0)*area)
    total=ndimage.uniform_filter(np.where(valid,values,0),size,mode='constant',cval=0)*area
    output_valid=(count>0) if ignore_nodata else (count==area)
    with np.errstate(all='ignore'):
        average=np.divide(total,count,out=np.zeros_like(total),where=count>0)
        if statistic=='count':output=count
        elif statistic=='sum':output=total
        elif statistic=='mean':output=average
        elif statistic=='std':
            squares=ndimage.uniform_filter(np.where(valid,values*values,0),size,mode='constant',cval=0)*area
            output=np.sqrt(np.maximum(0,np.divide(squares,count,out=np.zeros_like(total),where=count>0)-average**2))
        else:
            minimum=ndimage.minimum_filter(np.where(valid,values,np.inf),size,mode='constant',cval=np.inf)
            maximum=ndimage.maximum_filter(np.where(valid,values,-np.inf),size,mode='constant',cval=-np.inf)
            output=minimum if statistic=='min' else maximum if statistic=='max' else maximum-minimum
    return output,output_valid&np.isfinite(output)

def raster_output(values,valid,ds,descriptor,parent,operation,metadata,transform=None):
    representable=np.isfinite(values)&(np.abs(values)<=np.finfo('float32').max)
    metadata.update(invalid_result_count=int((valid&~representable).sum()),calibrated_once=True,output_dtype='float32')
    valid=valid&representable;metadata.update(stats(values,valid))
    return generated(values,valid,ds,descriptor,parent,(operation+' / '+descriptor.name)[:200],operation,metadata,transform=transform)

def execute(operation,data,store):
    if operation in {'calculator','align'}:
        from .raster_algebra import execute as algebra
        return algebra(operation,data,store)
    descriptor,blob,parent=get(data,store)
    if operation=='clip_mask':
        _,collection,mask_parent=resolve_source(store,data.mask);geometries(collection,{'Polygon','MultiPolygon'})
        if not collection['features']:raise ValueError('掩膜图层没有面要素')
        with opened(blob,allow_large=True) as ds:
            project=Transformer.from_crs(4326,ds.crs,always_xy=True).transform
            masks=[mapping(transform_geometry(project,shape(f['geometry']))) for f in collection['features']]
            try:window=geometry_window(ds,masks) if data.crop else Window(0,0,ds.width,ds.height)
            except WindowError:raise ValueError('掩膜范围与影像不相交') from None
            if window.width*window.height>MAX_PIXELS:raise ValueError('掩膜输出超过像元上限，请缩小面范围')
            values,valid=band_values(ds,data.band,window=window);affine=ds.window_transform(window)
            inside=geometry_mask(masks,out_shape=values.shape,transform=affine,invert=True,all_touched=data.all_touched)
            result=raster_output(values,valid&inside,ds,descriptor,parent,operation,{'mask_source':mask_parent,'all_touched':data.all_touched,'crop':data.crop},transform=affine)
            result.sources.append(mask_parent);return result
    with opened(blob) as ds:
        values,valid=band_values(ds,data.band)
        if operation=='reclassify':
            output=values.copy() if data.unmatched=='keep' else np.zeros_like(values);selected=np.zeros_like(valid)
            for i,value in enumerate(data.new_values):
                match=valid&(values>=data.breaks[i])&((values<=data.breaks[i+1]) if i==len(data.new_values)-1 else (values<data.breaks[i+1]))
                output[match]=value;selected|=match
            return raster_output(output,valid if data.unmatched=='keep' else selected,ds,descriptor,parent,operation,{'breaks':data.breaks,'new_values':data.new_values,'unmatched':data.unmatched,'interval_policy':'left-inclusive, right-exclusive; final upper bound inclusive'})
        if operation=='focal':
            output,mask=focal_values(values,valid,data.window_size,data.statistic,data.ignore_nodata)
            return raster_output(output,mask,ds,descriptor,parent,operation,{'window_size':data.window_size,'statistic':data.statistic,'ignore_nodata':data.ignore_nodata,'edge_policy':'outside raster is NoData; statistics use valid neighbors'})
        if operation=='resample':
            x=math.hypot(ds.transform.a,ds.transform.d);y=math.hypot(ds.transform.b,ds.transform.e)
            width=max(1,math.ceil(ds.width*x/data.cell_size));height=max(1,math.ceil(ds.height*y/data.cell_size))
            if width*height>MAX_PIXELS:raise ValueError('重采样输出超过像元上限，请增大像元大小')
            affine=ds.transform*Affine.scale(data.cell_size/x,data.cell_size/y);output=np.full((height,width),np.nan)
            reproject(np.where(valid,values,np.nan),output,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,dst_transform=affine,dst_crs=ds.crs,dst_nodata=np.nan,resampling=getattr(Resampling,data.resampling))
            return raster_output(output,np.isfinite(output),ds,descriptor,parent,operation,{'cell_size':data.cell_size,'cell_size_units':ds.crs.to_string()+' map units','resampling':data.resampling},transform=affine)
        if operation=='polygonize':
            if np.any(valid&((values!=np.rint(values))|(values<-(2**31))|(values>2**31-1))):raise ValueError('栅格转面需要 32 位整数类别值，请先重分类')
            project=Transformer.from_crs(ds.crs,4326,always_xy=True).transform;features=[]
            encoded=np.where(valid,values,0).astype('int32')
            for geometry,value in shapes(encoded,mask=valid,transform=ds.transform,connectivity=data.connectivity):
                if len(features)>=MAX_FEATURES:raise ValueError('栅格转面结果要素过多，请先裁剪或重分类')
                # Eight-connected diagonal cells can meet at one vertex. Preserve
                # their areas as a valid MultiPolygon instead of a self-touching ring.
                polygon=make_valid(shape(geometry))
                features.append({'type':'Feature','geometry':mapping(transform_geometry(project,polygon)),'properties':{'value':int(value)}})
            return checked_collection({'type':'FeatureCollection','features':features,'metadata':{'operation':operation,'connectivity':data.connectivity,'calibrated_once':True}}),[parent]
        if operation=='zonal':
            _,collection,zone_parent=resolve_source(store,data.zones);geometries(collection,{'Polygon','MultiPolygon'})
            if len(collection['features'])>1000:raise ValueError('分区统计最多处理 1000 个面')
            project=Transformer.from_crs(4326,ds.crs,always_xy=True).transform;extra=extra_fields(collection,['count','sum','mean','min','max','std']);features=[]
            for feature in collection['features']:
                geometry=mapping(transform_geometry(project,shape(feature['geometry'])))
                try:
                    window=geometry_window(ds,[geometry]);row,col=int(window.row_off),int(window.col_off);height,width=int(window.height),int(window.width)
                    inside=geometry_mask([geometry],out_shape=(height,width),transform=ds.window_transform(window),invert=True,all_touched=data.all_touched)
                    chosen=values[row:row+height,col:col+width][inside&valid[row:row+height,col:col+width]]
                except WindowError:chosen=np.array([])
                summary={'count':int(chosen.size),'sum':float(chosen.sum()) if chosen.size else None,'mean':float(chosen.mean()) if chosen.size else None,'min':float(chosen.min()) if chosen.size else None,'max':float(chosen.max()) if chosen.size else None,'std':float(chosen.std()) if chosen.size else None}
                features.append({**feature,'properties':{**(feature.get('properties') or {}),**{extra[k]:v for k,v in summary.items()}}})
            return checked_collection({'type':'FeatureCollection','features':features,'metadata':{'operation':operation,'statistics_fields':extra,'all_touched':data.all_touched,'calibrated_once':True,'overlap_policy':'each polygon is summarized independently'}}),[parent,zone_parent]
    raise ValueError('unknown raster operation')

def preflight(operation,data,sources):
    if operation in {'calculator','align'}:
        from .raster_algebra import preflight as algebra
        return algebra(operation,data,sources)
    descriptor=sources['source'].descriptor
    if data.band>descriptor.count:raise ValueError('波段编号超出来源范围')
    if operation in {'clip_mask','zonal'}:
        slot='mask' if operation=='clip_mask' else 'zones'
        if set(sources[slot].descriptor.geometry_types)-{'Polygon','MultiPolygon'}:raise ValueError('掩膜与分区图层必须为面')
    if operation in {'zonal','polygonize'}:
        state=sources['zones'].descriptor if operation=='zonal' else describe_collection('Polygonized raster',{'type':'FeatureCollection','features':[]})
        return SourceState(state.model_copy(update={'geometry_types':['Polygon','MultiPolygon'],'fields':[]}),fields_known=False)
    first=descriptor.bands[0].model_copy(update={'index':1,'scale':1.0,'offset':0.0,'dtype':'float32','nodata':None,'nodata_is_nan':True,'minimum':None,'maximum':None,'mean':None})
    return SourceState(descriptor.model_copy(update={'count':1,'bands':[first],'role':'generic'}),fields_known=False)

TOOLS=[
 ('calculator','栅格计算器','支持单影像波段或命名的多个图层；可明确统一目标网格，按共同有效像元执行地图代数。',Calculator),
 ('align','统一栅格网格','按目标坐标系、范围和像元大小，或参考栅格，精确对齐影像；支持面积平均。',Align),
 ('reclassify','重分类','按分界值和对应新值重新分类，支持保留或屏蔽未匹配像元。',Reclassify),
 ('focal','焦点统计','计算方形邻域内的均值、总和、极值、总体标准差、极差或有效像元数。',Focal),
 ('clip_mask','按掩膜提取','按面图层提取有效像元，可裁剪到掩膜外包范围，保留原像元网格。',ClipMask),
 ('zonal','分区统计','逐面独立统计栅格数值，支持重叠分区，并把统计字段加入面图层。',Zonal),
 ('polygonize','栅格转面','将相邻整数类别像元转换为面，保留类别值并排除 NoData。',Polygonize),
 ('resample','重采样','按栅格坐标系单位设置像元尺寸，支持最近邻、双线性、三次插值与面积平均。',Resample),
]

def definitions():
    result=[]
    for operation,name,description,model in TOOLS:
        slots=('source','reference') if operation in {'calculator','align'} else ('source','mask') if operation=='clip_mask' else ('source','zones') if operation=='zonal' else ('source',)
        spec=GeoToolSpec(id='raster.'+operation,name=name,description=description,input_schema=model.model_json_schema(),version='1.0.0',output_kind='FeatureCollection' if operation in {'zonal','polygonize'} else 'RasterResult',output_media_type='application/geo+json' if operation in {'zonal','polygonize'} else 'application/json')
        if operation in {'calculator','resample'}:spec=spec.model_copy(update={'version':'1.1.0'})
        result.append(Registration(spec,model,partial(execute,operation),slots,partial(preflight,operation),reference_types={**{slot:'raster' if slot in {'source','reference'} else 'geometry' for slot in slots},**({'rasters':'raster'} if operation=='calculator' else {})},reference_lists=('rasters',) if operation=='calculator' else (),eligibility_context=lambda context:context.get('raster') is not None))
    from .raster_classification import definitions as classification_definitions
    from .density_cost import definitions as density_cost_definitions
    from .raster_evaluation import definitions as evaluation_definitions
    return result + classification_definitions() + density_cost_definitions() + evaluation_definitions()
