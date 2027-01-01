"""Local project analyses. Road topology is defined by shared vertices, not crossings."""
from collections import defaultdict
from heapq import heappop, heappush
from typing import Literal
import math
import numpy as np
from pydantic import Field
from pyproj import Transformer

from .geometry import regional_crs
from .raster_core import opened, band_values
from .raster_tools import generated
from .registry import Registration, resolve_source, resolve_raster, SourceState
from .resource_models import RasterRef
from .schemas import GeoToolSpec, ToolLocalization, StrictModel, DataRef
from .terrain_tools import TerrainInput, elevation, horizontal_grid


def vector(features, sources, **metadata):
    return dict(type='FeatureCollection',features=features,metadata=metadata),sources


def metrics(values, fields, notes):
    row={key:values[key] for key in fields if key in values}
    return dict(columns=list(row),rows=[row],metadata={'notes':notes})


def positions(fc):
    if not fc['features'] or any(f['geometry']['type']!='Point' for f in fc['features']):
        raise ValueError('请选择非空单点图层')
    return np.array([f['geometry']['coordinates'][:2] for f in fc['features']],float)


def complete_cases(fc,d):
    missing=[i+1 for i,f in enumerate(fc['features']) if (f.get('properties') or {}).get(d.field) is None]
    if missing and d.nulls!='exclude':
        raise ValueError(f'字段 {d.field} 缺失 {len(missing)} 个值，请检查数据，或明确选择排除空值')
    skipped=set(missing)
    return dict(fc,features=[f for i,f in enumerate(fc['features'],1) if i not in skipped]),missing


def numeric(fc,field):
    vals=[(f.get('properties') or {}).get(field) for f in fc['features']]
    if any(type(v) not in (float,int) or not math.isfinite(v) for v in vals):
        raise ValueError('请选择没有空值的数值字段')
    return np.array(vals,float)


def metric(fc):
    return Transformer.from_crs('EPSG:4326',regional_crs(fc,0,batch_dissolve=True),always_xy=True)


class Route(StrictModel):
    source: DataRef=Field(title='道路线网（交叉口需共用顶点）',json_schema_extra={'x-geospace-geometry-types':['LineString','MultiLineString']})
    origins: DataRef=Field(title='起点或救援站',json_schema_extra={'x-geospace-geometry-types':['Point']})
    destinations: DataRef=Field(title='目的地或居民点',json_schema_extra={'x-geospace-geometry-types':['Point']})
    mode: Literal['fastest','shortest','nearest','service']=Field('fastest',title='路网分析方式')
    speed_kmh: float=Field(40,gt=0,le=300,title='默认速度（公里每小时）')
    speed_field: str=Field('',title='速度字段（0 表示封闭）',json_schema_extra={'x-geospace-field-source':'source','x-geospace-numeric-field':True})
    direction_field: str=Field('',title='方向字段（1 正向，-1 逆向，0 双向）',json_schema_extra={'x-geospace-field-source':'source','x-geospace-numeric-field':True})
    snap_m: float=Field(300,ge=0,le=5000,title='最大顶点吸附距离（米）')
    minutes: float=Field(15,gt=0,le=1440,title='保障时限（分钟）')


