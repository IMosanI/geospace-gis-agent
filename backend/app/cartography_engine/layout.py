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

def check_colors(colors):
    # Check the actual 8-bit export values, including fixed user palettes.
    from matplotlib.colors import to_rgb
    seen = []
    for color in colors:
        rgb = tuple(round(v*255) for v in to_rgb(color))
        if any(sum((x-y)**2 for x,y in zip(rgb,other)) < 12**2 for other in seen):
            raise ValueError('类别颜色重复或过于接近，请选择区分度更高的色带或重新指定类别颜色')
        seen.append(rgb)


def palette(name,n):
    if name not in colormaps:raise ValueError('unknown matplotlib colormap')
    cmap=colormaps[name]
    if n>cmap.N:
        if name in ('tab10','tab10_r') and n<=20:
            cmap=colormaps[name.replace('10','20')]
        else:
            raise ValueError(f'{name} 色带仅有 {cmap.N} 种颜色，无法表达 {n} 类，请更换色带')
    colors=[cmap(.5 if n==1 else i/(n-1)) for i in range(n)]
    check_colors(colors)
    return colors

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
    if paper and loc in ('upper left','upper right','lower left','lower right'):
        loc='auto'
    if loc=='auto' and w<6:loc='outside bottom'
    rect=[.10,.17,.69,.65] if data.legend and loc in ('auto','outside right') else [.25,.17,.65,.65] if data.legend and loc=='outside left' else [.10,.34,.83,.48] if data.legend and loc=='outside bottom' else [.10,.17,.83,.65]
    if data.legend_loc=='auto' and w<6 and data.legend:rect=[.10,.50,.83,.32]
    if paper:
        # Reserve physical space for type, independent of the raster DPI.
        small=w<5
        unit=data.font_scale
        left=(40 if small else 48)*unit/(72*w)
        right=.055
        top=1-(8+(15 if data.title else 0)+(12 if data.subtitle else 0))*unit/(72*h)
        if data.scalebar or data.north_arrow:
            top=min(top,1-27*unit/(72*h))
        bottom=(23+(13 if data.source_label or data.basemap else 0))*unit/(72*h)
        if data.legend:
            if loc=='outside bottom':
                bottom+=62*unit/(72*h)
            elif loc=='outside left':
                left+=84*unit/(72*w)
            elif loc in ('auto','outside right'):
                right=max(.19,90*unit/(72*w))
        if top-bottom<.2 or left+right>.78:
            raise ValueError('Publication layout has insufficient space. Increase the figure size.')
        rect=[left,bottom,1-left-right,top-bottom]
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
    if paper:
        for item,offset,size in [(title,6,10 if small else 12),(subtitle,20 if data.title else 6,7.5 if small else 8.5)]:
            item.set_position((.045,1-offset*unit/(72*h)))
            item.set_verticalalignment('top')
            item.set_fontsize(size*unit)
            item.set_color('#182938')
        ax.set_xlabel('')
        if not labelled_grid:
            ax.locator_params(axis='both',nbins=4 if small else 6)
    if not data.axis_labels:
        ax.tick_params(labelbottom=False,labelleft=False,bottom=False,left=False)
        ax.set_xlabel('')
    fig._geospace_page_text.extend([('title',title),('subtitle',subtitle)])
    return fig,ax,{'width_inches':w,'height_inches':h,'dpi':dpi,'width_pixels':round(w*dpi),'height_pixels':round(h*dpi)}

