"""Python toolbox entry-point tests, never a claim of native ArcGIS Pro validation."""
import copy
import hashlib
import json
import runpy
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

HERE=Path(__file__).resolve()
ROOT=HERE.parents[3]
TOOLBOX=ROOT/'integrations'/'arcgis-pro'/'GeoSpace.pyt'
sys.path.insert(0,str(HERE.parents[1]))
from geospace_desktop import DesktopError


class Param:
    def __init__(self,**kwargs):
        self.__dict__.update(kwargs);self.value=None;self.filter=types.SimpleNamespace(list=[])
    @property
    def valueAsText(self):
        if self.value is None:return None
        return str(self.value)


class Fixture:
    def __init__(self):
        self.project_id='p';self.mid='model';self.rev=1
        self.ref={'kind':'dataset','id':'source','version':'a'*64}
        self.layer={'id':'out-layer','name':'out','resource':{'kind':'artifact','id':'a','version':'c'*64}}
        self.kind='vector';self.fail=False;self.submitted=[];self.downloads=0;self.messages=[]
        self.graph={'name':'example','nodes':[{'id':'source','kind':'input','layer_id':'in'},
            {'id':'buffer','kind':'tool','tool_id':'vector.buffer','parameters':{'distance':100,'unit':'m'}},
            {'id':'out','kind':'output'}],'edges':[{'source':'source','target':'buffer','target_port':'source'},
                                                   {'source':'buffer','target':'out','target_port':'source'}]}
    def models(self,pid):return [self.model(pid,self.mid)]
    def model(self,pid,model_id):
        return {'id':self.mid,'project_id':pid,'revision':self.rev,'graph':copy.deepcopy(self.graph)}
    def model_input_bindings(self,pid,mid,rev):return {'source':dict(self.ref)}
    def api(self,method,path):
        assert (method,path)==('GET','/v1/model-tools')
        return {'tools':[{'id':'vector.buffer','output_type':self.kind}]}
    def run_saved_model(self,pid,mid,rev,**kwargs):
        assert not kwargs['cancelled']()
        assert kwargs['expected_inputs']=={'source':self.ref}
        run={'status':'failed' if self.fail else 'succeeded','id':'run','outputs':[{'node_id':'out','kind':self.kind}]}
        kwargs['on_update'](run);self.submitted.append(copy.deepcopy(kwargs['expected_inputs']));return run
    def result_layer(self,pid,run,output_node_id=None):
        assert output_node_id=='out' and run['status']=='succeeded';return self.layer
    def download_layer(self,pid,layer,directory):
        self.downloads+=1
        if self.kind=='raster':
            p=Path(directory)/'out.tif';p.write_bytes(b'II*\x00fixture');return p
        p=Path(directory)/'out.geojson';p.write_text(json.dumps({'type':'FeatureCollection','features':[
            {'type':'Feature','geometry':{'type':'Polygon','coordinates':[[[0,0],[0,1],[1,1],[0,0]]]},'properties':{'id':1}}]}));return p


