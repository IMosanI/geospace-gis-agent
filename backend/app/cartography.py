"""Self-contained SVG maps with scale, legend, north arrow and provenance."""
import html,math
from pydantic import Field,field_validator
from pyproj import Transformer
from .schemas import StrictModel,DataRef,GeoToolSpec,GeoModuleSpec
from .registry import Registration,SourceState,StagedResult,resolve_source
from .modules import ModuleDefinition

class MapInput(StrictModel):
    source: DataRef
    title: str = Field(default='空间分析专题图',min_length=1,max_length=120)
    legend: str = Field(default='分析要素',min_length=1,max_length=80)
    extent: tuple[float,float,float,float] | None = Field(default=None, description="Fallback WGS84 map extent for empty results; nonempty results use their actual bounds.")
    color: str = '#d58b37'
    @field_validator('extent')
    @classmethod
    def valid_extent(cls,v):
        if v is not None and (not all(math.isfinite(x) for x in v) or not -180<=v[0]<v[2]<=180 or not -85<=v[1]<v[3]<=85):raise ValueError('invalid map extent')
        return v
    @field_validator('title','legend')
    @classmethod
    def xml_text(cls,v):
        if not v.strip() or any(not (ord(c) in (9,10,13) or 32<=ord(c)<=0xD7FF or 0xE000<=ord(c)<=0xFFFD or 0x10000<=ord(c)<=0x10FFFF) for c in v):
            raise ValueError('map text must contain valid XML characters')
        return v
    @field_validator('color')
    @classmethod
    def color_hex(cls,v):
        import re
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',v):raise ValueError('color must be a hex RGB value')
        return v