def legend(ax,data,handles,*,location=None):
    if not data.legend or not handles:return
    kw={'handles':handles,'title':data.legend_title or '', 'fontsize':8*data.font_scale,'title_fontsize':9*data.font_scale,'framealpha':.93}
    loc=location or getattr(ax,'_geospace_legend_loc',data.legend_loc)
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
    if data.layout_style=='publication':
        kw.update(frameon=False,handlelength=1.35,handleheight=.85,handletextpad=.5,
                  borderpad=.25,columnspacing=1.25,labelspacing=.42,fontsize=7.5*data.font_scale,
                  title_fontsize=8*data.font_scale)
        largest=max([0]+[h.get_markersize() for h in handles if hasattr(h,'get_markersize') and h.get_marker() not in (None,'None','')])
        if largest>8*data.font_scale:
            kw['handleheight']=max(.85,largest/(7.5*data.font_scale))
            kw['handlelength']=max(1.35,kw['handleheight'])
        import unicodedata
        def wrap(label,limit):
            lines,part,width=[],[],0
            for char in label:
                units=2 if unicodedata.east_asian_width(char) in ('W','F') else 1
                if width+units>limit:
                    lines.append(''.join(part))
                    part,width=[],0
                part.append(char)
                width+=units
            return '\n'.join(lines+[''.join(part)])
        if loc in ('outside right','outside left','auto','outside bottom'):
            limit=26 if loc=='outside bottom' else 18
            for handle in handles:
                handle.set_label(wrap(handle.get_label(),limit))
            kw['title']=wrap(kw['title'],limit)
        if loc in ('outside right','outside left','auto'):
            fig=ax.figure
            pos=ax.get_position(original=True)
            for columns in ([data.legend_columns] if data.legend_columns else range(1,min(4,len(handles))+1)):
                test=ax.legend(**{**kw,'ncol':columns})
                apply_font(fig)
                bb=test.get_window_extent(fig.canvas.get_renderer())
                side=bb.width/fig.bbox.width+.044
                width=1-side-pos.x0 if loc!='outside left' else pos.x1-side-.085
                if width>=.38 and bb.height<fig.bbox.height*pos.height:
                    ax.set_position([pos.x0 if loc!='outside left' else side+.085,pos.y0,width,pos.height])
                    kw.update(loc='center left' if loc=='outside left' else 'center right',
                              bbox_to_anchor=(.018 if loc=='outside left' else .982,(pos.y0+pos.y1)/2),
                              bbox_transform=fig.transFigure,ncol=columns,borderaxespad=0)
                    break
            else:
                loc='outside bottom'
                fig._geospace_qa.append({'code':'legend_moved_to_bottom','element':'legend'})
        if loc=='outside bottom':
            # Fit the real glyphs, including bilingual category labels.
            candidates=sorted(range(1,min(len(handles),5)+1),
                              key=lambda n:(math.ceil(len(handles)/n),n))
            for columns in ([data.legend_columns] if data.legend_columns else candidates):
                artist=ax.legend(**{**kw,'ncol':columns})
                apply_font(ax.figure)
                bb=artist.get_window_extent(ax.figure.canvas.get_renderer())
                if bb.width<ax.figure.bbox.width*.94:break
            w,h=ax.figure.get_size_inches()
            pos=ax.get_position(original=True)
            base=(7+(13 if data.source_label or data.basemap else 0))*data.font_scale/(72*h)
            bottom=base+bb.height/ax.figure.bbox.height+20*data.font_scale/(72*h)
            if pos.y1-bottom<.20:raise ValueError('Legend does not fit the selected layout.')
            ax.set_position([pos.x0,bottom,pos.width,pos.y1-bottom])
            kw.update(loc='lower center',bbox_to_anchor=(.5,base),bbox_transform=ax.figure.transFigure,
                      borderaxespad=0,ncol=columns)
    artist=ax.legend(**kw);artist._geospace_layout_loc=loc
    if data.layout_style=='publication' and loc=='outside bottom' and all(isinstance(h,Patch) for h in handles):
        from matplotlib.colors import to_hex
        ax.figure._panel_legend={'title':data.legend_title,
            'entries':[[h.get_label(),to_hex(h.get_facecolor()),to_hex(h.get_edgecolor(),keep_alpha=True)] for h in handles]}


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
    if use_zh and data.layout_style!="publication":
        ax.set_xlabel('经纬度（WGS84）' if getattr(ax,'_geospace_labelled_grid',False) else '经纬度坐标' if crs.is_geographic else '投影坐标',fontsize=7*data.font_scale)
    # Materialize true legend/label boxes before choosing positions, including inset colourbars.
    apply_font(fig);fig.canvas.draw();renderer=fig.canvas.get_renderer()
    for artist in ([leg] if leg else [])+list(ax.child_axes)+[text for text in ax.texts if text.get_visible()]:
        bb=artist.get_window_extent(renderer).transformed(ax.transAxes.inverted())
        if bb.width>0 and bb.height>0:avoid.append((bb.x0,bb.y0,bb.x1,bb.y1))
    background=fig.get_facecolor()
    margin=data.layout_style=='publication'
    if margin:
        # A physical header strip outside the data frame. The scale segment is
        # translated without changing its displayed length or reference latitude.
        from matplotlib.lines import Line2D
        from matplotlib.patches import FancyArrowPatch
        width,height=fig.get_size_inches()*72
        unit=data.font_scale
        y_header=1-13*unit/height
        x_header=1-16*unit/width
    if data.scalebar:
        name,pos=corner(data.scalebar_position,geometries,ax,valid_position=valid_position,kind='scale',occupied=occupied,avoid=avoid);used.append(name)
        cx,cy,ex,distance,start,end=scale_segment(pos,ax,inverse,bounds);x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
        left,right=sorted((cx,ex));mid=(left+right)/2
        units={'km':1000,'m':1,'mi':1609.344};label=format(distance/units[data.scalebar_units],'.3g')+' '+data.scalebar_units
        if margin:
            end_x=x_header-(25 if data.north_arrow else 0)*unit/width
            length=(right-left)/(x1-x0)*ax.get_position().width
            start_x=end_x-length
            artists=[]
            def stroke(xs,ys,lw):
                artist=Line2D(xs,ys,color='#172937',lw=lw,transform=fig.transFigure,solid_capstyle='butt')
                fig.add_artist(artist)
                artists.append(artist)
            stroke([start_x,end_x],[y_header,y_header],1.3)
            for x in [start_x,end_x-length/2,end_x]:
                stroke([x,x],[y_header-1.8*unit/height,y_header+1.8*unit/height],.75)
            artists.append(fig.text(start_x-4*unit/width,y_header,label,va='center',ha='right',
                                    fontsize=7*unit,color='#172937',parse_math=False))
            fig._geospace_decoration_artists.append(('scalebar',ax,artists))
        else:
            line,=ax.plot([left,right],[cy,cy],color='#1f2328',lw=2.2,zorder=8)
            line.set_path_effects([pe.withStroke(linewidth=4.4,foreground='#ffffff',alpha=.9)])
            for coord in (left,mid,right):ax.plot([coord,coord],[cy-.008*(y1-y0),cy+.008*(y1-y0)],color='#1f2328',lw=1,zorder=8)
            scale_text=ax.text(mid,cy-.018*(y1-y0),label,fontsize=7*data.font_scale,ha='center',va='top',zorder=8,parse_math=False,bbox={'facecolor':background,'alpha':.88,'edgecolor':'none','pad':1.0})
            fig._geospace_decoration_artists.append(('scalebar',ax,[line,scale_text]))
        metadata['scalebar']={'position':name,'distance_m':distance,'label':label,'method':'WGS84 geodesic endpoint distance of horizontal map segment; local scale only','anchor_wgs84':list(start),'endpoint_wgs84':list(end),'halo':True}
        rect=footprint('scale',pos);avoid.append(rect)
        if margin:
            metadata['scalebar'].update(reference_position=name,position='header',halo=False)
        elif occupied is not None:metadata['scalebar']['occupancy_score']=occupied(rect)
    if data.north_arrow:
        name,(fx,fy)=corner(data.north_arrow_position,geometries,ax,used,valid_position,kind='north',occupied=occupied,avoid=avoid)
        x0,x1=ax.get_xlim();y0,y1=ax.get_ylim();cx=x0+fx*(x1-x0);cy=y0+fy*(y1-y0)
        lon,lat=inverse.transform(cx,cy);nlon,nlat,_=GEOD.fwd(lon,lat,0,1000)
        nx,ny=transformer.transform(nlon,nlat);dx=(nx-cx)/(x1-x0);dy=(ny-cy)/(y1-y0);length=math.hypot(dx,dy)
        if not math.isfinite(length) or length<=0:raise ValueError('cannot calculate true north in this projection')
        if margin:
            # Preserve true-north direction in physical page coordinates.
            angle=math.atan2(ny-cy,nx-cx)
            dx,dy=math.cos(angle)*6*unit/width,math.sin(angle)*6*unit/height
            arrow=FancyArrowPatch((x_header-dx,y_header-dy),(x_header+dx,y_header+dy),
                                  transform=fig.transFigure,arrowstyle='-|>',mutation_scale=9*unit,
                                  shrinkA=0,shrinkB=0,lw=1,color='#172937')
            fig.add_artist(arrow)
            mark=fig.text(x_header-10*unit/width,y_header,'N',fontsize=7.5*unit,va='center',ha='right')
            fig._geospace_decoration_artists.append(('north_arrow',ax,[arrow,mark]))
        else:
            tip=(fx+.065*dx/length,fy+.065*dy/length)
            ann=ax.annotate('N',xy=tip,xytext=(fx,fy),xycoords='axes fraction',textcoords='axes fraction',fontsize=9*data.font_scale,fontweight='bold',color='#1f2328',ha='center',va='center',bbox={'facecolor':background,'alpha':.78,'edgecolor':'none','pad':1.2},arrowprops={'arrowstyle':'-|>','color':'#1f2328','lw':1.6},zorder=9)
            ann.set_path_effects([pe.withStroke(linewidth=3.0,foreground='#ffffff',alpha=.92)])
            if ann.arrow_patch is not None:ann.arrow_patch.set_path_effects([pe.withStroke(linewidth=3.6,foreground='#ffffff',alpha=.92)])
            fig._geospace_decoration_artists.append(('north_arrow',ax,[ann]))
        metadata['north_arrow']={'position':name,'method':'local geodesic true north','anchor_wgs84':[lon,lat],'halo':True}
        if margin:
            metadata['north_arrow'].update(reference_position=name,position='header',halo=False)
        elif occupied is not None:metadata['north_arrow']['occupancy_score']=occupied(footprint('north',(fx,fy)))
    footer=data.source_label
    basemap_note='Natural Earth 1:110m 离线底图' if use_zh else 'Natural Earth 1:110m context'
    if data.basemap:footer+=((' | ' if footer else '')+basemap_note)
    first=fig.text(.10,.085,footer,fontsize=7*data.font_scale,parse_math=False)
    crs_label=localized_crs_name(crs,use_zh)
    source_line=(f'来源：{len(sources)} 个版本化资源 | {crs_label}') if use_zh else ('Sources: '+str(len(sources))+' versioned resources | '+crs_label)
    second=fig.text(.10,.045,source_line,fontsize=6*data.font_scale,parse_math=False)
    if data.layout_style=='publication':
        # Keep machine provenance in recipe.json, outside the artwork.
        second.set_text('')
        first.set_position((.045,6*data.font_scale/(72*fig.get_figheight())))
        first.set_color('#405263')
    fig._geospace_page_text.extend([('source',first),('provenance',second)])
    return metadata


