"""Project-scoped small multiples, location maps and change figures in physical units."""
import base64
import io
import math
from typing import Literal

import numpy as np
from pydantic import Field
from pyproj import Transformer, CRS
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling, transform_bounds, transform_geom
from shapely.geometry import shape, box

from ..agent_spatial import Study, resolve, require, vectors
from ..band_roles import categorical_band_role
from ..raster_core import opened
from ..schemas import StrictModel
from ..workspace_models import Identifier

RAMPS = dict(RSEI='YlGn', NDVI='YlGn', NDWI='Blues', DEM='terrain', temperature='inferno',
             precipitation='Blues', trend='RdBu_r', landcover='tab10', custom='viridis')
COLORS = ['#a84b33','#dc9657','#e4cd83','#76ad91','#136a59']


class Plate(StrictModel):
    layers: list[Identifier] = Field(min_length=1,max_length=9)
    versions: dict[str,str] | None = None
    zones: Identifier | None = None
    province: Identifier | None = None
    country: Identifier | None = None
    field: str = Field('name',max_length=60)
    labels: list[str] = Field(default_factory=list,max_length=9)
    kind: Literal['series','locator','change','rank','flow','matrix','density']='series'
    companion: Literal['rank','matrix','density'] | None = None
    theme: Literal['RSEI','NDVI','NDWI','DEM','temperature','precipitation','trend','landcover','custom']='RSEI'
    unit: str = Field('',max_length=25)
    limits: tuple[float,float] | None = None
    breaks: list[float] = Field(default_factory=list,max_length=4)
    columns: int = Field(3,ge=1,le=3)
    width: float = Field(180,ge=85,le=240)
    height: float | None = Field(None,ge=55,le=300)
    boxes: dict[str,tuple[float,float,float,float]] = Field(default_factory=dict,max_length=16)
    zoom: tuple[float,float] = (.5,.5)
    dpi: Literal[120,300,600]=300
    fmt: Literal['png','pdf','svg','tiff','proof']='proof'


