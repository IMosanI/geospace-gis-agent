"""Calibrated bands, mask aware reprojection, real RGB and categorical rendering."""
import math
import numpy as np
from rasterio.warp import reproject,Resampling
from rasterio.transform import from_bounds
from matplotlib import colormaps
from matplotlib.patches import Patch
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from ..raster_core import opened,band_values
from ..registry import resolve_raster,StagedResult
from .projection import frame,choose,RenderBudget
from .layout import rc_context,LOCK,prepare,legend,decorate,export
from .vector import overlays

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

def image(data,blob,target_crs,extent,wgs_bounds=None):
    with opened(blob) as ds:
        bands=data.rgb or (data.band,)
        if any(band>ds.count for band in bands):raise ValueError('selected band is not present')
        x0,y0,x1,y1=extent
        resolution=max((x1-x0)/min(1400,ds.width),(y1-y0)/min(1400,ds.height))
        width=max(1,math.ceil((x1-x0)/resolution));height=max(1,math.ceil((y1-y0)/resolution))
        if width*height>2_000_000:raise ValueError('warped map exceeds 2 million pixels')
        affine=from_bounds(*extent,width,height);arrays=[];masks=[];ranges=[]
        for band in bands:
            values,valid=band_values(ds,band)
            if data.nodata is not None:valid &= ds.read(band)!=data.nodata
            calibrated=np.where(valid,values,np.nan)
            warped=np.full((height,width),np.nan)
            reproject(calibrated,warped,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,dst_transform=affine,dst_crs=target_crs,dst_nodata=np.nan,resampling=Resampling.nearest if data.categorical else Resampling.bilinear,init_dest_nodata=True)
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
            categories=np.unique(arrays[0][valid])
            if len(categories)>32:raise ValueError('categorical raster maps support at most 32 categories')
            indices=np.searchsorted(categories,np.nan_to_num(arrays[0],nan=categories[0]));colors=colormaps[data.cmap](np.linspace(0,1,len(categories)))
            rgba=colors[np.minimum(indices,len(categories)-1)];rgba[:,:,3]=valid.astype(float)*data.opacity
            categories=categories.tolist()
        else:
            lo,hi=limits(arrays[0],valid,data);ranges.append([lo,hi]);scaled=np.power(np.clip((np.nan_to_num(arrays[0],nan=lo)-lo)/(hi-lo),0,1),1/data.gamma)
            rgba=colormaps[data.cmap](scaled);rgba[:,:,3]=valid.astype(float)*data.opacity;categories=[]
        metadata={'bands':list(bands),'rgb':bool(data.rgb),'categorical':data.categorical,'categories':categories,'stretch':'categorical (no continuous stretch)' if data.categorical else data.stretch,'ranges':ranges,'gamma':data.gamma,'resampling':'nearest' if data.categorical else 'bilinear','valid_pixels':int(valid.sum()),'width':width,'height':height,'warped':True,'frame_clipped':frame_bounds is not None,'source_crs':ds.crs.to_string(),'target_crs':target_crs.to_string(),'calibration':'per-band scales and offsets applied once','opacity':data.opacity}
        return rgba,affine,metadata

def shade(rgba,affine,data,blob,target_crs):
    with opened(blob) as ds:
        if ds.count!=1:raise ValueError('hillshade must have exactly one band')
        values,valid=band_values(ds,1)
        if not np.any(valid) or values[valid].min()<0 or values[valid].max()>255:raise ValueError('hillshade must contain values from 0 to 255')
        dst=np.full(rgba.shape[:2],np.nan)
        reproject(np.where(valid,values,np.nan),dst,src_transform=ds.transform,src_crs=ds.crs,src_nodata=np.nan,dst_transform=affine,dst_crs=target_crs,dst_nodata=np.nan,resampling=Resampling.bilinear)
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
            labels[format(float(code),'.8g')]=label.strip()
    return labels

def raster_map(data,store):
    descriptor,blob,source=resolve_raster(store,data.source)
    bounds=frame(descriptor.bounds,data.extent);crs,transformer,projected=choose(data.projection,bounds)
    rgba,affine,display=image(data,blob,crs,projected,bounds);sources=[source]
    resolved_labels={}
    if data.categorical:
        merged={**inferred_category_labels(descriptor),**(data.category_labels or {})}
        resolved_labels={format(category,'.8g'):merged.get(format(category,'.8g'),format(category,'.8g')) for category in display['categories']}
        display['category_labels']=resolved_labels
    if data.hillshade:
        _,shade_blob,shade_source=resolve_raster(store,data.hillshade);sources.append(shade_source)
        display['hillshade']=shade(rgba,affine,data,shade_blob,crs)
    budget=RenderBudget()
    with LOCK,rc_context({'text.usetex':False,'axes.unicode_minus':False,'svg.fonttype':'path'}):
        fig,ax,canvas=prepare(data,bounds,crs,transformer,projected,budget)
        ax.imshow(rgba,extent=(projected[0],projected[2],projected[1],projected[3]),origin='upper',interpolation='nearest',zorder=2)
        if data.legend and data.categorical:
            colors=colormaps[data.cmap](np.linspace(0,1,len(display['categories'])))
            legend(ax,data,[Patch(facecolor=color,label=resolved_labels[format(category,'.8g')]) for color,category in zip(colors,display['categories'])])
        elif data.legend and not data.rgb:
            lo,hi=display['ranges'][0];norm=Normalize(lo,hi)
            if data.legend_loc in ('lower right','lower left','upper right','upper left'):
                left=.08 if 'left' in data.legend_loc else .87
                bottom=.08 if 'lower' in data.legend_loc else .55
                cax=ax.inset_axes([left,bottom,.035,.35])
                bar=fig.colorbar(ScalarMappable(norm=norm,cmap=data.cmap),cax=cax)
            else:
                bar=fig.colorbar(ScalarMappable(norm=norm,cmap=data.cmap),ax=ax,fraction=.035,pad=.04,location='left' if data.legend_loc=='outside left' else 'bottom' if data.legend_loc=='outside bottom' else 'right')
            bar.set_label(data.legend_title or descriptor.bands[data.band-1].unit or '',fontsize=8*data.font_scale)
            bar.ax.tick_params(labelsize=7*data.font_scale)
            # Gamma affects the image transfer function; show a matching nonlinear color ramp.
            from matplotlib.colors import ListedColormap
            bar.mappable.set_cmap(ListedColormap(colormaps[data.cmap](np.linspace(0,1,256)**(1/data.gamma))))
        sources.extend(overlays(data,store,ax,transformer,bounds,budget))
        decorations=decorate(fig,ax,data,bounds,crs,transformer,[],sources)
        assets,font=export(fig,data);fig.clear()
    artifact={'type':'MapLayout','title':data.title,'bbox':list(bounds),'projection':crs.to_string(),'format':data.fmt,'filename':data.output or 'geospace-map.'+data.fmt,'metadata':{'display':display,'canvas':canvas,'font':font,'decorations':decorations,'basemap':data.basemap,'scene_coordinate_budget_used':budget.used,'legend_type':'categorical' if data.categorical else 'RGB no scalar legend' if data.rgb else 'continuous matching gamma'}}
    return StagedResult(artifact,sources,assets=assets)