def place_feature_labels(fig,ax,data):
    # Deterministic label candidates, anchored to their actual representative points.
    # No fabricated relocation: unreadable labels are suppressed and counted.
    if data.layout_style!='publication':return None
    apply_font(fig);fig.canvas.draw();renderer=fig.canvas.get_renderer()
    frame=ax.get_window_extent(renderer);legend_artist=ax.get_legend()
    blocked=[legend_artist.get_window_extent(renderer)] if legend_artist else []
    from matplotlib.transforms import Bbox, offset_copy
    for text in ax.texts:
        if hasattr(text,'_marker_radius'):
            x,y=ax.transData.transform(text.get_position())
            r=text._marker_radius*fig.dpi/72
            blocked.append(Bbox.from_extents(x-r,y-r,x+r,y+r))
    shown=omitted=moved=0
    for text in ax.texts:
        anchor=text.get_transform()
        gap=getattr(text,'_marker_radius',1)+2
        positions=[] if hasattr(text,'_marker_radius') else [(0,0)]
        positions.extend([(1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,1),(1,-1),(-1,-1)])
        for dx,dy in positions:
            text.set_ha({0:'center',1:'left',-1:'right'}[dx])
            text.set_va({0:'center',1:'bottom',-1:'top'}[dy])
            text.set_transform(offset_copy(anchor,fig=fig,x=dx*gap,y=dy*gap,units='points'))
            bb=text.get_window_extent(renderer).expanded(1.06,1.12)
            if frame.contains(bb.x0,bb.y0) and frame.contains(bb.x1,bb.y1) and not any(bb.overlaps(other) for other in blocked):
                text.set_path_effects([pe.withStroke(linewidth=2.2,foreground='white')] if not data.editable_svg else [])
                blocked.append(bb)
                moved+=int(bool(dx or dy))
                shown+=1
                break
        else:
            text.set_visible(False)
            omitted+=1
    return {'shown':shown,'offset':moved,'omitted_overlap_or_frame':omitted}


