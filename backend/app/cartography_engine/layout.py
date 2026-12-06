"""Offline figure layout, context layers, geodesic decorations and safe assets."""
import gzip,io,json,math,os,threading
from functools import lru_cache
from pathlib import Path
import numpy as np
from pyproj import Geod,Transformer
from shapely.geometry import shape
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib import colormaps,rc_context
import matplotlib.patheffects as pe
from matplotlib.font_manager import FontProperties,fontManager,findfont
from matplotlib.ft2font import FT2Font
from matplotlib.patches import PathPatch,Patch
from matplotlib.path import Path as MplPath
from .models import PRESETS
from .projection import projected_geometry

LOCK=threading.RLock()
GEOD=Geod(ellps='WGS84')

@lru_cache(maxsize=5)
def context_geometries(name):
    body=json.loads(gzip.decompress((Path(__file__).parent/'data'/(name+'.json.gz')).read_bytes()))
    return tuple(shape(geometry) for geometry in body)

def draw_geometry(ax,geometry,color,edge='#333333',width=.3,alpha=1,size=25,fill=True,zorder=3):
    if geometry.is_empty:return
    kind=geometry.geom_type
    if kind.startswith('Multi') or kind=='GeometryCollection':
        for part in geometry.geoms:draw_geometry(ax,part,color,edge,width,alpha,size,fill,zorder)
    elif kind=='Point':ax.scatter([geometry.x],[geometry.y],s=size,c=[color],edgecolors=edge,linewidths=width,alpha=alpha,zorder=zorder)
    elif kind in ('LineString','LinearRing'):
        x,y=geometry.xy;ax.plot(x,y,color=color,lw=max(width,.3),alpha=alpha,zorder=zorder)
    elif kind=='Polygon':
        from shapely.geometry.polygon import orient
        geometry=orient(geometry,sign=1)
        vertices=[];codes=[]
        for ring in (geometry.exterior,*geometry.interiors):
            points=[point[:2] for point in ring.coords]
            vertices.extend(points);codes.extend([MplPath.MOVETO]+[MplPath.LINETO]*(len(points)-2)+[MplPath.CLOSEPOLY])
        ax.add_patch(PathPatch(MplPath(vertices,codes),facecolor=color if fill else 'none',edgecolor=edge,linewidth=width,alpha=alpha,zorder=zorder))

def palette(name,n):
    if name not in colormaps:raise ValueError('unknown matplotlib colormap')
    cmap=colormaps[name]
    return [cmap(.5 if n==1 else i/(n-1)) for i in range(n)]

def has_cjk(*texts):
    return any('\u4e00'<=c<='\u9fff' for text in texts if isinstance(text,str) for c in text)

def is_chinese_map(data, extra_texts=()):
    return has_cjk(data.title, data.subtitle, data.source_label, data.legend_title, *extra_texts)

def localized_crs_name(crs, chinese=False):
    raw = crs.name if crs.name != 'unknown' else crs.coordinate_operation.method_name
    if not chinese:
        return raw
    translated = raw
    for src, dst in (
        ('Albers Equal Area', 'Albers 等面积投影'),
        ('Lambert Conformal Conic', 'Lambert 等角圆锥投影'),
        ('Transverse Mercator', '横轴墨卡托投影'),
        ('Web Mercator', 'Web 墨卡托投影'),
        ('Mercator', '墨卡托投影'),
    ):
        if src in translated:
            translated = translated.replace(src, dst)
    if translated == 'WGS 84':
        return 'WGS 84 地理坐标系'
    return translated

