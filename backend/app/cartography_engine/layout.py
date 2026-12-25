"""Offline figure layout, context layers, geodesic decorations and safe assets."""
import gzip,io,json,math,os,threading
from functools import lru_cache
from pathlib import Path
import numpy as np
from pyproj import Geod,Transformer
from shapely.geometry import shape,box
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

def degree_label(value,step,longitude):
    digits=max(0,min(9,math.ceil(-math.log10(step))+1))
    number=f'{abs(value):.{digits}f}'.rstrip('0').rstrip('.') if digits else f'{abs(value):.0f}'
    return number+'°'+('E' if value>0 else 'W' if value<0 else '') if longitude else number+'°'+('N' if value>0 else 'S' if value<0 else '')


def publication_grid(ax,bounds,transformer,projected):
    """Label actual meridian/parallel intersections with projected bottom/left neatline."""
    from matplotlib.ticker import MaxNLocator
    w,s,e,n=bounds;x0,y0,x1,y1=projected
    # Skip global and polar geometries where conventional bottom/left graticule
    # labeling is ambiguous. Keep the accurate projected ticks in those cases.
    if e-w>40 or n-s>40 or max(abs(s),abs(n))>75:return False
    def ticks(lo,hi):
        vals=MaxNLocator(nbins=5,steps=[1,2,2.5,5,10]).tick_values(lo,hi)
        candidates=vals[(vals>=lo-1e-10)&(vals<=hi+1e-10)]
        return candidates, float(vals[1]-vals[0])
    lons,dx=ticks(w,e);lats,dy=ticks(s,n)
    def crossing(xs,ys,edge,low,high):
        vals=[]
        for a,b,c,d in zip(xs[:-1],xs[1:],ys[:-1],ys[1:]):
            if not all(map(math.isfinite,(a,b,c,d))) or c==d or not min(c,d)<=edge<=max(c,d):continue
            value=a+(edge-c)/(d-c)*(b-a)
            if low<=value<=high:vals.append(value)
        return vals[0] if vals and max(vals)-min(vals)<(high-low)*1e-7 else None
    xx=[];yy=[];xlabels=[];ylabels=[];lines=[]
    margin_lat=max((n-s)*.8,.001);margin_lon=max((e-w)*.8,.001)
    for lon in lons:
        lat_arr=np.linspace(max(-89.99,s-margin_lat),min(89.99,n+margin_lat),401)
        x,y=transformer.transform(np.full_like(lat_arr,lon),lat_arr)
        point=crossing(x,y,y0,x0,x1)
        # Do not label crowded extreme corners.
        if point is not None and x0+.03*(x1-x0)<point<x1-.03*(x1-x0):
            xx.append(point);xlabels.append(degree_label(lon,dx,True))
        lines.append((x,y))
    for lat in lats:
        lon_arr=np.linspace(max(-180,w-margin_lon),min(180,e+margin_lon),401)
        x,y=transformer.transform(lon_arr,np.full_like(lon_arr,lat))
        point=crossing(y,x,x0,y0,y1)
        if point is not None and y0+.03*(y1-y0)<point<y1-.03*(y1-y0):
            yy.append(point);ylabels.append(degree_label(lat,dy,False))
        lines.append((x,y))
    def separated(items,low,high):
        return len(items)>=2 and all(b-a>(high-low)*.085 for a,b in zip(sorted(items),sorted(items)[1:]))
    if not separated(xx,x0,x1) or not separated(yy,y0,y1):return False
    for x,y in lines:ax.plot(x,y,color='#8a9298',lw=.35,alpha=.55,zorder=1)
    ax.set_xticks(xx,labels=xlabels);ax.set_yticks(yy,labels=ylabels)
    ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
    return True