def compose(data,store):
    descriptor,collection,source=resolve_source(store,data.source)
    if descriptor.feature_count>2000:raise ValueError('map export supports at most 2000 features')
    bounds=descriptor.bbox or data.extent or (-1,-1,1,1)
    w,s,e,n=bounds
    if s<-85 or n>85 or e-w>180:raise ValueError('map export requires a non-crossing Mercator extent within 85 degrees')
    px=max((e-w)*.08,.005);py=max((n-s)*.08,.005)
    w,e=max(-180,w-px),min(180,e+px);s,n=max(-85,s-py),min(85,n+py)
    project=Transformer.from_crs('EPSG:4326','EPSG:3857',always_xy=True)
    x0,y0=project.transform(w,s);x1,y1=project.transform(e,n)
    left,top,width,height=64,100,960,640
    ratio=min(width/(x1-x0),height/(y1-y0))
    ox=left+(width-(x1-x0)*ratio)/2;oy=top+(height-(y1-y0)*ratio)/2
    def point(pos):
        x,y=project.transform(pos[0],pos[1]);return ox+(x-x0)*ratio,oy+(y1-y)*ratio
    def path(rings):
        pieces=[]
        for ring in rings:
            coords=[point(p) for p in ring]
            if not coords:continue
            pieces.append('M '+' L '.join(format(x,'.2f')+' '+format(y,'.2f') for x,y in coords)+' Z')
        return ' '.join(pieces)
    drawings=[]
    def draw(geometry):
        kind=geometry['type'];coordinates=geometry['coordinates']
        if kind=='Point':
            x,y=point(coordinates);drawings.append('<circle cx="%.2f" cy="%.2f" r="4" fill="%s" stroke="#222"/>'%(x,y,data.color))
        elif kind=='MultiPoint':
            for p in coordinates:draw({'type':'Point','coordinates':p})
        elif kind in ('LineString','MultiLineString'):
            lines=[coordinates] if kind=='LineString' else coordinates
            for line in lines:drawings.append('<path d="'+path([line]).removesuffix(' Z')+'" fill="none" stroke="'+data.color+'" stroke-width="2"/>')
        else:
            polygons=[coordinates] if kind=='Polygon' else coordinates
            for polygon in polygons:drawings.append('<path d="'+path(polygon)+'" fill="'+data.color+'" fill-opacity=".35" stroke="'+data.color+'" stroke-width="1.5" fill-rule="evenodd"/>')
    for feature in collection['features']:draw(feature['geometry'])
    grid=[]
    for i in range(6):
        x=left+width*i/5;y=top+height*i/5
        grid.append('<path d="M %.2f %d V %d M %d %.2f H %d" stroke="#d4d9d8" stroke-width="1"/>'%(x,top,top+height,left,y,left+width))
    ground_per_pixel=(1/ratio)*math.cos(math.radians((s+n)/2))
    target=ground_per_pixel*150
    exponent=10**math.floor(math.log10(max(target,1)))
    distance=max(x*exponent for x in (1,2,5) if x*exponent<=target) if target>=exponent else exponent
    scale_width=distance/ground_per_pixel
    label=format(distance/1000,'.3g')+' km' if distance>=1000 else format(distance,'.3g')+' m'
    title=html.escape(data.title);legend=html.escape(data.legend)
    info=html.escape(source['kind']+' / '+source['id']+' / '+source['version'])
    svg='<svg xmlns="http://www.w3.org/2000/svg" width="1088" height="900" viewBox="0 0 1088 900"><rect width="1088" height="900" fill="#f7f6f0"/><style>text{font-family:Arial,"Microsoft YaHei",sans-serif;fill:#242c2d}</style>'
    svg+='<text x="64" y="56" font-size="28">'+title+'</text><text x="64" y="82" font-size="12">EPSG:3857 · 原始坐标 WGS84 · '+str(descriptor.feature_count)+' 要素</text>'
    svg+='<defs><clipPath id="map-frame"><rect x="64" y="100" width="960" height="640"/></clipPath></defs>'
    svg+='<rect x="64" y="100" width="960" height="640" fill="#eef1eb" stroke="#667474"/>'+''.join(grid)+'<g clip-path="url(#map-frame)">'+''.join(drawings)+'</g>'
    svg+='<path d="M 986 128 L 975 155 L 986 147 L 997 155 Z" fill="#242c2d"/><text x="981" y="120" font-size="16">N</text>'
    svg+='<rect x="64" y="768" width="'+format(scale_width,'.2f')+'" height="7" fill="#242c2d"/><text x="64" y="797" font-size="12">'+label+'（中心纬度近似比例尺）</text>'
    svg+='<circle cx="560" cy="773" r="5" fill="'+data.color+'"/><text x="576" y="779" font-size="14">'+legend+'</text>'
    svg+='<text x="64" y="830" font-size="11">来源：'+info+'</text><text x="64" y="855" font-size="11">底图：坐标网格；未加载外部瓦片。完整数据与版本随运行记录保存。</text></svg>'
    artifact={'type':'MapLayout','title':data.title,'legend':data.legend,'bbox':[w,s,e,n],'feature_count':descriptor.feature_count,'projection':'EPSG:3857','metadata':{'source':source,'scale_method':'center-latitude Mercator approximation'}}
    return StagedResult(artifact,[source],assets={'map.svg':(svg.encode(),'image/svg+xml')})


def preflight_compose(data, store_or_sources):
    descriptor = store_or_sources['source'].descriptor
    count = descriptor.feature_count if not isinstance(descriptor, dict) else descriptor.get('feature_count', 0)
    if count > 2000:
        raise ValueError('map export supports at most 2000 features')
    bbox = descriptor.bbox if not isinstance(descriptor, dict) else descriptor.get('bbox')
    bounds = bbox or data.extent
    if bounds is not None:
        w, s, e, n = bounds
        if s < -85 or n > 85 or e - w > 180:
            raise ValueError('map export requires a non-crossing Mercator extent within 85 degrees')
    return SourceState(descriptor, None)


def module_definition():
    spec=GeoToolSpec(id='map.compose',name='SVG thematic map composition',description='Compose a selected vector result with title, legend, north arrow, approximate scale and provenance; exports SVG.',input_schema=MapInput.model_json_schema(),version='1.0.0',output_kind='MapLayout',output_media_type='application/json')
    reg=Registration(spec,MapInput,compose,('source',),preflight=preflight_compose,eligibility=lambda primary,secondary:primary is not None)
    from .cartography_engine import registrations
    tools=(reg,*registrations())
    return ModuleDefinition(GeoModuleSpec(id='map.cartography',name='Cartography',version='2.0.0',description='Resource based vector/raster cartography and offline layouts',tool_ids=[item.spec.id for item in tools]),tools)