def route(d,store):
    from scipy.spatial import cKDTree
    _,roads,r=resolve_source(store,d.source)
    _,origins,a=resolve_source(store,d.origins)
    _,destinations,b=resolve_source(store,d.destinations)
    starts,ends=positions(origins),positions(destinations)
    if len(starts)>100 or len(starts)*len(ends)>10000:
        raise ValueError('单次最多 100 个起点、10000 对起讫点')
    proj=metric(roads)
    adj=defaultdict(list)
    for f in roads['features']:
        g=f['geometry']
        if g['type'] not in ('LineString','MultiLineString'):
            raise ValueError('路网需要线要素')
        props=f.get('properties') or {}
        speed=props.get(d.speed_field) if d.speed_field else d.speed_kmh
        way=props.get(d.direction_field) if d.direction_field else 0
        if type(speed) not in (int,float) or not 0<=speed<=300 or way not in (-1,0,1):
            raise ValueError('请核对速度和方向字段，速度范围 0–300，方向为 -1、0 或 1')
        if not speed:
            continue
        for line in ([g['coordinates']] if g['type']=='LineString' else g['coordinates']):
            for u,v in zip(line,line[1:]):
                u,v=tuple(u[:2]),tuple(v[:2])
                dist=math.dist(proj.transform(*u),proj.transform(*v))
                if not dist:
                    continue
                seconds=dist*3.6/speed
                if way>=0:
                    adj[u].append((v,dist,seconds))
                if way<=0:
                    adj[v].append((u,dist,seconds))
                adj.setdefault(u,[])
                adj.setdefault(v,[])
    if not adj or len(adj)*len(starts)>5_000_000:
        raise ValueError('无通行路段或图规模过大，请检查路网或分批计算')
    vertices=list(adj)
    tree=cKDTree(np.column_stack(proj.transform(*np.asarray(vertices).T)))
    dist,indices=tree.query(np.column_stack(proj.transform(*np.vstack([starts,ends]).T)))
    nodes=[vertices[i] if offset<=d.snap_m else None for i,offset in zip(indices,dist)]
    if not all(nodes[:len(starts)]):
        raise ValueError('部分起点超过吸附容差，请检查起点位置和通行路网')
    features,rows=[],[]
    total_vertices=0
    for i,start in enumerate(nodes[:len(starts)]):
        cost={start:(0.,0.,0.)}
        parent={}
        heap=[(0.,start)]
        while heap:
            value,u=heappop(heap)
            if value!=cost[u][0]:
                continue
            for v,length,sec in adj[u]:
                metres,time=cost[u][1]+length,cost[u][2]+sec
                score=metres if d.mode=='shortest' else time
                if v not in cost or score<cost[v][0]:
                    cost[v]=(score,metres,time)
                    parent[v]=u
                    heappush(heap,(score,v))
        candidates=list(enumerate(nodes[len(starts):]))
        if d.mode=='nearest':
            candidates=sorted((x for x in candidates if x[1] in cost),key=lambda x:cost[x[1]][0])[:1] or [(-1,None)]
        for j,end in candidates:
            value=cost.get(end)
            row=dict(origin=i+1,destination=j+1 if j>=0 else None,reachable=value is not None,
                     status='reachable' if value else 'outside_snap' if end is None and j>=0 else 'disconnected',
                     origin_snap_m=round(float(dist[i]),2),destination_snap_m=round(float(dist[len(starts)+j]),2) if j>=0 else None,
                     distance_m=round(value[1],3) if value else None,
                     minutes=round(value[2]/60,5) if value else None,
                     covered=bool(value and value[2]<=60*d.minutes))
            rows.append(row)
            if not value or end==start or (d.mode=='service' and not row['covered']):
                continue
            path=[end]
            while path[-1]!=start:
                path.append(parent[path[-1]])
            total_vertices+=len(path)
            if total_vertices>500000:
                raise ValueError('路径顶点超限，请按起点分批')
            features.append(dict(type='Feature',geometry=dict(type='LineString',coordinates=[list(v) for v in reversed(path)]),properties=row))
    return vector(features,[r,a,b],mode=d.mode,unattached_destinations=nodes[len(starts):].count(None),snap_max_m=float(dist.max()),covered_destinations=len({q['destination'] for q in rows if q['covered']}),
                  report=dict(columns=list(rows[0]),rows=rows,metadata={'notes':'编号从 1 开始。按共享顶点通行，时间不含吸附段。保障范围仅统计输入目的地，重合点和不可达点只列入表格。'}))


class Spatial(StrictModel):
    nulls: Literal['error','exclude']=Field('error',title='空值处理（error 停止，exclude 排除并记录）')
    source: DataRef=Field(title='空间单元')
    field: str=Field(title='数值字段',json_schema_extra={'x-geospace-field-source':'source','x-geospace-numeric-field':True})
    neighbors: int=Field(4,ge=1,le=64,title='最近邻数')
    permutations: int=Field(199,ge=19,le=9999,title='随机置换次数')
    seed: int=Field(42,ge=0,title='随机种子')
    alpha: float=Field(.05,gt=0,lt=1,title='显著性水平')


def bh(p):
    order=np.argsort(p)
    q=np.empty_like(p)
    q[order]=np.minimum.accumulate((p[order]*len(p)/np.arange(1,len(p)+1))[::-1])[::-1].clip(0,1)
    return q