def prepare(data,bounds,crs,transformer,projected,budget=None):
    w,h,dpi=PRESETS[data.preset];w,h=data.figsize or (w,h);dpi=data.dpi or dpi
    paper=data.layout_style=='publication';background='#ffffff' if paper else data.background
    fig=Figure(figsize=(w,h),dpi=dpi,facecolor=background);FigureCanvasAgg(fig)
    fig._geospace_page_text=[];fig._geospace_qa=[];fig._geospace_decoration_artists=[]
    loc=data.legend_loc
    if loc=='auto' and w<6:loc='outside bottom'
    rect=[.10,.17,.69,.65] if data.legend and loc in ('auto','outside right') else [.25,.17,.65,.65] if data.legend and loc=='outside left' else [.10,.34,.83,.48] if data.legend and loc=='outside bottom' else [.10,.17,.83,.65]
    if data.legend_loc=='auto' and w<6 and data.legend:rect=[.10,.50,.83,.32]
    ax=fig.add_axes(rect);ax.set_facecolor('#d9e9f2' if 'ocean' in data.basemap else background);ax.set_aspect('equal',adjustable='box');ax._geospace_legend_loc=loc
    colors={'land':'#ecebe0','coastline':'#82857d','borders':'#818181','lakes':'#bbdce9','rivers':'#81b5cb'}
    for name in data.basemap:
        if name=='ocean':continue
        for geom in context_geometries(name):
            clipped=projected_geometry(geom,transformer,bounds,budget)
            draw_geometry(ax,clipped,colors[name],colors[name],.35,fill=name in ('land','lakes'),zorder=0)
    x0,y0,x1,y1=projected;ax.set_xlim(x0,x1);ax.set_ylim(y0,y1)
    ax.tick_params(labelsize=7*data.font_scale,length=2,direction='out' if paper else 'inout')
    if paper:
        for spine in ax.spines.values():spine.set_color('#111111');spine.set_linewidth(.8)
        ax.ticklabel_format(useOffset=False,style='plain')
    labelled_grid=paper and data.graticule and publication_grid(ax,bounds,transformer,projected)
    ax._geospace_labelled_grid=labelled_grid
    if data.graticule and not labelled_grid:
        if paper:fig._geospace_qa.append({'code':'projected_grid_labels','element':'graticule'})
        west,south,east,north=bounds
        for lon in np.linspace(west,east,6):
            x,y=transformer.transform(np.full(101,lon),np.linspace(south,north,101));ax.plot(x,y,color='#8a9298',lw=.35,alpha=.6,zorder=1)
        for lat in np.linspace(south,north,6):
            x,y=transformer.transform(np.linspace(west,east,101),np.full(101,lat));ax.plot(x,y,color='#8a9298',lw=.35,alpha=.6,zorder=1)
    use_zh=is_chinese_map(data)
    ax.set_xlabel(('经纬度（WGS84）' if labelled_grid else '经纬度坐标' if crs.is_geographic else '投影坐标') if use_zh else ('Longitude / latitude (WGS84)' if labelled_grid else 'Longitude / latitude' if crs.is_geographic else 'Projected coordinates'),fontsize=7*data.font_scale)
    title=fig.text(.10,.92,data.title,fontsize=16*data.font_scale,weight='bold',parse_math=False)
    subtitle=fig.text(.10,.867,data.subtitle,fontsize=9*data.font_scale,parse_math=False)
    fig._geospace_page_text.extend([('title',title),('subtitle',subtitle)])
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


def footprint(kind,position):
    x,y=position
    if kind=='scale':
        # The outside end is the anchor; the scale always extends toward the map centre.
        return (x-.18 if x>.5 else x-.015,y-.07,x+.015 if x>.5 else x+.18,y+.026)
    return (x-.07,y-.07,x+.07,y+.11)


def corner(requested,geometries,ax,used=(),valid_position=None,kind='north',occupied=None,avoid=()):
    positions={'lower_left':(.13,.13),'lower_right':(.87,.13),'upper_left':(.13,.84),'upper_right':(.87,.84)}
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
    available={name:pos for name,pos in positions.items() if name not in used} or positions
    def score(pos):
        left,bottom,right,top=footprint(kind,pos)
        region=box(x0+left*(x1-x0),y0+bottom*(y1-y0),x0+right*(x1-x0),y0+top*(y1-y0))
        # Area coverage plus intersecting points/lines; raster masks use the same rectangle.
        score=0.
        for geom in geometries:
            if geom.is_empty or not geom.intersects(region):continue
            area=geom.intersection(region).area
            score+=max(.02,area/region.area)
        if occupied is not None:score+=occupied((left,bottom,right,top))
        return score+1000*sum(box(left,bottom,right,top).intersects(box(*other)) for other in avoid)
    name=min(available,key=lambda key:score(available[key]))
    return name,available[name]


