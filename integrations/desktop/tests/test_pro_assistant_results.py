"""Real .pyt GP entry points with ArcPy input/output parameters simulated.
Set GEOSPACE_PRO_UI_FIXTURE and GEOSPACE_PRO_TEST_DISPOSABLE_URL to also use a
disposable real local Web/GIS service seeded with vector/report/raster/map.
This is not native ArcGIS Pro, a FileGDB write or a WPF GUI test.
"""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import subprocess
import zipfile
import types
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from test_pro_interop import Param, TOOLBOX
from geospace_desktop import Client, DesktopError

ROOT='/v1/projects/p/assistant-results'
B64='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAL/7X8tEwAAAABJRU5ErkJggg=='
URL=os.getenv('GEOSPACE_PRO_TEST_DISPOSABLE_URL')
FIXTURE=os.getenv('GEOSPACE_PRO_UI_FIXTURE')


def row(tid='m',kind='map',state='succeeded'):
    return {'task_id':tid,'name':'实际结果 '+tid,'status':state,'kind':kind,'tool_id':'layout.render','updated_at':'2026-12-25T01:00:00Z',
            'artifact_id':'a','output_layer_id':'l','resource':{'kind':'artifact','id':'a','version':'b'*64},
            'preview_path':ROOT+'/'+tid+'/preview.png','download_path':ROOT+'/'+tid+'/asset/pdf','format':'pdf',
            'metrics':[{'label':'有效像元','value':0,'unit':'个'}]}


class Backend:
    origin='http://127.0.0.1:18780'
    def __init__(self):
        self.rows=[row(),row('v','vector'),row('r','report'),row('q','task','queued'),row('f','task','failed')]
        self.calls=[];self.scope='p';self.binary=None;self.after=lambda:None
    def api(self,method,path):
        self.calls.append((method,path))
        if method!='GET':raise AssertionError('catalog must not modify server state')
        if path==ROOT:return {'project_id':self.scope,'results':copy.deepcopy(self.rows),'truncated':False}
        r=next((r for r in self.rows if path==ROOT+'/'+r['task_id']),None)
        if not r:raise DesktopError('任务不存在')
        return {'project_id':self.scope,'result':copy.deepcopy(r)}
    def request(self,path,body):
        self.calls.append((body['method'],body['path']))
        assert path=='/api/geospace/request' and body['method']=='GET'
        self.after()
        return self.binary or ({'status':200,'media_type':'image/png','encoding':'base64','data':B64} if body['path'].endswith('/preview.png')
               else {'status':200,'media_type':'application/pdf','encoding':'base64','data':base64.b64encode(b'%PDF-1.4 fixture').decode()})


class Pyt:
    def __init__(self,backend=None):
        self.messages=[];self.arc=types.SimpleNamespace(Parameter=Param,env=types.SimpleNamespace(isCancelled=False),AddMessage=self.messages.append)
        with patch.dict(sys.modules,{'arcpy':self.arc}):self.mod=runpy.run_path(str(TOOLBOX))
        if backend is not None:self.mod['InspectAssistantResults'].execute.__globals__['Client']=lambda endpoint:backend
    def call(self,name,*vals):
        tool=self.mod[name]();params=tool.getParameterInfo()
        for p,v in zip(params,vals):p.value=v
        tool.execute(params,None)
        return params[-1].value


