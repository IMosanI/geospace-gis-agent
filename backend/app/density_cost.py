"""Planar point KDE and isotropic raster travel costs on explicit metric grids."""
from datetime import datetime, timezone
from functools import partial
import math
from . import windowed_rasters as tiled
from typing import Literal

import numpy as np
from affine import Affine
from pydantic import Field, model_validator
from pyproj import CRS, Transformer
from rasterio.features import rasterize
from rasterio.warp import transform_bounds
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import mapping
from .coordinates import transform

from .schemas import StrictModel, DataRef, GeoToolSpec
from .resource_models import RasterRef, RasterDescriptor, RasterBand
from .raster_grid import RasterGrid, target_grid, grid_from
from .raster_core import opened, band_values, encode, describe, stats
from .registry import Registration, SourceState, StagedResult, resolve_source, resolve_raster
from .builtin_modules.basic_analysis import geometries

POINTS={'Point','MultiPoint'}
LINES={'LineString','MultiLineString'}


class MetricGrid(StrictModel):
    grid: RasterGrid | None = None
    reference: RasterRef | None = Field(default=None,title='参考网格栅格')

    @model_validator(mode='after')
    def explicit(self):
        if (self.grid is None)==(self.reference is None):raise ValueError('请明确选择目标网格或参考栅格，且只能选择一种')
        if self.grid is not None:metric(target_grid(self.grid))
        return self


class KernelDensity(MetricGrid):
    source: DataRef = Field(json_schema_extra={'x-geospace-geometry-types':sorted(POINTS)})
    radius: float = Field(default=1500.,gt=0,le=100000.,strict=True,allow_inf_nan=False,title='核密度搜索半径（米）')
    weight_field: str | None = Field(default=None,min_length=1,max_length=200,title='权重字段（可选）')
    area_unit: Literal['km2','m2'] = 'km2'


class RoadCost(MetricGrid):
    source: DataRef = Field(json_schema_extra={'x-geospace-geometry-types':sorted(LINES)})
    overlays: list[DataRef] = Field(default_factory=list,max_length=7,title='其他道路批次',json_schema_extra={'x-geospace-geometry-types':sorted(LINES)})
    background_cost: float = Field(default=.6,gt=0,le=1e6,strict=True,allow_inf_nan=False,title='非道路阻力（秒/米）')
    road_cost: float = Field(default=.12,gt=0,le=1e6,strict=True,allow_inf_nan=False,title='默认道路阻力（秒/米）')
    cost_field: str | None = Field(default=None,min_length=1,max_length=200,title='道路阻力数值字段（可选）')
    class_field: str | None = Field(default=None,min_length=1,max_length=200,title='道路分类字段（可选）')
    class_costs: dict[str,float] = Field(default_factory=lambda:{'motorway':.06,'motorway_link':.06,'trunk':.09,'trunk_link':.09,'primary':.09,'primary_link':.09,'secondary':.09,'secondary_link':.09,'tertiary':.09,'tertiary_link':.09},max_length=64)
    all_touched: bool = Field(default=True,strict=True)

    @model_validator(mode='after')
    def rates(self):
        keys=[(r.kind,r.id) for r in [self.source,*self.overlays]]
        if len(keys)!=len(set(keys)):raise ValueError('道路批次不能重复选择同一资源')
        if self.cost_field and self.class_field:raise ValueError('数值阻力字段与分类字段只能选择一种')
        if self.road_cost>self.background_cost or any(not math.isfinite(v) or v<=0 or v>self.background_cost for v in self.class_costs.values()):
            raise ValueError('道路阻力必须为有限正数，且不高于非道路阻力')
        return self


class CostDistance(StrictModel):
    source: DataRef = Field(title='目标设施点',json_schema_extra={'x-geospace-geometry-types':sorted(POINTS)})
    cost: RasterRef = Field(title='阻力栅格（秒/米）')
    band: int = Field(default=1,ge=1,le=16,strict=True)
    connectivity: Literal[4,8] = 8
    allow_corner_cutting: bool = Field(default=False,strict=True,title='允许对角跨越屏障角点')
    maximum_cost: float | None = Field(default=None,gt=0,le=1e12,strict=True,allow_inf_nan=False,title='最大累计成本（秒，可选）')


