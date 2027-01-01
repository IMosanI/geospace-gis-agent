"""Bounded raster algebra, neighborhoods, extraction and zone statistics."""
import ast
import math
import re
from functools import partial
from typing import Annotated, Literal
import numpy as np
from affine import Affine
from pydantic import Field, model_validator
from pyproj import CRS, Transformer
from rasterio.enums import MergeAlg
from rasterio.errors import WindowError
from rasterio.features import geometry_mask, geometry_window, rasterize as rio_rasterize, shapes
from rasterio.windows import Window
from rasterio.warp import reproject, Resampling, transform_bounds
from scipy import ndimage
from shapely import make_valid
from shapely.geometry import mapping, shape
from .coordinates import transform as transform_geometry

from .schemas import StrictModel, DataRef, GeoToolSpec
from .resource_models import RasterRef
from .registry import Registration, SourceState, resolve_source, resolve_raster
from .raster_tools import get, generated
from . import windowed_rasters as tiled
from .raster_core import opened, band_values, stats, MAX_PIXELS, MAX_CELLS
from .data import describe_collection, MAX_FEATURES
from .geometry import checked_collection
from .builtin_modules.basic_analysis import geometries, extra_fields
from .raster_algebra import Align, Calculator
from .raster_grid import Grid, RasterGrid, target_grid, class_preserving_resampling, check_discrete_output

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

class Rasterize(StrictModel):
    source: DataRef
    reference: RasterRef | None = Field(default=None, description='参考栅格（复用其 CRS、范围与像元网格）；与 grid / cell_size 三选一。', json_schema_extra={'x-geospace-label': '参考栅格'})
    grid: RasterGrid | None = None
    cell_size: float | None = Field(default=None, gt=0, strict=True, allow_inf_nan=False, description='未提供参考栅格或自定义网格时，按矢量范围自动构建网格的像元尺寸。')
    target_crs: str | None = Field(default=None, pattern=r'^EPSG:[0-9]{4,6}$', description='使用 cell_size 自动构建网格时的目标坐标系，默认 EPSG:4326。')
    field: str | None = Field(default=None, min_length=1, max_length=128, description='写入像元的数值属性字段；留空则统一写入 burn_value。')
    burn_value: float = Field(default=1.0, strict=True, allow_inf_nan=False, description='未指定数值字段时写入要素像元的固定值。')
    fill_value: float | None = Field(default=None, strict=True, allow_inf_nan=False, description='背景像元填充值；留空则要素外部为 NoData。')
    all_touched: bool = Field(default=False, strict=True)
    merge_alg: Literal['replace', 'add'] = 'replace'

    @model_validator(mode='after')
    def grid_spec_exclusive(self):
        chosen = int(self.reference is not None) + int(self.grid is not None) + int(self.cell_size is not None)
        if chosen != 1:
            raise ValueError('请在 reference（参考栅格）、grid（自定义网格）、cell_size（像元尺寸）中选择且仅选择一种方式确定输出网格')
        if self.target_crs is not None and (self.reference is not None or self.grid is not None):
            raise ValueError('已指定 reference 或 grid 时请勿额外设置 target_crs')
        return self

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

def raster_output(values,valid,ds,descriptor,parent,operation,metadata,transform=None,role=None):
    check_discrete_output(values, valid, role)
    representable=np.isfinite(values)&(np.abs(values)<=np.finfo('float32').max)
    metadata.update(invalid_result_count=int((valid&~representable).sum()),calibrated_once=True,output_dtype='float32')
    valid=valid&representable;metadata.update(stats(values,valid))
    return generated(values,valid,ds,descriptor,parent,(operation+' / '+descriptor.name)[:200],role or operation,metadata,transform=transform)

def _rasterize_grid(data, bounds, ref_descriptor=None):
    if data.reference is not None or data.grid is not None:
        return target_grid(data.grid, ref_descriptor)
    crs = CRS.from_user_input(data.target_crs or 'EPSG:4326')
    if not (crs.is_geographic or crs.is_projected) or len(crs.axis_info) != 2:
        raise ValueError('目标坐标系必须为二维地理或投影坐标系')
    west, south, east, north = transform_bounds('EPSG:4326', crs, *bounds, densify_pts=21)
    cell = float(data.cell_size)
    if east <= west:
        west -= cell * 0.5
        east += cell * 0.5
    if north <= south:
        south -= cell * 0.5
        north += cell * 0.5
    width = max(1, math.ceil((east - west) / cell))
    height = max(1, math.ceil((north - south) / cell))
    if max(width, height) >= 2**31:
        raise ValueError('目标范围超出可支持的 GeoTIFF 网格尺寸')
    return Grid(crs, Affine(cell, 0.0, west, 0.0, -cell, north), width, height)