class ProResultUi(unittest.TestCase):
    def setUp(self):
        self.b=Backend();self.h=Pyt(self.b);self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    def ls(self,mode='全部任务',tid=None):
        self.h.messages.clear();self.h.call('InspectAssistantResults',self.b.origin,'p',mode,tid)
        return '\n'.join(self.h.messages)
    def save(self,choice='PNG 预览',tid='m',aid='a'):
        return Path(self.h.call('SaveMapResult',self.b.origin,'p',tid,aid,choice,self.tmp.name))
    def test_read_only_states_metrics_and_task_links(self):
        text=self.ls();self.assertIn('显示 5 / 5',text);self.assertIn('有效像元：0 个',text);self.assertIn('workspace=tasks&project=p&task=v',text)
        self.assertIn('工具 4 可回载图层 l',text);self.assertEqual(self.b.calls,[('GET',ROOT)])
        self.assertIn('显示 1 / 5',self.ls('未成功（失败或取消）'));self.assertNotIn('有效像元',self.ls('执行中（含排队）'))
        self.assertIn('显示 3 / 5',self.ls('已有成果'));self.assertIn('统计报告',self.ls(tid='r'))
        self.assertNotIn('工具 4 可回载',self.ls(tid='r'))
    def test_empty_scope_invalid_identifiers_and_foreign_response(self):
        self.b.rows=[];self.assertIn('没有独立分析任务',self.ls())
        self.b.scope='foreign'
        with self.assertRaisesRegex(DesktopError,'当前工程'):self.ls()
        for tid in ('../other','q?project=else','a/b'):
            with self.assertRaises(DesktopError):self.ls(tid=tid)
    def test_two_actual_files_no_overwrite_no_shell(self):
        first=self.save();second=self.save();pdf=self.save('版式原件')
        self.assertNotEqual(first,second);self.assertEqual(first.read_bytes(),base64.b64decode(B64));self.assertTrue(pdf.read_bytes().startswith(b'%PDF-'))
        self.assertEqual(self.b.calls[:3],[('GET',ROOT+'/m'),('GET',ROOT+'/m/preview.png'),('GET',ROOT+'/m')])
        self.assertFalse(hasattr(self.h.arc,'mp'))
    def test_never_uses_unknown_paths_states_or_nonmaps(self):
        for url in ('https://else.invalid/a',ROOT+'/v/preview.png',ROOT+'/m/preview.png?foo'):
            self.b.rows[0]['preview_path']=url
            with self.assertRaisesRegex(DesktopError,'路径'):self.save()
        for tid in ('v','r','q','f'):
            with self.assertRaises(DesktopError):self.save(tid=tid)
        self.assertFalse(list(Path(self.tmp.name).iterdir()))
        self.assertTrue(all(not path.endswith('/preview.png') for _,path in self.b.calls))
    def test_rebind_wrong_artifact_cancel_or_corrupt_preview_leaves_nothing(self):
        with self.assertRaisesRegex(DesktopError,'变化'):self.save(aid='other')
        self.b.after=lambda:self.b.rows[0].update(artifact_id='new')
        with self.assertRaisesRegex(DesktopError,'变化'):self.save()
        self.b.after=lambda:None;self.b.rows[0]['artifact_id']='a'
        for packet in ({'media_type':'text/html','data':B64},{'data':'!!!'},{'data':'PGh0bWw+'}):
            self.b.binary={'status':200,'media_type':'image/png','encoding':'base64',**packet}
            with self.assertRaises(DesktopError):self.save()
        self.h.arc.env.isCancelled=True
        with self.assertRaisesRegex(DesktopError,'取消'):self.save()
        self.assertFalse(list(Path(self.tmp.name).iterdir()))
    def test_card_backload_refuses_detached_or_changed_task_even_with_old_layer_resource(self):
        r=self.b.rows[1]
        layer={'id':'l','name':'保留名','resource':r['resource']}
        self.b.project=lambda pid:{'layers':[layer]}
        calls=[]
        self.b.download_layer=lambda *args:calls.append(args)
        # Simulate a source edit detaching a result while the resource on
        # the Layer record itself is still the same as the clicked version.
        r['output_layer_id']=None
        args=[self.b.origin,'p','l',self.tmp.name,'a','b'*64,None,False,'v']
        with self.assertRaisesRegex(DesktopError,'编辑或重绑'):self.h.call('FetchResults',*args)
        self.assertFalse(calls)
    def test_production_xaml_routes_and_action_bindings(self):
        base=TOOLBOX.parent/'addin';doc=ET.parse(base/'AssistantView.xaml')
        w={'w':'http://schemas.microsoft.com/winfx/2006/xaml/presentation'}
        self.assertEqual([tab.get('Header') for tab in doc.findall('.//w:TabItem',w)],['助手','成果','联动'])
        names={el.get('{http://schemas.microsoft.com/winfx/2006/xaml}Name'):el for el in doc.iter()}
        self.assertEqual(names['CardDetails'].get('Visibility'),'Collapsed')
        for k in ('PreviewButton','SaveAssetButton','LoadCardButton'):self.assertEqual(names[k].get('Visibility'),'Collapsed')
        for k in ('ShareContext','FollowResults'):self.assertEqual(names[k].get('IsChecked'),'False')
        ui=(base/'ResultCards.cs').read_text();self.assertIn('ReferenceEquals(e.OriginalSource,Tabs)',ui)
        self.assertIn('request!=catalogRequest||!Current(t)',ui);self.assertIn('ReadOne(t.Pid,row.TaskId',ui)
        self.assertIn('workspace=tasks&project=',ui);self.assertNotIn('Process.Start',ui)
        self.assertIn('GPWithToken(t.Token,"FetchResults",t.Origin,t.Pid,row.Id,path,row.ResourceId,row.Version,key,focus)',(base/'AssistantView.xaml.cs').read_text())


