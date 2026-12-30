"""Bounded project-scoped comparison. Preview and original-grid execution."""
import base64
import csv
import hashlib
import io
import json
import zipfile
from datetime import date
from typing import Annotated, Literal

import numpy as np
from pydantic import Field
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.io import MemoryFile
from shapely.geometry import shape, box, Polygon
from shapely.ops import transform as project_shape, unary_union

from .schemas import StrictModel
from .registry import ToolError
from .workspace_models import Identifier
from .scene_analysis import Point
from .raster_core import opened, png
from .scene_cache import display_handle

Band = Annotated[int, Field(ge=1,le=256)]


class Study(StrictModel):
    action: Literal['inspect','compare','bundle']='inspect'
    layers: list[Identifier] = Field(min_length=1,max_length=32)
    bands: tuple[Band,Band]=(1,1)
    resolution: Literal['preview','native']='preview'
    mode: Literal['continuous','classes','coverage']='continuous'
    tolerance: float=Field(default=0,ge=0,le=1e12,allow_inf_nan=False)
    polygon: list[Point] | None=Field(default=None,min_length=3,max_length=256)
    boundary: Identifier | None=None
    feature: int | None=Field(default=None,ge=0)
    dates: tuple[date,date] | None=None
    include_project: bool=False
    versions: dict[str,str] | None=None


def require(ok,msg):
    if not ok:
        raise ToolError(msg,422)


def vectors(repo,pid,layer):
    content=repo.layer_content(pid,layer.id)
    require(content['kind']=='vector','请选择本地矢量图层')
    features=content['geojson']['features']
    require(len(features)<=50000,'矢量超过 5 万个要素，请先裁剪')
    return features


def resolve(repo,pid,req):
    p=repo.get_project(pid)
    lookup={l.id:l for l in p.layers}
    ids=list(dict.fromkeys(req.layers+([req.boundary] if req.boundary else [])))
    require(all(i in lookup for i in ids),'图层已移除或不属于当前工程')
    versions={i:lookup[i].resource.version for i in ids}
    if req.versions is not None and versions!=req.versions:
        raise ToolError('输入数据版本已变化，请重新预检',409)
    if req.dates:
        require(req.dates[0]<=req.dates[1],'时间范围顺序错误')
    require(req.boundary or req.feature is None,'请指定行政区图层')
    rows=[]
    issues=[]
    for index,i in enumerate(req.layers):
        layer=lookup[i]
        info=repo.resource_info(layer.resource,metadata_only=True)
        d=info['descriptor']
        kind=info['kind']
        row=dict(id=i,name=layer.name,kind=kind,version=versions[i],resource=layer.resource.id,
                 crs='OGC:CRS84' if kind=='vector' else d.get('crs'),bounds=d.get('bounds') or d.get('bbox'))
        rows.append(row)
        if kind=='raster':
            band=req.bands[min(1,index)]
            row.update(size=[d['width'],d['height']],count=d['count'],role=d.get('role'),transform=d['transform'])
            row['resolution']=[float(np.hypot(d['transform'][a],d['transform'][b])) for a,b in [(0,3),(1,4)]]
            if band>d['count']:
                issues.append(layer.name+' 缺少所选波段')
                continue
            b=d['bands'][band-1]
            row.update(band=band,band_name=b['name'],unit=b.get('unit'),nodata=b.get('nodata'),
                       valid_count=b.get('valid_count'),scale=b.get('scale'),offset=b.get('offset'))
            if b.get('nodata_is_nan'):
                row['nodata']='NaN'
            if row['nodata'] is None:
                issues.append(layer.name+' 未声明 NoData，不会擅自排除零值')
            if not row['unit']:
                issues.append(layer.name+' 缺少波段单位，请确认量纲和波段含义')
        elif kind=='vector':
            row.update(features=d.get('feature_count'),geometry=d.get('geometry_types'))
        else:
            issues.append(layer.name+' 需先转换为本地图层')
    if len({r['crs'] for r in rows})>1:
        issues.append('坐标系不同，比较时将投影至同一等面积网格')
    rasters=[r for r in rows if r['kind']=='raster']
    if len(rasters)>1:
        for key,msg in [('resolution','分辨率不同'),('transform','像元网格不对齐'),('unit','波段单位不一致'),('band_name','波段名称不同')]:
            if any(r.get(key)!=rasters[0].get(key) for r in rasters[1:]):
                issues.append(msg)
    if req.dates:
        issues.append('日期作为研究时段记录，输入影像的获取日期需自行核对')
    bounds=[row['bounds'] for row in rows if row['bounds']]
    if len(bounds)>1 and (max(b[0] for b in bounds)>min(b[2] for b in bounds) or max(b[1] for b in bounds)>min(b[3] for b in bounds)):
        issues.append('图层范围不相交')
    if req.polygon:
        poly=Polygon(req.polygon)
        require(poly.is_valid and poly.area>0,'手绘范围无效，请避免自交')
    else:
        poly=None
    if req.boundary:
        features=vectors(repo,pid,lookup[req.boundary])
        if req.feature is not None:
            require(req.feature<len(features),'行政区要素已失效')
            features=[features[req.feature]]
        require(0<len(features)<=3000,'请指定一个行政区或减少边界要素')
        shapes=[shape(f['geometry']) for f in features if f.get('geometry')]
        require(shapes and all(g.geom_type in ('Polygon','MultiPolygon') and g.is_valid for g in shapes),'边界需要有效面要素')
        area=unary_union(shapes)
        poly=area if poly is None else area.intersection(poly)
        require(poly.area>0,'研究范围与边界无交集')
    return lookup,rows,versions,issues,poly


