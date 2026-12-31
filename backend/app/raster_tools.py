"""Real raster and InSAR operations registered through the common dispatcher."""
import math
from dataclasses import replace
import numpy as np
from rasterio.windows import from_bounds as window_from_bounds,Window
from rasterio.warp import transform_bounds,calculate_default_transform,reproject,Resampling
from rasterio.features import shapes
from pyproj import Transformer
from shapely.geometry import shape,mapping
from .coordinates import transform as transform_geometry
from .registry import Registration,SourceState,StagedResult,resolve_raster,ToolError
from .schemas import GeoToolSpec,GeoModuleSpec,DatasetField
from .resource_models import *
from .raster_core import opened,band_values,stats,describe,encode,area,analysis_tags,MAX_PIXELS,NODATA
from .data import describe_collection
from .modules import ModuleDefinition


def result(descriptor,provenance,metadata=None):
    return {'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':metadata or {}},[provenance]

def generated(values,valid,ds,source,provenance,name,role,metadata,transform=None,crs=None):
    blob=encode(values,valid,transform or ds.transform,crs or ds.crs,[name] if np.ndim(values)==2 else None,unit=metadata.get("output_unit"), tags=analysis_tags(metadata))
    descriptor=describe(blob,name,role,{'parents':[provenance],'operation':metadata})
    artifact,sources=result(descriptor,provenance,metadata)
    if 'warnings' in metadata:
        artifact['warnings'] = metadata['warnings']
    return StagedResult(artifact,sources,(descriptor,blob))

def get(data,store):return resolve_raster(store,data.source)

def describe_handler(data,store):
    descriptor,blob,source=get(data,store)
    if data.band>descriptor.count:raise ValueError('band index exceeds source')
    return result(descriptor,source,{'selected_band':data.band,'statistics':descriptor.provenance.get('band_statistics','full resolution, calibrated values')})