def metric(grid):
    crs=CRS.from_user_input(grid.crs)
    if not crs.is_projected or len(crs.axis_info)!=2 or any(abs(axis.unit_conversion_factor-1.)>1e-9 for axis in crs.axis_info):
        raise ValueError('密度与成本分析需要二维、以米为单位的投影网格；请使用适合研究区的投影')
    t=grid.transform
    if t.b or t.d or t.a<=0 or t.e>=0:raise ValueError('密度与成本分析需要无旋转、北向朝上的网格')
    return grid


def numeric(value,label,*,zero=False):
    if isinstance(value,bool) or value is None:raise ValueError(label+'需要有限数值')
    try:number=float(value)
    except (ValueError,TypeError,OverflowError):raise ValueError(label+'需要有限数值') from None
    if not math.isfinite(number) or (number<0 if zero else number<=0):raise ValueError(label+'需要有限'+('非负' if zero else '正')+'数值')
    return number


def points(collection,grid):
    forward=Transformer.from_crs(4326,grid.crs,always_xy=True).transform
    output=[]
    for index,g in enumerate(geometries(collection,POINTS)):
        if g.has_z or getattr(g,'has_m',False):raise ValueError('点分析目前需要二维坐标')
        for part in g.geoms if g.geom_type=='MultiPoint' else [g]:
            x,y=forward(part.x,part.y)
            if not math.isfinite(x) or not math.isfinite(y):raise ValueError('点无法转换到目标坐标系')
            output.append((x,y,index))
    if not output:raise ValueError('来源至少需要一个点')
    if len(output)>100000:raise ValueError('点部件超过 100000 个；请裁剪来源')
    return output


def surface(store,values,valid,grid,parents,name,metadata,unit):
    if grid.width*grid.height>tiled.MAX_PIXELS:
        metadata.update(grid=grid.metadata(),output_unit=unit)
        def blocks():
            for win in tiled.windows(grid.width,grid.height):
                v=values[win.toslices()]
                yield win,v,valid[win.toslices()] if valid is not None else np.ones(v.shape,bool)
        return tiled.output(store,name,'generic',parents,metadata,grid.width,grid.height,
                            grid.transform,grid.crs,blocks(),include_stats=True)
    if valid is None:valid=np.ones(values.shape,dtype=bool)
    if np.any(valid&(~np.isfinite(values)|(np.abs(values)>np.finfo('float32').max))):raise ValueError('计算结果超过可表示范围；请核对权重、阻力或单位')
    metadata={**metadata,'grid':grid.metadata(),'output_unit':unit,**stats(values,valid)}
    blob=encode(values,valid,grid.transform,grid.crs,[name],unit=unit)
    descriptor=describe(blob,name,'generic',{'parents':parents,'operation':metadata})
    return StagedResult({'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':metadata},parents,(descriptor,blob))


def resolve_grid(data,store):
    parents=[];reference=None
    if data.reference is not None:
        reference,_,parent=resolve_raster(store,data.reference);parents.append(parent)
    return metric(target_grid(data.grid,reference)),parents


def kernel_values(locations,weights,grid,radius,store=None):
    if store is not None and grid.width*grid.height>tiled.MAX_PIXELS:
        result=tiled.scratch(store,(grid.height,grid.width),'float64')
        result.fill(0)
    else:result=np.zeros((grid.height,grid.width),dtype='float64')
    t=grid.transform;used=0;evaluations=0
    for (x,y,_),weight in zip(locations,weights):
        left=max(0,math.ceil((x-radius-t.c)/t.a-.5));right=min(grid.width,math.floor((x+radius-t.c)/t.a-.5)+1)
        top=max(0,math.ceil((t.f-y-radius)/-t.e-.5));bottom=min(grid.height,math.floor((t.f-y+radius)/-t.e-.5)+1)
        if right<=left or bottom<=top:continue
        evaluations+=(right-left)*(bottom-top)
        contributes=False
        for win in tiled.windows(right-left,bottom-top):
            col,row=left+win.col_off,top+win.row_off
            xs=t.c+(np.arange(col,col+win.width)+.5)*t.a
            ys=t.f+(np.arange(row,row+win.height)+.5)*t.e
            ratio=((xs[None,:]-x)**2+(ys[:,None]-y)**2)/(radius*radius)
            inside=ratio<1
            contributes|=bool(np.any(inside))
            result[row:row+win.height,col:col+win.width]+=weight*(3/(math.pi*radius*radius))*np.where(inside,(1-ratio)**2,0)
        used+=int(contributes)
    return result,used,evaluations