def spatial(d,store):
    from scipy.spatial import cKDTree
    from shapely.geometry import shape
    from .coordinates import transform
    _,fc,src=resolve_source(store,d.source)
    fc,missing=complete_cases(fc,d)
    n=len(fc['features'])
    k=d.neighbors
    if n<=k+1 or n*k*d.permutations>60_000_000:
        raise ValueError('样本数须大于邻居数加一，或请减少邻居数与置换次数')
    proj=metric(fc)
    pts=[transform(proj.transform,shape(f['geometry'])).centroid for f in fc['features']]
    xy=np.array([(p.x,p.y) for p in pts])
    if len(np.unique(xy,axis=0))!=n:
        raise ValueError('存在重合质心，请先汇总')
    idx=cKDTree(xy).query(xy,k=k+1)[1][:,1:]
    x=numeric(fc,d.field)
    if x.std()==0:
        raise ValueError('常量字段无法计算空间自相关')
    z=(x-x.mean())/x.std()
    lag=z[idx].mean(axis=1)
    lisa=z*lag
    global_i=lisa.mean()
    expected=-1/(n-1)
    rng=np.random.default_rng(d.seed)
    hits=0
    local_hits=np.zeros(n)
    star_hits=np.zeros(n)
    for _ in range(d.permutations):
        shuffled=rng.permutation(z)
        test=(shuffled*shuffled[idx].mean(axis=1)).mean()
        hits+=int(abs(test-expected)>=abs(global_i-expected)-1e-12)
        # Draw distinct neighbours conditional on each fixed observation.
        # Each shift is nonzero and unique, giving each focal observation a
        # simple random sample without replacement from the other n-1 units.
        offsets=rng.choice(n-1,k,replace=False)+1
        samples=z[(np.arange(n)[:,None]+offsets)%n].mean(axis=1)
        local_hits+=np.abs(z*(samples-expected*z))>=np.abs(lisa-expected*z*z)-1e-12
        star_hits+=np.abs(shuffled+shuffled[idx].sum(axis=1))>=np.abs(z+k*lag)-1e-12
    gp=(hits+1)/(d.permutations+1)
    lp,sp=[(a+1)/(d.permutations+1) for a in (local_hits,star_hits)]
    lq,sq=bh(lp),bh(sp)
    star=(z+k*lag)/math.sqrt((k+1)*(n-k-1)/(n-1))
    features=[]
    for i,f in enumerate(fc['features']):
        cluster=('H' if z[i]>0 else 'L')+('H' if lag[i]>0 else 'L')
        vals=dict(local_I=float(lisa[i]),lisa_p=float(lp[i]),lisa_q=float(lq[i]),cluster=cluster if lq[i]<=d.alpha else 'NS',
                  gi_star=float(star[i]),gi_p=float(sp[i]),gi_q=float(sq[i]),hotspot=('hot' if star[i]>0 else 'cold') if sq[i]<=d.alpha else 'NS')
        if vals.keys() & (f.get('properties') or {}).keys():
            raise ValueError('输出字段已存在，请先改名')
        features.append({**f,'properties':{**(f.get('properties') or {}),**vals}})
    row=dict(samples=n,excluded=len(missing),moran_i=float(global_i),expected_i=expected,p_value=gp,neighbors=k,permutations=d.permutations,seed=d.seed)
    return vector(features,[src],**row,excluded_rows=missing,report=dict(columns=list(row),rows=[row],metadata={'notes':'UTM 质心 KNN 行标准化。全局双侧随机置换，局部 Moran 固定中心置换，Gi* 包括自身并全局置换。两组局部检验分别使用 BH 校正。'}))


class Surface(StrictModel):
    nulls: Literal['error','exclude']=Field('error',title='空值处理（error 停止，exclude 排除并记录）')
    source: DataRef=Field(title='观测点',json_schema_extra={'x-geospace-geometry-types':['Point']})
    field: str=Field(title='观测值字段',json_schema_extra={'x-geospace-field-source':'source','x-geospace-numeric-field':True})
    reference: RasterRef=Field(title='输出网格模板')
    method: Literal['idw','tin']=Field('idw',title='插值方法')
    neighbors: int=Field(8,ge=1,le=64,title='最近邻数')
    power: float=Field(2,gt=0,le=8,title='距离幂次')


