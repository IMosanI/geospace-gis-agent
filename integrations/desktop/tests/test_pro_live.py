"""Optional full loopback Web/GIS smoke through the source .pyt actions.

Start an isolated, disposable GeoSpace Web/GIS service, then set
GEOSPACE_PRO_TEST_DISPOSABLE_URL to its loopback Web URL. The tests create
two temporary project records there. Raster bytes and the buffer features
come from the real service. Only ArcPy's parameter model and vector reader
are emulated; this is not an ArcGIS Pro/FileGDB/ModelBuilder GUI test.
"""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import types
import unittest
from contextlib import nullcontext
from unittest.mock import patch
from test_pro_interop import Param,ROOT,TOOLBOX
from geospace_desktop import Client

URL=os.getenv('GEOSPACE_PRO_TEST_DISPOSABLE_URL')

@unittest.skipUnless(URL,'requires a separately launched disposable local Web/GIS service')
class ProLive(unittest.TestCase):
    def run_case(self,raster,root):
        client=Client(URL);project=client.create_project('Pro interoperability synthetic verification');pid=project['id']
        geojson=[];messages=[]
        def conversion(source,target,family):
            self.assertEqual(family,'POLYGON')
            geojson.append(json.loads(Path(source).read_text(encoding='utf-8')))
            Path(target).touch()  # Explicit stand-in, not a FileGDB writer.
        arcpy=types.SimpleNamespace(Parameter=Param,env=types.SimpleNamespace(isCancelled=False),
            AddMessage=messages.append,AddWarning=lambda *_:None,Exists=lambda p:Path(p).exists(),
            EnvManager=lambda **kw:nullcontext(),conversion=types.SimpleNamespace(JSONToFeatures=conversion))
        with patch.dict(sys.modules,{'arcpy':arcpy}):module=runpy.run_path(str(TOOLBOX))
        def call(name,values):
            task=module[name]();p=task.getParameterInfo()
            for param,val in zip(p,values):param.value=val
            task.execute(p,None);return p[-1].value
        if raster:
            import numpy as np,rasterio
            from rasterio.transform import from_origin
            src=root/'input.tif';data=np.array([np.where(np.indices((32,32))[1]<16,8,2),
                                                np.where(np.indices((32,32))[1]<16,2,8)],dtype='float32')
            data[:,0,0]=-9999
            with rasterio.open(src,'w',driver='GTiff',height=32,width=32,count=2,dtype='float32',nodata=-9999,
                               crs='EPSG:32650',transform=from_origin(420000,2600000,30,30)) as ds:
                ds.write(data);ds.set_band_description(1,'B03');ds.set_band_description(2,'B11')
            chain=[('index','raster.index',{'index':'MNDWI','band_a':1,'band_b':2}),('mask','raster.otsu',{'bins':128})]
        else:
            src=ROOT/'examples/demo-facilities.geojson'
            chain=[('buffer','vector.buffer',{'distance':100,'unit':'m','dissolve':False})]
        client.import_file(pid,src,'synthetic-input');lid=client.project(pid)['layers'][0]['id']
        nodes=[{'id':'source','kind':'input','layer_id':lid}]+[
            {'id':id,'kind':'tool','tool_id':tool,'parameters':params} for id,tool,params in chain]+[{'id':'out','kind':'output'}]
        graph={'name':'review smoke','nodes':nodes,'edges':[{'id':'e'+str(i),'source':a['id'],'target':b['id'],'target_port':'source'}
                                                            for i,(a,b) in enumerate(zip(nodes,nodes[1:]))]}
        model=client.api('POST',f'/v1/projects/{pid}/models',{'graph':graph})
        call('ReviewSavedModel',[URL,pid]);assert any(model['id'] in m for m in messages)
        receipt=call('ReviewSavedModel',[URL,pid,model['id'],model['revision'],root])
        self.assertEqual(len(client.api('GET',f'/v1/projects/{pid}/model-runs')['runs']),0)
        gdb=root/'qa.gdb';gdb.mkdir()
        out=Path(call('RunSavedRasterModel' if raster else 'RunSavedModel',
                       [URL,pid,receipt,'out',True,root if raster else gdb]))
        self.assertTrue(out.exists());r=client.api('GET',f'/v1/projects/{pid}/model-runs')['runs']
        self.assertEqual(len(r),1);self.assertEqual(r[0]['status'],'succeeded')
        self.assertEqual(len(client.completed_outputs(pid)),1)
        if raster:
            with rasterio.open(out) as result:
                m=result.read(1,masked=True)
                self.assertEqual((result.crs.to_epsg(),result.width,result.height),(32650,32,32))
                self.assertEqual((m.count(),(m==1).sum()),(1023,511))
                print('actual GeoTIFF: EPSG:32650, 32x32, valid=1023, candidates=511')
        else:
            features=geojson[0]['features'];self.assertEqual(len(features),6)
            from shapely.geometry import shape
            self.assertTrue(all(shape(f['geometry']).is_valid and not shape(f['geometry']).is_empty for f in features))
            print('actual GeoJSON: 6 valid non-empty buffer areas; FileGDB call stubbed')
    def test_real_raster(self):
        with tempfile.TemporaryDirectory() as t:self.run_case(True,Path(t))
    def test_real_vector(self):
        with tempfile.TemporaryDirectory() as t:self.run_case(False,Path(t))

if __name__=='__main__':unittest.main()
