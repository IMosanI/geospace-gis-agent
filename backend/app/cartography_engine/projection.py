"""Real CRS selection and bounded projection of an explicit WGS84 frame."""
import math
import numpy as np
from pyproj import CRS,Transformer
from shapely.geometry import box
from shapely import get_num_coordinates,segmentize
from ..coordinates import transform

PROJECTIONS=('auto','platecarree','albers','lambert','mercator','webmercator','utm','robinson','mollweide','polar_north','polar_south','orthographic')

def frame(bounds,explicit=None):
    w,s,e,n=explicit or bounds or (-1,-1,1,1)
    if e-w>180 or not (-180<=w<=e<=180 and -90<=s<=n<=90): raise ValueError('antimeridian / world spanning source bounds are unsupported')
    if not explicit:
        dx=max((e-w)*.06,.001);dy=max((n-s)*.06,.001)
        w,e=max(-180,w-dx),min(180,e+dx);s,n=max(-89.9,s-dy),min(89.9,n+dy)
    if w>=e or s>=n: raise ValueError('degenerate map extent')
    return (w,s,e,n)

def choose(name,bounds):
    w,s,e,n=bounds;lon=(w+e)/2;lat=(s+n)/2
    if name=='auto': name='albers' if abs(lat)<65 else 'polar_north' if lat>=0 else 'polar_south'
    if name=='utm':
        if s<-80 or n>84 or e-w>6 or int((w+180)//6)!=int((min(e,179.999999)+180)//6): raise ValueError('UTM requires one zone and latitude -80 to 84')
        crs=CRS.from_epsg((32600 if lat>=0 else 32700)+min(60,int((lon+180)//6)+1))
    elif name in ('albers','lambert'):
        # Avoid opposite parallels at the equator and invalid pole standards.
        p1=max(-80,min(80,lat-5));p2=max(-80,min(80,lat+5))
        if abs(p1+p2)<1e-6:p1,p2=1,10
        crs=CRS.from_proj4('+proj='+('aea' if name=='albers' else 'lcc')+' +lat_1='+str(p1)+' +lat_2='+str(p2)+' +lat_0='+str(lat)+' +lon_0='+str(lon)+' +datum=WGS84 +units=m')
    elif name in ('robinson','mollweide','orthographic'):
        crs=CRS.from_proj4('+proj='+{'robinson':'robin','mollweide':'moll','orthographic':'ortho'}[name]+' +lon_0='+str(lon)+' +lat_0='+str(lat)+' +datum=WGS84 +units=m')
    elif name in ('polar_north','polar_south'):
        crs=CRS.from_epsg(3413 if name=='polar_north' else 3031)
    elif name in ('platecarree','mercator','webmercator'): crs=CRS.from_epsg({'platecarree':4326,'mercator':3395,'webmercator':3857}[name])
    elif name.lower().startswith('epsg:') and name[5:].isdigit():
        try:crs=CRS.from_epsg(int(name[5:]))
        except Exception:raise ValueError('unknown EPSG projection') from None
    else:raise ValueError('unsupported projection; use a listed name or epsg:code')
    if not (crs.is_projected or crs.to_epsg()==4326) or len(crs.axis_info)!=2: raise ValueError('target must be a two dimensional projected CRS or WGS84')
    if crs.to_epsg() in (3857,3395) and (s<=-85 or n>=85):raise ValueError('Mercator requires latitudes strictly inside -85 to 85')
    transformer=Transformer.from_crs(4326,crs,always_xy=True)
    lonpoints=np.concatenate([np.linspace(w,e,65),np.full(65,e),np.linspace(e,w,65),np.full(65,w)])
    latpoints=np.concatenate([np.full(65,s),np.linspace(s,n,65),np.full(65,n),np.linspace(n,s,65)])
    x,y=transformer.transform(lonpoints,latpoints)
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)): raise ValueError('map frame crosses the visible / valid projection domain')
    projected=(float(np.min(x)),float(np.min(y)),float(np.max(x)),float(np.max(y)))
    if projected[0]>=projected[2] or projected[1]>=projected[3]:raise ValueError('degenerate projected frame')
    return crs,transformer,projected

MAX_SCENE_COORDINATES=300_000

class RenderBudget:
    def __init__(self,limit=None):self.limit=MAX_SCENE_COORDINATES if limit is None else limit;self.used=0
    def reserve(self,count):
        count=int(count)
        if self.used+count>self.limit:raise ValueError('map exceeds its total densified coordinate budget')
        self.used+=count

def projected_geometry(geometry,transformer,bounds,budget=None):
    clipped=geometry.intersection(box(*bounds))
    if clipped.is_empty:return clipped
    # GeoJSON edges are linear in WGS84. Densify before nonlinear projection,
    # with an explicit allocation bound for coordinate-heavy resources.
    if get_num_coordinates(clipped)+clipped.length/.1>100_000:raise ValueError('projected geometry exceeds 100000 densified coordinates')
    if budget is not None:budget.reserve(get_num_coordinates(clipped)+math.ceil(clipped.length/.1)+1)
    clipped=segmentize(clipped,max_segment_length=.1)
    result=transform(transformer.transform,clipped)
    if not all(math.isfinite(v) for v in result.bounds):raise ValueError('geometry lies outside projection domain')
    return result