def kernel(data,store):
    _,collection,parent=resolve_source(store,data.source)
    grid,parents=resolve_grid(data,store);parents.insert(0,parent)
    locations=points(collection,grid)
    weights=[]
    for _,_,index in locations:
        feature=collection['features'][index]
        if data.weight_field is None:weight=1.
        else:
            properties=feature.get('properties') or {}
            if data.weight_field not in properties:raise ValueError('权重字段不存在：'+data.weight_field)
            weight=numeric(properties[data.weight_field],'权重',zero=True)
        weights.append(weight)
    values,used,evaluations=kernel_values(locations,weights,grid,data.radius,store)
    if data.area_unit=='km2':values*=1e6
    return surface(store,values,None,grid,parents,'点核密度',{
        'operation':'kernel_density','kernel':'normalized planar quartic; evaluate at pixel centers',
        'formula':'sum(w * 3/(pi*h^2) * (1-d^2/h^2)^2) for d<h',
        'radius_m':data.radius,'point_count':len(locations),'contributing_point_count':used,'weight_sum':float(sum(weights)),
        'weight_field':data.weight_field,'evaluations':evaluations,'boundary_policy':'zero outside source support; include points up to radius beyond output extent; no edge correction'},
        'points/'+('km2' if data.area_unit=='km2' else 'm2'))


def road_cost(data,store):
    _,collection,parent=resolve_source(store,data.source)
    grid,parents=resolve_grid(data,store);parents.insert(0,parent)
    collections=[collection]
    for reference in data.overlays:
        _,other,parent=resolve_source(store,reference);collections.append(other);parents.append(parent)
    forward=Transformer.from_crs(4326,grid.crs,always_xy=True).transform
    pieces=[];unknown=0
    pairs=[(feature,g) for collection in collections for feature,g in zip(collection['features'],geometries(collection,LINES))]
    for feature,g in pairs:
        if g.has_z or getattr(g,'has_m',False):raise ValueError('道路栅格化目前需要二维坐标')
        props=feature.get('properties') or {}
        if data.cost_field:
            rate=numeric(props.get(data.cost_field),'道路阻力字段')
        elif data.class_field:
            if data.class_field not in props:raise ValueError('道路分类字段不存在：'+data.class_field)
            key=str(props[data.class_field]);rate=data.class_costs.get(key,data.road_cost)
            unknown+=key not in data.class_costs
        else:rate=data.road_cost
        if rate>data.background_cost:raise ValueError('道路阻力不能高于非道路阻力；请核对秒/米单位')
        pieces.append((mapping(transform(forward,g)),rate))
    # Later writes win: cheapest line wins at intersections, independent of order.
    pieces.sort(key=lambda item:-item[1])
    import rasterio
    shape=(grid.height,grid.width)
    values=tiled.scratch(store,shape,'float64') if grid.width*grid.height>tiled.MAX_PIXELS else np.empty(shape)
    values.fill(data.background_cost)
    if pieces:
        with rasterio.Env(GDAL_CACHEMAX=32*1024**2):
            rasterize(pieces,out=values,transform=grid.transform,all_touched=data.all_touched)
    road_cells=sum(int((values[w.toslices()]<data.background_cost).sum()) for w in tiled.windows(grid.width,grid.height))
    return surface(store,values,None,grid,parents,'道路阻力',{
        'operation':'road_cost','road_count':len(pieces),'source_batches':len(collections),'default_class_count':unknown,'cost_field':data.cost_field,'class_field':data.class_field,
        'class_costs':data.class_costs if data.class_field else {},'default_road_cost':data.road_cost,'background_cost':data.background_cost,
        'all_touched':data.all_touched,'overlap_policy':'minimum positive road cost; background off-road travel allowed',
        'road_cells':road_cells},'s/m')