def scale_segment(position,ax,inverse,bounds):
    """Horizontal projected segment with WGS84 endpoint distance, not equatorial grid metres."""
    fx,fy=position;x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
    cx=x0+fx*(x1-x0);cy=y0+fy*(y1-y0)
    lon,lat=inverse.transform(cx,cy)
    direction=-1 if fx>.5 else 1
    span=.16*(x1-x0)
    west,south,east,north=bounds
    def endpoint(length):
        x=cx+direction*length;end_lon,end_lat=inverse.transform(x,cy)
        if not (math.isfinite(end_lon) and math.isfinite(end_lat) and west<=end_lon<=east and south<=end_lat<=north):
            return None
        _,_,dist=GEOD.inv(lon,lat,end_lon,end_lat)
        return (x,end_lon,end_lat,dist) if math.isfinite(dist) else None
    for _ in range(16):
        candidate=endpoint(span)
        if candidate and candidate[3]>0:break
        span/=2
    else:raise ValueError('cannot calculate scale in this projection')
    target=candidate[3];exponent=10**math.floor(math.log10(target));distance=max(v*exponent for v in (1,2,5) if v*exponent<=target)
    lo,hi=0.,span
    for _ in range(48):
        mid=(lo+hi)/2;point=endpoint(mid)
        if point is None or point[3]>distance:hi=mid
        else:lo=mid
    result=endpoint((lo+hi)/2)
    if result is None or abs(result[3]-distance)>max(.001,distance*1e-7):raise ValueError('cannot resolve geodesic scale segment')
    ex,elon,elat,_=result
    return cx,cy,ex,distance,(lon,lat),(elon,elat)


def raster_occupancy(mask):
    def occupied(rect):
        left,bottom,right,top=rect;h,w=mask.shape
        x0,x1=max(0,int(left*w)),min(w,math.ceil(right*w))
        y0,y1=max(0,int((1-top)*h)),min(h,math.ceil((1-bottom)*h))
        return float(mask[y0:y1,x0:x1].mean()) if x1>x0 and y1>y0 else 0.
    return occupied