def placement(p):
    w=p.width
    if p.kind in ('series','change','locator'):
        count=len(p.layers) if p.kind=='series' else 1
        cols=min(count,p.columns)
        rows=math.ceil(count/cols)
        cell=(w-6)/cols
        require(cell>=41,'每张地图至少需要 41 mm，请减少列数')
        h=p.height or round(min(295,rows*min(100,cell*1.06)+26),2)
        row=(h-26)/rows
        require(row>=36,'地图高度不足，请增加图版高度')
        layout={f'map{i}':(4+i%cols*cell,3+i//cols*row,cell-2,row-2) for i in range(count)}
        if p.kind=='locator':
            require(w>=150 and h>=116,'研究区图需至少 150 × 116 mm')
            layout={'map0':(4,3,w*.61-5,h-28),'country':(w*.62,3,w*.35,(h-31)*.32),
                    'province':(w*.62,4+(h-31)*.32,w*.35,(h-31)*.32),
                    'zoom':(w*.62,5+(h-31)*.64,w*.35,(h-31)*.36)}
        layout.update(legend=(5,h-21,w*.57,19),scale=(w*.61,h-18,w*.22,13),north=(w*.86,h-20,w*.11,16))
    else:
        h=p.height or (145 if p.kind=='rank' else 105)
        layout={'chart':(3,3,w-6,h-6)}
    if p.companion:
        require(p.kind in ('series','change') and w>=150,'混排需要双栏地图')
        height=130 if p.companion=='rank' else 82
        layout['chart']=(4,h+1,w-8,height)
        h+=height+4
    require(p.boxes.keys()<=layout.keys(),'图版元素已变化，请重置排版')
    layout.update(p.boxes)
    for name,(x,y,a,b) in layout.items():
        require(0<=x<x+a<=w+.001 and 0<=y<y+b<=h+.001 and min(a,b)>=6,'图版元素越界或过小')
        if name.startswith('map'):
            require(a>=36 and b>=32,'地图过小')
        for other,(u,v,c,d) in layout.items():
            if other!=name:
                require(min(x+a,u+c)-max(x,u)<.001 or min(y+b,v+d)-max(y,v)<.001,
                        f'{name} 与 {other} 重叠，请移动或自动排版')
    return h,layout


def data_for(repo,pid,p):
    ids=list(dict.fromkeys(p.layers+[x for x in (p.zones,p.country,p.province) if x]))
    lookup,rows,versions,_,_=resolve(repo,pid,Study(layers=ids,versions=p.versions))
    require(len(set(p.layers))==len(p.layers),'请勿重复选择时相')
    require(p.kind in ('series','locator') or len(p.layers)>=2,'请至少选择两个时相')
    require(not p.labels or len(p.labels)==len(p.layers),'子图名称数量与输入不匹配')
    labels=p.labels or [lookup[k].name for k in p.layers]
    require(all(0<len(t.strip())<=40 and t.isprintable() for t in labels),'请缩短子图名称')
    arrays=[]
    discrete=[]
    for row in rows[:len(p.layers)]:
        require(row['kind']=='raster','图版输入必须是栅格')
        desc=repo.resource_info(lookup[row['id']].resource,metadata_only=True)['descriptor']
        operation=desc.get('provenance',{}).get('operation')
        item=repo.store.get_raster(desc['id'])
        # resource_info validates the project reference. For a derived layer that
        # reference points to the whole artifact, not to its embedded raster.
        require(item and item[0].version==desc['version'],'数据版本已变化')
        discrete.append(bool(categorical_band_role(item[0],1) or
                             isinstance(operation,dict) and operation.get('operation')=='jenks'))
        with opened(item[1],allow_large=True) as ds:
            if not arrays:
                grid=(ds.crs,ds.transform,ds.shape)
                require(ds.width*ds.height*len(p.layers)<=12_000_000,'单版总量最多 1200 万像元，请先裁剪')
                bounds=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds)
            require((ds.crs,ds.transform,ds.shape)==grid,'请先对齐所有时相的原始网格')
            z=ds.read(1,masked=True,out_dtype='float64').filled(np.nan)*ds.scales[0]+ds.offsets[0]
            if p.theme=='custom' and not discrete[-1] and not p.limits:
                sample=z[np.isfinite(z)]
                if np.any(sample==0) and np.any(sample==1) and np.all((sample==0)|(sample==1)):
                    discrete[-1]=True
            arrays.append(z)
    require(len({r['unit'] for r in rows[:len(p.layers)] if r.get('unit')})<=1,'波段单位不同')
    valid=np.logical_and.reduce([np.isfinite(a) for a in arrays])
    require(valid.any(),'没有共同有效像元')
    for a in arrays:
        a[~valid]=np.nan
    groups={}
    for key in (p.zones,p.country,p.province):
        if key:
            fs=vectors(repo,pid,lookup[key])
            require(0<len(fs)<=500 and all((f.get('geometry') or {}).get('type') in ('Polygon','MultiPolygon') for f in fs),'边界需 1–500 个面要素')
            groups[key]=fs
    return arrays,valid,labels,grid,bounds,versions,groups,discrete


def thematic(fig,axis,p,arrays,labels,grid,bounds,groups,stats):
    from matplotlib import colormaps
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize, ListedColormap
    from matplotlib.patches import Rectangle, ConnectionPatch
    from .layout import context_geometries, draw_geometry

    crs,affine,_=grid
    west,south,east,north=bounds
    lon,lat=(west+east)/2,(south+north)/2
    require(east-west<15 and -80<lat<84,'此图版使用区域 UTM 投影，请按研究区裁剪')
    target=CRS.from_epsg((32600 if lat>=0 else 32700)+min(60,int((lon+180)//6)+1))
    xy=Transformer.from_crs(4326,target,always_xy=True)
    x0,y0,x1,y1=transform_bounds('EPSG:4326',target,*bounds)
    stats['projection']=str(target)
    delta=p.kind=='change'
    frames=[arrays[-1]-arrays[0]] if delta else arrays[:1] if p.kind=='locator' else arrays
    lo=min(float(np.nanmin(a)) for a in frames)
    hi=max(float(np.nanmax(a)) for a in frames)
    signed=delta or p.theme=='trend'
    if p.limits:
        low,high=p.limits
    elif signed:
        vmax=max(abs(lo),abs(hi),1e-8)
        low,high=-vmax,vmax
    else:
        low,high=(lo,hi) if hi>lo else (lo-.5,hi+.5)
    require(math.isfinite(low) and math.isfinite(high) and low<high and (not signed or low==-high),'请检查色域，变化图需正负对称')
    stats.update(limits=[low,high],clipped=bool(lo<low or hi>high))
    cmap=colormaps['BrBG' if delta else RAMPS[p.theme]]
    discrete=stats['categorical']
    require(not discrete or not delta,'类别编码不能直接相减')
    if discrete:
        codes=np.unique(np.concatenate([np.unique(a[np.isfinite(a)]) for a in frames]))
        from .layout import palette
        require(len(codes)<=20,'分类图版最多支持二十类')
        cmap=ListedColormap(palette('tab10',len(codes)))
        low,high=-.5,len(codes)-.5
        stats['codes']=codes.tolist()
    edges=[shape(transform_geom('EPSG:4326',target,f['geometry'])) for f in groups.get(p.zones,[])]
    axes=[]
    for i,a in enumerate(frames):
        ax=axis('map'+str(i),(.6,6,.6,1))
        axes.append(ax)
        res=max(x1-x0,y1-y0)/min(1800,max(a.shape)*2)
        shape_px=(max(1,round((y1-y0)/res)),max(1,round((x1-x0)/res)))
        out=np.full(shape_px,np.nan,dtype='float64')
        reproject(a,out,src_transform=affine,src_crs=crs,dst_transform=from_bounds(x0,y0,x1,y1,shape_px[1],shape_px[0]),
                  dst_crs=target,src_nodata=np.nan,dst_nodata=np.nan,resampling=Resampling.nearest if discrete else Resampling.bilinear)
        if discrete:
            out=np.where(np.isfinite(out),np.searchsorted(codes,out),np.nan)
        ax.imshow(out,extent=(x0,x1,y0,y1),cmap=cmap,vmin=low,vmax=high,interpolation='nearest')
        for geom in edges:
            draw_geometry(ax,geom,'none','#263f44',.3,.7,fill=False)
        ax.set(xlim=(x0,x1),ylim=(y0,y1),xticks=[],yticks=[])
        ax.set_title(f"({chr(97+i)})   "+(labels[-1]+' − '+labels[0] if delta else labels[i]),loc='left',fontsize=8.5,pad=3)
    if p.kind=='locator':
        for name,key,pad in [('country',p.country,18),('province',p.province,2.5)]:
            ax=axis(name,(1,5,1,1))
            region=box(west,south,east,north)
            if key:
                shapes=[shape(f['geometry']) for f in groups[key]]
                require(any(g.intersects(region) for g in shapes),'定位底图与研究区不相交')
                for g in shapes:draw_geometry(ax,g,'#e1e9e7','#637680',.4)
                ax.autoscale_view()
            else:
                ax.set(xlim=(lon-pad*1.7,lon+pad*1.7),ylim=(lat-pad,lat+pad))
                for g in context_geometries('land'):draw_geometry(ax,g,'#e1e9e7','#697984',.28)
                for g in context_geometries('borders'):draw_geometry(ax,g,'none','#697984',.35)
            ax.set(xticks=[],yticks=[],aspect='equal')
            ax.set_title(('(b)  ' if name=='country' else '(c)  ')+('Location' if key else 'Regional context' if name=='country' else 'Study boundary'),loc='left',fontsize=7.5,pad=2)
            if p.zones:
                for f in groups[p.zones]:
                    draw_geometry(ax,shape(f['geometry']),'#cf643b','#833519',.26,.9)
            else:
                draw_geometry(ax,region,'#cf643b','#94381f',.8,.9)
            if name=='country':ax.plot(lon,lat,'o',ms=3,color='#992e17',zorder=6)
        u,v=p.zoom
        require(.15<=u<=.85 and .15<=v<=.85,'放大中心必须位于 15% 至 85% 范围内')
        x=x0+u*(x1-x0);y=y0+v*(y1-y0)
        dx=(x1-x0)*.15;dy=(y1-y0)*.15
        main=axes[0];detail=axis('zoom',(1,5,1,1))
        detail.imshow(out,extent=(x0,x1,y0,y1),cmap=cmap,vmin=low,vmax=high,interpolation='nearest')
        for geom in edges:draw_geometry(detail,geom,'none','#273739',.5,fill=False)
        detail.set(xlim=(x-dx,x+dx),ylim=(y-dy,y+dy),xticks=[],yticks=[])
        detail.set_title('(d)  Detail',loc='left',fontsize=7.5,pad=2)
        main.add_patch(Rectangle((x-dx,y-dy),2*dx,2*dy,fill=False,edgecolor='#903615',linewidth=.9,zorder=7))
        fig.add_artist(ConnectionPatch((x+dx,y-dy),(0,.5),main.transData,detail.transAxes,color='#934624',lw=.55))
    legend=axis('legend',(5,1,5,14))
    bar=fig.colorbar(ScalarMappable(norm=Normalize(low,high),cmap=cmap),cax=legend,orientation='horizontal')
    if discrete:
        bar.set_ticks(range(len(codes)),labels=[str(int(x)) if x.is_integer() else repr(float(x)) for x in codes])
    else:
        ticks=np.linspace(low,high,5)
        if signed:ticks[2]=0
        bar.set_ticks(ticks,labels=[f'{t:.4g}' for t in ticks])
    bar.set_label(('Δ' if delta else '')+('Class' if discrete else p.theme)+(' ('+p.unit+')' if p.unit else ''),labelpad=2)
    fig.canvas.draw()
    sizes=[ax.get_window_extent().width for ax in axes]
    require(max(sizes)-min(sizes)<1,'共享比例尺需所有地图同比例，请统一地图宽高')
    scale=axis('scale')
    scale.axis('off')
    span=(x1-x0)*scale.bbox.width/sizes[0]
    step=10**math.floor(math.log10(span*.77))
    length=max(i*step for i in (1,2,5) if i*step<=span*.77)
    fraction=length/span
    scale.plot([.5-fraction/2,.5+fraction/2],[.32,.32],marker='|',lw=1.1,color='#21323d',transform=scale.transAxes)
    scale.text(.5,.48,f'{length/1000:g} km' if length>=1000 else f'{length:g} m',ha='center',transform=scale.transAxes)
    arrow=axis('north');arrow.axis('off')
    ax,ay=xy.transform(lon,lat);bx,by=xy.transform(lon,lat+.001)
    arrow.annotate('',(.5+.49*(bx-ax)/(by-ay)*arrow.bbox.height/arrow.bbox.width,.65),(.5,.1),xycoords='axes fraction',
                   arrowprops=dict(arrowstyle='-|>',color='#21323d',lw=1.2))
    arrow.text(.5,.68,'N',ha='center',fontsize=7.5)


def analytical(axis,p,arrays,valid,labels,grid,groups,stats):
    from matplotlib import colormaps
    from matplotlib.patches import Rectangle, PathPatch
    from matplotlib.path import Path

    if p.kind=='rank':
        require(p.zones,'请选择分区边界')
        values=[]
        for f in groups[p.zones]:
            geom=transform_geom(4326,grid[0],f['geometry'])
            mask=valid & geometry_mask([geom],valid.shape,transform=grid[1],invert=True)
            if mask.any():
                name=str(f['properties'].get(p.field,''))
                require(name and len(name)<=25,'请指定分区名称字段')
                values.append((float(np.mean(arrays[-1][mask]-arrays[0][mask])),name,int(mask.sum())))
        require(0<len(values)<=40,'有效分区须为 1 至 40 个')
        values.sort(reverse=True)
        stats['zones']=values
        ax=axis('chart',(24,8,7,14))
        ax.set_axisbelow(True);ax.grid(axis='x',lw=.4,color='#dce3e5')
        numbers,names,_=zip(*values)
        bars=ax.barh(range(len(values)),numbers,color=['#197563' if v>=0 else '#ac572e' for v in numbers],height=.62)
        ax.bar_label(bars,fmt='%.4f',padding=3,fontsize=7)
        ax.margins(x=.24,y=.02);ax.axvline(0,color='#314653',lw=.7)
        ax.set_yticks(range(len(values)),labels=names);ax.invert_yaxis()
        ax.set_xlabel('Mean Δ'+p.theme+'    /    '+labels[-1]+' − '+labels[0])
        ax.spines[['left','top','right']].set_visible(False)
        return
    if p.kind=='density':
        from scipy.stats import gaussian_kde
        ax=axis('chart',(14,10,8,14))
        domain=np.linspace(min(np.nanmin(a) for a in arrays),max(np.nanmax(a) for a in arrays),256)
        for i,a in enumerate(arrays):
            sample=a[valid][::math.ceil(valid.sum()/15000)]
            require(len(sample)>1 and np.ptp(sample)>0,'核密度需要有变化的数据')
            ax.plot(domain,gaussian_kde(sample)(domain),color=colormaps['tab10'](i),lw=1.25,label=labels[i])
        ax.legend(loc='lower center',bbox_to_anchor=(.5,1),ncol=len(labels),frameon=False)
        ax.set(xlabel=p.theme,ylabel='Density')
        ax.spines[['top','right']].set_visible(False)
        return
    cuts=p.breaks or ([.2,.4,.6,.8] if p.theme=='RSEI' else [])
    require(cuts and sorted(set(cuts))==cuts and all(math.isfinite(n) for n in cuts),'请提供 1–4 个递增分界点')
    n=len(cuts)+1
    pairs=[]
    for a,b in zip(arrays,arrays[1:]):
        cell=np.searchsorted(cuts,a[valid],side='right')*n+np.searchsorted(cuts,b[valid],side='right')
        pairs.append(np.bincount(cell,minlength=n*n).reshape(n,n))
    stats.update(breaks=cuts,adjacent_counts=[m.tolist() for m in pairs])
    if p.kind=='matrix':
        ax=axis('chart',(19,11,10,16))
        first,last=arrays[0],arrays[-1]
        code=np.searchsorted(cuts,first[valid],side='right')*n+np.searchsorted(cuts,last[valid],side='right')
        matrix=np.bincount(code,minlength=n*n).reshape(n,n)
        stats['matrix']=matrix.tolist()
        ax.imshow(matrix,cmap='Blues',vmin=0,aspect='auto')
        for (i,j),count in np.ndenumerate(matrix):
            ax.text(j,i,f'{count:,}',ha='center',va='center',color='white' if count>.55*matrix.max() else '#223543')
        for setter in [ax.set_xticks,ax.set_yticks]:
            setter(range(n),labels=[f'C{k+1}' for k in range(n)])
        ax.set(xlabel=labels[-1],ylabel=labels[0])
        ax.set_title('Pixel counts',fontsize=9,loc='left')
        return
    ax=axis('chart',(9,10,10,14))
    ax.set(xlim=(-.08,len(arrays)-.92),ylim=(-.10,1.09));ax.axis('off')
    factor=.84/valid.sum()
    for i,mat in enumerate(pairs):
        origin=mat.sum(axis=1);dest=mat.sum(axis=0)
        def starts(size):
            return np.r_[0,np.cumsum(size[:-1])]*factor+np.arange(n)*.16/(n-1)
        left,right=starts(origin),starts(dest)
        for v,base,sizes in ((i,left,origin),(i+1,right,dest)):
            if v==i and i:continue
            ax.text(v,1.04,labels[v],ha='center',weight='bold')
            for j,count in enumerate(sizes):
                ax.add_patch(Rectangle((v-.018,base[j]),.036,count*factor,color=COLORS[j],lw=0,zorder=3))
                if count and (v==0 or v==len(pairs)):
                    ax.text(v+(-.034 if v==0 else .034),base[j]+count*factor/2,f'C{j+1}',ha='right' if v==0 else 'left',va='center')
        for (k,j),count in np.ndenumerate(mat):
            if not count:continue
            a,b=left[k],right[j];d=count*factor
            vertices=[(i+.018,a),(i+.5,a),(i+.5,b),(i+.982,b),(i+.982,b+d),(i+.5,b+d),(i+.5,a+d),(i+.018,a+d),(i+.018,a)]
            ax.add_patch(PathPatch(Path(vertices,[1,4,4,4,2,4,4,4,79]),fc=COLORS[k],alpha=.48,lw=0))
            left[k]+=d;right[j]+=d
    ax.text(.5,-.04,p.theme+'    /    '+ '    '.join(['C1 < '+str(cuts[0])]+[f'C{i+2} ≥ {v:g}' for i,v in enumerate(cuts)]),
            ha='center',transform=ax.transAxes,fontsize=7)


def produce(repo,pid,p):
    from .layout import LOCK, apply_font, rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    h,layout=placement(p)
    require(p.width*h*(p.dpi/25.4)**2<=28e6,'超过 2800 万像素，请缩小尺寸或降低 DPI')
    arrays,valid,labels,grid,bounds,versions,groups,discrete=data_for(repo,pid,p)
    if any(discrete):
        require(all(discrete),'分类与连续栅格不能混用同一色带')
        p=p.model_copy(update={'limits':None})
    categorical=p.theme=='landcover' or any(discrete)
    require(not categorical or not p.companion,'类别编码不能直接进行连续统计')
    require(not categorical or p.kind in ('series','locator'),'类别请使用分类地图，避免对编码作连续分析')
    stats=dict(valid=int(valid.sum()),categorical=categorical,resampling='nearest' if categorical else 'bilinear')
    if not categorical:
        stats['means']=[float(a[valid].mean()) for a in arrays]
    with LOCK,rc_context({'font.size':8,'axes.linewidth':.55,'text.parse_math':False,'axes.unicode_minus':False,
                          'text.usetex':False,'svg.fonttype':'path','pdf.fonttype':42,'text.color':'#192f39',
                          'axes.edgecolor':'#53636b','xtick.labelsize':7,'ytick.labelsize':7}):
        fig=Figure(figsize=(p.width/25.4,h/25.4),dpi=p.dpi)
        FigureCanvasAgg(fig)
        def axis(name,padding=(0,0,0,0)):
            x,y,w,t=layout[name]
            l,u,r,b=padding
            require(w>l+r+2 and t>u+b+2,'元素空间不足')
            return fig.add_axes([(x+l)/p.width,1-(y+t-b)/h,(w-l-r)/p.width,(t-u-b)/h],label=name)
        try:
            if p.kind in ('series','locator','change'):
                thematic(fig,axis,p,arrays,labels,grid,bounds,groups,stats)
                if p.companion:
                    analytical(axis,p.model_copy(update={'kind':p.companion}),arrays,valid,labels,grid,groups,stats)
            else:
                analytical(axis,p,arrays,valid,labels,grid,groups,stats)
            apply_font(fig);fig.canvas.draw();apply_font(fig);fig.canvas.draw()
            renderer=fig.canvas.get_renderer()
            occupied=[]
            for ax in fig.axes:
                bb=ax.get_tightbbox(renderer)
                require(bb.x0>=0 and bb.y0>=0 and bb.x1<=fig.bbox.width and bb.y1<=fig.bbox.height,'文字越界，请缩短标签或增大图幅')
                require(not any(bb.overlaps(other) for other in occupied),'图版内容碰撞，请增加间距')
                occupied.append(bb)
                for texts in (ax.get_xticklabels(),ax.get_yticklabels(),ax.texts):
                    boxes=[]
                    for t in texts:
                        if not t.get_text() or not t.get_visible():continue
                        rect=t.get_window_extent(renderer)
                        require(not any(rect.overlaps(b) for b in boxes),'标注过密，请增加图幅或缩短标签')
                        boxes.append(rect)
            stream=io.BytesIO()
            fmt='png' if p.fmt=='proof' else p.fmt
            options={'pil_kwargs':{'compression':'tiff_lzw'}} if fmt=='tiff' else {}
            fig.savefig(stream,format=fmt,dpi=p.dpi,**options)
            require(stream.tell()<32*1024**2,'输出超过 32 MiB，请降低分辨率')
        finally:
            fig.clear()
    current={l.id:l.resource.version for l in repo.get_project(pid).layers}
    require(versions.items()<=current.items(),'数据已更新，请重新生成')
    zh,en={'series':('多期空间分布','Spatial distribution'),'change':('末期减初期','Last minus first'),
           'locator':('研究区与局部放大','Study area and detail'),'density':('核密度分布','Kernel density'),
           'rank':('分区平均变化','Mean change by zone'),'matrix':('首末期等级转移矩阵','First-to-last transition matrix'),
           'flow':('相邻时相等级转移','Transitions between consecutive observations')}[p.kind]
    if p.companion:
        zh+='与'+dict(rank='分区变化',matrix='等级转移',density='密度分布')[p.companion]
        en+=' and '+dict(rank='zonal changes',matrix='class transitions',density='density estimates')[p.companion]
    dates=' / '.join(labels[:1] if p.kind=='locator' else labels)
    note=f"共同有效像元 {stats['valid']:,}，原始网格第 1 波段。"
    if 'breaks' in stats:note+='按像元数统计，分界值归入高一级。分界点 '+str(stats['breaks'])
    if p.kind=='density':note+='每期等间隔抽取至多 15000 个有效值，Scott 带宽。'
    if p.kind=='locator' and not (p.country and p.province):note+='缺失上级边界时使用 Natural Earth 示意，正式发表前请替换和核审。'
    if p.kind=='rank' or p.companion=='rank':note+='像元中心纳入，未作面积加权。'
    if stats.get('clipped'):note+='存在超出色限的有效值，已使用端点色。'
    if 'projection' in stats:note+=f"显示投影 {stats['projection']}，"+('分类最近邻。' if categorical else '连续值双线性显示。')
    english=f"{stats['valid']:,} valid source cells shared across inputs, band 1."
    if 'breaks' in stats:english+=' Pixel counts, lower bounds inclusive. Breaks '+str(stats['breaks'])+'.'
    if 'zones' in stats:english+=' Cell centre inclusion, unweighted means.'
    if 'projection' in stats:english+=' Display CRS '+stats['projection']+'.'
    if p.kind=='density':english+=' Gaussian KDE with Scott bandwidth, systematic subsample of up to 15,000 cells per date.'
    if p.kind=='locator' and not (p.country and p.province):english+=' Natural Earth context for orientation only.'
    theme='Class' if categorical and p.theme!='landcover' else p.theme
    return dict(methods_en=english,recipe={**p.model_dump(mode='json'), 'versions':versions}, boxes=layout,height=h,stats=stats,
                caption=[theme+' '+zh+'（'+dates+'）',en+' of '+theme+' ('+dates+')'],methods=note,
                image=base64.b64encode(stream.getvalue()).decode())