def accumulated(values,valid,seeds,grid,connectivity=8,corner_cutting=False,limit=None):
    height,width=values.shape
    nodes=np.arange(height*width,dtype='int32').reshape(values.shape)
    starts=[];ends=[];costs=[]
    directions=[(0,1),(1,0)]+([(1,1),(1,-1)] if connectivity==8 else [])
    for dr,dc in directions:
        r1=slice(0,height-dr);r2=slice(dr,height)
        c1=slice(max(0,-dc),min(width,width-dc));c2=slice(max(0,dc),min(width,width+dc))
        linked=valid[r1,c1]&valid[r2,c2]
        if dr and dc and not corner_cutting:linked &= valid[r1,c2]&valid[r2,c1]
        starts.append(nodes[r1,c1][linked]);ends.append(nodes[r2,c2][linked])
        distance=math.hypot(dc*grid.transform.a,dr*grid.transform.e)
        costs.append(((values[r1,c1][linked]+values[r2,c2][linked])/2)*distance)
    start=np.concatenate(starts);end=np.concatenate(ends);cost=np.concatenate(costs)
    if not np.isfinite(cost).all():raise ValueError('阻力与网格尺度导致链路成本溢出')
    graph=coo_matrix((cost,(start,end)),shape=(height*width,)*2).tocsr()
    result=dijkstra(graph,directed=False,indices=np.asarray(seeds,dtype='int32'),min_only=True,limit=np.inf if limit is None else limit)
    return result.reshape(values.shape)


def disk_distance(store,values,valid,seeds,grid,connectivity,corner_cutting,limit):
    """Multi-source Dijkstra over implicit neighbours; no sparse graph allocation."""
    from heapq import heapify,heappush,heappop
    height,width=values.shape
    result=tiled.scratch(store,values.shape,'float64')
    result.fill(np.inf)
    best=memoryview(result.ravel())
    resistance=memoryview(values.ravel())
    allowed=memoryview(valid.ravel())
    moves=[(0,1),(0,-1),(1,0),(-1,0)]
    if connectivity==8:moves.extend([(1,1),(1,-1),(-1,1),(-1,-1)])
    moves=[(dy,dx,math.hypot(dx*grid.transform.a,dy*grid.transform.e)*.5) for dy,dx in moves]
    heap=[(0.,i) for i in seeds]
    heapify(heap)
    for i in seeds:best[i]=0.
    while heap:
        cost,idx=heappop(heap)
        if cost!=best[idx]:continue
        y,x=divmod(idx,width)
        for dy,dx,half in moves:
            if not (0<=x+dx<width and 0<=y+dy<height):continue
            v=idx+dy*width+dx
            if not allowed[v]:continue
            if dx and dy and not corner_cutting and not (allowed[idx+dx] and allowed[idx+dy*width]):continue
            candidate=cost+(resistance[idx]+resistance[v])*half
            if not math.isfinite(candidate):raise ValueError('阻力与网格尺度导致链路成本溢出')
            if candidate<best[v] and (limit is None or candidate<=limit):
                best[v]=candidate
                heappush(heap,(candidate,v))
    return result


def cost_distance(data,store):
    _,collection,parent=resolve_source(store,data.source)
    descriptor,blob,cost_parent=resolve_raster(store,data.cost)
    with opened(blob,allow_large=True) as ds:
        grid=metric(grid_from(ds))
        large=tiled.needs_windows(descriptor)
        values,valid=tiled.band_grid(store,ds,data.band) if large else band_values(ds,data.band)
        if not valid.any() or any(np.any(values[w.toslices()][valid[w.toslices()]]<=0) for w in tiled.windows(ds.width,ds.height)):
            raise ValueError('阻力栅格需有有效的有限正数（秒/米）；屏障请使用 NoData')
        if ds.units[data.band-1] not in (None,'','s/m'):raise ValueError('阻力栅格声明单位不是秒/米，请先转换')
        locations=points(collection,grid);seeds=set();outside=blocked=0
        for x,y,_ in locations:
            col=math.floor((x-grid.transform.c)/grid.transform.a);row=math.floor((y-grid.transform.f)/grid.transform.e)
            if not 0<=row<grid.height or not 0<=col<grid.width:outside+=1;continue
            if not valid[row,col]:blocked+=1;continue
            seeds.add(row*grid.width+col)
        if not seeds:raise ValueError('设施点没有落在有效阻力像元内；请核对范围、CRS 和屏障')
        args=(values,valid,sorted(seeds),grid,data.connectivity,data.allow_corner_cutting,data.maximum_cost)
        result=disk_distance(store,*args) if large else accumulated(*args)
        reachable=tiled.scratch(store,ds.shape,bool) if large else np.empty(ds.shape,bool)
        for win in tiled.windows(ds.width,ds.height):
            sl=win.toslices()
            reachable[sl]=valid[sl]&np.isfinite(result[sl])
        return surface(store,result,reachable,grid,[parent,cost_parent],'累计成本距离',{
            'operation':'cost_distance','point_count':len(locations),'source_cells':len(seeds),'outside_point_count':outside,'blocked_point_count':blocked,
            'connectivity':data.connectivity,'allow_corner_cutting':data.allow_corner_cutting,'maximum_cost':data.maximum_cost,
            'unreachable_or_limited_cells':int(valid.sum()-reachable.sum()),'calibrated_once':True,
            'link_rule':'mean endpoint resistance * center-to-center distance; multi-source Dijkstra; source cells start at zero',
            'limitations':'isotropic raster travel; no one-way roads, turns, congestion, slope, bridge levels or subcell access distances'},'s')


