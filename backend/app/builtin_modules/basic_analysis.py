"""Core desktop-GIS operations with bounded outputs and explicit spatial semantics."""
from copy import deepcopy
from functools import partial
from itertools import product
from math import ceil, floor, isfinite
from statistics import mean, pstdev
from typing import Annotated, Literal
import json

from pydantic import Field, model_validator
from pyproj import CRS, Transformer
from shapely import STRtree, delaunay_triangles, voronoi_polygons
from shapely.geometry import Point, MultiPoint, Polygon, LineString, box, mapping, shape
from shapely.ops import polygonize, unary_union
from ..coordinates import transform

from ..data import MAX_FEATURES, GEOMETRY_TYPES
from ..geometry import _coordinates, checked_collection
from ..registry import Registration, SourceState, resolve_source
from ..schemas import DataRef, GeoToolSpec, StrictModel
from .vector_operations import validate_source

MAX_VERTICES=200_000
POLYGONS={'Polygon','MultiPolygon'}
LINES={'LineString','MultiLineString'}
POINTS={'Point','MultiPoint'}
PREDICATES=Literal['intersects','within','contains','covers','touches','overlaps','disjoint']

class Unary(StrictModel):
    source: DataRef

class Binary(Unary):
    overlay: DataRef

class SelectLocation(Binary):
    predicate: PREDICATES='intersects'
    invert: bool=Field(default=False,strict=True)

class SpatialJoin(Binary):
    predicate: Literal['intersects','within','contains','covers','touches','overlaps']='intersects'
    join_type: Literal['left','inner']='left'
    match_mode: Literal['first','all']='first'

class AttributeJoin(Binary):
    target_field: str
    join_field: str
    join_type: Literal['left','inner']='left'
    match_mode: Literal['first','all']='first'

class Near(Binary):
    maximum_distance: float|None=Field(default=None,gt=0,le=1_000_000,strict=True)

class Simplify(Unary):
    tolerance: float=Field(gt=0,le=100_000,strict=True)

class Smooth(Unary):
    iterations: int=Field(default=1,ge=1,le=5,strict=True)

class Along(Unary):
    spacing: float=Field(gt=0,le=100_000,strict=True)
    include_end: bool=Field(default=True,strict=True)

class Grid(Unary):
    cell_size: float=Field(gt=0,le=100_000,strict=True)

class Voronoi(Unary):
    padding: float=Field(default=1000,ge=0,le=100_000,strict=True)

class DissolveField(Unary):
    group_field: str

class Rings(Unary):
    distances: list[Annotated[float,Field(strict=True,gt=0,le=100_000)]]=Field(min_length=1,max_length=20)
    @model_validator(mode='after')
    def ordered(self):
        if any(type(v) is bool or not 0<v<=100_000 for v in self.distances) or self.distances!=sorted(set(self.distances)):
            raise ValueError('缓冲半径必须是严格递增的正数，单位米，最大 100000 米')
        return self

class Summary(Unary):
    field: str
    group_field: str|None=None

class Frequency(Unary):
    field: str

class SummarizeWithin(Binary):
    source: DataRef = Field(json_schema_extra={'x-geospace-geometry-types': sorted(POLYGONS)})
    overlay: DataRef = Field(title='汇总图层', json_schema_extra={
        'x-geospace-label': '汇总图层', 'x-geospace-homogeneous-geometry': True})
    field: str|None = Field(default=None, title='汇总数值字段', json_schema_extra={
        'x-geospace-label': '汇总数值字段', 'x-geospace-field-source': 'overlay', 'x-geospace-numeric-field': True})
    keep_all: bool = Field(default=True, strict=True, title='保留无匹配的区域')
    proportional: bool = Field(default=True, strict=True, title='按相交比例分摊数值（适用于总量）',
        description='按点数、线长或面积比例分摊后，再计算总和、均值、最值和总体标准差；关闭时使用命中记录的完整属性。')

def geometries(collection,allowed=None):
    result=validate_source(collection)
    if allowed and any(g.geom_type not in allowed for g in result):
        raise ValueError('输入几何类型不适用；需要 '+', '.join(sorted(allowed)))
    if sum(1 for f in collection['features'] for _ in _coordinates(f['geometry']['coordinates']))>MAX_VERTICES:
        raise ValueError('输入超过 200000 个顶点，请先裁剪或简化')
    return result

