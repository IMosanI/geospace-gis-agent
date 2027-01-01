"""Calibrated bands, mask aware reprojection, real RGB and categorical rendering."""
import math
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import json
import matplotlib,pyproj,rasterio
from rasterio.warp import reproject,Resampling
from rasterio.transform import from_bounds
from matplotlib import colormaps
from matplotlib.patches import Patch
from matplotlib.colors import Normalize, to_rgba, to_hex
from matplotlib.cm import ScalarMappable
from ..band_roles import categorical_band_role
from ..raster_core import opened,band_values
from .. import windowed_rasters as tiled
from ..registry import resolve_raster,StagedResult
from .projection import frame,choose,RenderBudget
from .layout import palette,rc_context,LOCK,prepare,legend,decorate,export,raster_occupancy,is_chinese_map
from .vector import overlays
from .models import category_key

def limits(values,valid,data):
    v=values[valid]
    if not len(v):raise ValueError('map contains no valid raster pixels in the requested extent')
    if data.vmin is not None:lo,hi=data.vmin,data.vmax
    elif data.stretch=='percent':lo,hi=np.percentile(v,data.stretch_pct)
    elif data.stretch=='minmax':lo,hi=v.min(),v.max()
    elif data.stretch=='stddev':lo,hi=v.mean()-2*v.std(),v.mean()+2*v.std()
    else:lo,hi=v.min(),v.max()
    if not math.isfinite(lo) or not math.isfinite(hi):raise ValueError('invalid raster stretch')
    if lo==hi:lo,hi=lo-.5,hi+.5
    return float(lo),float(hi)

@contextmanager
def calibrated_source(ds, band, nodata=None):
    """Use the full calibrated source, bounding memory by the display grid."""
    low, high = math.inf, -math.inf
    binary = True

    def read(win):
        nonlocal low, high, binary
        values, valid = band_values(ds, band, window=win)
        if nodata is not None:
            valid &= ds.read(band, window=win) != nodata
        if valid.any():
            v = values[valid]
            low, high = min(low, v.min()), max(high, v.max())
            binary = binary and bool(np.all((v == 0) | (v == 1)))
        return np.where(valid, values, np.nan)

    if ds.width * ds.height <= tiled.MAX_PIXELS:
        calibrated = read(None)
        yield calibrated, low, high, binary
        return
    with TemporaryDirectory(prefix='geospace-map-') as scratch:
        path = Path(scratch) / 'band.tif'
        with rasterio.open(path, 'w', driver='GTiff', width=ds.width, height=ds.height,
                           count=1, dtype='float64', nodata=np.nan, crs=ds.crs,
                           transform=ds.transform, tiled=True, BIGTIFF='IF_SAFER') as dst:
            for win in tiled.windows(ds.width, ds.height):
                dst.write(read(win), 1, window=win)
        with rasterio.open(path) as source:
            yield rasterio.band(source, 1), low, high, binary


