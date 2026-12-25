import base64,sys,tempfile,unittest,json
from unittest.mock import patch
from copy import deepcopy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from geospace_desktop import Client,DesktopError

class ClientTests(unittest.TestCase):
    def test_loopback_only_no_remote_paths(self):
        for origin in ['https://example.com','http://localhost:18780','http://user@127.0.0.1:18780','http://127.0.0.1:18780/path']:
            with self.subTest(origin=origin),self.assertRaises(DesktopError):Client(origin)
    def test_chunk_upload_preserves_bytes_and_registers_only_final_resource(self):
        calls=[];parts=[];client=Client()
        def api(method,path,body=None):
            calls.append((method,path))
            if path=='/v1/files/uploads':return {'id':'u','chunk_size':4}
            if path.endswith('/chunks'):
                self.assertEqual(body['offset'],sum(map(len,parts)));parts.append(base64.b64decode(body['content_base64']));return {'offset':sum(map(len,parts))}
            if path.endswith('/finalize'):return {'resource':{'kind':'raster','id':'r','version':'sha256:test'}}
            self.assertEqual(path,'/v1/projects/p/layers');self.assertEqual(body['resource']['id'],'r');return {'id':'layer'}
        client.api=api
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'x.tif';path.write_bytes(b'II'+bytes([42,0])+b'123456789');self.assertEqual(client.import_file('p',path)['id'],'layer');self.assertEqual(b''.join(parts),path.read_bytes())
        self.assertEqual(calls[-2:],[('POST','/v1/files/uploads/u/finalize'),('POST','/v1/projects/p/layers')])
    def test_failed_chunk_cancels_upload_and_never_registers_layer(self):
        client=Client();calls=[]
        def api(method,path,body=None):
            calls.append((method,path))
            if path=='/v1/files/uploads':return {'id':'u','chunk_size':4}
            if path.endswith('/chunks'):raise DesktopError('failed chunk')
            return {}
        client.api=api
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'x.tif';path.write_bytes(b'12345678')
            with self.assertRaises(DesktopError):client.import_file('p',path)
        self.assertEqual(calls[-1],('DELETE','/v1/files/uploads/u'));self.assertFalse(any(path.endswith('/layers') for _,path in calls))
    def test_model_link_contains_project_and_review_panel(self):
        self.assertEqual(Client().link('p','model'),'http://127.0.0.1:18780/?project_id=p&panel=model')

