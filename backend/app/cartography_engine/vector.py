"""Thematic geometry rendering with geodesic normalization and discrete legends."""
import numpy as np
import json
import matplotlib,pyproj,rasterio
from matplotlib.colors import to_hex
from shapely.geometry import shape
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from ..registry import resolve_source,StagedResult
from .models import ThematicInput
from .classification import numeric,classify
from .projection import frame,choose,projected_geometry,RenderBudget
from .layout import rc_context,LOCK,GEOD,prepare,draw_geometry,palette,legend,decorate,export,is_chinese_map,place_feature_labels

def field_values(features,name):
    if not any(name in (feature.get('properties') or {}) for feature in features):raise ValueError('field does not exist: '+name)
    return [(feature.get('properties') or {}).get(name) for feature in features]

def normalize(features,values,by):
    if by is None:return values,{'method':'none','invalid_denominators':0}
    if by=='area':
        denominators=[]
        for feature in features:
            geom=shape(feature['geometry'])
            if geom.geom_type not in ('Polygon','MultiPolygon'):raise ValueError('area normalization requires polygon features')
            from shapely.geometry.polygon import orient
            def area(g):
                if g.geom_type=='MultiPolygon':return sum(area(part) for part in g.geoms)
                return abs(GEOD.geometry_area_perimeter(orient(g,sign=1))[0])/1_000_000
            denominators.append(area(geom))
        unit='per square kilometre (WGS84 ellipsoidal area)'
    else:denominators=field_values(features,by);unit='divided by field '+by
    numerator=numeric(values,'normalization numerator');denominator=numeric(denominators,'normalization denominator')
    valid=np.isfinite(numerator)&np.isfinite(denominator)&(denominator>0)
    result=np.full(len(values),np.nan);np.divide(numerator,denominator,out=result,where=valid)
    if np.any(np.isinf(result)):raise ValueError('normalization overflow')
    return [float(v) if np.isfinite(v) else None for v in result],{'method':by,'unit':unit,'invalid_denominators':int(np.sum(~np.isfinite(denominator)|(denominator<=0)))}

def symbol_handle(kind, color, label, edge='none', filled=True):
    if kind=='Point':
        return Line2D([],[],marker='o',linestyle='none',markerfacecolor=color,
                      markeredgecolor=edge,markersize=5,label=label)
    if kind=='LineString':
        return Line2D([],[],color=color,linewidth=1.2,label=label)
    return Patch(facecolor=color if filled else 'none',edgecolor=edge,label=label)


def overlays(data,store,ax,transformer,bounds,budget=None,geometries=None):
    sources,handles,styles=[],[],[]
    count=0
    colors=['#146b98','#aa4826','#485663','#6a488d']
    for i,reference in enumerate(data.overlays):
        descriptor,body,provenance=resolve_source(store,reference)
        sources.append(provenance)
        count+=descriptor.feature_count
        if count>4000:raise ValueError('overlay exceeds 4000 features')
        kinds=set()
        color=reference.color or colors[i]
        label=reference.label or descriptor.name
        if reference.label_field:
            field_values(body['features'],reference.label_field)
        for feature in body['features']:
            geom=projected_geometry(shape(feature['geometry']),transformer,bounds,budget)
            if geom.is_empty:continue
            if geometries is not None:geometries.append(geom)
            kind=feature['geometry']['type'].removeprefix('Multi')
            kinds.add(kind)
            point=kind=='Point'
            draw_geometry(ax,geom,color,'white' if point else color,.65 if point else .95,
                          size=22,fill=False,zorder=5+i*.25)
            if reference.label_field:
                value=(feature.get('properties') or {}).get(reference.label_field)
                if value is not None:
                    anchor=geom.representative_point()
                    text=ax.text(anchor.x,anchor.y,str(value)[:100],fontsize=7*data.font_scale,
                                 va='bottom',zorder=7,parse_math=False)
                    if point:
                        text._marker_radius=4
                        if data.layout_style=='publication':
                            text.set_bbox(dict(facecolor='white',edgecolor='none',alpha=.88,pad=.55))
        for kind in sorted(kinds):
            styles.append(dict(label=label,geometry=kind,color=color,order=i,legend=reference.show_legend))
            if reference.show_legend:
                handles.append(symbol_handle(kind,color,label,'white' if kind=='Point' else color,False))
    return sources,handles,styles