def stats_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=band_values(ds,data.band);details=stats(values,valid)
        area_value,method=area(valid,ds.transform,ds.crs)
        selected=values[valid]
        if descriptor.role=='mask':
            selected_mask=valid&(values!=0)
            selected_area,selected_method=area(selected_mask,ds.transform,ds.crs)
            sel_count=int(selected_mask.sum())
            val_count=int(valid.sum())
            sel_km2=(selected_area/1e6) if selected_area is not None else None
            val_km2=(area_value/1e6) if area_value is not None else None
            bg_km2=((area_value-selected_area)/1e6) if (area_value is not None and selected_area is not None) else None
            details.update(
                selected_count=sel_count,
                valid_area_m2=area_value,
                valid_area_km2=val_km2,
                area_km2=sel_km2,
                area_basis='nonzero mask pixels',
                report={
                    'columns':['category','label','pixel_count','area_km2','share_pct'],
                    'rows':[
                        {'category':1,'label':'目标提取区 (1)','pixel_count':sel_count,'area_km2':sel_km2,'share_pct':(100.0*sel_count/val_count) if val_count else 0.0},
                        {'category':0,'label':'背景非目标 (0)','pixel_count':val_count-sel_count,'area_km2':bg_km2,'share_pct':(100.0*(val_count-sel_count)/val_count) if val_count else 0.0},
                    ],
                    'metadata':{'notes':'二值掩膜全分辨率统计：统计非零目标像元与有效背景像元数及面积。'},
                },
            )
            area_value,method=selected_area,selected_method
        elif descriptor.role=='classification' and selected.size>0 and np.all(selected==np.rint(selected)):
            unique_vals,counts=np.unique(np.rint(selected).astype('int64'),return_counts=True)
            if unique_vals.size<=32:
                op_rows=descriptor.provenance.get('operation',{}).get('report',{}).get('rows',[]) if isinstance(descriptor.provenance,dict) else []
                label_map={}
                if isinstance(op_rows,list):
                    for row in op_rows:
                        if not isinstance(row,dict):continue
                        raw_code=next((row[k] for k in ('code','category','class_value','class') if k in row and row[k] is not None),None)
                        raw_label=row.get('label')
                        if isinstance(raw_code,(int,float)) and not isinstance(raw_code,bool) and isinstance(raw_label,str) and raw_label.strip():
                            label_map[int(round(raw_code))]=raw_label.strip()
                rounded=np.rint(values)
                class_rows=[];class_counts={}
                total_valid=int(selected.size)
                for cls_val,cnt in zip(unique_vals.tolist(),counts.tolist()):
                    cls_area_m2,_=area(valid&(rounded==cls_val),ds.transform,ds.crs)
                    cls_km2=(cls_area_m2/1e6) if cls_area_m2 is not None else None
                    entry={'class_value':int(cls_val)}
                    if label_map:
                        entry['label']=label_map.get(int(cls_val),str(int(cls_val)))
                    entry['pixel_count']=int(cnt)
                    entry['area_km2']=cls_km2
                    entry['share_pct']=(100.0*int(cnt)/total_valid) if total_valid else 0.0
                    class_rows.append(entry)
                    class_counts[str(int(cls_val))]=int(cnt)
                cols=['class_value','label','pixel_count','area_km2','share_pct'] if label_map else ['class_value','pixel_count','area_km2','share_pct']
                details.update(
                    classes=[int(v) for v in unique_vals.tolist()],
                    class_counts=class_counts,
                    area_km2=(area_value/1e6) if area_value is not None else None,
                    report={'columns':cols,'rows':class_rows,'metadata':{'notes':'按离散整数类别统计全分辨率有效像元频数与面积。'}},
                )
                if set(unique_vals.tolist())<={0,1}:
                    selected_mask=valid&(rounded!=0)
                    sel_area_m2,_=area(selected_mask,ds.transform,ds.crs)
                    details.update(selected_count=int(selected_mask.sum()),selected_area_m2=sel_area_m2,selected_area_km2=(sel_area_m2/1e6) if sel_area_m2 is not None else None)
        details.update(selected_band=data.band,invalid_count=int(valid.size-valid.sum()),area_m2=area_value,area_method=method,
                       standard_deviation=float(selected.std()) if selected.size else None,statistics='full resolution, calibrated values')
        analysis_tags(details)
        return result(descriptor,source,details)