def decorate(fig,ax,data,bounds,crs,transformer,geometries,sources,occupied=None):
    metadata={'scalebar':None,'north_arrow':None}
    used=[];avoid=[];inverse=Transformer.from_crs(crs,4326,always_xy=True)
    def valid_position(position):
        fx,fy=position;x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
        lon,lat=inverse.transform(x0+fx*(x1-x0),y0+fy*(y1-y0))
        west,south,east,north=bounds
        return math.isfinite(lon) and math.isfinite(lat) and west<=lon<=east and south<=lat<=north
    leg=ax.get_legend()
    legend_texts=[t.get_text() for t in leg.get_texts()] if leg else []
    use_zh=is_chinese_map(data,legend_texts)
    if use_zh:
        ax.set_xlabel('经纬度（WGS84）' if getattr(ax,'_geospace_labelled_grid',False) else '经纬度坐标' if crs.is_geographic else '投影坐标',fontsize=7*data.font_scale)
    # Materialize true legend/label boxes before choosing positions, including inset colourbars.
    apply_font(fig);fig.canvas.draw();renderer=fig.canvas.get_renderer()
    for artist in ([leg] if leg else [])+list(ax.child_axes)+[text for text in ax.texts if text.get_visible()]:
        bb=artist.get_window_extent(renderer).transformed(ax.transAxes.inverted())
        if bb.width>0 and bb.height>0:avoid.append((bb.x0,bb.y0,bb.x1,bb.y1))
    background=fig.get_facecolor()
    if data.scalebar:
        name,pos=corner(data.scalebar_position,geometries,ax,valid_position=valid_position,kind='scale',occupied=occupied,avoid=avoid);used.append(name)
        cx,cy,ex,distance,start,end=scale_segment(pos,ax,inverse,bounds);x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
        left,right=sorted((cx,ex));mid=(left+right)/2
        line,=ax.plot([left,right],[cy,cy],color='#1f2328',lw=2.2,zorder=8)
        line.set_path_effects([pe.withStroke(linewidth=4.4,foreground='#ffffff',alpha=.9)])
        for coord in (left,mid,right):ax.plot([coord,coord],[cy-.008*(y1-y0),cy+.008*(y1-y0)],color='#1f2328',lw=1,zorder=8)
        units={'km':1000,'m':1,'mi':1609.344};label=format(distance/units[data.scalebar_units],'.3g')+' '+data.scalebar_units
        scale_text=ax.text(mid,cy-.018*(y1-y0),label,fontsize=7*data.font_scale,ha='center',va='top',zorder=8,parse_math=False,bbox={'facecolor':background,'alpha':.88,'edgecolor':'none','pad':1.0})
        fig._geospace_decoration_artists.append(('scalebar',ax,[line,scale_text]))
        metadata['scalebar']={'position':name,'distance_m':distance,'label':label,'method':'WGS84 geodesic endpoint distance of horizontal map segment; local scale only','anchor_wgs84':list(start),'endpoint_wgs84':list(end),'halo':True}
        rect=footprint('scale',pos);avoid.append(rect)
        if occupied is not None:metadata['scalebar']['occupancy_score']=occupied(rect)
    if data.north_arrow:
        name,(fx,fy)=corner(data.north_arrow_position,geometries,ax,used,valid_position,kind='north',occupied=occupied,avoid=avoid)
        x0,x1=ax.get_xlim();y0,y1=ax.get_ylim();cx=x0+fx*(x1-x0);cy=y0+fy*(y1-y0)
        lon,lat=inverse.transform(cx,cy);nlon,nlat,_=GEOD.fwd(lon,lat,0,1000)
        nx,ny=transformer.transform(nlon,nlat);dx=(nx-cx)/(x1-x0);dy=(ny-cy)/(y1-y0);length=math.hypot(dx,dy)
        if not math.isfinite(length) or length<=0:raise ValueError('cannot calculate true north in this projection')
        tip=(fx+.065*dx/length,fy+.065*dy/length)
        ann=ax.annotate('N',xy=tip,xytext=(fx,fy),xycoords='axes fraction',textcoords='axes fraction',fontsize=9*data.font_scale,fontweight='bold',color='#1f2328',ha='center',va='center',bbox={'facecolor':background,'alpha':.78,'edgecolor':'none','pad':1.2},arrowprops={'arrowstyle':'-|>','color':'#1f2328','lw':1.6},zorder=9)
        ann.set_path_effects([pe.withStroke(linewidth=3.0,foreground='#ffffff',alpha=.92)])
        if ann.arrow_patch is not None:ann.arrow_patch.set_path_effects([pe.withStroke(linewidth=3.6,foreground='#ffffff',alpha=.92)])
        fig._geospace_decoration_artists.append(('north_arrow',ax,[ann]))
        metadata['north_arrow']={'position':name,'method':'local geodesic true north','anchor_wgs84':[lon,lat],'halo':True}
        if occupied is not None:metadata['north_arrow']['occupancy_score']=occupied(footprint('north',(fx,fy)))
    footer=data.source_label
    basemap_note='Natural Earth 1:110m 离线底图' if use_zh else 'Natural Earth 1:110m context'
    if data.basemap:footer+=((' | ' if footer else '')+basemap_note)
    first=fig.text(.10,.085,footer,fontsize=7*data.font_scale,parse_math=False)
    crs_label=localized_crs_name(crs,use_zh)
    source_line=(f'来源：{len(sources)} 个版本化资源 | {crs_label}') if use_zh else ('Sources: '+str(len(sources))+' versioned resources | '+crs_label)
    second=fig.text(.10,.045,source_line,fontsize=6*data.font_scale,parse_math=False)
    fig._geospace_page_text.extend([('source',first),('provenance',second)])
    return metadata


