"""Synthetic native-runtime fixtures; run with the bundled interpreter itself."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import zipfile
import numpy as np
from pyogrio import raw
from pyproj import CRS, Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point


def main():
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args()
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
    shape=root/'schools.shp';crs=CRS.from_epsg(3857);forward=Transformer.from_crs(4326,crs,always_xy=True)
    raw.write(shape,geometry=np.array([Point(*forward.transform(114.17,22.32)).wkb,Point(*forward.transform(114.18,22.32)).wkb],dtype=object),fields=['name','pupils'],field_data=[np.array(['学校A','学校B'],dtype=object),np.array([120,80],dtype=np.int32)],driver='ESRI Shapefile',geometry_type='Point',crs=crs.to_wkt(),encoding='UTF-8')
    buffer=BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.glob('schools.*')):archive.write(path,path.name)
    shape_blob=buffer.getvalue()
    values=np.array([[[0,-9999],[10,20]],[[-9999,30],[40,50]]],dtype='int16')
    with MemoryFile() as memory:
        with memory.open(driver='GTiff',width=2,height=2,count=2,dtype='int16',crs='EPSG:3857',transform=from_origin(12700000,2550000,100,100),nodata=-9999) as dataset:
            dataset.write(values);dataset.scales=(.1,.2);dataset.offsets=(-1,2)
        raster_blob=memory.read()
    def envelope(name,blob):return {'filename':name,'content_base64':base64.b64encode(blob).decode()}
    (root/'inputs.json').write_text(json.dumps({'shape':envelope('schools.zip',shape_blob),'raster':envelope('spectral.tif',raster_blob)}))
    print('Synthetic Shapefile and calibrated TIFF generated')


if __name__=='__main__':main()