def prepare(data,bounds,crs,transformer,projected,budget=None):
    w,h,dpi=PRESETS[data.preset];w,h=data.figsize or (w,h);dpi=data.dpi or dpi
    fig=Figure(figsize=(w,h),dpi=dpi,facecolor=data.background);FigureCanvasAgg(fig)
    loc=data.legend_loc
    if loc=='auto' and w<6:loc='outside bottom'
    rect=[.10,.17,.69,.65] if data.legend and loc in ('auto','outside right') else [.25,.17,.65,.65] if data.legend and loc=='outside left' else [.10,.34,.83,.48] if data.legend and loc=='outside bottom' else [.10,.17,.83,.65]
    if data.legend_loc=='auto' and w<6 and data.legend:rect=[.10,.50,.83,.32]
    ax=fig.add_axes(rect);ax.set_facecolor('#d9e9f2' if 'ocean' in data.basemap else data.background);ax.set_aspect('equal',adjustable='box');ax._geospace_legend_loc=loc
    colors={'land':'#ecebe0','coastline':'#82857d','borders':'#818181','lakes':'#bbdce9','rivers':'#81b5cb'}
    for name in data.basemap:
        if name=='ocean':continue
        for geom in context_geometries(name):
            clipped=projected_geometry(geom,transformer,bounds,budget)
            draw_geometry(ax,clipped,colors[name],colors[name],.35,fill=name in ('land','lakes'),zorder=0)
    x0,y0,x1,y1=projected;ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
    ax.tick_params(labelsize=7*data.font_scale,length=2)
    if data.graticule:
        west,south,east,north=bounds
        for lon in np.linspace(west,east,6):
            x,y=transformer.transform(np.full(101,lon),np.linspace(south,north,101));ax.plot(x,y,color='#8a9298',lw=.35,alpha=.6,zorder=1)
        for lat in np.linspace(south,north,6):
            x,y=transformer.transform(np.linspace(west,east,101),np.full(101,lat));ax.plot(x,y,color='#8a9298',lw=.35,alpha=.6,zorder=1)
    use_zh=is_chinese_map(data)
    ax.set_xlabel(('经纬度坐标' if crs.is_geographic else '投影坐标') if use_zh else ('Longitude / latitude' if crs.is_geographic else 'Projected coordinates'),fontsize=7*data.font_scale)
    fig.text(.10,.92,data.title,fontsize=16*data.font_scale,weight='bold',parse_math=False)
    fig.text(.10,.867,data.subtitle,fontsize=9*data.font_scale,parse_math=False)
    return fig,ax,{'width_inches':w,'height_inches':h,'dpi':dpi,'width_pixels':round(w*dpi),'height_pixels':round(h*dpi)}

def legend(ax,data,handles):
    if not data.legend or not handles:return
    kw={'handles':handles,'title':data.legend_title or '', 'fontsize':8*data.font_scale,'title_fontsize':9*data.font_scale,'framealpha':.93}
    loc=getattr(ax,'_geospace_legend_loc',data.legend_loc)
    if loc in ('auto','outside right'):kw.update(loc='center left',bbox_to_anchor=(1.03,.5))
    elif loc=='outside left':kw.update(loc='center right',bbox_to_anchor=(-.09,.5))
    elif loc=='outside bottom':
        import unicodedata
        longest=max(sum(2 if unicodedata.east_asian_width(c) in ('W','F') else 1 for c in handle.get_label()) for handle in handles)
        estimated=(longest*.62+6)*8*data.font_scale*ax.figure.dpi/72
        columns=max(1,min(8,len(handles),int(ax.figure.get_figwidth()*ax.figure.dpi*.86/max(estimated,1))))
        if data.legend_loc=='auto' and ax.figure.get_figwidth()<6 and len(handles)>=5:columns=max(2,columns)
        kw.update(loc='upper center',bbox_to_anchor=(.5,-.06),ncol=columns)
    else:kw['loc']=loc
    artist=ax.legend(**kw);artist._geospace_layout_loc=loc


