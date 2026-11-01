import base64,sys,tempfile,unittest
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

if __name__=='__main__':unittest.main()
