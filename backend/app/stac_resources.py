"""Bounded STAC metadata snapshots; asset URLs never go through GDAL."""
import hashlib,json
from datetime import datetime,timezone
from urllib.parse import urlsplit,urlencode
from uuid import uuid4
from .sources import SafeHTTP,Budget,endpoint_url
from .source_support import SourceError
from .data import describe_collection
from .json_values import finite_web_number,validate_web_json_numbers

# Earth Search keeps the original raster:offset metadata on these harmonized
# Sentinel-2 L2A COG assets; their BOA additive offset is already baked in.
EARTH_SEARCH_HOST = 'earth-search.aws.element84.com'
BOA_REFLECTANCE_ASSETS = frozenset({
    'coastal', 'blue', 'green', 'red', 'rededge1', 'rededge2',
    'rededge3', 'nir', 'nir08', 'nir09', 'swir16', 'swir22',
})


def earthsearch_boa_offset_applied(provider, collection, flag, key, url):
    if (flag is not True or collection != 'sentinel-2-l2a'
            or urlsplit(provider).hostname != EARTH_SEARCH_HOST
            or key not in BOA_REFLECTANCE_ASSETS or not url):
        return False
    asset = urlsplit(url)
    return (asset.hostname == 'sentinel-cogs.s3.us-west-2.amazonaws.com'
            and asset.path.startswith('/sentinel-s2-l2a-cogs/'))


class StacResources:
    def __init__(self,http=None):self.http=http or SafeHTTP()
    def search(self,request):
        root=endpoint_url(request.endpoint);budget=Budget(self.http,1024*1024)
        query=urlencode({'collections':request.collection,'bbox':','.join(str(x) for x in request.bbox),'datetime':request.datetime,'limit':request.limit})
        body=self.http.get_json(root+'/search?'+query,budget)
        if body.get('type')!='FeatureCollection' or not isinstance(body.get('features'),list) or len(body['features'])>request.limit:
            raise SourceError('STAC search returned invalid bounded item results')
        records=[];seen=set()
        for item in body['features']:
            if not isinstance(item,dict) or item.get('type')!='Feature' or item.get('stac_version') not in ('1.0.0','1.1.0'):
                raise SourceError('STAC item version/type is unsupported')
            identifier=item.get('id');collection=item.get('collection')
            if not isinstance(identifier,str) or not 1<=len(identifier)<=200 or collection!=request.collection or identifier in seen:
                raise SourceError('STAC item identity is invalid or duplicated')
            seen.add(identifier)
            props=item.get('properties');assets=item.get('assets')
            if not isinstance(props,dict) or not isinstance(assets,dict) or len(assets)>64:raise SourceError('STAC item properties/assets are invalid')
            instant=props.get('datetime')
            if instant is None:
                for key in ('start_datetime','end_datetime'):
                    if not isinstance(props.get(key),str):raise SourceError('STAC temporal interval is required')
                    value=datetime.fromisoformat(props[key].replace('Z','+00:00'))
                    if value.tzinfo is None:raise SourceError('STAC timestamps require timezone')
                if datetime.fromisoformat(props['start_datetime'].replace('Z','+00:00'))>datetime.fromisoformat(props['end_datetime'].replace('Z','+00:00')):raise SourceError('STAC time interval is reversed')
            elif not isinstance(instant,str):raise SourceError('STAC datetime is invalid')
            else:
                if datetime.fromisoformat(instant.replace('Z','+00:00')).tzinfo is None:raise SourceError('STAC timestamps require timezone')
            geometry=item.get('geometry');bounds=None
            if geometry is not None:
                try:bounds=describe_collection('STAC footprint',{'type':'FeatureCollection','features':[{'type':'Feature','geometry':geometry,'properties':{}}]}).bbox
                except ValueError:raise SourceError('STAC footprint is not valid WGS84 geometry') from None
            normalized=[]
            boa_applied = props.get('earthsearch:boa_offset_applied') is True
            for key,asset in assets.items():
                if not isinstance(key,str) or len(key)>128 or not isinstance(asset,dict):raise SourceError('STAC asset is invalid')
                href=asset.get('href');url=None
                if isinstance(href,str) and len(href)<=2048:
                    parts=urlsplit(href)
                    if parts.scheme=='https' and parts.hostname and parts.port in (None,443) and not parts.username and not parts.password and not parts.query and not parts.fragment and not any(ord(c)<=32 for c in href):url=href
                bands=asset.get('bands',asset.get('eo:bands',[]));raster_bands=asset.get('raster:bands',[])
                common=None
                if isinstance(bands,list) and bands and isinstance(bands[0],dict):common=bands[0].get('eo:common_name',bands[0].get('common_name'))
                calibration=raster_bands[0] if isinstance(raster_bands,list) and raster_bands and isinstance(raster_bands[0],dict) else (bands[0] if isinstance(bands,list) and bands and isinstance(bands[0],dict) else {})
                scale=calibration.get('scale',calibration.get('raster:scale'));offset=calibration.get('offset',calibration.get('raster:offset'))
                correction = earthsearch_boa_offset_applied(root, collection, boa_applied, key, url)
                normalized.append({'key':key,'title':str(asset.get('title',key))[:200],'media_type':str(asset.get('type',''))[:128],
                    'roles':[v[:64] for v in asset.get('roles',[]) if isinstance(v,str)][:8] if isinstance(asset.get('roles',[]),list) else [],
                    'url':url,'availability':'metadata_only' if url else 'unsupported_url',
                    'common_name':common if isinstance(common,str) and len(common)<=64 else None,
                    'scale':scale if finite_web_number(scale) else None,
                    'offset':0.0 if correction else (offset if finite_web_number(offset) else None),
                    **({'declared_offset':offset if finite_web_number(offset) else None,
                        'offset_source':'earthsearch_boa_already_applied'} if correction else {}),
                    'bands':bands if isinstance(bands,list) else [],'raster_bands':raster_bands if isinstance(raster_bands,list) else [],
                    'nodata':calibration.get('nodata') if finite_web_number(calibration.get('nodata')) or calibration.get('nodata')=='nan' else None,
                    'unit':str(calibration.get('unit'))[:128] if calibration.get('unit') is not None else None})
            cloud=props.get('eo:cloud_cover');cloud=cloud if finite_web_number(cloud) and 0<=cloud<=100 else None
            record={'id':str(uuid4()),'kind':'stac_item','name':identifier,'provider':root,'collection':collection,'item_id':identifier,
                'datetime':instant,'start_datetime':props.get('start_datetime') if instant is None else None,'end_datetime':props.get('end_datetime') if instant is None else None,
                'bounds':bounds,'geometry':geometry,'cloud_cover':cloud,'assets':normalized,'created_at':datetime.now(timezone.utc).isoformat(),
                'query':request.model_dump(mode='json'),'stac_version':item['stac_version']}
            if boa_applied and urlsplit(root).hostname == EARTH_SEARCH_HOST and collection == 'sentinel-2-l2a':
                record['earthsearch:boa_offset_applied'] = True
            validate_web_json_numbers(record)
            record['version']='sha256:'+hashlib.sha256(json.dumps({k:v for k,v in record.items() if k not in ('id','created_at','query')},sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
            records.append(record)
        budget.check()
        links=body.get('links',[])
        if not isinstance(links,list):raise SourceError('STAC links must be an array')
        return {'items':records,'truncated':any(isinstance(link,dict) and link.get('rel')=='next' for link in links),'query':request.model_dump(mode='json')}