def corner(requested,geometries,ax,used=(),valid_position=None):
    positions={'lower_left':(.13,.10),'lower_right':(.83,.10),'upper_left':(.13,.88),'upper_right':(.83,.88)}
    if requested!='auto':
        if valid_position and not valid_position(positions[requested]):raise ValueError('requested decoration position lies outside the valid projection frame')
        return requested,positions[requested]
    if valid_position:
        for name,(x,y) in list(positions.items()):
            for factor in (1,.75,.5,.25):
                candidate=(.5+(x-.5)*factor,.5+(y-.5)*factor)
                if valid_position(candidate):positions[name]=candidate;break
            else:positions.pop(name)
        if not positions:raise ValueError('cannot place decorations in the valid projection frame')
    x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
    counts={name:0 for name in positions if name not in used}
    for geom in geometries:
        if geom.is_empty:continue
        for name,(x,y) in positions.items():
            if name not in counts:continue
            from shapely.geometry import box
            region=box(x0+(x-.12)*(x1-x0),y0+(y-.08)*(y1-y0),x0+(x+.12)*(x1-x0),y0+(y+.08)*(y1-y0))
            if geom.intersects(region):counts[name]+=1
    name=min(counts,key=counts.get);return name,positions[name]

def decorate(fig,ax,data,bounds,crs,transformer,geometries,sources):
    metadata={'scalebar':None,'north_arrow':None}
    used=[];inverse=Transformer.from_crs(crs,4326,always_xy=True)
    def valid_position(position):
        fx,fy=position;x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
        lon,lat=inverse.transform(x0+fx*(x1-x0),y0+fy*(y1-y0))
        west,south,east,north=bounds
        return math.isfinite(lon) and math.isfinite(lat) and west<=lon<=east and south<=lat<=north
    leg=ax.get_legend()
    legend_texts=[t.get_text() for t in leg.get_texts()] if leg else []
    use_zh=is_chinese_map(data,legend_texts)
    if use_zh:
        ax.set_xlabel('经纬度坐标' if crs.is_geographic else '投影坐标',fontsize=7*data.font_scale)
    if data.scalebar:
        name,(fx,fy)=corner(data.scalebar_position,geometries,ax,valid_position=valid_position);used.append(name)
        x0,x1=ax.get_xlim();y0,y1=ax.get_ylim();cx=x0+fx*(x1-x0);cy=y0+fy*(y1-y0)
        lon,lat=inverse.transform(cx,cy)
        lon2,lat2=inverse.transform(cx+.12*(x1-x0),cy)
        _,_,target=GEOD.inv(lon,lat,lon2,lat2)
        if not math.isfinite(target) or target<=0:raise ValueError('cannot calculate scale in this projection')
        exponent=10**math.floor(math.log10(target));distance=max(v*exponent for v in (1,2,5) if v*exponent<=target)
        # Use a real geodesic segment, projected back to this CRS at the decoration location.
        elon,elat,_=GEOD.fwd(lon,lat,90,distance);ex,ey=transformer.transform(elon,elat)
        line,=ax.plot([cx,ex],[cy,ey],color='#1f2328',lw=2.2,zorder=8)
        line.set_path_effects([pe.withStroke(linewidth=4.4,foreground='#ffffff',alpha=.9)])
        units={'km':1000,'m':1,'mi':1609.344};label=format(distance/units[data.scalebar_units],'.3g')+' '+data.scalebar_units
        ax.text(cx,cy-.025*(y1-y0),label,fontsize=7*data.font_scale,ha='left',va='top',zorder=8,parse_math=False,bbox={'facecolor':data.background,'alpha':.88,'edgecolor':'#ffffff','linewidth':.5,'pad':1.5})
        metadata['scalebar']={'position':name,'distance_m':distance,'label':label,'method':'WGS84 geodesic at scale location; map scale varies elsewhere','anchor_wgs84':[lon,lat],'halo':True}
    if data.north_arrow:
        name,(fx,fy)=corner(data.north_arrow_position,geometries,ax,used,valid_position)
        x0,x1=ax.get_xlim();y0,y1=ax.get_ylim();cx=x0+fx*(x1-x0);cy=y0+fy*(y1-y0)
        lon,lat=inverse.transform(cx,cy);nlon,nlat,_=GEOD.fwd(lon,lat,0,1000)
        nx,ny=transformer.transform(nlon,nlat);dx=(nx-cx)/(x1-x0);dy=(ny-cy)/(y1-y0);length=math.hypot(dx,dy)
        if not math.isfinite(length) or length<=0:raise ValueError('cannot calculate true north in this projection')
        tip=(fx+.08*dx/length,fy+.08*dy/length)
        ann=ax.annotate('N',xy=tip,xytext=(fx,fy),xycoords='axes fraction',textcoords='axes fraction',fontsize=9*data.font_scale,fontweight='bold',color='#1f2328',ha='center',va='center',bbox={'facecolor':data.background,'alpha':.78,'edgecolor':'none','pad':1.2},arrowprops={'arrowstyle':'-|>','color':'#1f2328','lw':1.6},zorder=9)
        ann.set_path_effects([pe.withStroke(linewidth=3.0,foreground='#ffffff',alpha=.92)])
        if ann.arrow_patch is not None:
            ann.arrow_patch.set_path_effects([pe.withStroke(linewidth=3.6,foreground='#ffffff',alpha=.92)])
        metadata['north_arrow']={'position':name,'method':'local geodesic true north','halo':True}
    footer=data.source_label
    basemap_note='Natural Earth 1:110m 离线底图' if use_zh else 'Natural Earth 1:110m context'
    if data.basemap:footer+=((' | ' if footer else '')+basemap_note)
    fig.text(.10,.085,footer,fontsize=7*data.font_scale,parse_math=False)
    crs_label=localized_crs_name(crs,use_zh)
    source_line=(f'来源：{len(sources)} 个版本化资源 | {crs_label}') if use_zh else ('Sources: '+str(len(sources))+' versioned resources | '+crs_label)
    fig.text(.10,.045,source_line,fontsize=6*data.font_scale,parse_math=False)
    return metadata