def append(output,geometry,properties,**provenance):
    if geometry.is_empty:return
    if geometry.geom_type=='GeometryCollection':
        for part in geometry.geoms:append(output,part,properties,**provenance)
        return
    if len(output)>=MAX_FEATURES:raise ValueError('结果超过最大要素数，请缩小输入范围')
    output.append({'type':'Feature','geometry':mapping(geometry),'properties':deepcopy(properties),'provenance':provenance})

def attribute(feature):return feature.get('properties') or {}

def fields_exist(collection,*fields):
    if not collection['features']:return
    names={key for f in collection['features'] for key in attribute(f)}
    for field in fields:
        if field is not None and field not in names:raise ValueError('字段不存在：'+field)

def typed_key(value):
    if value is None:return ('null',None)
    if isinstance(value,bool):return ('bool',value)
    if isinstance(value,(int,float)) and isfinite(value):return ('number',value)
    if isinstance(value,str):return ('string',value)
    raise ValueError('分组与连接字段必须是字符串、有限数值、布尔值或空值')

def prefixed(left,right,left_index,right_index):
    return {**{'left__'+k:v for k,v in (left or {}).items()},**{'right__'+k:v for k,v in (right or {}).items()},'_gs_left_index':left_index,'_gs_right_index':right_index}

def extra_fields(collection,names):
    occupied={key for f in collection['features'] for key in attribute(f)};result={}
    for name in names:
        key='_gs_'+name
        while key in occupied:key+='_'
        result[name]=key;occupied.add(key)
    return result

def metric_context(collections,margin=0):
    points=[p for collection in collections for f in collection['features'] for p in _coordinates(f['geometry']['coordinates'])]
    if not points:return None,None,None
    west,east=min(p[0] for p in points),max(p[0] for p in points)
    south,north=min(p[1] for p in points),max(p[1] for p in points)
    zones={min(60,floor((p[0]+180)/6)+1) for p in points}
    if south< -80 or north>84 or east-west>5 or north-south>5 or len(zones)!=1 or south<0<=north:
        raise ValueError('米制分析需位于同一 UTM 分区和半球，经纬跨度不超过 5°，纬度范围 -80° 至 84°')
    crs=CRS.from_epsg((32600 if south>=0 else 32700)+next(iter(zones)))
    return crs,Transformer.from_crs(4326,crs,always_xy=True).transform,Transformer.from_crs(crs,4326,always_xy=True).transform

def polygon_overlay(operation,left,right):
    a=geometries(left,POLYGONS);b=geometries(right,POLYGONS);output=[]
    if len(a)+len(b)>2000:raise ValueError('叠加分析最多处理 2000 个输入面')
    if not a and not b:return output
    ta=STRtree(a);tb=STRtree(b)
    boundaries=unary_union([g.boundary for g in a+b])
    for cell in polygonize(boundaries):
        point=cell.representative_point()
        ai=sorted(map(int,ta.query(point,predicate='within')));bi=sorted(map(int,tb.query(point,predicate='within')))
        if operation=='overlay_intersection' and not (ai and bi):continue
        if operation=='identity' and not ai:continue
        if operation=='symmetric_difference' and bool(ai)==bool(bi):continue
        if not ai and not bi:continue
        for i,j in product(ai or [-1],bi or [-1]):
            properties=prefixed(attribute(left['features'][i]) if i>=0 else {},attribute(right['features'][j]) if j>=0 else {},i,j)
            append(output,cell,properties,left_index=i,right_index=j)
    return output

def chaikin(coords,iterations,closed):
    values=[tuple(p) for p in coords];values=values[:-1] if closed else values
    for _ in range(iterations):
        result=[] if closed else [values[0]]
        for i in range(len(values) if closed else len(values)-1):
            a,b=values[i],values[(i+1)%len(values)]
            result.extend([(a[0]*.75+b[0]*.25,a[1]*.75+b[1]*.25),(a[0]*.25+b[0]*.75,a[1]*.25+b[1]*.75)])
        if not closed:result.append(values[-1])
        values=result
        if len(values)>MAX_VERTICES:raise ValueError('平滑结果顶点过多，请减少迭代次数')
    return values+[values[0]] if closed else values