def output_state(grid):
    bounds=transform_bounds(grid.crs,4326,*(grid.transform.c,grid.transform.f+grid.height*grid.transform.e,grid.transform.c+grid.width*grid.transform.a,grid.transform.f),densify_pts=21)
    band=RasterBand(index=1,name='Output',dtype='float32',nodata=None,nodata_is_nan=True,scale=1.,offset=0.,valid_count=0,minimum=None,maximum=None,mean=None)
    descriptor=RasterDescriptor(id='pending',name='Density / cost',version='pending',created_at=datetime.now(timezone.utc),width=grid.width,height=grid.height,
        count=1,crs=CRS.from_user_input(grid.crs).to_string(),transform=list(grid.transform)[:6],bounds=bounds,byte_size=0,bands=[band],role='generic',provenance={})
    return SourceState(descriptor,fields_known=False)


def preflight(operation,data,sources):
    types=set(sources['source'].descriptor.geometry_types)
    allowed=LINES if operation=='road_cost' else POINTS
    if types-allowed:raise ValueError('输入几何类型不适用')
    for item in sources.get('overlays',[]):
        if set(item.descriptor.geometry_types)-LINES:raise ValueError('其他道路批次必须为线图层')
    if operation=='cost_distance':
        descriptor=sources['cost'].descriptor
        if data.band>descriptor.count:raise ValueError('波段编号超出来源范围')
        grid=metric(grid_from(descriptor))
    else:grid=metric(target_grid(data.grid,sources['reference'].descriptor if data.reference is not None else None))
    return output_state(grid)


def definitions():
    result=[]
    for operation,name,model,handler,description in [
        ('kernel_density','点核密度',KernelDensity,kernel,'在精确米制网格的像元中心计算四次核点密度；固定半径，可选权重与每平方千米单位。'),
        ('road_cost','道路阻力栅格',RoadCost,road_cost,'按道路数值字段或类别阻力生成秒/米栅格，路口取最低阻力，非道路允许给定阻力通行。'),
        ('cost_distance','累计成本距离',CostDistance,cost_distance,'基于道路等阻力面计算到最近设施的最小累计秒数；支持 NoData 屏障和 4/8 邻域。'),
    ]:
        slots=('source','cost') if operation=='cost_distance' else ('source','reference')
        spec=GeoToolSpec(id='raster.'+operation,name=name,description=description,input_schema=model.model_json_schema(),version='1.0.0',output_kind='RasterResult',output_media_type='application/json')
        allowed=LINES if operation=='road_cost' else POINTS
        eligibility=(lambda primary,secondary,allowed=allowed:primary is not None and bool(primary.geometry_types) and set(primary.geometry_types)<=allowed) if operation!='cost_distance' else None
        result.append(Registration(spec,model,handler,slots,partial(preflight,operation),eligibility=eligibility,
            reference_types={**{slot:'geometry' if slot=='source' else 'raster' for slot in slots},**({'overlays':'geometry'} if operation=='road_cost' else {})},
            reference_lists=('overlays',) if operation=='road_cost' else (),
            eligibility_context=(lambda context:context.get('raster') is not None and context.get('dataset') is not None and bool(context['dataset'].geometry_types) and set(context['dataset'].geometry_types)<=POINTS) if operation=='cost_distance' else None))
    return result