def surface(d,store):
    from scipy.spatial import cKDTree, QhullError
    from scipy.interpolate import LinearNDInterpolator
    _,fc,a=resolve_source(store,d.source)
    fc,missing=complete_cases(fc,d)
    desc,blob,b=resolve_raster(store,d.reference)
    pts=positions(fc)
    values=numeric(fc,d.field)
    from . import windowed_rasters as tiled
    with opened(blob,allow_large=True) as ds:
        if not ds.crs.is_projected:
            raise ValueError('插值请选投影坐标网格，避免以度计算距离')
        xy=np.column_stack(Transformer.from_crs(4326,ds.crs,always_xy=True).transform(*pts.T))
        if len(xy)<3 or len(np.unique(xy,axis=0))!=len(xy) or not np.isfinite(xy).all():
            raise ValueError('至少需要三个分离的有效观测点，请先汇总重合点')
        tree=cKDTree(xy)
        if d.method=='tin':
            try:
                fn=LinearNDInterpolator(xy,values)
            except QhullError:
                raise ValueError('TIN 需要非共线采样点') from None
        def idw(coords,skip=0):
            dist,ix=tree.query(coords,k=list(range(1+skip,1+min(len(xy),d.neighbors+skip))))
            weights=(np.maximum(dist[:,0:1],1e-10)/np.maximum(dist,1e-10))**d.power
            return np.where(dist[:,0]<1e-10,values[ix[:,0]],(values[ix]*weights).sum(1)/weights.sum(1))
        large=tiled.needs_windows(desc)
        out=tiled.scratch(store,ds.shape,'float64') if large else np.empty(ds.shape)
        valid=tiled.scratch(store,ds.shape,bool) if large else np.empty(ds.shape,bool)
        count=0
        for win in tiled.windows(ds.width,ds.height):
            _,mask=band_values(ds,1,window=win)
            values_out=np.full(mask.shape,np.nan)
            rows,cols=np.nonzero(mask)
            for j in range(0,len(rows),30000):
                rr,cc=rows[j:j+30000],cols[j:j+30000]
                coords=np.column_stack(ds.transform @ (cc+win.col_off+.5,rr+win.row_off+.5))
                values_out[rr,cc]=fn(coords) if d.method=='tin' else idw(coords)
            good=mask & np.isfinite(values_out)
            count+=int(good.sum())
            out[win.toslices()],valid[win.toslices()]=values_out,good
        if not count:
            raise ValueError('输出网格与有效插值范围不相交')
        meta=dict(operation=d.method,valid_count=count,samples=len(xy),excluded_rows=missing,excluded=len(missing))
        if d.method=='idw':
            errors=idw(xy,1)-values
            meta.update(loocv_rmse=float(np.sqrt((errors**2).mean())),loocv_mae=float(abs(errors).mean()))
        meta['report']=metrics(meta,('operation','samples','excluded','valid_count','loocv_rmse','loocv_mae'),
                               '留一交叉验证，误差单位与观测字段一致。' if d.method=='idw' else '线性 TIN 仅覆盖观测点凸包与模板有效范围的交集。')
        if large:
            return tiled.from_grid(store,ds,[a,b],d.method.upper()+' / '+d.field,'generic',meta,out,valid)
        result=generated(out,valid,ds,desc,b,d.method.upper()+' / '+d.field,'generic',meta)
        result.sources=[a,b]
        return result


class Sample(StrictModel):
    source: DataRef=Field(title='采样点',json_schema_extra={'x-geospace-geometry-types':['Point']})
    raster: RasterRef=Field(title='待采样栅格')
    field: str=Field('value',min_length=1,max_length=64,title='输出字段前缀')