def smooth_geometry(g,iterations):
    if g.geom_type=='LineString':return LineString(chaikin(g.coords,iterations,False))
    if g.geom_type=='Polygon':return Polygon(chaikin(g.exterior.coords,iterations,True),[chaikin(r.coords,iterations,True) for r in g.interiors])
    return type(g)([smooth_geometry(part,iterations) for part in g.geoms])

def linear_parts(g):
    if g.geom_type=='LineString':yield 0,0,g
    elif g.geom_type=='Polygon':
        for ring,line in enumerate([g.exterior,*g.interiors]):yield 0,ring,LineString(line.coords)
    else:
        for part,item in enumerate(g.geoms):
            for _,ring,line in linear_parts(item):yield part,ring,line

def numeric_summary(features,field):
    values=[]
    for feature in features:
        value=attribute(feature).get(field)
        if value is None:continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value):raise ValueError('统计字段必须为有限数值或空值：'+field)
        values.append(value)
    return {'count':len(values),'sum':sum(values) if values else None,'mean':mean(values) if values else None,'min':min(values) if values else None,'max':max(values) if values else None,'std':pstdev(values) if values else None}

def calculate(operation,data,source,overlay=None):
    if operation in {'summarize_within','summarize_nearby'}:
        from .spatial_summary import calculate_summary
        return calculate_summary(operation,data,source,overlay)
    a=geometries(source);b=geometries(overlay) if overlay is not None else []
    output=[];metadata={'operation':operation,'output_crs':'EPSG:4326','calculation_crs':'EPSG:4326','source_count':len(a)}
    if overlay is not None:metadata['overlay_count']=len(b)
    if operation in {'overlay_intersection','union','identity','symmetric_difference'}:
        output=polygon_overlay(operation,source,overlay);metadata['field_prefixes']={'input':'left__','overlay':'right__'}
    elif operation in {'spatial_join','attribute_join','select_location'}:
        tree=STRtree(b)
        if operation=='attribute_join':
            fields_exist(source,data.target_field);fields_exist(overlay,data.join_field);lookup={}
            for j,f in enumerate(overlay['features']):
                value=attribute(f).get(data.join_field)
                if value is not None:lookup.setdefault(typed_key(value),[]).append(j)
        for i,(f,g) in enumerate(zip(source['features'],a)):
            if operation=='attribute_join':
                value=attribute(f).get(data.target_field);matches=lookup.get(typed_key(value),[]) if value is not None else []
            elif operation=='select_location' and data.predicate=='disjoint':
                # Disjoint from every overlay feature, including an empty overlay.
                matches=[] if len(tree.query(g,predicate='intersects')) else [-1]
            else:matches=sorted(map(int,tree.query(g,predicate=getattr(data,'predicate','intersects'))))
            if operation=='select_location':
                if bool(matches)!=data.invert:append(output,g,attribute(f),source_index=i)
            else:
                selected=matches if data.match_mode=='all' else matches[:1]
                for j in selected or ([-1] if data.join_type=='left' else []):
                    props=prefixed(attribute(f),attribute(overlay['features'][j]) if j>=0 else {},i,j)
                    props['_gs_join_count']=len(matches);append(output,g,props,source_index=i,join_index=j)
                metadata['field_prefixes']={'input':'left__','joined':'right__'}
    elif operation=='merge':
        extra=extra_fields({'features':source['features']+overlay['features']},['source_layer'])
        for layer,collection in enumerate([source,overlay]):
            for i,f in enumerate(collection['features']):append(output,shape(f['geometry']),{**attribute(f),extra['source_layer']:layer},source_layer=layer,source_index=i)
        metadata['source_layer_field']=extra['source_layer']
    elif operation in {'summary','frequency','dissolve_field'}:
        if operation=='dissolve_field' and len({g.geom_type.removeprefix('Multi') for g in a})>1:
            raise ValueError('按字段融合要求输入为同一几何类型的点、线或面')
        field=data.group_field if operation!='frequency' else data.field
        fields_exist(source,field,getattr(data,'field',None));groups={}
        for i,f in enumerate(source['features']):
            value=attribute(f).get(field) if field is not None else None
            groups.setdefault(typed_key(value),{'value':value,'indices':[]})['indices'].append(i)
        if operation in {'summary','frequency'}:
            rows=[]
            for group in groups.values():
                row={'group':group['value'],'feature_count':len(group['indices'])}
                if operation=='summary':row.update(numeric_summary([source['features'][i] for i in group['indices']],data.field))
                rows.append(row)
            columns=['group','feature_count']+(['count','sum','mean','min','max','std'] if operation=='summary' else [])
            return {'type':'DatasetSummary','columns':columns,'rows':rows,'returned_rows':len(rows),'truncated':False,'metadata':metadata}
        for group in groups.values():
            result=unary_union([a[i] for i in group['indices']]);append(output,result,{field:group['value']},source_indices=group['indices'])
    elif operation in {'simplify','points_along','create_grid','multiple_ring_buffer','near','voronoi','delaunay'}:
        crs,forward,backward=metric_context([source]+([overlay] if overlay is not None else []))
        metadata['calculation_crs']=crs.to_string() if crs else None
        metric=[transform(forward,g) for g in a] if a else []
        if operation=='near':
            others=[transform(forward,g) for g in b] if b else [];tree=STRtree(others);extra=extra_fields(source,['near_index','distance_m'])
            for i,(f,g) in enumerate(zip(source['features'],metric)):
                indices,distances=tree.query_nearest(g,all_matches=True,return_distance=True) if others else ([],[])
                candidates=[(float(d),int(j)) for j,d in zip(indices,distances) if not(data.source==data.overlay and int(j)==i)]
                if not candidates and others and data.source==data.overlay:
                    indices,distances=tree.query_nearest(g,all_matches=True,return_distance=True,exclusive=True)
                    candidates=[(float(d),int(j)) for j,d in zip(indices,distances)]
                distance,j=min(candidates) if candidates else (None,-1)
                if distance is not None and data.maximum_distance is not None and distance>data.maximum_distance:distance,j=None,-1
                append(output,a[i],{**attribute(f),extra['near_index']:j,extra['distance_m']:distance},source_index=i)
            metadata['nearest_fields']=extra
        elif operation=='simplify':
            geometries(source,LINES|POLYGONS)
            for i,(f,g) in enumerate(zip(source['features'],metric)):
                append(output,transform(backward,g.simplify(data.tolerance,preserve_topology=True)),attribute(f),source_index=i)
            metadata['tolerance_m']=data.tolerance
        elif operation=='points_along':
            geometries(source,LINES|POLYGONS);extra=extra_fields(source,['part','ring','distance_m'])
            for i,(f,g) in enumerate(zip(source['features'],metric)):
                for part,ring,line in linear_parts(g):
                    count=floor(line.length/data.spacing)+1
                    if count>MAX_FEATURES:raise ValueError('采样点过多，请增大间距')
                    distances=[k*data.spacing for k in range(count)]
                    if data.include_end and (not distances or abs(distances[-1]-line.length)>max(1e-6,line.length*1e-10)):distances.append(line.length)
                    for distance in distances:append(output,transform(backward,line.interpolate(distance)),{**attribute(f),extra['part']:part,extra['ring']:ring,extra['distance_m']:distance},source_index=i)
        elif operation=='multiple_ring_buffer':
            extra=extra_fields(source,['inner_m','outer_m']);metadata['ring_fields']=extra
            for i,(f,g) in enumerate(zip(source['features'],metric)):
                previous=None
                for distance in data.distances:
                    buffered=g.buffer(distance,quad_segs=32);ring=buffered if previous is None else buffered.difference(previous)
                    inner=0 if previous is None else data.distances[data.distances.index(distance)-1]
                    append(output,transform(backward,ring),{**attribute(f),extra['inner_m']:inner,extra['outer_m']:distance},source_index=i)
                    previous=buffered
        elif operation=='create_grid' and metric:
            west,south,east,north=unary_union(metric).bounds
            # Ignore sub-micrometer round-trip projection noise at exact cell boundaries.
            cols=max(1,ceil((east-west-1e-6)/data.cell_size));rows=max(1,ceil((north-south-1e-6)/data.cell_size))
            if cols*rows>MAX_FEATURES:raise ValueError('网格单元过多，请增大单元尺寸')
            for row in range(rows):
                for col in range(cols):
                    cell=box(west+col*data.cell_size,south+row*data.cell_size,west+(col+1)*data.cell_size,south+(row+1)*data.cell_size)
                    append(output,transform(backward,cell),{'row':row,'column':col})
            metadata.update(rows=rows,columns=cols,cell_size_m=data.cell_size)
        elif operation in {'voronoi','delaunay'} and metric:
            geometries(source,{'Point'});points=MultiPoint(metric)
            if len({(p.x,p.y) for p in metric})!=len(metric):raise ValueError('点位存在重复，请先合并重复点')
            if operation=='delaunay':
                if len(metric)<3 or points.convex_hull.geom_type!='Polygon':raise ValueError('三角剖分至少需要三个不共线的点')
                for i,triangle in enumerate(delaunay_triangles(points).geoms):append(output,transform(backward,triangle),{'triangle':i})
            else:
                w,s,e,n=points.bounds;extent=box(w-data.padding,s-data.padding,e+data.padding,n+data.padding)
                if extent.area==0:raise ValueError('点范围没有面积，请设置正的扩展距离')
                cells=[extent] if len(metric)==1 else voronoi_polygons(points,extend_to=extent).geoms
                tree=STRtree(metric)
                for cell in cells:
                    owner=sorted(map(int,tree.query(cell,predicate='covers')))
                    if owner:append(output,transform(backward,cell.intersection(extent)),attribute(source['features'][owner[0]]),source_index=owner[0])
                metadata['padding_m']=data.padding
    else:
        if operation in {'smooth','extract_vertices'}:geometries(source,LINES|POLYGONS)
        if operation=='boundary':geometries(source,POLYGONS)
        extra=extra_fields(source,['part','ring','vertex'])
        for i,(f,g) in enumerate(zip(source['features'],a)):
            if operation=='representative_point':append(output,g.representative_point(),attribute(f),source_index=i)
            elif operation=='boundary':append(output,g.boundary,attribute(f),source_index=i)
            elif operation=='smooth':append(output,smooth_geometry(g,data.iterations),attribute(f),source_index=i)
            elif operation=='extract_vertices':
                for part,ring,line in linear_parts(g):
                    coords=list(line.coords);coords=coords[:-1] if line.is_ring else coords
                    for vertex,p in enumerate(coords):append(output,Point(p),{**attribute(f),extra['part']:part,extra['ring']:ring,extra['vertex']:vertex},source_index=i)
            else:raise ValueError('unknown vector operation')
    metadata['matched_count']=len(output)
    return checked_collection({'type':'FeatureCollection','features':output,'metadata':metadata})