def index_warnings(valid, first, second, observed, calibration):
    """Warn about implausible reflectance without altering scientific outputs."""
    warnings = []
    excluded = valid.size - int(valid.sum())
    if excluded * 2 > valid.size:
        percent = (excluded * 1000 + valid.size // 2) // valid.size / 10
        warnings.append(f'掩膜比例过高（{percent:g}%），请检查 NoData、质量掩膜和定标参数。')
    # Unscaled digital numbers are not reflectance and commonly exceed one.
    calibrated = any(value != (1 if key.endswith('scale') else 0) for key, value in calibration.items())
    half = np.count_nonzero(observed) / 2
    if np.count_nonzero(observed & ((first < 0) | (second < 0))) > half:
        warnings.append('超过一半的有效输入像元至少一个波段反射率为负，请核对比例因子（scale）和偏移量（offset）。')
    if calibrated and np.count_nonzero(observed & ((first > 1) | (second > 1))) > half:
        warnings.append('超过一半的有效输入像元至少一个波段反射率超过 1，请核对比例因子（scale）和偏移量（offset）。')
    return warnings


def ndvi_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        red,rv=band_values(ds,data.red_band,data.red_scale,data.red_offset)
        nir,nv=band_values(ds,data.nir_band,data.nir_scale,data.nir_offset)
        valid=rv&nv&(red>=0)&(nir>=0)&(red+nir>1e-12)
        if data.quality_band is not None:
            quality,qv=band_values(ds,data.quality_band,1,0)
            valid &= qv & np.isin(quality,data.quality_values)
        output=np.zeros(red.shape,dtype='float64')
        np.divide(nir-red,nir+red,out=output,where=valid)
        metadata={'formula':'(NIR-red)/(NIR+red)','red_band':data.red_band,'nir_band':data.nir_band,
                  'quality_band':data.quality_band,'quality_values':data.quality_values if data.quality_band else [],
                  'calibration':{'red_scale':data.red_scale if data.red_scale is not None else ds.scales[data.red_band-1],
                    'red_offset':data.red_offset if data.red_offset is not None else ds.offsets[data.red_band-1],
                    'nir_scale':data.nir_scale if data.nir_scale is not None else ds.scales[data.nir_band-1],
                    'nir_offset':data.nir_offset if data.nir_offset is not None else ds.offsets[data.nir_band-1]},
                  'mask_policy':'intersection of both band masks, finite nonnegative reflectance, denominator >1e-12 and optional raw quality classes',
                  **stats(output,valid),'excluded_count':int(valid.size-valid.sum())}
        metadata['warnings'] = index_warnings(valid, red, nir, rv & nv, metadata['calibration'])
        return generated(output,valid,ds,descriptor,source,'NDVI / '+descriptor.name,'ndvi',metadata)

def threshold_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=band_values(ds,data.band)
        selected=valid&(values>=data.minimum)&(values<=data.maximum)
        area_value,method=area(selected,ds.transform,ds.crs)
        return generated(selected.astype('float32'),valid,ds,descriptor,source,'Threshold / '+descriptor.name,'mask',
                         {'output_semantics':'binary mask: 1 selected, 0 unselected within valid source pixels; not original values','minimum':data.minimum,'maximum':data.maximum,'selected_count':int(selected.sum()),'valid_count':int(valid.sum()),'area_m2':area_value,'area_method':method})

def clip_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob,allow_large=True) as ds:
        if ds.transform.b or ds.transform.d:raise ValueError('clip currently requires a north-up raster; reproject first')
        bounds=transform_bounds('EPSG:4326',ds.crs,*data.bbox,densify_pts=21)
        if data.band>ds.count:raise ValueError('band index exceeds source')
        window=window_from_bounds(*bounds,transform=ds.transform)
        left=math.floor(window.col_off);top=math.floor(window.row_off)
        right=math.ceil(window.col_off+window.width);bottom=math.ceil(window.row_off+window.height)
        try:window=Window(left,top,right-left,bottom-top).intersection(Window(0,0,ds.width,ds.height))
        except Exception:raise ValueError('crop does not intersect raster') from None
        if window.width<1 or window.height<1:raise ValueError('crop does not contain a source pixel')
        if window.width*window.height>MAX_PIXELS:raise ValueError('crop exceeds the bounded pixel budget; choose a smaller bbox before reading')
        output,valid=band_values(ds,data.band,window=window)
        return generated(output,valid,ds,descriptor,source,'Clip / '+descriptor.name,descriptor.role,
                         {'requested_bbox':list(data.bbox),'band':data.band,'calibrated_once':True,'crop_policy':'outward aligned pixel coverage'},transform=ds.window_transform(window))

def reproject_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        transform,width,height=calculate_default_transform(ds.crs,data.target_crs,ds.width,ds.height,*ds.bounds)
        if width*height>MAX_PIXELS:raise ValueError('reprojection exceeds pixel limit')
        values,valid=band_values(ds,data.band)
        output=np.full((height,width),NODATA,dtype='float64')
        reproject(np.where(valid,values,NODATA),output,src_transform=ds.transform,src_crs=ds.crs,src_nodata=NODATA,
                  dst_transform=transform,dst_crs=data.target_crs,dst_nodata=NODATA,resampling=Resampling.nearest)
        return generated(output,np.isfinite(output),ds,descriptor,source,'Reproject / '+descriptor.name,descriptor.role,
                         {'target_crs':data.target_crs,'resampling':'nearest','calibrated_once':True},transform=transform,crs=data.target_crs)

