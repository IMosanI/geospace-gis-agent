"""Execute installed spatial algorithms with private, bounded resource files."""
import json,math,tempfile
from pathlib import Path
from copy import deepcopy
import numpy as np
from pyproj import CRS,Transformer
from shapely.geometry import shape,mapping
from ..coordinates import transform
from ..providers import qgis
from ..registry import ToolError,StagedResult,resolve_source,resolve_raster
from ..geometry import checked_collection,regional_crs
from ..raster_core import opened,band_values,describe as describe_raster,encode
from ..file_resources import scalar as json_scalar
from .contract import compile_contract,scalar,safe_crs

MAX_OUTPUT_BYTES=16*1024*1024

def resources(data,store):
    vectors=[resolve_source(store,reference) for reference in data.sources]
    rasters=[resolve_raster(store,reference) for reference in data.rasters]
    return vectors,rasters

def get_binding(value,vectors,rasters):
    kind,index=value.split(':');return (vectors if kind=='vector' else rasters)[int(index)]

def validate(data,contract,vectors,rasters,*,planning=False):
    if not contract['supported']:raise ToolError('QGIS algorithm is not executable: '+'; '.join(contract['reasons']))
    if data.output_parameter not in contract['outputs']:raise ToolError('selected QGIS output is unavailable')
    unknown=set(data.parameters)|set(data.bindings)
    unknown-=set(contract['parameters'])
    if unknown:raise ToolError('unknown QGIS input parameter')
    scalars={}
    for name,node in contract['parameters'].items():
        if node['kind']=='resource':
            if name in data.parameters:raise ToolError(name+' must use a resource binding')
            binding=data.bindings.get(name)
            if binding is None:
                if not node['optional']:raise ToolError(name+' requires a project layer')
                continue
            values=binding if isinstance(binding,list) else [binding]
            if node['resource_kind']!='multiple' and isinstance(binding,list):raise ToolError(name+' requires one resource')
            for value in values:
                kind=value.split(':')[0]
                allowed=node.get('allowed_resource_kinds') or ([node['resource_kind']] if node['resource_kind']!='multiple' else ['vector','raster'])
                if kind not in allowed:raise ToolError(name+' resource kind is incompatible')
                descriptor,body,source=get_binding(value,vectors,rasters)
                if descriptor is not None and kind=='vector' and node.get('data_types'):
                    geom={'Point':0,'MultiPoint':0,'LineString':1,'MultiLineString':1,'Polygon':2,'MultiPolygon':2}
                    required=set(node['data_types'])
                    if not required.intersection({-1,5}) and any(geom[kind] not in required for kind in descriptor.geometry_types):raise ToolError(name+' geometry type is incompatible')
            continue
        if name in data.bindings:raise ToolError(name+' cannot bind a resource')
        value=data.parameters.get(name,node.get('default'))
        if value is None:
            if not node['optional'] and node['kind']!='unsupported':raise ToolError(name+' requires a value')
            continue
        if node['kind']=='unsupported':raise ToolError(name+' parameter is not supported by this adapter')
        parent=data.bindings.get(node.get('parent'));fields=None;band_count=None
        if parent and not isinstance(parent,list):
            descriptor,body,source=get_binding(parent,vectors,rasters)
            if descriptor is None and planning:
                if node['kind']=='field':
                    fields = [value] if isinstance(value,str) else value if isinstance(value,list) else []
            elif parent.startswith('vector:'):fields={f.name for f in descriptor.fields}
            else:band_count=descriptor.count
        scalars[name]=scalar(node,value,fields,band_count)
    return scalars