def execute_rasterize(data, store):
    from . import raster_algebra
    source_desc, collection, source_parent = resolve_source(store, data.source)
    features = collection.get('features') or []
    if not features:
        raise ValueError('输入矢量图层没有要素')
    parents = [source_parent]
    ref_desc = None
    if data.reference is not None:
        ref_desc, _, ref_parent = resolve_raster(store, data.reference)
        parents.append(ref_parent)
    bounds = source_desc.bbox
    if data.cell_size is not None and not bounds:
        raise ValueError('输入矢量图层缺少有效空间范围')
    grid = _rasterize_grid(data, bounds, ref_desc)
    project = Transformer.from_crs('EPSG:4326', grid.crs, always_xy=True).transform
    shapes_with_values = []
    for feature in features:
        raw_geom = feature.get('geometry') if isinstance(feature, dict) else None
        if raw_geom is None:
            continue
        if data.field is not None:
            raw_val = (feature.get('properties') or {}).get(data.field)
            if raw_val is None or isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)) or not math.isfinite(float(raw_val)):
                continue
            val = float(raw_val)
        else:
            val = float(data.burn_value)
        geom = transform_geometry(project, shape(raw_geom))
        if not geom.is_empty:
            shapes_with_values.append((mapping(geom), val))
    if not shapes_with_values:
        raise ValueError('指定属性字段没有有效数值或不存在可栅格化的有效几何' if data.field else '没有可栅格化的有效几何')
    fill = float('nan') if data.fill_value is None else float(data.fill_value)
    merge_alg = MergeAlg.add if data.merge_alg == 'add' else MergeAlg.replace
    if grid.width*grid.height>MAX_PIXELS:
        import rasterio
        arr=tiled.scratch(store,(grid.height,grid.width),'float64')
        arr.fill(fill)
        with rasterio.Env(GDAL_CACHEMAX=32*1024**2):
            rio_rasterize(shapes_with_values,out=arr,transform=grid.transform,
                          all_touched=data.all_touched,merge_alg=merge_alg)
        meta=dict(operation='rasterize',field=data.field,burn_value=data.burn_value,fill_value=data.fill_value,
                  all_touched=data.all_touched,merge_alg=data.merge_alg,burned_feature_count=len(shapes_with_values),
                  grid=grid.metadata(),invalid_result_count=0,calibrated_once=True,output_dtype='float32')
        def blocks():
            for win in tiled.windows(grid.width,grid.height):
                x=arr[win.toslices()]
                valid=np.isfinite(x)
                good=np.abs(x)<=np.finfo('float32').max
                meta['invalid_result_count']+=int((valid&~good).sum())
                yield win,x,valid&good
        return tiled.output(store,'栅格化 / '+source_desc.name,'generic',parents,meta,grid.width,grid.height,
                            grid.transform,grid.crs,blocks(),include_stats=True)
    arr = rio_rasterize(
        shapes_with_values,
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        fill=fill,
        all_touched=data.all_touched,
        merge_alg=merge_alg,
        dtype='float64',
    )
    valid = np.isfinite(arr)
    return raster_algebra.output(
        arr,
        valid,
        grid,
        parents,
        ('栅格化 / ' + source_desc.name)[:200],
        {
            'operation': 'rasterize',
            'field': data.field,
            'burn_value': data.burn_value,
            'fill_value': data.fill_value,
            'all_touched': data.all_touched,
            'merge_alg': data.merge_alg,
            'burned_feature_count': len(shapes_with_values),
        },
    )


def preflight_rasterize(data, sources):
    from . import density_cost
    source = sources['source']
    desc = source.descriptor
    if data.field is not None and source.fields_known:
        field_obj = next((f for f in desc.fields if f.name == data.field), None)
        if field_obj is None:
            raise ValueError('矢量图层中不存在字段：' + data.field)
        if field_obj.type != 'number':
            raise ValueError('栅格化字段必须为数值类型：' + data.field)
    ref_desc = sources['reference'].descriptor if data.reference is not None and 'reference' in sources else None
    bounds = desc.bbox or (-1.0, -1.0, 1.0, 1.0)
    grid = _rasterize_grid(data, bounds, ref_desc)
    return density_cost.output_state(grid)