def sample(repo,pid,layer,row,grid,forward):
    width,height,transform=grid
    if row['kind']=='vector':
        shapes=[]
        for f in vectors(repo,pid,layer):
            if not f.get('geometry'):
                continue
            geom=shape(f['geometry'])
            require(geom.is_valid,'请先修复无效矢量几何')
            if not geom.is_empty:
                shapes.append(project_shape(forward.transform,geom))
        return rasterize(shapes,out_shape=(height,width),transform=transform,default_value=1,
                         fill=0,dtype='uint8').astype(float) if shapes else np.zeros((height,width))
    item=repo.store.get_raster(row['raster_id'])
    require(item is not None,'找不到栅格数据')
    desc,handle=item
    with opened(display_handle(handle,desc),allow_large=True) as ds:
        band=row['band']
        with WarpedVRT(ds,crs='EPSG:6933',width=width,height=height,transform=transform,
                       dtype='float64',nodata=np.nan,warp_mem_limit=48) as vrt:
            arr=vrt.read(band,masked=True).filled(np.nan)
            return arr*ds.scales[band-1]+ds.offsets[band-1]


def encoded(img):
    return base64.b64encode(png(img)).decode('ascii')


def pictures(left,right,valid,plus,minus):
    height,width=valid.shape
    colors=np.zeros((height,width,4),dtype='uint8')
    colors[valid]=[205,215,226,255]
    colors[plus]=[210,86,27,255]
    colors[minus]=[25,111,204,255]
    lo=min(left[valid].min(),right[valid].min())
    hi=max(left[valid].max(),right[valid].max())
    def picture(z):
        img=np.zeros_like(colors)
        t=(z[valid]-lo)/max(hi-lo,1e-15)
        img[valid,:3]=np.array([233,245,250])-t[:,None]*[220,170,133]
        img[valid,3]=255
        return encoded(img)
    return [picture(left),picture(right),encoded(colors)]