def place_feature_labels(fig,ax,data):
    # Deterministic label candidates, anchored to their actual representative points.
    # No fabricated relocation: unreadable labels are suppressed and counted.
    if data.layout_style!='publication':return None
    apply_font(fig);fig.canvas.draw();renderer=fig.canvas.get_renderer()
    frame=ax.get_window_extent(renderer);legend_artist=ax.get_legend()
    blocked=[legend_artist.get_window_extent(renderer)] if legend_artist else []
    shown=0;omitted=0
    for text in ax.texts:
        bb=text.get_window_extent(renderer).expanded(1.06,1.12)
        if not (frame.contains(bb.x0,bb.y0) and frame.contains(bb.x1,bb.y1)) or any(bb.overlaps(other) for other in blocked):
            text.set_visible(False);omitted+=1;continue
        text.set_path_effects([pe.withStroke(linewidth=2.2,foreground='white')]);blocked.append(bb);shown+=1
    return {'shown':shown,'omitted_overlap_or_frame':omitted}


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
    font=apply_font(fig);fig.canvas.draw();font=apply_font(fig);fig.canvas.draw()
    from matplotlib.legend import Legend
    renderer=fig.canvas.get_renderer();canvas_width,canvas_height=fig.canvas.get_width_height()
    for item in fig.findobj(match=Legend):
        bbox=item.get_window_extent(renderer)
        if bbox.x0<1 or bbox.x1>canvas_width-1 or bbox.y1>canvas_height-1 or bbox.y0<1 or getattr(item,'_geospace_layout_loc',data.legend_loc)=='outside bottom' and bbox.y0<.12*canvas_height:
            raise ValueError('Legend does not fit the selected layout. Use outside right, a larger canvas or smaller font_scale.')
    qa=list(getattr(fig,'_geospace_qa',[]));hard=[]
    page=[(name,item.get_window_extent(renderer)) for name,item in getattr(fig,'_geospace_page_text',[]) if item.get_text().strip()]
    for name,bbox in page:
        if bbox.x0<1 or bbox.y0<1 or bbox.x1>canvas_width-1 or bbox.y1>canvas_height-1:hard.append({'code':'page_text_clipped','element':name})
    for i,(name,bbox) in enumerate(page):
        for other,ob in page[i+1:]:
            if bbox.overlaps(ob):hard.append({'code':'page_text_overlap','element':name+' / '+other})
        for axis in fig.axes:
            # Include axis ticks and labels, not just the plot frame.
            axis_box=axis.get_tightbbox(renderer)
            if axis_box is not None and bbox.overlaps(axis_box):hard.append({'code':'page_text_map_overlap','element':name});break
    from matplotlib.transforms import Bbox
    occupied=[]
    for name,axis,artists in getattr(fig,'_geospace_decoration_artists',[]):
        bb=Bbox.union([artist.get_window_extent(renderer) for artist in artists]);frame=axis.get_window_extent(renderer)
        if not (frame.contains(bb.x0,bb.y0) and frame.contains(bb.x1,bb.y1)):hard.append({'code':'decoration_outside_frame','element':name})
        leg=axis.get_legend();other_boxes=[leg.get_window_extent(renderer)] if leg else []
        other_boxes.extend(child.get_tightbbox(renderer) for child in axis.child_axes)
        if any(bb.overlaps(other) for other in [*occupied,*other_boxes] if other is not None):hard.append({'code':'decoration_overlap','element':name})
        occupied.append(bb)
    qa.extend(hard)
    if data.layout_style=='publication' and hard:
        raise ValueError('Publication layout has clipped or overlapping '+', '.join(dict.fromkeys(item['element'] for item in hard))+'. Shorten text, enlarge canvas or reduce font_scale.')
    if not data.source_label.strip():qa.append({'code':'missing_human_source','element':'source'})
    if data.preset in ('print','a4_portrait','poster') and fig.dpi<300:qa.append({'code':'print_dpi_below_300','element':'dpi'})
    if data.layout_style=='publication' and data.font_scale<.875:qa.append({'code':'small_print_text','element':'font_scale'})
    fig._geospace_qa=qa
    primary=io.BytesIO();fig.savefig(primary,format=data.fmt,dpi=fig.dpi,facecolor=fig.get_facecolor())
    assets={'map.'+data.fmt:(primary.getvalue(),{'png':'image/png','svg':'image/svg+xml','pdf':'application/pdf','jpg':'image/jpeg'}[data.fmt])}
    if data.fmt!='png':
        preview=io.BytesIO();fig.savefig(preview,format='png',dpi=min(120,fig.dpi),facecolor=fig.get_facecolor())
        assets['map.png']=(preview.getvalue(),'image/png')
    return assets,font