def thematic(data,store):
    descriptor,body,source=resolve_source(store,data.source);features=body['features']
    if not 1<=len(features)<=2000:raise ValueError('thematic maps require 1–2000 features')
    bounds=frame(descriptor.bbox,data.extent);crs,transformer,projected=choose(data.projection,bounds)
    values=field_values(features,data.field) if data.field is not None else None
    norm={'method':'none','invalid_denominators':0}
    if values is not None:values,norm=normalize(features,values,data.normalize_by)
    classified=classify(values,data.scheme,data.classes,data.breaks,data.class_min) if values is not None else {'indices':np.zeros(len(features),dtype=int),'bins':[],'labels':[data.legend_title or descriptor.name],'counts':[len(features)],'actual_classes':1}
    point_layer=all(shape(feature['geometry']).geom_type in ('Point','MultiPoint') for feature in features)
    dense_points=point_layer and data.layout_style=='publication' and len(features)>100
    symbol=data.symbol if data.symbol!='auto' else 'proportional' if point_layer and data.field is not None and data.scheme!='categorical' and (not dense_points or data.size_field) else 'choropleth'
    if symbol in ('proportional','graduated') and not point_layer:raise ValueError('proportional / graduated symbols require point features')
    if symbol in ('proportional','graduated') and data.field is None and data.size_field is None:raise ValueError('symbol sizing requires field or size_field')
    size_missing=0;size_valid=np.ones(len(features),dtype=bool)
    if symbol in ('proportional','graduated'):
        sized=field_values(features,data.size_field) if data.size_field is not None else values
        sized=numeric(sized,'symbol size field');valid=np.isfinite(sized)
        if not np.any(valid) or np.any(sized[valid]<0):raise ValueError('symbol sizes require nonnegative values')
        lo,hi=float(sized[valid].min()),float(sized[valid].max());size_valid=valid;size_missing=int(np.sum(~valid))
        if symbol=='graduated':
            size_classes=classify([float(v) if np.isfinite(v) else None for v in sized],data.scheme if data.scheme!='categorical' else 'quantile',data.classes,data.breaks,data.class_min if data.size_field is None else None)
            sizes=np.array([data.size_min+(data.size_max-data.size_min)*max(0,i)/max(1,size_classes['actual_classes']-1) for i in size_classes['indices']])
        else:
            # Areas scale linearly from zero; maximum is capped, never inverse radius scaling.
            sizes=np.clip(np.maximum(data.size_min,np.nan_to_num(sized,nan=0)/max(hi,1e-300)*data.size_max),data.size_min,data.size_max)
    else:sizes=np.full(len(features),8.0 if dense_points else 25.0)
    budget=RenderBudget()
    colors=palette(data.cmap,classified['actual_classes']);geometries=[]
    with LOCK,rc_context({'text.usetex':False,'axes.unicode_minus':False,'svg.fonttype':'none' if data.editable_svg else 'path'}):
        fig,ax,canvas=prepare(data,bounds,crs,transformer,projected,budget)
        for index,feature in enumerate(features):
            geom=projected_geometry(shape(feature['geometry']),transformer,bounds,budget);geometries.append(geom)
            if not size_valid[index]:continue
            color=data.missing_color if classified['indices'][index]<0 else colors[classified['indices'][index]]
            draw_geometry(ax,geom,color,data.edge_color,data.edge_width,data.opacity,float(sizes[index]))
            if data.label_field is not None:
                value=(feature.get('properties') or {}).get(data.label_field)
                if value is not None and not geom.is_empty:
                    anchor=geom.representative_point()
                    text=ax.text(anchor.x,anchor.y,str(value)[:160],fontsize=7*data.font_scale,ha='center',va='center',zorder=7,parse_math=False)
                    if point_layer:
                        text._marker_radius=max(3.,float(sizes[index])**.5/2)
        if data.label_field is not None:field_values(features,data.label_field)
        kind='Point' if point_layer else 'LineString' if all('LineString' in f['geometry']['type'] for f in features) else 'Polygon'
        handles=[symbol_handle(kind,color,label,data.edge_color) for color,label in zip(colors,classified['labels'])]
        missing=int(np.sum(classified['indices']<0))
        if missing:handles.append(Patch(facecolor=data.missing_color,label=(f'无数据（{missing}）' if is_chinese_map(data) else f'No data ({missing})')))
        size_legend=[]
        if symbol in ('proportional','graduated'):
            if symbol=='graduated':
                for index,label in enumerate(size_classes['labels']):
                    area=data.size_min+(data.size_max-data.size_min)*index/max(1,size_classes['actual_classes']-1)
                    size_legend.append({'value_range':label,'area_pt2':area})
            else:
                for value in np.unique(np.array([lo,(lo+hi)/2,hi])):
                    area=float(np.clip(max(data.size_min,value/max(hi,1e-300)*data.size_max),data.size_min,data.size_max))
                    size_legend.append({'value':float(value),'area_pt2':area})
            for entry in size_legend:
                label=entry.get('value_range') or (format(entry['value'],',.2f').rstrip('0').rstrip('.') if abs(entry['value'])>=1 else format(entry['value'],'.6g'))
                handles.append(Line2D([],[],marker='o',linestyle='none',markerfacecolor='#aaaaaa',markeredgecolor=data.edge_color,markersize=float(np.sqrt(entry['area_pt2'])),label=('大小：' if is_chinese_map(data) else 'Size: ')+label))

        if size_missing:handles.append(Line2D([],[],linestyle='none',marker='x',color='#555555',label=(f'缺少大小数据（{size_missing}，已略过）' if is_chinese_map(data) else f'No size data ({size_missing}, omitted)')))
        refs,extra,overlay_styles=overlays(data,store,ax,transformer,bounds,budget,geometries)
        sources=[source,*refs]
        legend(ax,data,handles+extra)
        label_layout=place_feature_labels(fig,ax,data) if data.label_field is not None or any(o.label_field for o in data.overlays) else None
        decorations=decorate(fig,ax,data,bounds,crs,transformer,geometries,sources)
        assets,font=export(fig,data)
        qa=list(fig._geospace_qa)
        if label_layout and label_layout['omitted_overlap_or_frame']:qa.append({'code':'feature_labels_omitted','element':'labels','count':label_layout['omitted_overlap_or_frame']})
        if data.field is not None and data.scheme!='categorical' and data.normalize_by is None and symbol=='choropleth' and not point_layer:qa.append({'code':'check_normalization','element':'field'})
        if classified['actual_classes']>1 and not data.legend:qa.append({'code':'missing_thematic_legend','element':'legend'})
        if hasattr(fig,'_panel_legend') and 'band' in fig._panel_legend:
            canvas['panel_legend']=fig._panel_legend
        fig.clear()
    artifact={'type':'MapLayout','title':data.title,'bbox':list(bounds),'projection':crs.to_string(),'feature_count':len(features),'format':data.fmt,'filename':data.output or 'geospace-map.'+data.fmt,'metadata':{'layout_style':data.layout_style,'layout_qa':qa,'label_layout':label_layout,'overlays':overlay_styles,'class_colors':[to_hex(c) for c in colors],'classification':{key:value for key,value in classified.items() if key!='indices'},'scheme':data.scheme if values is not None else 'single','missing_features':missing,'excluded_size_count':size_missing,'normalization':norm,'symbol':symbol,'size_legend':size_legend,'symbol_size_method':'area proportional to nonnegative value, bounded by size_min/max' if symbol=='proportional' else 'classed area' if symbol=='graduated' else None,'canvas':canvas,'font':font,'decorations':decorations,'basemap':data.basemap,'scene_coordinate_budget_used':budget.used,'legend_type':'discrete classes and symbol areas' if size_legend else 'discrete classes'}}
    recipe={'schema':'geospace.cartography.recipe/v1','tool_id':'map.thematic','input':data.model_dump(mode='json'),'sources':sources,'renderer':{'matplotlib':matplotlib.__version__,'pyproj':pyproj.__version__,'rasterio':rasterio.__version__},'projection_wkt':crs.to_wkt(),'rendered_metadata':artifact['metadata']}
    assets['recipe.json']=(json.dumps(recipe,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2).encode('utf-8'),'application/json')
    return StagedResult(artifact,sources,assets=assets)