def calculation_crs(data,vectors,rasters,scalars,contract):
    if data.algorithm_id == 'native:alignsingleraster':
        if vectors:raise ToolError('raster alignment accepts raster inputs only')
        binding=data.bindings.get('REFERENCE_LAYER')
        if not isinstance(binding,str) or not binding.startswith('raster:'):
            raise ToolError('raster alignment requires a reference raster')
        reference=get_binding(binding,vectors,rasters)[0]
        crs=safe_crs(scalars['CRS']) if scalars.get('CRS') else CRS.from_user_input(reference.crs)
        if data.calculation_crs and safe_crs(data.calculation_crs)!=crs:
            raise ToolError('calculation_crs does not match the alignment target CRS')
    elif rasters:
        crs=CRS.from_user_input(rasters[0][0].crs)
        if any(CRS.from_user_input(item[0].crs)!=crs for item in rasters):raise ToolError('raster sources must share a CRS; reproject them explicitly before QGIS execution')
        if data.calculation_crs and safe_crs(data.calculation_crs)!=crs:raise ToolError('calculation_crs does not match raster grids; use raster.reproject first')
    elif data.calculation_crs:
        crs=safe_crs(data.calculation_crs)
        if not crs.is_projected or any(abs(axis.unit_conversion_factor-1)>1e-10 for axis in crs.axis_info):raise ToolError('vector calculation_crs must be a projected metre CRS')
    else:
        features=[feature for _,body,_ in vectors for feature in body['features']]
        if not features:raise ToolError('empty vector inputs need an explicit calculation_crs')
        try:crs=regional_crs({'type':'FeatureCollection','features':features},0)
        except ValueError as error:raise ToolError('automatic regional UTM is unsuitable; set an explicit projected metre calculation_crs: '+str(error)) from error
    if any(contract['parameters'][name]['kind']=='distance' for name in scalars) and (not crs.is_projected or any(abs(axis.unit_conversion_factor-1)>1e-10 for axis in crs.axis_info)):raise ToolError('distance parameters require projected metre inputs')
    if data.algorithm_id in ('native:slope','native:aspect','native:hillshade'):
        if not crs.is_projected or any(abs(axis.unit_conversion_factor-1)>1e-10 for axis in crs.axis_info):raise ToolError('DEM algorithms require a projected metre raster; reproject the grid explicitly first')
        unit=(rasters[0][0].bands[0].unit or '').lower() if rasters else ''
        metre_units={'m','metre','meter','metres','meters'}
        if data.algorithm_id!='native:aspect' and unit not in metre_units and 'Z_FACTOR' not in data.parameters:raise ToolError('DEM elevation unit is not metres or is unknown; specify Z_FACTOR explicitly after checking its vertical unit')
    return crs

def prepare_vector(body,path,crs):
    transformer=Transformer.from_crs(4326,crs,always_xy=True)
    projected=deepcopy(body)
    for feature in projected['features']:
        geometry=transform(transformer.transform,shape(feature['geometry']))
        if not geometry.is_empty and (not geometry.is_valid or not all(math.isfinite(v) for v in geometry.bounds)):raise ToolError('source geometry is invalid in calculation CRS')
        feature['geometry']=mapping(geometry)
    projected['crs']={'type':'name','properties':{'name':crs.to_string()}}
    path.write_text(json.dumps(projected,ensure_ascii=False,allow_nan=False),encoding='utf-8')

def prepare_raster(blob,path):
    # QGIS receives physical values; scales/offsets cannot be silently applied twice.
    with opened(blob) as ds:
        values=[];valid=[]
        for band in range(1,ds.count+1):
            arr,mask=band_values(ds,band);values.append(arr);valid.append(mask)
        from rasterio.io import MemoryFile
        with MemoryFile() as mem:
            with mem.open(driver='GTiff',height=ds.height,width=ds.width,count=ds.count,dtype='float64',crs=ds.crs,transform=ds.transform,nodata=float('nan'),compress='deflate') as output:
                for index,(arr,mask) in enumerate(zip(values,valid),1):
                    output.write(np.where(mask,arr,np.nan),index)
                    if ds.descriptions[index-1]:output.set_band_description(index,ds.descriptions[index-1])
                    if ds.units[index-1]:output.set_band_unit(index,ds.units[index-1])
            path.write_bytes(mem.read())