class ProInterop(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.gdb=self.root/'out.gdb';self.gdb.mkdir()
        self.f=Fixture();self.created=[]
        def convert(file,target,kind):
            self.assertEqual(kind,'POLYGON');self.created.append(target)
            Path(target).write_text(Path(file).read_text())
        self.arc=types.SimpleNamespace(Parameter=Param,env=types.SimpleNamespace(isCancelled=False),
            AddMessage=self.f.messages.append,AddWarning=lambda *args:None,Exists=lambda path:Path(path).exists(),
            EnvManager=lambda **kwargs:nullcontext(),conversion=types.SimpleNamespace(JSONToFeatures=convert))
        with patch.dict(sys.modules,{'arcpy':self.arc}):self.mod=runpy.run_path(str(TOOLBOX))
        self.mod['ReviewSavedModel'].execute.__globals__['Client']=lambda *args:self.f
    def call(self,name,values):
        task=self.mod[name]();params=task.getParameterInfo()
        for param,value in zip(params,values):param.value=value
        task.execute(params,None);return params
    def review(self):return Path(self.call('ReviewSavedModel',['http://127.0.0.1:18780','p','model',1,self.root])[-1].value)
    def run_tool(self,name,receipt,node='out',confirm=True,project='p'):
        return self.call(name,['http://127.0.0.1:18780',project,receipt,node,confirm,self.gdb if name=='RunSavedModel' else self.root])
    def test_catalog_and_native_derived_types(self):
        names=[t.__name__ for t in self.mod['Toolbox']().tools]
        self.assertIn('RunSavedModel',names);self.assertIn('RunSavedRasterModel',names)
        for n,dt in [('ReviewSavedModel','DEFile'),('RunSavedModel','DEFeatureClass'),('RunSavedRasterModel','DERasterDataset')]:
            out=self.mod[n]().getParameterInfo()[-1];self.assertEqual((out.datatype,out.parameterType,out.direction),(dt,'Derived','Output'))
    def test_list_does_not_submit_or_write(self):
        p=self.call('ReviewSavedModel',['http://127.0.0.1:18780','p'])
        self.assertIsNone(p[-1].value);self.assertFalse(self.f.submitted);self.assertIn('example · model · r1 · outputs: out',self.f.messages)
    def test_review_then_vector_typed_output_unique(self):
        review=self.review()
        self.assertEqual(json.loads(review.read_text())['inputs']['source'],self.f.ref)
        self.assertEqual(self.f.submitted,[])
        output=Path(self.run_tool('RunSavedModel',review)[-1].value);self.assertEqual(output.parent,self.gdb)
        self.assertIn(str(output),self.created);self.assertEqual(len(self.f.submitted),1)
        output2=Path(self.run_tool('RunSavedModel',review)[-1].value);self.assertNotEqual(output,output2);self.assertTrue(output.is_file())
    def test_raster_typed_output_preserves_supplied_bytes(self):
        self.f.kind='raster';review=self.review()
        file=Path(self.run_tool('RunSavedRasterModel',review)[-1].value)
        self.assertEqual(file.suffix,'.tif');self.assertEqual(file.read_bytes(),b'II*\x00fixture')
    def test_old_version_receipt_rebind_wrong_node_kind_project_unconfirmed(self):
        review=self.review()
        for args,needle in [(dict(confirm=False),'确认'),(dict(project='another'),'工程'),(dict(node='absent'),'输出节点')]:
            with self.subTest(args=args),self.assertRaisesRegex(DesktopError,needle):self.run_tool('RunSavedModel',review,**args)
        with self.assertRaisesRegex(DesktopError,'类型'):self.run_tool('RunSavedRasterModel',review)
        self.f.rev=2
        with self.assertRaisesRegex(DesktopError,'变化'):self.run_tool('RunSavedModel',review)
        self.f.rev=1;self.f.ref['version']='b'*64
        with self.assertRaisesRegex(DesktopError,'重绑'):self.run_tool('RunSavedModel',review)
        self.assertFalse(self.f.submitted);self.assertFalse(self.created)
    def test_uncertain_or_cancelled_never_returns_desktop_dataset(self):
        review=self.review();self.arc.env.isCancelled=True
        with self.assertRaisesRegex(DesktopError,'取消'):self.run_tool('RunSavedModel',review)
        self.assertFalse(self.f.submitted)
        self.arc.env.isCancelled=False;self.f.fail=True
        with self.assertRaisesRegex(DesktopError,'未成功'):self.run_tool('RunSavedModel',review)
        self.assertEqual(self.f.downloads,0)
    def test_geojson_cannot_silently_drop_points_or_late_fields(self):
        geom=self.mod['geometry_family']
        def f(k,**p):return {'geometry':{'type':k},'properties':p}
        with self.assertRaisesRegex(DesktopError,'几何'):geom([f('Point'),f('MultiPoint')])
        with self.assertRaisesRegex(DesktopError,'字段'):geom([f('Point'),f('Point',late=1)])
        self.assertEqual(geom([f('Polygon',a=1),f('MultiPolygon')]),'POLYGON')
    def test_invalid_receipts_fail_before_run(self):
        p=self.root/'bad.json'
        for data in [b'{"project_id":"p","project_id":"p"}',b'x'*100000,b'xyz',b'[]']:
            p.write_bytes(data)
            with self.subTest(size=len(data)),self.assertRaises(DesktopError):self.run_tool('RunSavedModel',p)
        self.assertFalse(self.f.submitted)
    def test_auto_fetch_checks_version_map_and_never_zooms(self):
        self.f.kind='raster'
        class Map:
            URI='map1'
            def __init__(self):self.layers=[];self.add_count=0
            def listLayers(self):return self.layers
            def addDataFromPath(self,path):
                self.add_count+=1
                layer=types.SimpleNamespace(dataSource=path,supports=lambda _:True,visible=False)
                self.layers.append(layer);return layer
            def moveLayer(self,*args):raise AssertionError('auto result must not change map order')
        m=Map();project=types.SimpleNamespace(filePath='C:/work/test.aprx',activeMap=m,activeView=None)
        self.arc.mp=types.SimpleNamespace(ArcGISProject=lambda name:project)
        self.f.project=lambda pid:{'layers':[self.f.layer]}
        key=hashlib.sha256(('C:\\work\\test.aprx\nmap1').encode()).hexdigest()
        args=['http://127.0.0.1:18780','p','out-layer',self.root,'a','c'*64,key,False]
        self.call('FetchResults',args);self.call('FetchResults',args)
        self.assertEqual(m.add_count,1);self.assertFalse(m.layers[0].visible)
        with self.assertRaisesRegex(DesktopError,'改变'):self.call('FetchResults',args[:5]+['d'*64,key,False])
        with self.assertRaisesRegex(DesktopError,'地图'):self.call('FetchResults',args[:6]+['0'*64,False])
        self.assertEqual(self.f.downloads,2)
    def test_xaml_wiring_and_compatibility_target(self):
        base=TOOLBOX.parent/'addin';root=ET.parse(base/'AssistantView.xaml').getroot()
        cs=(base/'AssistantView.xaml.cs').read_text()+(base/'DesktopBridge.cs').read_text()
        for el in root.iter():
            for name in ('Click','Checked','Unchecked','SelectionChanged'):
                if name in el.attrib:self.assertIn(' '+el.get(name)+'(',cs)
        boxes=[el for el in root.iter() if el.tag.endswith('}CheckBox')]
        self.assertEqual(len(boxes),2);self.assertTrue(all(b.get('IsChecked')=='False' for b in boxes))
        self.assertIn('net6.0-windows',(base/'GeoSpace.Pro.csproj').read_text())
        self.assertIn('desktopVersion="3.0.0"',(base/'Config.daml').read_text())


if __name__=='__main__':unittest.main()
