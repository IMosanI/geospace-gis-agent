"""Deterministic synthetic fixtures, explicitly separate from research data."""
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from .raster_core import describe

def demo_rasters():
    red=np.full((64,64),3000,dtype='float32');nir=np.full((64,64),7000,dtype='float32');quality=np.full((64,64),4,dtype='float32')
    nir[16:32]=9000;nir[32:]=3000;quality[:8,:8]=9;red[5:9,10:14]=0;nir[40:44,40:44]=0
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=64,height=64,count=3,dtype='float32',crs='EPSG:4326',transform=from_origin(114.16,22.34,.0005,.0005),nodata=0,compress='deflate') as ds:
            ds.write(np.stack([red,nir,quality]));ds.scales=(.0001,.0001,1);ds.offsets=(-.1,-.1,0)
            ds.descriptions=('red (synthetic)','nir (synthetic)','quality class (synthetic)')
            ds.units=('reflectance','reflectance','class')
        reflectance=mem.read()
    rate=np.full((32,32),2,dtype='float32');rate[7:15,8:18]=25;rate[20:27,20:28]=-35;rate[:2,:2]=-9999
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=32,height=32,count=1,dtype='float32',crs='EPSG:4326',transform=from_origin(114.16,22.34,.0005,.0005),nodata=-9999,compress='deflate') as ds:
            ds.write(rate,1);ds.descriptions=('synthetic LOS velocity',);ds.units=('mm/year',)
        insar=mem.read()
    provenance={'kind':'synthetic_demo','research_data':False,'description':'Deterministic numerical verification fixture; no real observation'}
    raster=describe(reflectance,'合成遥感三波段 / 非真实研究数据','reflectance',provenance)
    insar_metadata={**provenance,'insar':{'quantity':'velocity','unit':'mm/year','positive_direction':'away','reference':'合成参考点（非真实观测）'}}
    deformation=describe(insar,'合成LOS形变速率 / 非真实研究数据','insar',insar_metadata)
    return [(raster,reflectance),(deformation,insar)]