def points_handler(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=band_values(ds,data.band)
        rows,cols=np.where(valid&(values>=data.minimum)&(values<=data.maximum))
        if len(rows)>data.max_features:raise ValueError('selected pixels exceed max_features; narrow thresholds or clip first')
        project=Transformer.from_crs(ds.crs,'EPSG:4326',always_xy=True)
        features=[]
        for row,col in zip(rows,cols):
            x,y=ds.transform @ (int(col)+.5,int(row)+.5);lon,lat=project.transform(x,y)
            features.append({'type':'Feature','id':str(int(row))+'-'+str(int(col)),'geometry':{'type':'Point','coordinates':[lon,lat]},
                             'properties':{'row':int(row),'column':int(col),'value':float(values[row,col])}})
        return {'type':'FeatureCollection','features':features,'metadata':{'source_raster':descriptor.id,'selection':'inclusive calibrated threshold','matched_count':len(features)}},[source]

def insar_values(data,ds):
    values,valid=band_values(ds,data.band)
    factor=1000 if data.unit in ('m','m/year') else 1
    factor*= -1 if data.positive_direction=='away' else 1
    return values*factor,valid

def insar_details(data):
    return {'quantity':data.quantity,'input_unit':data.unit,'output_unit':'mm/year' if data.quantity=='velocity' else 'mm',
            'component':'LOS','input_positive_direction':data.positive_direction,'output_positive_direction':'toward',
            'reference':data.reference,'interpretation':'relative line-of-sight change; vertical uplift/subsidence is not inferred'}

def insar_describe(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=insar_values(data,ds)
        return result(descriptor,source,{'selected_band':data.band,**insar_details(data),**stats(values,valid),'statistics_unit':'canonical output unit; source raster unchanged'})

def insar_normalize(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=insar_values(data,ds)
        return generated(values,valid,ds,descriptor,source,'LOS normalized / '+descriptor.name,'insar',insar_details(data))

def insar_anomaly(data,store):
    descriptor,blob,source=get(data,store)
    with opened(blob) as ds:
        values,valid=insar_values(data,ds)
        selected=valid&(np.abs(values)>=data.absolute_threshold_mm)
        project=Transformer.from_crs(ds.crs,'EPSG:4326',always_xy=True)
        features=[]
        for geometry,value in shapes(selected.astype('uint8'),mask=selected,transform=ds.transform,connectivity=4):
            if len(features)>=data.max_regions:raise ValueError('anomaly regions exceed max_regions')
            converted=transform_geometry(project.transform,shape(geometry))
            features.append({'type':'Feature','id':str(len(features)+1),'geometry':mapping(converted),
                             'properties':{'absolute_threshold_mm':data.absolute_threshold_mm,'unit':insar_details(data)['output_unit'],
                                           'component':'LOS','positive_direction':'toward','reference':data.reference}})
        area_value,method=area(selected,ds.transform,ds.crs)
        return {'type':'FeatureCollection','features':features,'metadata':{**insar_details(data),'selected_pixels':int(selected.sum()),'area_m2':area_value,'area_method':method}},[source]

def preflight_for(id):
    def preflight(data,sources):
        descriptor=sources['source'].descriptor
        indices=[data.red_band,data.nir_band]+([data.quality_band] if data.quality_band else []) if isinstance(data,NdviInput) else [data.band]
        if any(index>descriptor.count for index in indices):raise ValueError('band index exceeds source')
        if id in ('raster.points','insar.anomaly'):
            state=describe_collection('Raster-derived vector contract',{'type':'FeatureCollection','features':[]})
            fields=[DatasetField(name=n,type=t) for n,t in [('row','number'),('column','number'),('value','number')]] if id=='raster.points' else [DatasetField(name=n,type=t) for n,t in [('absolute_threshold_mm','number'),('unit','string'),('component','string'),('positive_direction','string'),('reference','string')]]
            return SourceState(state.model_copy(update={'geometry_types':['Point'] if id=='raster.points' else ['Polygon','MultiPolygon'],'fields':fields}),fields_known=True)
        if id in ('raster.describe','raster.stats','insar.describe'):return sources['source']
        first=descriptor.bands[indices[0]-1].model_copy(update={'index':1,'scale':1.0,'offset':0.0,'minimum':None,'maximum':None,'mean':None,'nodata':None,'nodata_is_nan':True})
        return SourceState(descriptor.model_copy(update={'count':1,'bands':[first]}),fields_known=False)
    return preflight

def eligible(id,context):
    raster=context.get('raster')
    if raster is None:return False
    if id=='raster.ndvi':return raster.count>=2
    if id.startswith('insar.'):return raster.role=='insar' or bool(raster.provenance.get('insar'))
    return True

def definitions():
    definitions=[]
    for id,name,model,handler,output in [
        ('raster.describe','Raster metadata',RasterInput,describe_handler,'RasterResult'),
        ('raster.ndvi','NDVI with explicit bands and masks',NdviInput,ndvi_handler,'RasterResult'),
        ('raster.threshold','Inclusive raster threshold',ThresholdInput,threshold_handler,'RasterResult'),
        ('raster.clip','WGS84 bbox crop',ClipInput,clip_handler,'RasterResult'),
        ('raster.stats','Full resolution raster statistics',RasterInput,stats_handler,'RasterResult'),
        ('raster.points','Selected pixel centers',PointsInput,points_handler,'FeatureCollection'),
        ('raster.reproject','Bounded raster reprojection',ReprojectInput,reproject_handler,'RasterResult'),
        ('insar.describe','InSAR result metadata interpretation',InsarInput,insar_describe,'RasterResult'),
        ('insar.normalize','Explicit LOS unit/sign normalization',InsarInput,insar_normalize,'RasterResult'),
        ('insar.anomaly','LOS magnitude anomaly polygons',InsarAnomalyInput,insar_anomaly,'FeatureCollection')]:
        spec=GeoToolSpec(id=id,name=name,description=('Read only a selected source band/window from original rasters, including managed large TIFFs; preserve the original pixel grid without resampling; crop must fit the bounded pixel budget.' if id=='raster.clip' else 'Outputs a binary mask: 1 within the inclusive thresholds, 0 outside, preserving the source valid/NoData mask. This does not retain original NDVI values. raster.stats on this mask reports selected_count and selected area; its mean is a selected fraction, not an NDVI mean.' if id=='raster.threshold' else 'Full-resolution calibrated statistics. For a binary mask, selected_count and area_m2 refer to nonzero pixels; valid_count includes valid zeros. min/max/mean describe the mask, not its source NDVI.' if id=='raster.stats' else name+'; requires a selected raster and explicit scientific parameters.'),input_schema=model.model_json_schema(),version='1.1.0' if id=='raster.clip' else '1.0.0',output_kind=output,output_media_type='application/json' if output=='RasterResult' else 'application/geo+json')
        definitions.append(Registration(spec,model,handler,('source',),preflight_for(id),reference_types={'source':'raster'},eligibility_context=lambda context,id=id:eligible(id,context)))
    return definitions

def module_definitions():
    from .basic_rasters import definitions as basic_definitions
    all=definitions()+basic_definitions();modules=[]
    for prefix,name in [('raster','Raster analysis'),('insar','InSAR results')]:
        selected=tuple(item for item in all if item.spec.id.startswith(prefix+'.') or (prefix=='raster' and item.spec.id=='vector.rasterize'))
        modules.append(ModuleDefinition(GeoModuleSpec(id=prefix+'.analysis',name=name,version='1.0.0',description=name,tool_ids=[item.spec.id for item in selected]),selected))
    return modules