def vector_output(path):
    import pyogrio
    from pyogrio.raw import read
    from ..data import MAX_FEATURES
    # Generated FlatGeobuf carries an explicit CRS and no external sidecars.
    info=pyogrio.read_info(path)
    if not info.get('crs') or info.get('features',0)>MAX_FEATURES:raise ToolError('QGIS output lacks CRS or exceeds the feature limit')
    meta,fids,geometries,fields=read(path,return_fids=True)
    from shapely import from_wkb
    crs=CRS.from_user_input(info['crs']);backward=Transformer.from_crs(crs,4326,always_xy=True)
    features=[]
    for i,wkb in enumerate(geometries):
        if wkb is None:raise ToolError('QGIS produced a null geometry')
        geometry=transform(backward.transform,from_wkb(wkb))
        features.append({'type':'Feature','id':str(fids[i]),'geometry':mapping(geometry),'properties':{str(name):json_scalar(values[i]) for name,values in zip(meta['fields'],fields)}})
    return checked_collection({'type':'FeatureCollection','features':features}),crs.to_string()

def execute(data,store):
    help=qgis.algorithm_help(data.algorithm_id);contract=compile_contract(help)
    vectors,rasters=resources(data,store);scalars=validate(data,contract,vectors,rasters)
    crs=calculation_crs(data,vectors,rasters,scalars,contract)
    path=qgis.executable()
    if path is None:raise ToolError('QGIS implementation is unavailable',503)
    bridge=qgis.is_windows_bridge(path)
    sources=[item[2] for item in vectors+rasters]
    metadata={'provider':'qgis','algorithm_id':data.algorithm_id,'engine_version':help.get('qgis_version'),'qgis_version':help.get('qgis_version'),'calculation_crs':crs.to_string(),'parameters':scalars,'bindings':data.bindings,'output_parameter':data.output_parameter,'identity_policy':contract['identity_policy'],'calibration':'raster physical values; scales/offsets applied once'}
    with tempfile.TemporaryDirectory(prefix='geospace-qgis-run-') as scratch:
        root=Path(scratch);files={}
        for index,(_,body,_) in enumerate(vectors):
            destination=root/('vector-'+str(index)+'.geojson');prepare_vector(body,destination,crs);files['vector:'+str(index)]=qgis.external_path(destination,bridge)
        for index,(_,blob,_) in enumerate(rasters):
            destination=root/('raster-'+str(index)+'.tif');prepare_raster(blob,destination);files['raster:'+str(index)]=qgis.external_path(destination,bridge)
        inputs=dict(scalars)
        for name,node in contract['parameters'].items():
            if node['kind']=='extent' and name in scalars:
                west,south,east,north=scalars[name]
                # The public contract uses ordinary bounds. QGIS expects its
                # own x-min,x-max,y-min,y-max string with an explicit CRS.
                inputs[name]=f'{west},{east},{south},{north} [{crs.to_string()}]'
        for name,value in data.bindings.items():inputs[name]=[files[item] for item in value] if isinstance(value,list) else files[value]
        outputs={name:root/(name+('.fgb' if spec['kind']=='vector' else '.tif')) for name,spec in contract['outputs'].items()}
        for name,destination in outputs.items():inputs[name]=qgis.external_path(destination,bridge)
        qgis.invoke('run',data.algorithm_id,inputs,timeout=120)
        destination=outputs[data.output_parameter]
        if not destination.is_file() or destination.is_symlink() or not 0<destination.stat().st_size<=MAX_OUTPUT_BYTES:raise ToolError('QGIS did not produce a bounded spatial output',502)
        if contract['outputs'][data.output_parameter]['kind']=='vector':
            body,output_crs=vector_output(destination);body['metadata']=metadata;metadata['output_crs']=output_crs;metadata['resource_crs']='EPSG:4326'
            return StagedResult(body,sources)
        role={'native:slope':'slope','native:aspect':'aspect','native:hillshade':'hillshade'}.get(data.algorithm_id,'generic')
        if role in ('slope','aspect'):
            import rasterio
            with rasterio.open(destination,'r+') as output:output.set_band_unit(1,'degree')
        blob=destination.read_bytes();descriptor=describe_raster(blob,help['algorithm_details'].get('name',data.algorithm_id),role,{'parents':sources,'operation':metadata});metadata['output_crs']=descriptor.crs
        artifact={'type':'RasterResult','raster':descriptor.model_dump(mode='json'),'metadata':metadata}
        return StagedResult(artifact,sources,raster=(descriptor,blob))
