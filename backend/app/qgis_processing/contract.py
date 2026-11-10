"""Compile installed help metadata into controlled parameter capabilities."""
import re
from pyproj import CRS
from ..registry import ToolError
from ..json_values import finite_web_number

RESOURCE_TYPES={'source':'vector','vector':'vector','raster':'raster','multilayer':'multiple'}
DESTINATIONS={'sink':'vector','vectorDestination':'vector','rasterDestination':'raster'}
SCALARS={'boolean','number','distance','enum','field','string','crs','band'}
SENSITIVE=re.compile('(^|_)(FILE|FOLDER|DIRECTORY|PATH|URL|URI|DATABASE|CONNECTION|SQL|CODE|SCRIPT|COMMAND|COORDINATE_OPERATION)($|_)')

def compile_contract(help):
    reasons=[];params={};outputs={}
    identifier=help.get('algorithm_details',{}).get('id',help.get('id',''))
    if not re.fullmatch('native:[a-z][a-z0-9_]*',identifier):reasons.append('Only installed native algorithms are supported by this adapter')
    for name,item in help.get('parameters',{}).items():
        if not re.fullmatch('[A-Z][A-Z0-9_]{0,79}',name):reasons.append('Unsupported parameter identifier');continue
        raw=item.get('raw_definition',{});declared=item.get('type',{});type=declared.get('id') if isinstance(declared,dict) else declared;optional=item.get('optional',False)
        node={'name':name,'label':item.get('description') or name,'help':item.get('help') or raw.get('help') or '', 'optional':bool(optional),'advanced':bool(item.get('is_advanced')),'default':item.get('default_value'),'type':type}
        if item.get('is_destination'):
            if type in DESTINATIONS and not (DESTINATIONS[type]=='vector' and raw.get('data_type')==5):
                outputs[name]={'kind':DESTINATIONS[type],'label':node['label']}
            elif not optional:reasons.append(name+': output type is not supported')
            continue
        if type in RESOURCE_TYPES:
            node.update(kind='resource',resource_kind=RESOURCE_TYPES[type],data_types=raw.get('data_types',[]),layer_type=raw.get('layer_type'))
            if type=='multilayer':
                layer_type=raw.get('layer_type')
                node['allowed_resource_kinds']=['raster'] if layer_type==3 else ['vector'] if layer_type in (-1,0,1,2,5) else ['vector','raster'] if layer_type==-2 else []
                if not node['allowed_resource_kinds']:
                    node['kind']='unsupported'
                    if not optional:reasons.append(name+': unsupported multiple layer type')
                if layer_type in (0,1,2):node['data_types']=[layer_type]

        elif type=='extent' and identifier=='native:alignsingleraster' and name=='EXTENT':
            node.update(kind='extent',coordinate_order=['west','south','east','north'],units='alignment target CRS')
        elif type in SCALARS and not SENSITIVE.search(name):
            node['kind']=type
            if type in ('number','distance'):node.update(integer=raw.get('data_type')==0,minimum=raw.get('min'),maximum=raw.get('max'))
            if type=='enum':node.update(options=raw.get('options',[]),multiple=bool(raw.get('allow_multiple')),static_strings=bool(raw.get('uses_static_strings')))
            if type=='field':node.update(parent=raw.get('parent_layer'),multiple=bool(raw.get('allow_multiple')),data_type=raw.get('data_type'))
            if type=='band':node['parent']=raw.get('parent_layer')
        else:
            node['kind']='unsupported';node['default']=None
            if not optional:reasons.append(name+': unsupported required parameter '+str(type))
        params[name]=node
    if not outputs:reasons.append('No supported spatial output destination')
    if not any(p['kind']=='resource' for p in params.values()):reasons.append('No resource based input')
    crs_policy='alignment: retain each input CRS; reference raster or CRS override defines target' if identifier=='native:alignsingleraster' else 'vector: regional UTM or explicit metre CRS; raster: retain source CRS/grid'
    return {'supported':not reasons,'reasons':reasons,'tool_id':'qgis.run','parameters':params,'outputs':outputs,'crs_policy':crs_policy,'identity_policy':'QGIS may regenerate output IDs; inputs remain versioned','status':'parameter_contract_ready' if not reasons else 'catalog_only'}

def safe_crs(value):
    if not isinstance(value,str) or not re.fullmatch('EPSG:[0-9]{4,6}',value):raise ToolError('CRS must be an EPSG code')
    try:crs=CRS.from_epsg(int(value[5:]))
    except Exception:raise ToolError('unknown EPSG code') from None
    if not (crs.is_projected or crs.to_epsg()==4326) or len(crs.axis_info)!=2:raise ToolError('unsupported CRS dimensions')
    return crs

def scalar(node,value,fields=None,band_count=None):
    kind=node['kind'];name=node['name']
    if kind=='boolean':
        if type(value) is not bool:raise ToolError(name+' requires a boolean')
    elif kind in ('number','distance','band'):
        if not finite_web_number(value) or kind=='band' and type(value) is not int or node.get('integer') and type(value) is not int:raise ToolError(name+' requires a finite '+('integer' if node.get('integer') or kind=='band' else 'number'))
        if abs(value)>1e12 or node.get('minimum') is not None and value<node['minimum'] or node.get('maximum') is not None and value>node['maximum']:raise ToolError(name+' is outside the supported numeric bounds')
        if kind=='distance' and abs(value)>100_000:raise ToolError('distance exceeds the 100 kilometre limit')
        if kind=='band' and (value<1 or band_count is not None and value>band_count):raise ToolError(name+' band is unavailable')
    elif kind=='enum':
        values=value if node.get('multiple') and isinstance(value,list) else [value]
        if not values or len(values)>32 or not node.get('multiple') and isinstance(value,list):raise ToolError(name+' invalid enum selection')
        for item in values:
            if node.get('static_strings'):
                if item not in node['options']:raise ToolError(name+' invalid enum choice')
            elif type(item) is not int or not 0<=item<len(node['options']):raise ToolError(name+' invalid enum index')
    elif kind=='field':
        values=value if node.get('multiple') and isinstance(value,list) else [value]
        if not node.get('multiple') and isinstance(value,list) or len(values)>32 or any(not isinstance(item,str) or fields is None or item not in fields for item in values):raise ToolError(name+' field does not exist in its bound parent resource')
    elif kind=='extent':
        if not isinstance(value,list) or len(value)!=4 or any(not finite_web_number(v) or abs(v)>1e12 for v in value) or value[0]>=value[2] or value[1]>=value[3]:
            raise ToolError(name+' requires finite west,south,east,north bounds in the target CRS')
    elif kind=='crs':safe_crs(value)
    elif kind=='string':
        if not isinstance(value,str) or len(value)>300 or any(ord(c)<32 for c in value):raise ToolError(name+' invalid string')
        if value.startswith(('field:','expression:')):raise ToolError('dynamic QGIS expressions require a separate validated contract')
    else:raise ToolError(name+' parameter is not supported')
    return value