@unittest.skipUnless(URL and FIXTURE,'requires real disposable seeded local Web/GIS service')
class ProUiLive(unittest.TestCase):
    def test_read_metrics_and_download_real_preview_pdf(self):
        from PIL import Image
        fixture=json.loads(Path(FIXTURE).read_text());pid=fixture['project_id'];map_id=fixture['tasks']['map'];aid=fixture['resources']['map']
        h=Pyt();h.call('InspectAssistantResults',URL,pid,'全部任务')
        text='\n'.join(h.messages)
        for label in ('专题图','栅格','统计报告','矢量'):self.assertIn(label,text)
        for task_id in fixture['tasks'].values():self.assertIn(task_id,text)
        for report in ('要素数','统计记录','制图预检提示'):self.assertIn(report,text)
        print('tool 10 with real service: vector/report/raster/map, IDs and scalar metrics; no GIS write')
        with tempfile.TemporaryDirectory() as root:
            for variant in ('PNG 预览','版式原件'):
                f=Path(h.call('SaveMapResult',URL,pid,map_id,aid,variant,root))
                b=f.read_bytes()
                if variant=='PNG 预览':
                    with Image.open(io.BytesIO(b)) as im:
                        im.load();w,height=im.size;self.assertGreater(w*height,100);print('tool 11: real',im.format,im.size,len(b),'bytes')
                else:self.assertTrue(b.startswith(b'%PDF-'));print('tool 11: real PDF',len(b),'bytes')
            with self.assertRaises(DesktopError):
                h.call('SaveMapResult',URL,fixture['foreign_project_id'],map_id,aid,'PNG 预览',root)
        empty=Pyt();empty.call('InspectAssistantResults',URL,fixture['foreign_project_id'],'全部任务');self.assertIn('没有独立分析任务','\n'.join(empty.messages))
        print('cross-project access refused; empty project has no results')

    def test_card_pinned_geotiff_entry_point(self):
        import rasterio
        fx=json.loads(Path(FIXTURE).read_text());pid=fx['project_id'];tid=fx['tasks']['raster']
        r=Client(URL).api('GET','/v1/projects/'+pid+'/assistant-results/'+tid)['result']
        layer_id=r['output_layer_id'];ref=r['resource']
        self.assertIsNotNone(layer_id);self.assertEqual(ref['kind'],'artifact')
        h=Pyt();layers=[]
        def add(path):
            obj=types.SimpleNamespace(dataSource=path,name='',supports=lambda key:key=='DATASOURCE')
            layers.append(obj);return obj
        project=types.SimpleNamespace(filePath='C:/qa/pro.aprx',activeView=None,activeMap=types.SimpleNamespace(
            URI='map',listLayers=lambda:layers,addDataFromPath=add))
        h.arc.mp=types.SimpleNamespace(ArcGISProject=lambda name:project)
        key=hashlib.sha256(('C:\\qa\\pro.aprx'+'\nmap').encode()).hexdigest()
        with tempfile.TemporaryDirectory() as out:
            args=[URL,pid,layer_id,out,ref['id'],ref['version'],key,False,tid]
            h.call('FetchResults',*args);h.call('FetchResults',*args)
            self.assertEqual(len(layers),1)
            with rasterio.open(layers[0].dataSource) as ds:
                self.assertTrue(ds.crs and ds.width>0 and ds.height>0)
                print('task-pinned GP load: actual TIFF',ds.crs,ds.width,ds.height,'; only ArcPy map add simulated')
            with self.assertRaises(DesktopError):h.call('FetchResults',*(args[:8]+[fx['tasks']['report']]))
            self.assertEqual(len(layers),1)

    def test_new_tools_from_actual_packaged_zip_in_isolated_python(self):
        # No working-copy sys.path: loads the bundled thin client, not the one
        # imported above for the source tests. Does not create a Pro DLL.
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);root=TOOLBOX.parents[2]
            subprocess.run([sys.executable,str(root/'integrations/desktop/pack.py'),'--output',str(out)],check=True,capture_output=True)
            filename=next(out.glob('geospace-arcgis-pro-*.zip'))
            with zipfile.ZipFile(filename) as z:
                self.assertIsNone(z.testzip());z.extractall(out)
            code="""
import json,runpy,sys,types
from pathlib import Path
class Param:
    def __init__(self,**attributes):self.value=None;self.filter=types.SimpleNamespace(list=[])
    @property
    def valueAsText(self):return str(self.value) if self.value is not None else None
arc=types.SimpleNamespace(Parameter=Param,env=types.SimpleNamespace(isCancelled=False),AddMessage=print)
sys.modules['arcpy']=arc
pyt,url,seed,root=sys.argv[1:]
mod=runpy.run_path(pyt);import geospace_desktop
assert Path(geospace_desktop.__file__).resolve().parent.parent==Path(pyt).parent.resolve()
fx=json.loads(Path(seed).read_text())
def call(name,*v):
    t=mod[name]();p=t.getParameterInfo()
    for a,b in zip(p,v):a.value=b
    t.execute(p,None);return p[-1].value
call('InspectAssistantResults',url,fx['project_id'],'全部任务')
f=Path(call('SaveMapResult',url,fx['project_id'],fx['tasks']['map'],fx['resources']['map'],'PNG 预览',root))
assert f.is_file() and f.read_bytes()[:8]==bytes.fromhex('89504e470d0a1a0a')
print('PACKAGED ZIP OK',f.stat().st_size)
"""
            r=subprocess.run([sys.executable,'-I','-c',code,str(out/'geospace-pro/GeoSpace.pyt'),URL,FIXTURE,str(out)],check=True,capture_output=True,text=True)
            self.assertIn('PACKAGED ZIP OK',r.stdout);self.assertIn('专题图',r.stdout);print(r.stdout.splitlines()[-1])

if __name__=='__main__':unittest.main()
