import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class ProResultTests(unittest.TestCase):
    def scenario(self,has_map_view=True):
        camera=types.SimpleNamespace(mode='MAP',scale=100,extent=None)
        camera.setExtent=lambda extent:setattr(camera,'extent',extent)
        class Layer:
            dataSource='';name='';visible=False
            def supports(self,key):return key=='DATASOURCE'
        class Map:
            URI='map';layers=[];added=0
            def listLayers(self):return list(self.layers)
            def addDataFromPath(self,path):
                layer=Layer();layer.dataSource=path;self.layers.append(layer);self.added+=1;return layer
            def moveLayer(self,first,loaded,where):self.layers.remove(loaded);self.layers.insert(0,loaded)
        mapping=Map();mapping.layers=[]
        view=types.SimpleNamespace(map=mapping,camera=camera,getLayerExtent=lambda *args:'projected-extent') if has_map_view else types.SimpleNamespace()
        project=types.SimpleNamespace(activeMap=mapping,activeView=view)
        arcpy=types.SimpleNamespace(mp=types.SimpleNamespace(ArcGISProject=lambda _:project),AddMessage=lambda _:None,AddWarning=lambda _:None)
        # Pro 3.0 returns a view instance but does not export mp.MapView.
        toolbox=Path(__file__).resolve().parents[2]/'arcgis-pro/GeoSpace.pyt'
        with patch.dict(sys.modules,{'arcpy':arcpy}):module=runpy.run_path(str(toolbox))
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'output.tif';path.touch()
            class Client:
                def __init__(self,*args):pass
                def project(self,_):return {'layers':[{'id':'result','name':'语义成果名'}]}
                def download_layer(self,*args):return path
            module['FetchResults'].execute.__globals__['Client']=Client
            params=[types.SimpleNamespace(valueAsText=v) for v in ['http://127.0.0.1:18780','project','result',root]]
            task=module['FetchResults']();task.execute(params,None)
            layer=mapping.layers[0];self.assertEqual(layer.name,'语义成果名');self.assertTrue(layer.visible)
            layer.visible=False;task.execute(params,None)
            self.assertEqual(mapping.added,1);self.assertTrue(layer.visible)
            return camera
    def test_pro30_view_without_exported_class_is_located_and_duplicate_restored(self):
        camera=self.scenario();self.assertEqual(camera.extent,'projected-extent');self.assertAlmostEqual(camera.scale,132.25)
    def test_layout_active_does_not_fail_after_layer_added(self):
        self.assertIsNone(self.scenario(False).extent)

if __name__=='__main__':unittest.main()