def compare(repo,pid,req,stream=None):
    if stream is not None:
        require(req.resolution=='native' and req.action=='bundle' and req.versions and not req.include_project,'请先运行原始网格比较')
    layers,rows,versions,issues,poly=resolve(repo,pid,req)
    report=dict(layers=rows,versions=versions,issues=issues,parameters=req.model_dump(mode='json',exclude_none=True,exclude={'action','versions','include_project'}))
    if req.action=='inspect':
        return report
    require(len(rows)==2,'比较需要两项输入')
    kind=rows[0]['kind']
    require(all(row['kind']==kind and row['bounds'] for row in rows),'需要两个同类型且具备有效范围的图层')
    require(kind==('vector' if req.mode=='coverage' else 'raster'),'矢量请选择要素覆盖模式，栅格请选择连续值或分类模式')
    if kind=='raster':
        require(all('band' in row for row in rows),'波段不存在')
        units={row['unit'] for row in rows if row['unit']}
        require(len(units)<=1,'单位不一致，请先换算')
        for row in rows:
            row['raster_id']=repo.resource_info(layers[row['id']].resource,metadata_only=True)['descriptor']['id']
    if req.resolution=='native':
        from .native_study import scan, write_archive
        require(kind=='raster','原始网格仅支持栅格')
        if stream is not None:
            return write_archive(repo,pid,req,report,poly,stream)
        require(req.action=='compare','原始网格请使用流式下载')
        return scan(repo,pid,req,report,poly)
    a,b=[row['bounds'] for row in rows]
    if kind=='raster':
        bounds=[max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
        require(bounds[0]<bounds[2] and bounds[1]<bounds[3],'栅格无共同分析范围')
    else:
        bounds=[min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])]
        for i in (0,1):
            if bounds[i]==bounds[i+2]:
                bounds[i]-=.001
                bounds[i+2]+=.001
    domain=box(*bounds)
    if poly is not None:
        domain=domain.intersection(poly)
    require(not domain.is_empty and domain.area>0,'选区和数据没有共同覆盖')
    w,s,e,n=domain.bounds
    require(-86<=s<n<=86 and 0<e-w<=180,'区域超出支持范围，请分区处理')
    forward=Transformer.from_crs('OGC:CRS84','EPSG:6933',always_xy=True)
    extent=project_shape(forward.transform,domain)
    x0,y0,x1,y1=extent.bounds
    cell=max(x1-x0,y1-y0)/384
    width,height=[max(1,round(v/cell)) for v in (x1-x0,y1-y0)]
    transform=from_bounds(x0,y0,x1,y1,width,height)
    grid=width,height,transform
    mask=rasterize([extent],out_shape=(height,width),transform=transform).astype(bool)
    left,right=[sample(repo,pid,layers[row['id']],row,grid,forward) for row in rows]
    valid=mask&np.isfinite(left)&np.isfinite(right)
    require(valid.any(),'共同范围没有有效像元')
    delta=right-left
    if req.mode=='classes':
        plus=valid&(left!=right)
        minus=np.zeros_like(plus)
        pairs,freq=np.unique(np.stack([left[valid],right[valid]],axis=1),axis=0,return_counts=True)
        require(len(freq)<=1024,'转移组合过多，请检查分类数据或选用连续值')
        report['transitions']=[[float(l),float(r),int(count)] for (l,r),count in zip(pairs,freq)]
    else:
        tol=req.tolerance if kind=='raster' else 0
        plus,minus=valid&(delta>tol),valid&(delta< -tol)
    changed=plus|minus
    report['grid']=dict(crs='EPSG:6933',width=width,height=height,transform=list(transform)[:6],
                        bounds_wgs84=[w,s,e,n],cell_m2=abs(transform.a*transform.e))
    report['metrics']=dict(valid=int(valid.sum()),excluded=int((mask&~valid).sum()),
                           changed=int(changed.sum()),changed_pct=float(changed.sum()/valid.sum()*100))
    if req.mode!='classes':
        report['metrics'].update(increased=int(plus.sum()),decreased=int(minus.sum()))
    if req.mode=='continuous':
        report['metrics']['mean_delta']=float(delta[valid].mean())
    if kind=='vector':
        issues.append('按要素覆盖像元比较，点线不代表真实面积，同一像元内的变动可能不可见')
    issues.append('EPSG:6933 共同网格最近邻采样，最长边 384 格，仅供探索性比较')
    report['images']=pictures(left,right,valid,plus,minus)
    require(all(versions.get(l.id,l.resource.version)==l.resource.version for l in repo.get_project(pid).layers)
            and versions.keys()<={l.id for l in repo.get_project(pid).layers},'计算期间输入发生变化')
    if req.action=='bundle':
        archive=None
        if req.include_project:
            from .project_packages import export_package
            package=export_package(repo,pid)
            with package.stream as stream:
                require(package.size<=12*1024*1024,'原始工程超过 12 MiB，请取消勾选并单独导出工程')
                archive=stream.read()
            current={l.id:l.resource.version for l in repo.get_project(pid).layers}
            require(versions.items()<=current.items(),'导出期间输入发生变化')
        return bundle(report,left,right,valid,changed,transform,archive)
    return report