def image(data,blob,target_crs,extent,wgs_bounds=None):
    with opened(blob, allow_large=True) as ds:
        bands=data.rgb or (data.band,)
        if any(band>ds.count for band in bands):raise ValueError('selected band is not present')
        x0,y0,x1,y1=extent
        resolution=max((x1-x0)/min(1400,ds.width),(y1-y0)/min(1400,ds.height))
        width=max(1,math.ceil((x1-x0)/resolution));height=max(1,math.ceil((y1-y0)/resolution))
        if width*height>2_000_000:raise ValueError('warped map exceeds 2 million pixels')
        affine=from_bounds(*extent,width,height);arrays=[];masks=[];ranges=[]
        for band in bands:
            with calibrated_source(ds,band,data.nodata) as (calibrated,low,high,binary):
                if (not data.rgb and 'categorical' not in data.model_fields_set and data.vmin is None
                        and data.gamma==1 and binary and low==0 and high==1):
                    data=data.model_copy(update={'categorical':True})
                warped=np.full((height,width),np.nan)
                reproject(calibrated,warped,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,
                          dst_transform=affine,dst_crs=target_crs,dst_nodata=np.nan,
                          resampling=Resampling.nearest if data.categorical else Resampling.bilinear)
            arrays.append(warped);masks.append(np.isfinite(warped))
        valid=np.logical_and.reduce(masks)
        frame_bounds=wgs_bounds or data.extent
        if frame_bounds is not None:
            from pyproj import Transformer
            xx,yy=np.meshgrid(affine.c+(np.arange(width)+.5)*affine.a,affine.f+(np.arange(height)+.5)*affine.e)
            lon,lat=Transformer.from_crs(target_crs,4326,always_xy=True).transform(xx,yy)
            west,south,east,north=frame_bounds
            valid &= np.isfinite(lon)&np.isfinite(lat)&(lon>=west)&(lon<=east)&(lat>=south)&(lat<=north)

        if not np.any(valid):raise ValueError('map contains no valid raster pixels in the requested extent')
        if data.cmap not in colormaps and not data.rgb:raise ValueError('unknown matplotlib colormap')
        if data.rgb:
            channels=[]
            for arr in arrays:
                lo,hi=limits(arr,valid,data);ranges.append([lo,hi]);channels.append(np.power(np.clip((np.nan_to_num(arr,nan=lo)-lo)/(hi-lo),0,1),1/data.gamma))
            rgba=np.dstack([*channels,valid.astype(float)*data.opacity]);categories=[]
        elif data.categorical:
            observed=np.unique(arrays[0][valid])
            categories=np.array(sorted(map(float,data.category_colors))) if data.category_colors is not None else observed
            if data.category_colors is not None and not np.all(np.isin(observed,categories)):raise ValueError('fixed category_colors domain does not cover all observed categories')
            if len(categories)>32:raise ValueError('categorical raster maps support at most 32 categories')
            indices=np.searchsorted(categories,np.nan_to_num(arrays[0],nan=categories[0]));colors=np.array([to_rgba(data.category_colors[category_key(c)]) for c in categories]) if data.category_colors is not None else np.array(palette(data.cmap,len(categories)))
            colors=np.array([to_rgba(to_hex(color)) for color in colors]);rgba=colors[np.minimum(indices,len(categories)-1)];rgba[:,:,3]=valid.astype(float)*data.opacity
            category_counts=[int(np.sum(valid & (arrays[0]==c))) for c in categories]
            category_palette={category_key(c):to_hex(color) for c,color in zip(categories,colors)}
            categories=categories.tolist()
        else:
            lo,hi=limits(arrays[0],valid,data);ranges.append([lo,hi]);scaled=np.power(np.clip((np.nan_to_num(arrays[0],nan=lo)-lo)/(hi-lo),0,1),1/data.gamma)
            rgba=colormaps[data.cmap](scaled);rgba[:,:,3]=valid.astype(float)*data.opacity;categories=[]
        metadata={'bands':list(bands),'rgb':bool(data.rgb),'categorical':data.categorical,'categories':categories,'stretch':'categorical (no continuous stretch)' if data.categorical else data.stretch,'ranges':ranges,'gamma':data.gamma,'resampling':'nearest' if data.categorical else 'bilinear','valid_pixels':int(valid.sum()),'masked_or_outside_pixels':int(valid.size-valid.sum()),'width':width,'height':height,'warped':True,'frame_clipped':frame_bounds is not None,'source_crs':ds.crs.to_string(),'target_crs':target_crs.to_string(),'calibration':'per-band scales and offsets applied once','opacity':data.opacity}
        if data.categorical:metadata.update(category_counts=category_counts,category_palette=category_palette,fixed_category_domain=data.category_colors is not None,category_count_basis='rendered valid pixels; not source counts or class areas')
        return rgba,affine,metadata

def shade(rgba,affine,data,blob,target_crs):
    with opened(blob, allow_large=True) as ds:
        if ds.count!=1:raise ValueError('hillshade must have exactly one band')
        with calibrated_source(ds,1) as (calibrated,low,high,_):
            if low>high or low<0 or high>255:raise ValueError('hillshade must contain values from 0 to 255')
            dst=np.full(rgba.shape[:2],np.nan)
            reproject(calibrated,dst,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,
                      dst_transform=affine,dst_crs=target_crs,dst_nodata=np.nan,resampling=Resampling.bilinear)
        mask=np.isfinite(dst)&(rgba[:,:,3]>0)
        factor=(1-data.hillshade_alpha)+data.hillshade_alpha*np.nan_to_num(dst,nan=255)/255
        rgba[mask,:3]*=factor[mask,None]
        return {'aligned':True,'valid_overlap_pixels':int(mask.sum()),'alpha':data.hillshade_alpha}