def apply_font(fig):
    from matplotlib.text import Text
    texts=fig.findobj(match=Text)
    chars={ord(c) for text in texts for c in text.get_text() if not c.isspace()}
    candidates=[os.environ.get('GEOSPACE_MAP_FONT'),'/System/Library/Fonts/STHeiti Light.ttc','/System/Library/Fonts/Hiragino Sans GB.ttc','/mnt/c/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/msyh.ttc','/mnt/c/Windows/Fonts/simhei.ttf','C:/Windows/Fonts/simhei.ttf','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',findfont(FontProperties(family='DejaVu Sans'))]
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
    if data.layout_style=='publication':
        # Keep the coordinates anchored to the true grid intersections. Thin
        # labels only, never change the extent or shift geographic positions.
        for axis in fig.axes:
            if not data.axis_labels:continue
            for labels in (axis.get_xticklabels(),axis.get_yticklabels()):
                kept=[]
                for tick in labels:
                    bb=tick.get_window_extent(renderer).expanded(1.12,1.22)
                    if bb.x0<2 or bb.y0<2 or bb.x1>canvas_width-2 or bb.y1>canvas_height-2 or any(bb.overlaps(other) for other in kept):
                        tick.set_visible(False)
                        fig._geospace_qa.append({'code':'tick_thinned','element':'graticule'})
                    else:kept.append(bb)
        fig.canvas.draw()
    for item in fig.findobj(match=Legend):
        bbox=item.get_window_extent(renderer)
        if bbox.x0<1 or bbox.x1>canvas_width-1 or bbox.y1>canvas_height-1 or bbox.y0<1 or data.layout_style!='publication' and getattr(item,'_geospace_layout_loc',data.legend_loc)=='outside bottom' and bbox.y0<.12*canvas_height:
            raise ValueError('Legend does not fit the selected layout. Use outside right, a larger canvas or smaller font_scale.')
    qa=list(getattr(fig,'_geospace_qa',[]));hard=[]
    if data.layout_style=='publication':
        for axis in fig.axes:
            leg=axis.get_legend()
            if leg and leg.get_window_extent(renderer).overlaps(axis.get_window_extent(renderer)):
                hard.append({'code':'legend_overlap','element':'legend / data'})
            for labels in (axis.get_xticklabels(),axis.get_yticklabels()):
                boxes=[]
                for tick in labels:
                    if not tick.get_visible() or not tick.get_text():continue
                    bb=tick.get_window_extent(renderer)
                    if bb.x0<1 or bb.y0<1 or bb.x1>canvas_width-1 or bb.y1>canvas_height-1:
                        hard.append({'code':'tick_clipped','element':'coordinate ticks'})
                    if any(bb.overlaps(other) for other in boxes):
                        hard.append({'code':'tick_overlap','element':'coordinate ticks'})
                    if leg and bb.overlaps(leg.get_window_extent(renderer)):
                        hard.append({'code':'legend_tick_overlap','element':'legend / ticks'})
                    boxes.append(bb)
    if hasattr(fig,'_geospace_colorbar'):
        axis,cax=fig._geospace_colorbar
        scale=cax.get_tightbbox(renderer)
        if scale.overlaps(axis.get_tightbbox(renderer)):
            hard.append({'code':'colorbar_overlap','element':'colorbar / map ticks'})
        if scale.x0<1 or scale.y0<1 or scale.x1>canvas_width-1 or scale.y1>canvas_height-1:
            hard.append({'code':'colorbar_clipped','element':'colorbar'})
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
        if data.layout_style=='publication':
            if bb.x0<1 or bb.x1>canvas_width-1 or bb.y0<1 or bb.y1>canvas_height-1 or bb.overlaps(frame):
                hard.append({'code':'decoration_overlap','element':name})
            if any(bb.expanded(1.06,1.1).overlaps(box) for _,box in page):
                hard.append({'code':'page_text_overlap','element':name+' / title'})
        elif not (frame.contains(bb.x0,bb.y0) and frame.contains(bb.x1,bb.y1)):hard.append({'code':'decoration_outside_frame','element':name})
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
    if hasattr(fig,'_panel_legend'):
        # Relative trim coordinates belong to this exact render, not a guessed
        # screenshot rectangle. Keep all ticks above and any credit below.
        artist=fig.axes[0].get_legend()
        bb=artist.get_window_extent(renderer)
        plot_bottom=min([fig.axes[0].bbox.y0]+[t.get_window_extent(renderer).y0 for t in fig.axes[0].get_xticklabels()])
        if bb.y1<plot_bottom:
            fig._panel_legend['band']=[1-(bb.y1+plot_bottom)/2/fig.bbox.height,1-(bb.y0-fig.dpi/72*2)/fig.bbox.height]
    if data.layout_style=='publication':
        if data.fmt in ('png','jpg','tiff') and fig.dpi<300:
            qa.append({'code':'low_print_dpi','element':str(fig.dpi)})
        if data.font_scale*7<6:
            qa.append({'code':'small_print_text','element':'labels'})
    fig._geospace_qa=qa
    primary=io.BytesIO()
    options={'pil_kwargs':{'compression':'tiff_lzw'}} if data.fmt=='tiff' else {}
    fig.savefig(primary,format=data.fmt,dpi=fig.dpi,facecolor=fig.get_facecolor(),**options)
    assets={'map.'+data.fmt:(primary.getvalue(),{'png':'image/png','svg':'image/svg+xml','pdf':'application/pdf','jpg':'image/jpeg','tiff':'image/tiff'}[data.fmt])}
    if data.fmt!='png':
        preview=io.BytesIO();fig.savefig(preview,format='png',dpi=min(300 if data.layout_style=='publication' else 120,fig.dpi),facecolor=fig.get_facecolor())
        assets['map.png']=(preview.getvalue(),'image/png')
    return assets,font