def execute(operation,data,store):
    _,source,parent=resolve_source(store,data.source);parents=[parent];overlay=None
    if isinstance(data,Binary):
        _,overlay,parent=resolve_source(store,data.overlay);parents.append(parent)
    return calculate(operation,data,source,overlay),parents

def preflight(operation,data,sources):
    if operation=='summarize_within':
        from .spatial_summary import summary_preflight
        return summary_preflight(operation,data,sources)
    descriptor=sources['source'].descriptor
    allowed=POLYGONS if operation in {'overlay_intersection','union','identity','symmetric_difference','boundary'} else {'Point'} if operation in {'voronoi','delaunay'} else LINES|POLYGONS if operation in {'smooth','extract_vertices','points_along','simplify'} else GEOMETRY_TYPES
    if set(descriptor.geometry_types)-allowed:raise ValueError('输入图层的几何类型不适用此工具')
    if 'overlay' in sources and operation in {'overlay_intersection','union','identity','symmetric_difference'}:
        accepted=POLYGONS
        if set(sources['overlay'].descriptor.geometry_types)-accepted:raise ValueError('叠加图层的几何类型不适用此工具')
    for name in ['field','group_field','target_field']:
        value=getattr(data,name,None)
        if value is not None and sources['source'].fields_known and value not in {f.name for f in descriptor.fields}:
            raise ValueError('输入字段不存在：'+value)
    if isinstance(data,AttributeJoin) and sources['overlay'].fields_known and data.join_field not in {f.name for f in sources['overlay'].descriptor.fields}:raise ValueError('连接字段不存在：'+data.join_field)
    output_types=['Polygon','MultiPolygon'] if operation in {'overlay_intersection','union','identity','symmetric_difference','create_grid','voronoi','delaunay','multiple_ring_buffer'} else ['Point'] if operation in {'representative_point','extract_vertices','points_along'} else ['LineString','MultiLineString'] if operation=='boundary' else list(set(descriptor.geometry_types)|set(sources['overlay'].descriptor.geometry_types)) if operation=='merge' else list(GEOMETRY_TYPES) if operation=='dissolve_field' else descriptor.geometry_types
    return SourceState(descriptor.model_copy(update={'geometry_types':output_types,'fields':[]}),fields_known=False)