def sample(d,store):
    _,fc,a=resolve_source(store,d.source)
    desc,blob,b=resolve_raster(store,d.raster)
    pts=positions(fc)
    from .windowed_rasters import TILE
    from rasterio.windows import Window
    with opened(blob,allow_large=True) as ds:
        xy=Transformer.from_crs(4326,ds.crs,always_xy=True).transform(*pts.T)
        from rasterio.transform import rowcol
        rr,cc=rowcol(ds.transform,*xy)
        inside=(rr>=0)&(cc>=0)&(rr<ds.height)&(cc<ds.width)
        features=[{**f,'properties':dict(f.get('properties') or {})} for f in fc['features']]
        groups=defaultdict(list)
        for i in np.flatnonzero(inside):
            groups[(int(rr[i])//TILE*TILE,int(cc[i])//TILE*TILE)].append(i)
        for band in range(1,ds.count+1):
            name=f'{d.field}_{band}'
            for f in features:
                if name in f['properties']:
                    raise ValueError('采样字段已存在，请更换前缀')
                f['properties'][name]=None
            for (row,col),indices in groups.items():
                win=Window(col,row,min(TILE,ds.width-col),min(TILE,ds.height-row))
                vals,valid=band_values(ds,band,window=win)
                for i in indices:
                    y,x=rr[i]-row,cc[i]-col
                    if valid[y,x]:
                        features[i]['properties'][name]=float(vals[y,x])
        missing=[i+1 for i,f in enumerate(features) if f['properties'][d.field+'_1'] is None]
        stats=dict(samples=len(features),bands=ds.count,outside=int((~inside).sum()),first_band_missing=len(missing))
        return vector(features,[a,b],**stats,first_band_null_rows=missing,
                      report=metrics(stats,stats,'首波段空值包括范围外和无数据像元。各波段采样值保留在输出图层的属性表中。'))

class Hydro(TerrainInput):
    operation: Literal['fill','direction','accumulation','streams','watershed']=Field('accumulation',title='水文分析步骤')
    threshold: int=Field(100,ge=1,title='河网阈值（含自身的上游像元数）')
    outlet_row: int | None=Field(None,ge=0,title='出口行（从 0 开始）')
    outlet_col: int | None=Field(None,ge=0,title='出口列（从 0 开始）')
    radius: int=Field(0,ge=0,le=100,title='出口吸附半径（像元）')


def hydro(d,store):
    """One drainage graph for the whole DEM. Window edges are never outlets."""
    from tempfile import TemporaryFile
    from scipy.ndimage import binary_erosion
    from . import windowed_rasters as tiled

    desc,blob,a=resolve_raster(store,d.source)
    with opened(blob,allow_large=True) as ds:
        height,width=ds.height,ds.width
        size=height*width
        large=tiled.needs_windows(desc)
        t=ds.transform
        if t.b or t.d or t.a<=0 or t.e>=0:
            raise ValueError('D8 需要北向上的规则网格')
        if large:
            tiled.check_space(store,width,height,44)

        def grid(dtype):
            if not large:
                return np.empty((height,width),dtype=dtype)
            # Back global D8 state with anonymous scratch files. A worker exit
            # also releases them on cancellation, without leaving task files.
            with TemporaryFile(dir=store.path.parent) as f:
                return np.asarray(np.memmap(f,dtype=dtype,mode='w+',shape=(height,width)))

        filled,valid,seen=grid('float64'),grid(bool),grid(bool)
        count=0
        for win in tiled.windows(width,height):
            z,good,meta=elevation(d,ds,win)
            filled[win.toslices()]=z
            valid[win.toslices()]=good
            count+=int(good.sum())
        if not count:
            raise ValueError('水文分析需要有效高程')
        matrix,units=horizontal_grid(ds)
        meta.update(units)
        queue=[]
        for win in tiled.windows(width,height):
            outer,core=tiled.padded(ds,win,1)
            interior=binary_erosion(valid[outer.toslices()],structure=np.ones((3,3)))[core]
            edge=valid[win.toslices()] & ~interior
            seen[win.toslices()]=edge
            for y,x in zip(*np.where(edge)):
                row,col=int(y)+win.row_off,int(x)+win.col_off
                heappush(queue,(float(filled[row,col]),row*width+col))

        # ESRI clockwise directions. Break elevation ties in global row-major
        # order, independent of tile layout. Flats keep their flood parent.
        steps=((0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1),(-1,0),(-1,1))
        receiver=grid('int64')
        receiver.fill(-1)
        rec=memoryview(receiver.ravel())
        code=grid('uint8')
        code.fill(0)
        levels=memoryview(filled.ravel())
        active=memoryview(valid.ravel())
        visited=memoryview(seen.ravel())
        directions=memoryview(code.ravel())
        changed=0
        while queue:
            level,idx=heappop(queue)
            y,x=divmod(idx,width)
            dx,dy=(matrix[0],-matrix[3]) if len(matrix)==4 else (float(matrix[0][y]),float(matrix[1][y]))
            diagonal=math.hypot(dx,dy)
            slope=0.
            for i,(dr,dc) in enumerate(steps):
                v,u=y+dr,x+dc
                other=v*width+u
                if not (0<=v<height and 0<=u<width and active[other]):
                    continue
                if not visited[other]:
                    visited[other]=True
                    if level>levels[other]:
                        levels[other]=level
                        changed+=1
                    rec[other]=idx
                    directions[other]=1<<((i+4)%8)
                    heappush(queue,(levels[other],other))
                grad=(level-levels[other])/(diagonal if dr and dc else dy if dr else dx)
                if grad>slope:
                    slope=grad
                    rec[idx]=other
                    directions[idx]=1<<i

        meta.update(operation=d.operation,filled_cells=changed,valid_count=count,
                    direction_codes='E 1, SE 2, S 4, SW 8, W 16, NW 32, N 64, NE 128, outlet 0',
                    method='Priority flood, D8 steepest descent, flats route to flood parent, open NoData edges, accumulation includes self')
        role='generic'
        if d.operation=='fill':
            out=filled
            meta['output_unit']='m'
        elif d.operation=='direction':
            out,role=code,'classification'
        else:
            # In-degree never exceeds 8. Reuse a disk-backed FIFO as the
            # topological order for watershed extraction, avoiding Python lists.
            degree=grid('uint8').ravel()
            degree.fill(0)
            accumulation=grid('int64')
            accumulation[:]=valid
            acc=memoryview(accumulation.ravel())
            order=grid('uint32').ravel()
            chunk=tiled.TILE**2
            for start in range(0,size,chunk):
                target=np.asarray(rec[start:start+chunk])
                np.add.at(degree,target[target>=0],1)
            end=0
            for start in range(0,size,chunk):
                sl=slice(start,start+chunk)
                leaves=np.flatnonzero(valid.ravel()[sl] & (degree[sl]==0))
                order[end:end+len(leaves)]=start+leaves
                end+=len(leaves)
            deg,work=memoryview(degree),memoryview(order)
            pos=0
            while pos<end:
                u=work[pos]
                pos+=1
                v=rec[u]
                if v>=0:
                    acc[v]+=acc[u]
                    deg[v]-=1
                    if not deg[v]:
                        work[end]=v
                        end+=1
            if pos!=count:
                raise ValueError('流向存在循环，停止输出')
            out=accumulation
            if d.operation=='streams':
                out,role=code,'mask'
                np.greater_equal(accumulation,d.threshold,out=out)
                meta['threshold']=d.threshold
            elif d.operation=='watershed':
                y,x=d.outlet_row,d.outlet_col
                if y is None or x is None or y>=height or x>=width:
                    raise ValueError('请指定网格内的出口行列')
                top,left=max(0,y-d.radius),max(0,x-d.radius)
                bottom,right=min(height,y+d.radius+1),min(width,x+d.radius+1)
                rr,cc=np.ogrid[top:bottom,left:right]
                window=valid[top:bottom,left:right] & ((rr-y)**2+(cc-x)**2<=d.radius**2)
                if not window.any():
                    raise ValueError('出口吸附范围内无有效高程')
                scores=np.where(window,accumulation[top:bottom,left:right],0)
                row,col=divmod(int(np.argmax(scores)),right-left)
                outlet=(top+row)*width+left+col
                code.fill(0)
                mask=memoryview(code.ravel())
                mask[outlet]=1
                for i in range(end-1,-1,-1):
                    u=work[i]
                    if rec[u]>=0 and mask[rec[u]]:
                        mask[u]=1
                out,role=code,'mask'
                meta.update(outlet=list(divmod(outlet,width)),upstream_cells=int(code.sum()))
        meta['report']=metrics(meta,('operation','valid_count','filled_cells','threshold','outlet','upstream_cells'),
                               'D8 按最陡坡降确定流向，平坦区沿填洼路径排水。汇流累积包含自身，无数据边缘允许出流。')
        if large:
            blocks=((win,out[win.toslices()],valid[win.toslices()]) for win in tiled.windows(width,height))
            dtype='float64' if d.operation=='accumulation' and count>2**24 else 'float32'
            meta['drainage_extent']='whole DEM'
            return tiled.output(store,'D8 / '+d.operation,role,a,meta,width,height,t,ds.crs,blocks,dtype=dtype)
        return generated(out,valid,ds,desc,a,'D8 / '+d.operation,role,meta)


def check(d,sources):
    source=sources['source'].descriptor
    if isinstance(d,Hydro):
        if d.band>source.count:
            raise ValueError('请检查高程波段')
        if d.operation=='watershed' and (d.outlet_row is None or d.outlet_col is None):
            raise ValueError('流域提取需要出口行列')
    else:
        expected={'LineString','MultiLineString'} if isinstance(d,Route) else {'Point'}
        if not isinstance(d,Spatial) and set(source.geometry_types)-expected:
            raise ValueError('输入几何类型与分析要求不符')
        if isinstance(d,Route):
            size=sources['origins'].descriptor.feature_count
            if size>100 or size*sources['destinations'].descriptor.feature_count>10000:
                raise ValueError('单次最多 100 个起点、10000 对起讫点，请按起点拆分')
            for slot in ['origins','destinations']:
                if set(sources[slot].descriptor.geometry_types)-{'Point'}:
                    raise ValueError('起点和目的地需要点图层')
            source=source.model_copy(update={'geometry_types':['LineString']})
        if isinstance(d,(Surface,Spatial)) and sources['source'].fields_known and d.field not in [f.name for f in source.fields]:
            raise ValueError('未找到分析字段')
        if isinstance(d,Surface):
            source=sources['reference'].descriptor
    if isinstance(d,(Surface,Hydro)):
        role='generic'
        if isinstance(d,Hydro):
            role={'direction':'classification','streams':'mask','watershed':'mask'}.get(d.operation,'generic')
        first=source.bands[0].model_copy(update=dict(dtype='float32',scale=1.,offset=0.,unit=None,minimum=None,maximum=None,mean=None))
        source=source.model_copy(update=dict(role=role,count=1,bands=[first]))
    return SourceState(source,fields_known=False)


def extend(module):
    from dataclasses import replace
    items=list(module.registrations)
    for group,ident,name,description,model,fn,slots,rasters,output in [
        ('vector.operations','network.route','道路网络与保障范围','有向路网最短、最快路径，OD 矩阵，最近设施和时限内目的地。仅沿路网共享顶点通行。',Route,route,('source','origins','destinations'),(),False),
        ('vector.operations','statistics.spatial','空间自相关与显著性热点','全局 Moran I、局部 LISA 与 Getis-Ord Gi*，KNN 权重、随机置换和 BH 校正。',Spatial,spatial,('source',),(),False),
        ('raster.analysis','raster.interpolate','点插值与交叉验证','按模板网格进行反距离加权 IDW 或线性 TIN 插值，IDW 同时返回留一验证误差。',Surface,surface,('source','reference'),('reference',),True),
        ('raster.analysis','raster.sample_points','多波段采样至点','按像元位置提取各波段校准值，掩膜和范围外记录为空。',Sample,sample,('source','raster'),('raster',),False),
        ('terrain.analysis','terrain.hydrology','DEM 水文分析','优先队列填洼、D8 流向、汇流累积、河网阈值和出口吸附流域。',Hydro,hydro,('source',),('source',),True),
    ]:
        if group!=module.manifest.id:
            continue
        aliases={
            'network.route':['最近设施','最短路径','路网分析','OD矩阵','service area','shortest path'],
            'statistics.spatial':['全局莫兰指数','局部莫兰指数','热点分析','Moran','LISA','Gi*'],
            'raster.interpolate':['空间插值','IDW','TIN','反距离加权'],
            'raster.sample_points':['值提取至点','栅格采样','sample raster'],
            'terrain.hydrology':['水文分析','流域','填洼','汇流累积','D8','watershed']
        }
        spec=GeoToolSpec(id=ident,name=name,description=description,version='1.0.0',input_schema=model.model_json_schema(),
                         localizations={'zh-CN':ToolLocalization(name=name,description=description,aliases=aliases[ident])},
                         output_kind='RasterResult' if output else 'FeatureCollection',
                         output_media_type='application/json' if output else 'application/geo+json')
        items.append(Registration(spec,model,fn,slots,check,reference_types={key:'raster' for key in rasters}))
    return replace(module,manifest=module.manifest.model_copy(update={'tool_ids':[i.spec.id for i in items]}),registrations=tuple(items))