def bundle(report,left,right,valid,changed,transform,archive):
    images=report.pop('images')
    grid=report['grid']
    files={'project.geospace.zip':archive} if archive else {}
    for key,value in zip(['A','B','difference'],images):
        files[key+'.png']=base64.b64decode(value)
    def table(rows):
        buf=io.StringIO()
        csv.writer(buf).writerows(rows)
        return buf.getvalue().encode('utf-8-sig')
    files['statistics.csv']=table([list(report['metrics']),list(report['metrics'].values())])
    if 'transitions' in report:
        files['transitions.csv']=table([['from','to','cells'],*report['transitions']])
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',crs=grid['crs'],transform=transform,width=grid['width'],height=grid['height'],
                      count=3,dtype='float64',compress='deflate',nodata=np.nan) as ds:
            for idx,(name,z) in enumerate([('A',left),('B',right),('changed',changed)],1):
                ds.write(np.where(valid,z,np.nan),idx)
                ds.set_band_description(idx,name)
        files['comparison.tif']=mem.read()
    files['study.json']=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False).encode()
    files['methods.md']=('# 空间比较方法\n\n输入图层和版本见 study.json。按研究范围投影至 EPSG:6933，使用共同有效像元。'
        '栅格 A 与 B 按共同交集最近邻采样，矢量按并集范围栅格化。连续值按 B 减 A 判断是否超出容差，分类比较类别编码，矢量比较覆盖。'
        '有效像元数为 '+str(report['metrics']['valid'])+'。\n\n'+ '\n'.join(report['issues'])+
        '\n\ncomparison.tif 含 A、B 和变化标记三波段。使用项目内原输入与 study.json 中的版本和参数可重新计算。日期为研究标签。\n').encode()
    svg=['<svg xmlns="http://www.w3.org/2000/svg" width="180mm" height="82mm" viewBox="0 0 1200 547"><rect width="100%" height="100%" fill="white"/>']
    for i,(label,img) in enumerate(zip(['(a) A','(b) B','(c) Change'],images)):
        x=20+i*395
        svg.append(f'<text x="{x}" y="40" font-family="sans-serif" font-size="22">{label}</text><image x="{x}" y="55" width="370" height="370" href="data:image/png;base64,{img}"/>')
    notes='Orange: changed class' if 'transitions' in report else 'Orange: increase    Blue: decrease'
    svg.append(f'<text x="20" y="470" font-size="20">{notes}    Grey: unchanged    White: excluded</text>')
    svg.append('<text x="20" y="510" font-size="18">EPSG:6933    Sampled comparison    A and B share a common intensity scale</text></svg>')
    files['figure.svg']=''.join(svg).encode()
    files['SHA256SUMS']=''.join(hashlib.sha256(v).hexdigest()+'  '+k+'\n' for k,v in files.items()).encode()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as out:
        for key,data in files.items():
            out.writestr(key,data)
    return {'zip':base64.b64encode(buf.getvalue()).decode()}