def execute(operation,data,store):
    if operation=='rasterize':
        return execute_rasterize(data,store)
    if operation in {'calculator','align'}:
        from .raster_algebra import execute as algebra
        return algebra(operation,data,store)
    descriptor,blob,parent=get(data,store)
    if operation=='resample':
        method, role = class_preserving_resampling(descriptor, data)
        with opened(blob,allow_large=True) as ds:
            x=math.hypot(ds.transform.a,ds.transform.d)
            y=math.hypot(ds.transform.b,ds.transform.e)
            width=max(1,math.ceil(ds.width*x/data.cell_size))
            height=max(1,math.ceil(ds.height*y/data.cell_size))
            affine=ds.transform @ Affine.scale(data.cell_size/x,data.cell_size/y)
            meta={'cell_size':data.cell_size,'cell_size_units':ds.crs.to_string()+' map units','resampling':method}
            if tiled.needs_windows(descriptor) or width*height>MAX_PIXELS:
                meta.update(calibrated_once=True,output_dtype='float32',invalid_result_count=0)
                return tiled.warp(store,ds,data.band,'resample / '+descriptor.name,role or operation,parent,
                                  meta,width,height,affine,ds.crs,method)
            values,valid=band_values(ds,data.band)
            output=np.full((height,width),np.nan)
            reproject(np.where(valid,values,np.nan),output,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,dst_transform=affine,dst_crs=ds.crs,dst_nodata=np.nan,resampling=getattr(Resampling,method))
            return raster_output(output,np.isfinite(output),ds,descriptor,parent,operation,meta,transform=affine,role=role)
    if operation=='clip_mask':
        _,collection,mask_parent=resolve_source(store,data.mask);geometries(collection,{'Polygon','MultiPolygon'})
        if not collection['features']:raise ValueError('掩膜图层没有面要素')
        with opened(blob,allow_large=True) as ds:
            project=Transformer.from_crs(4326,ds.crs,always_xy=True).transform
            masks=[mapping(transform_geometry(project,shape(f['geometry']))) for f in collection['features']]
            try:window=geometry_window(ds,masks) if data.crop else Window(0,0,ds.width,ds.height)
            except WindowError:raise ValueError('掩膜范围与影像不相交') from None
            if window.width*window.height>MAX_PIXELS:
                meta={'mask_source':mask_parent,'all_touched':data.all_touched,'crop':data.crop,'calibrated_once':True}
                result=tiled.crop(store,ds,window,data.band,'clip_mask / '+descriptor.name,descriptor.role,parent,meta,masks=masks)
                result.sources.append(mask_parent)
                return result
            values,valid=band_values(ds,data.band,window=window);affine=ds.window_transform(window)
            inside=geometry_mask(masks,out_shape=values.shape,transform=affine,invert=True,all_touched=data.all_touched)
            result=raster_output(values,valid&inside,ds,descriptor,parent,operation,{'mask_source':mask_parent,'all_touched':data.all_touched,'crop':data.crop},transform=affine)
            result.sources.append(mask_parent);return result
    if operation in ('reclassify','focal'):
        with opened(blob,allow_large=True) as ds:
            if operation=='focal':
                meta={'window_size':data.window_size,'statistic':data.statistic,'ignore_nodata':data.ignore_nodata,
                      'edge_policy':'outside raster is NoData; statistics use valid neighbors'}
                radius=data.window_size//2
            else:
                meta={'breaks':data.breaks,'new_values':data.new_values,'unmatched':data.unmatched,
                      'interval_policy':'left-inclusive, right-exclusive; final upper bound inclusive'}
                radius=0
            def process(values,valid):
                if operation=='focal':
                    return focal_values(values,valid,data.window_size,data.statistic,data.ignore_nodata)
                output=values.copy() if data.unmatched=='keep' else np.zeros_like(values)
                selected=np.zeros_like(valid)
                for i,value in enumerate(data.new_values):
                    match=valid&(values>=data.breaks[i])&((values<=data.breaks[i+1]) if i==len(data.new_values)-1 else (values<data.breaks[i+1]))
                    output[match]=value
                    selected|=match
                return output,valid if data.unmatched=='keep' else selected

            if not tiled.needs_windows(descriptor):
                values,valid=process(*band_values(ds,data.band))
                return raster_output(values,valid,ds,descriptor,parent,operation,meta)
            meta.update(calibrated_once=True,output_dtype='float32',invalid_result_count=0)
            def blocks():
                for win in tiled.windows(ds.width,ds.height):
                    outer,core=tiled.padded(ds,win,radius)
                    values,valid=process(*band_values(ds,data.band,window=outer))
                    values,valid=values[core],valid[core]
                    good=np.isfinite(values)&(np.abs(values)<=np.finfo('float32').max)
                    meta['invalid_result_count']+=int((valid&~good).sum())
                    yield win,values,valid&good
            return tiled.output(store,operation+' / '+descriptor.name,operation,parent,meta,ds.width,ds.height,
                                ds.transform,ds.crs,blocks(),include_stats=True)
    with opened(blob,allow_large=True) as ds:
        if operation=='polygonize':
            # Polygonize once over the complete raster. Splitting the connected
            # component pass into independent tiles would create false edges.
            large=tiled.needs_windows(descriptor)
            encoded=tiled.scratch(store,ds.shape,'int32') if large else np.empty(ds.shape,'int32')
            valid=tiled.scratch(store,ds.shape,bool) if large else np.empty(ds.shape,bool)
            for win in tiled.windows(ds.width,ds.height):
                x,v=band_values(ds,data.band,window=win)
                if np.any(v&((x!=np.rint(x))|(x<-(2**31))|(x>2**31-1))):
                    raise ValueError('栅格转面需要 32 位整数类别值，请先重分类')
                encoded[win.toslices()]=np.where(v,x,0).astype('int32')
                valid[win.toslices()]=v
            project=Transformer.from_crs(ds.crs,4326,always_xy=True).transform;features=[]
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
                totals=tiled.Moments()
                try:
                    zone=geometry_window(ds,[geometry])
                    for block in tiled.windows(int(zone.width),int(zone.height)):
                        win=Window(zone.col_off+block.col_off,zone.row_off+block.row_off,block.width,block.height)
                        values,valid=band_values(ds,data.band,window=win)
                        inside=geometry_mask([geometry],out_shape=values.shape,transform=ds.window_transform(win),
                                             invert=True,all_touched=data.all_touched)
                        totals.add(values,valid&inside)
                except WindowError:
                    pass
                summary={'count':totals.n,'sum':totals.total if totals.n else None,
                         'mean':totals.mean if totals.n else None,'min':totals.minimum if totals.n else None,
                         'max':totals.maximum if totals.n else None,
                         'std':math.sqrt(totals.m2/totals.n) if totals.n else None}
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
    output_role = class_preserving_resampling(descriptor, data)[1] if operation == 'resample' else None
    band_index = data.band-1 if operation == 'resample' else 0
    first=descriptor.bands[band_index].model_copy(update={'index':1,'scale':1.0,'offset':0.0,'dtype':'float32','nodata':None,'nodata_is_nan':True,'minimum':None,'maximum':None,'mean':None})
    predicted = {'count': 1, 'bands': [first], 'role': output_role or 'generic'}
    if operation == 'resample':
        predicted['provenance'] = {}  # Source stack band indices do not describe this single-band output.
    return SourceState(descriptor.model_copy(update=predicted),fields_known=False)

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
        if operation in {'align','calculator','resample'}:
            spec=spec.model_copy(update={'version':'1.2.0' if operation == 'resample' else '1.1.0'})
        result.append(Registration(spec,model,partial(execute,operation),slots,partial(preflight,operation),reference_types={**{slot:'raster' if slot in {'source','reference'} else 'geometry' for slot in slots},**({'rasters':'raster'} if operation=='calculator' else {})},reference_lists=('rasters',) if operation=='calculator' else (),eligibility_context=lambda context:context.get('raster') is not None))
    rasterize_spec=GeoToolSpec(
        id='vector.rasterize',
        name='矢量转栅格',
        description='将点/线/面矢量要素或数值字段栅格化到参考栅格、自定义网格或指定像元尺寸规则网格，对称于 raster.polygonize。',
        input_schema=Rasterize.model_json_schema(),
        version='1.0.0',
        output_kind='RasterResult',
        output_media_type='application/json',
    )
    result.append(Registration(
        rasterize_spec,
        Rasterize,
        partial(execute, 'rasterize'),
        ('source', 'reference'),
        preflight_rasterize,
        eligibility=lambda primary, secondary: primary is not None,
        reference_types={'source': 'geometry', 'reference': 'raster'},
        eligibility_context=lambda context: context.get('dataset') is not None,
    ))
    from .raster_classification import definitions as classification_definitions
    from .density_cost import definitions as density_cost_definitions
    from .raster_evaluation import definitions as evaluation_definitions
    return result + classification_definitions() + density_cost_definitions() + evaluation_definitions()