TOOLS=[
 ('overlay_intersection','相交叠加','叠加两个面图层，保留交集并合并两侧属性。',Binary),
 ('union','联合叠加','对两个面图层进行完整平面分区，保留相交和独有区域及两侧属性。',Binary),
 ('identity','标识叠加','以第一个面图层为范围，按第二个图层分割并附加属性。',Binary),
 ('symmetric_difference','对称差','提取两个面图层各自独有的区域，排除重叠部分。',Binary),
 ('spatial_join','空间连接','按相交、包含等空间关系连接属性；支持首个匹配或一对多。',SpatialJoin),
 ('attribute_join','属性连接','按匹配字段连接属性，支持保留全部输入或仅保留匹配项。',AttributeJoin),
 ('select_location','按位置选择','按图层间的空间关系提取完整要素，可反选。',SelectLocation),
 ('near','最近要素','在同一区域 UTM 投影中计算最近要素及米制距离，保持输入几何。',Near),
 ('merge','合并图层','合并两个图层并保留全部字段，记录来源；可在模型中串联合并更多图层。',Binary),
 ('simplify','简化几何','按米制容差执行保持拓扑的 Douglas–Peucker 简化。',Simplify),
 ('smooth','平滑几何','用 Chaikin 算法平滑线和面，保持线端点及面内环。',Smooth),
 ('extract_vertices','要素折点转点','提取线与面边界的折点，记录部件、环和顶点序号。',Unary),
 ('points_along','沿线生成点','沿线或面边界按米制固定间距采样，可包括端点。',Along),
 ('create_grid','创建渔网','在输入图层的 UTM 范围内创建以米为单位的规则方格。',Grid),
 ('voronoi','创建泰森多边形','按单点图层生成 UTM 泰森多边形，裁剪到扩展后的点集范围。',Voronoi),
 ('delaunay','Delaunay 三角剖分','对单点图层执行 UTM 平面 Delaunay 三角剖分。',Unary),
 ('dissolve_field','按字段融合','对具有相同字段值的要素进行融合，空值作为独立分组。',DissolveField),
 ('multiple_ring_buffer','多环缓冲区','按递增的米制半径生成逐要素互不重叠的缓冲环。',Rings),
 ('summary','汇总统计','按可选分组字段汇总数值字段，输出计数、总和、均值、最值和总体标准差。',Summary),
 ('frequency','频数统计','统计字段中每个唯一值的出现次数，保留数值、字符串和空值的区别。',Frequency),
 ('summarize_within','面内汇总','汇总每个面内的点数、线长或面积，并可按相交比例分摊数值字段，保留原区域属性。',SummarizeWithin),
 ('boundary','面转线','将面图层的外边界及内环转换为线，保留原属性。',Unary),
 ('representative_point','要素内部点','生成保证落在要素内部的代表点，适合凹面与带孔面。',Unary),
]

def definitions():
    from .spatial_summary import summary_eligible
    result=[]
    for operation,name,description,model in TOOLS:
        table=operation in {'summary','frequency'}
        spec=GeoToolSpec(id='vector.'+operation,name=name,description=description,version='1.1.0' if operation=='summarize_within' else '1.0.0',input_schema=model.model_json_schema(),output_kind='DatasetSummary' if table else 'FeatureCollection',output_media_type='application/json' if table else 'application/geo+json')
        eligibility=partial(summary_eligible,operation) if operation=='summarize_within' else lambda primary,secondary:primary is not None
        result.append(Registration(spec,model,partial(execute,operation),('source','overlay') if issubclass(model,Binary) else ('source',),partial(preflight,operation),eligibility))
    return result