class DesktopInteropTests(unittest.TestCase):
    def setUp(self):
        self.client=Client()
        self.ref={'kind':'dataset','id':'d','version':'sha256:'+'a'*64}
        self.artifact={'kind':'artifact','id':'a','version':'b'*64}
        self.refs={'input':self.ref}
        self.layer={'id':'layer','name':'output','resource':self.artifact}
        self.saved={'id':'m','project_id':'p','revision':2,'graph':{'nodes':[
            {'id':'input','kind':'input','layer_id':'source'},
            {'id':'buf','kind':'tool','tool_id':'vector.buffer'},
            {'id':'out','kind':'output'}],'edges':[{'source':'input','target':'buf','target_port':'source'}]}}
    def test_native_receipt_uses_server_compiler_and_rejects_fixed_inputs(self):
        calls=[]
        def api(method,path,body=None):
            calls.append((method,path,body))
            if path.endswith('/models/m'):return self.saved
            if path.endswith('/models/validate'):
                self.assertEqual(body,self.saved['graph'])
                return {'valid':True,'resolved_inputs':self.refs}
            self.fail(path)
        self.client.api=api
        self.assertEqual(self.client.model_input_bindings('p','m',2),self.refs)
        original=deepcopy(self.refs)
        self.refs['fixed:buf:source:d']=self.ref
        self.assertEqual(self.client.model_input_bindings('p','m',2),original)
        self.refs['fixed:buf:other:d']=self.ref
        with self.assertRaises(DesktopError):self.client.model_input_bindings('p','m',2)
        self.saved['graph']['nodes'][1]['tool_id']='python.run'
        with self.assertRaises(DesktopError):self.client.model_input_bindings('p','m',2)
    def test_native_review_allows_only_registered_qgis_buffer_alternative(self):
        def api(method,path,body=None):
            if method=='GET':return self.saved
            self.assertEqual(body,{'graph':self.saved['graph'],'probe_engines':True})
            return {'valid':True,'resolved_inputs':self.refs}
        self.client.api=api
        self.saved['graph']['nodes'][1]['implementation_id']='qgis'
        self.assertEqual(self.client.model_input_bindings('p','m',2),self.refs)
        self.saved['graph']['nodes'][1]['tool_id']='vector.intersection'
        with self.assertRaises(DesktopError):self.client.model_input_bindings('p','m',2)
        self.saved['graph']['nodes'][1]['tool_id']='qgis.run'
        with self.assertRaises(DesktopError):self.client.model_input_bindings('p','m',2)

    def run_record(self,status):
        return {'id':'run','project_id':'p','model_id':'m','revision':2,'status':status,'graph':self.saved['graph'],'resolved_inputs':self.refs,
                'outputs':[{'node_id':'out','kind':'vector','layer_id':'layer','artifact_id':'a'}]}
    def test_run_requires_review_posts_exact_bindings_and_waits_for_success(self):
        calls=[];updates=[]
        self.client.model_input_bindings=lambda *unused:self.refs
        def api(method,path,body=None):
            calls.append((method,path,body))
            if method=='POST':return self.run_record('running')
            return self.run_record('succeeded')
        self.client.api=api
        with self.assertRaises(DesktopError):self.client.run_saved_model('p','m',2)
        self.assertEqual(calls,[])
        stale=deepcopy(self.refs);stale['input']['version']='c'*64
        with self.assertRaises(DesktopError):self.client.run_saved_model('p','m',2,expected_inputs=stale)
        self.assertEqual(calls,[])
        with patch('time.sleep'):
            run=self.client.run_saved_model('p','m',2,expected_inputs=self.refs,on_update=lambda r:updates.append(r['status']))
        self.assertEqual(run['status'],'succeeded')
        self.assertEqual(updates,['running','succeeded'])
        self.assertEqual(calls[0][2]['expected_inputs'],self.refs)
        self.assertTrue(calls[1][1].endswith('/model-runs/run'))
    def test_run_cancel_and_no_submit_when_cancelled(self):
        calls=[];self.client.model_input_bindings=lambda *unused:self.refs
        def api(method,path,body=None):
            calls.append((method,path))
            return self.run_record('running')
        self.client.api=api
        with self.assertRaises(DesktopError):self.client.run_saved_model('p','m',2,expected_inputs=self.refs,cancelled=lambda:True)
        self.assertEqual(calls,[])
        with self.assertRaisesRegex(DesktopError,'取消模型'):
            self.client.run_saved_model('p','m',2,expected_inputs=self.refs,cancelled=lambda:bool(calls))
        self.assertEqual(calls[-1],('POST','/v1/projects/p/model-runs/run/cancel'))
    def test_result_requires_exact_successful_output_and_binding(self):
        self.client.project=lambda p:{'layers':[self.layer]}
        self.assertEqual(self.client.result_layer('p',self.run_record('succeeded'),'out'),self.layer)
        for run in [self.run_record('running'),{**self.run_record('succeeded'),'project_id':'other'}]:
            with self.assertRaises(DesktopError):self.client.result_layer('p',run,'out')
        self.layer['resource']['id']='swapped'
        with self.assertRaises(DesktopError):self.client.result_layer('p',self.run_record('succeeded'),'out')
    def test_vector_download_checks_reference_both_before_and_after(self):
        geo={'type':'FeatureCollection','features':[]}
        self.client.project=lambda p:{'layers':[deepcopy(self.layer)]}
        self.client.api=lambda *args:{'kind':'vector','resource':deepcopy(self.artifact),'geojson':geo}
        with tempfile.TemporaryDirectory() as tmp:
            path=self.client.download_layer('p',self.layer,tmp)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')),geo)
            self.client.api=lambda *args:{'kind':'vector','resource':{**self.artifact,'version':'c'*64},'geojson':geo}
            with self.assertRaises(DesktopError):self.client.download_layer('p',self.layer,tmp)
            self.assertEqual(list(Path(tmp).glob('*.part')),[])
            count=[0]
            def project(_):
                count[0]+=1
                ref=self.artifact if count[0]==1 else {**self.artifact,'id':'changed'}
                return {'layers':[{**self.layer,'resource':ref}]}
            self.client.project=project
            self.client.api=lambda *args:{'kind':'vector','resource':deepcopy(self.artifact),'geojson':geo}
            with self.assertRaises(DesktopError):self.client.download_layer('p',self.layer,tmp)
            self.assertEqual(list(Path(tmp).glob('*.part')),[])
            self.assertEqual(path.read_text(encoding='utf-8'),json.dumps(geo,ensure_ascii=False))
    def test_shared_api_is_project_scoped_and_never_sends_source_data_implicitly(self):
        calls=[]
        def api(method,path,body=None):
            calls.append((method,path,body));return {'layers':[], 'sessions':[]}
        self.client.api=api
        self.client.publish_desktop_context('p','s',{'host':'qgis','sequence':1})
        self.client.close_desktop_session('p','s');self.client.desktop_sessions('p');self.client.completed_outputs('p')
        self.assertEqual([x[:2] for x in calls],[('POST','/v1/projects/p/desktop-sessions/s'),('POST','/v1/projects/p/desktop-sessions/s/close'),('GET','/v1/projects/p/desktop-sessions'),('GET','/v1/projects/p/desktop-completed-outputs')])
        with self.assertRaises(DesktopError):self.client.desktop_sessions('../x')

    def test_map_link_is_separate_from_project_writes(self):
        calls=[]
        def api(method,path,body=None):
            calls.append((method,path,body));return {'links':[]}
        self.client.api=api
        payload={'host':'qgis','sequence':1,'kind':'viewport','view':{'crs':'EPSG:32650','extent':[1,2,3,4]}}
        self.client.publish_map_link('p','session',payload)
        self.client.map_links('p')
        self.client.close_map_link('p','session')
        self.assertEqual(calls,[('POST','/v1/projects/p/map-links/session',payload),('GET','/v1/projects/p/map-links',None),('POST','/v1/projects/p/map-links/session/close',{})])
        with self.assertRaises(DesktopError):self.client.map_links('../outside')

if __name__=='__main__':unittest.main()