def inferred_category_labels(descriptor):
    prov=descriptor.provenance if isinstance(descriptor.provenance,dict) else {}
    op=prov.get('operation') if isinstance(prov,dict) else {}
    report=op.get('report') if isinstance(op,dict) else {}
    rows=report.get('rows') if isinstance(report,dict) else []
    if not isinstance(rows,list):return {}
    labels={}
    for row in rows:
        if not isinstance(row,dict):continue
        code=next((row[k] for k in ('code','category','class_value','class') if k in row and row[k] is not None),None)
        label=row.get('label')
        if isinstance(code,(int,float)) and not isinstance(code,bool) and math.isfinite(float(code)) and isinstance(label,str) and label.strip():
            labels[category_key(code)]=label.strip()
    return labels

def raster_map(data,store):
    descriptor,blob,source=resolve_raster(store,data.source)
    operation=descriptor.provenance.get('operation') or {}
    if not isinstance(operation,dict):
        operation={}
    if (not data.rgb and data.band<=descriptor.count and categorical_band_role(descriptor,data.band)) or descriptor.role in ('classification','mask') or operation.get('operation')=='jenks':
        settings={'categorical': True}
        if operation.get('codebook') and not data.category_colors and data.cmap=='viridis':
            settings['category_colors']={str(row['code']):row['color'] for row in operation['codebook']}
        data=type(data).model_validate({**data.model_dump(), **settings})
    bounds=frame(descriptor.bounds,data.extent);crs,transformer,projected=choose(data.projection,bounds)
    rgba,affine,display=image(data,blob,crs,projected,bounds);sources=[source]
    if display['categorical'] and not data.categorical:
        data=data.model_copy(update={'categorical':True})
    display['resampling']='nearest' if data.categorical else 'bilinear'
    if operation.get('area_label'):
        display['area_label']=operation['area_label']
    resolved_labels={}
    if data.categorical:
        merged={**inferred_category_labels(descriptor),**(data.category_labels or {})}
        resolved_labels={category_key(category):merged.get(category_key(category),category_key(category)) for category in display['categories']}
        display['category_labels']=resolved_labels
    if data.hillshade:
        _,shade_blob,shade_source=resolve_raster(store,data.hillshade);sources.append(shade_source)
        display['hillshade']=shade(rgba,affine,data,shade_blob,crs)
    budget=RenderBudget()
    with LOCK,rc_context({'text.usetex':False,'axes.unicode_minus':False,'svg.fonttype':'none' if data.editable_svg else 'path'}):
        fig,ax,canvas=prepare(data,bounds,crs,transformer,projected,budget)
        ax.imshow(rgba,extent=(projected[0],projected[2],projected[1],projected[3]),origin='upper',interpolation='nearest',zorder=2)
        geometries=[]
        refs,extra,overlay_styles=overlays(data,store,ax,transformer,bounds,budget,geometries)
        sources.extend(refs)
        if data.legend and data.categorical:
            handles=[Patch(facecolor=display['category_palette'][category_key(category)], label=resolved_labels[category_key(category)]) for category in display['categories']]
            if data.layout_style=='publication' and display['masked_or_outside_pixels']:
                use_zh=is_chinese_map(data,resolved_labels.values())
                handles.append(Patch(facecolor=ax.get_facecolor(),edgecolor='#999999',label='无数据 / 范围外' if use_zh else 'No data / outside'))
            legend(ax,data,handles+extra)
        elif data.legend and not data.rgb:
            lo,hi=display['ranges'][0];norm=Normalize(lo,hi)
            if data.layout_style!='publication' and data.legend_loc in ('lower right','lower left','upper right','upper left'):
                left=.08 if 'left' in data.legend_loc else .87
                bottom=.08 if 'lower' in data.legend_loc else .55
                cax=ax.inset_axes([left,bottom,.035,.35])
                bar=fig.colorbar(ScalarMappable(norm=norm,cmap=data.cmap),cax=cax)
            elif data.layout_style=='publication':
                # prepare() already reserves these physical margins. Do not shrink
                # the map again or let a percentage pad consume its tick labels.
                unit=data.font_scale
                w,h=fig.get_size_inches()*72
                loc=ax._geospace_legend_loc
                pos=ax.get_position(original=True)
                bottom=loc=='outside bottom'
                if bottom:
                    cax=fig.add_axes([.15,pos.y0-38*unit/h,.70,6*unit/h])
                else:
                    left=loc=='outside left'
                    x=pos.x0-52*unit/w if left else pos.x1+20*unit/w
                    cax=fig.add_axes([x,pos.y0+.1*pos.height,6*unit/w,.8*pos.height])
                bar=fig.colorbar(ScalarMappable(norm=norm,cmap=data.cmap),cax=cax,
                                 location='bottom' if bottom else 'left' if left else 'right')
                if bottom:
                    bar.set_ticks(np.linspace(lo,hi,5 if w>=210*unit else 3))
                fig._geospace_colorbar=(ax,cax)
            else:
                bar=fig.colorbar(ScalarMappable(norm=norm,cmap=data.cmap),ax=ax,fraction=.035,pad=.04,location='left' if ax._geospace_legend_loc=='outside left' else 'bottom' if ax._geospace_legend_loc=='outside bottom' else 'right')
            bar.set_label(data.legend_title or descriptor.bands[data.band-1].unit or '',fontsize=8*data.font_scale)
            bar.ax.tick_params(labelsize=7*data.font_scale)
            # Gamma affects the image transfer function; show a matching nonlinear color ramp.
            from matplotlib.colors import ListedColormap
            bar.mappable.set_cmap(ListedColormap(colormaps[data.cmap](np.linspace(0,1,256)**(1/data.gamma))))
        if data.legend and extra and not data.categorical:
            overlay_layout=data.model_copy(update={'legend_title':'','legend_loc':'outside bottom' if ax._geospace_legend_loc!='outside bottom' else 'outside right'})
            legend(ax,overlay_layout,extra,location=overlay_layout.legend_loc)
        occupied=raster_occupancy(rgba[:,:,3]>0)
        if data.categorical:
            # Valid pixels always have cost; less common thematic colors get
            # extra weight so automatic decorations do not preferentially hide
            # a small class (e.g. water) under a large background class.
            weights=(rgba[:,:,3]>0).astype(float)
            valid_count=max(1,display['valid_pixels'])
            for code,count in zip(display['categories'],display['category_counts']):
                if not count:continue
                rgb=np.array(to_rgba(display['category_palette'][category_key(code)])[:3])
                # Hillshade may modify colors, so in that case use validity only.
                if not data.hillshade:
                    same=np.all(rgba[:,:,:3]==rgb,axis=2)&(rgba[:,:,3]>0)
                    weights[same]+=1-count/valid_count
            occupied=raster_occupancy(weights)
        decorations=decorate(fig,ax,data,bounds,crs,transformer,geometries,sources,occupied=occupied)
        assets,font=export(fig,data);qa=list(fig._geospace_qa)
        for element,detail in decorations.items():
            if detail and detail.get('occupancy_score',0)>.05:qa.append({'code':'decoration_on_data','element':element})
        if (not extra and hasattr(fig,'_geospace_colorbar') and ax._geospace_legend_loc=='outside bottom'
                and not data.hillshade and data.opacity==1):
            renderer=fig.canvas.get_renderer()
            cb=bar.ax.get_tightbbox(renderer)
            pad=fig.dpi/72
            canvas['panel_legend']=dict(title=bar.ax.get_xlabel(), entries=dict(
                kind='continuous',limits=[lo,hi],gamma=data.gamma,cmap=data.cmap,
                unit=descriptor.bands[data.band-1].unit,crs=crs.to_wkt(),bounds=list(bounds)),
                band=[1-(cb.y1+pad)/fig.bbox.height,1-(cb.y0-pad)/fig.bbox.height])
        if not data.rgb and not data.legend:qa.append({'code':'missing_thematic_legend','element':'legend'})
        if hasattr(fig,'_panel_legend') and 'band' in fig._panel_legend:
            canvas['panel_legend']=fig._panel_legend
        fig.clear()
    artifact={'type':'MapLayout','title':data.title,'bbox':list(bounds),'projection':crs.to_string(),'format':data.fmt,'filename':data.output or 'geospace-map.'+data.fmt,'metadata':{'layout_style':data.layout_style,'layout_qa':qa,'display':display,'overlays':overlay_styles,'canvas':canvas,'font':font,'decorations':decorations,'basemap':data.basemap,'scene_coordinate_budget_used':budget.used,'legend_type':'categorical' if data.categorical else 'RGB no scalar legend' if data.rgb else 'continuous matching gamma'}}
    recipe={'schema':'geospace.cartography.recipe/v1','tool_id':'map.raster','input':data.model_dump(mode='json'),'sources':sources,'renderer':{'matplotlib':matplotlib.__version__,'pyproj':pyproj.__version__,'rasterio':rasterio.__version__},'projection_wkt':crs.to_wkt(),'rendered_metadata':artifact['metadata']}
    assets['recipe.json']=(json.dumps(recipe,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2).encode('utf-8'),'application/json')
    return StagedResult(artifact,sources,assets=assets)