def apply_font(fig):
    from matplotlib.text import Text
    texts=fig.findobj(match=Text)
    chars={ord(c) for text in texts for c in text.get_text() if not c.isspace()}
    candidates=[os.environ.get('GEOSPACE_MAP_FONT'),'/mnt/c/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/msyh.ttc','/mnt/c/Windows/Fonts/simhei.ttf','C:/Windows/Fonts/simhei.ttf','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',findfont(FontProperties(family='DejaVu Sans'))]
    candidates.extend(entry.fname for entry in fontManager.ttflist if any(part in entry.name.lower() for part in ('noto','source han','yahei','wenquanyi')))
    for filename in dict.fromkeys(name for name in candidates if name):
        if not Path(filename).is_file():continue
        try:available=FT2Font(filename).get_charmap()
        except (RuntimeError,OSError):continue
        if chars-set(available):continue
        for text in texts:
            prop=FontProperties(fname=filename,size=text.get_fontsize(),weight=text.get_weight());text.set_fontproperties(prop);text.set_parse_math(False)
        return {'family':FT2Font(filename).family_name,'glyphs_verified':True}
    raise ValueError('No installed font covers all map text. Install a CJK font for Chinese labels or set GEOSPACE_MAP_FONT to a font file.')

def export(fig,data):
    # Draw first to materialize numeric tick and legend text before font verification.
    font=apply_font(fig);fig.canvas.draw();font=apply_font(fig)
    from matplotlib.legend import Legend
    renderer=fig.canvas.get_renderer();canvas_width,canvas_height=fig.canvas.get_width_height()
    for item in fig.findobj(match=Legend):
        bbox=item.get_window_extent(renderer)
        if bbox.x0<1 or bbox.x1>canvas_width-1 or bbox.y1>canvas_height-1 or bbox.y0<1 or getattr(item,'_geospace_layout_loc',data.legend_loc)=='outside bottom' and bbox.y0<.12*canvas_height:
            raise ValueError('Legend does not fit the selected layout. Use outside right, a larger canvas or smaller font_scale.')
    primary=io.BytesIO();fig.savefig(primary,format=data.fmt,dpi=fig.dpi,facecolor=data.background)
    assets={'map.'+data.fmt:(primary.getvalue(),{'png':'image/png','svg':'image/svg+xml','pdf':'application/pdf','jpg':'image/jpeg'}[data.fmt])}
    if data.fmt!='png':
        preview=io.BytesIO();fig.savefig(preview,format='png',dpi=min(120,fig.dpi),facecolor=data.background)
        assets['map.png']=(preview.getvalue(),'image/png')
    return assets,font
