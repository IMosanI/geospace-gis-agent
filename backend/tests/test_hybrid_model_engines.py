"""Node-engine contracts and an optional real, loopback HTTP/QGIS geometric oracle."""
import json
import math
import os
from pathlib import Path
import platform
import shutil
import socket
import sqlite3
from types import SimpleNamespace
import subprocess
import sys
import time

import httpx
import pytest
from pyproj import Transformer
from shapely.geometry import Polygon

from app.model_builder.models import EnginePlan, ModelGraph, ModelRun, ModelStep, ModelValidate
from app.model_builder.engine_plan import review, probe_native, observe
from app.providers import qgis
from app.registry import ToolError, get_registration

ROOT = Path(__file__).resolve().parents[2]


def test_preflight_only_probes_selected_native_once_and_reports_absent_algorithm(monkeypatch):
    from app.model_builder.models import ToolNode
    from app.browser_tasks import engine_for
    node = ToolNode(kind='tool', id='buf', implementation_id='qgis', tool_id='vector.buffer')
    reg = get_registration(node.tool_id)
    light = review(node, reg, 'qgis', None)
    assert light['availability'] == 'configured' and light['engine_version'] is None
    calls = []
    def catalog():
        calls.append(1)
        return {'version':'runtime-test', 'algorithms':[{'id':'native:buffer'}]}
    monkeypatch.setattr(qgis, 'catalog', catalog)
    probes = {}
    for _ in range(2):
        verified = dict(light)
        probe_native(verified, probes)
        assert EnginePlan(**verified).version_source == 'qgis_catalog'
        assert verified['availability'] == 'runtime_checked' and verified['engine_version'] == 'runtime-test'
    assert len(calls) == 1 and light['engine_version'] is None
    monkeypatch.setattr(qgis, 'catalog', lambda:{'version':'something', 'algorithms':[]})
    with pytest.raises(ToolError, match='native:buffer'):
        probe_native(dict(light), {})
    py = review(node.model_copy(update={'implementation_id': None}), reg, 'python', None)
    assert py['engine_version'] == platform.python_version() and py['selection'] == 'default'
    from app.browser_tasks import CONTRACTS
    contract = next(c for c in CONTRACTS if 'vector.query' in c['tools'])
    bn = node.model_copy(update={'tool_id':'vector.query','implementation_id':contract['id']})
    web = review(bn, get_registration(bn.tool_id), contract['id'], engine_for(bn.tool_id, bn.implementation_id))
    assert web['version_source'] == 'browser_contract' and web['availability'] == 'workbench_required'


def test_unprobed_arcpy_and_legacy_review_do_not_claim_runtime(monkeypatch):
    from app.model_builder.models import ToolNode
    from app.arcpy_engine import bridge
    n = ToolNode(kind='tool', id='b', tool_id='vector.buffer', implementation_id='arcpy')
    p = review(n, get_registration(n.tool_id), 'arcpy', None)
    assert p['availability'] == 'configured' and p['engine_version'] is None
    monkeypatch.setattr(bridge, 'probe', lambda: (_ for _ in ()).throw(ToolError('license offline')))
    with pytest.raises(ToolError, match='license offline'):
        probe_native(p, {})
    assert p['engine_version'] is None
    graph = ModelGraph(name='old')
    assert ModelValidate(graph=graph).probe_engines is False
    old = ModelRun.model_validate({
        'id':'old', 'project_id':'p', 'model_id':'m', 'revision':1, 'status':'succeeded',
        'created_at':'2025-01-01T00:00:00Z', 'updated_at':'2025-01-01T00:00:00Z',
        'graph':graph, 'order':[], 'tool_versions':{}, 'resolved_inputs':{}, 'tool_inputs':{},
        'steps':[{'id':'b','kind':'tool','status':'succeeded'}],
    })
    assert not old.engine_plan and old.steps[0].execution is None


@pytest.mark.parametrize('requested,executed,metadata,source,version,mode', [
    ('browser-jsts','python',{'engine_version':'3.12.example','execution':{'engine_version':'wrong-contract'}},
      'worker_interpreter','3.12.example','published'),
    ('browser-jsts','browser-jsts',{'engine_version':'irrelevant','execution':{'engine_version':'contract-1'}},
      'browser_contract','contract-1','published'),
    ('qgis','qgis',{'algorithm_id':'native:buffer','empty_input':True},None,None,'empty_shortcut'),
    ('arcpy','arcpy',{'empty_source':True},None,None,'empty_shortcut'),
    ('arcpy','arcpy',{'arcpy':{'version':'reported-only'}},'arcpy_result','reported-only','published'),
])
def test_receipt_uses_bound_publication_not_requested_engine(requested,executed,metadata,source,version,mode):
    # Semantics/format contract only; an ArcPy fixture is not licensed execution.
    c=sqlite3.connect(':memory:')
    try:
        c.executescript('CREATE TABLE artifacts (id TEXT,body TEXT); CREATE TABLE runs(id TEXT,record TEXT,artifact_id TEXT);')
        c.execute('INSERT INTO artifacts VALUES (?,?)',('a',json.dumps({'metadata':metadata})))
        c.execute('INSERT INTO runs VALUES (?,?,?)',('r',json.dumps({'implementation_id':executed,'tool_version':'t1'}),'a'))
        task=SimpleNamespace(status='succeeded',run_id='r',artifact_id='wrong',
                             request=SimpleNamespace(implementation_id=requested,tool_id='vector.buffer'))
        step=ModelStep(kind='tool',id='tool')
        observe(c,step,task)
        assert step.execution is None
        task.artifact_id='a'
        observe(c,step,task)
        receipt=step.execution
        assert receipt.implementation_id==executed and receipt.version_source==source
        assert receipt.engine_version==version and receipt.mode==mode
        assert receipt.algorithm_id is None and receipt.tool_version=='t1'
    finally:
        c.close()


def _graph(stations, region, buffer_engine):
    return {'name':'Hybrid station coverage', 'nodes':[
        {'id':'stations', 'kind':'input','layer_id':stations},
        {'id':'region', 'kind':'input','layer_id':region},
        {'id':'selected', 'kind':'tool','tool_id':'vector.query',
         'parameters':{'field':'active','operator':'eq','value':True}},
        {'id':'buffer', 'kind':'tool','tool_id':'vector.buffer','implementation_id':buffer_engine,
         'parameters':{'distance':100,'unit':'m','dissolve':False}},
        {'id':'clip','kind':'tool','tool_id':'vector.intersection','implementation_id':'python'},
        {'id':'out','kind':'output','label':'Study area coverage'}],
        'edges':[{'id':f'e{i}','source':a,'target':b,'target_port':p} for i,(a,b,p) in enumerate([
           ('stations','selected','source'),('selected','buffer','source'),('buffer','clip','left'),
           ('region','clip','right'),('clip','out','source')])]}


def _fixture_layers(call, root):
    to_wgs = Transformer.from_crs(32650,4326,always_xy=True)
    def xy(x, y):
        return list(to_wgs.transform(405000+x,3230000+y))
    points = [{'type':'Feature','id':name, 'properties':{'station':name,'active':active},
               'geometry':{'type':'Point','coordinates':xy(x,0)}}
              for name,x,active in [('A',0,True),('B',450,True),('C',650,False)]]
    polygon = [{'type':'Feature','properties':{'region':'study'},'geometry':{
        'type':'Polygon','coordinates':[[xy(x,y) for x,y in [(0,-300),(750,-300),(750,300),(0,300),(0,-300)]]]}}]
    layers, refs = {}, {}
    for name, features in [('stations',points), ('region',polygon)]:
        ds = call('POST','/v1/datasets',{'name':name,'geojson':{'type':'FeatureCollection','features':features}})
        refs[name] = {'kind':'dataset','id':ds['id'],'version':ds['version']}
        p = call('POST',root+'/layers',{'name':name,'resource':refs[name]})
        layers[name] = next(layer['id'] for layer in p['layers'] if layer['name']==name)
    return layers, refs


def _port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


@pytest.mark.skipif(os.environ.get('GEOSPACE_TEST_HYBRID_QGIS') != '1',
                    reason='opt-in: installed qgis_process + Node web gateway + real service workers')
def test_mixed_native_chain_via_real_web_gateway(tmp_path):
    """Real Node proxy → isolated FastAPI service → leased workers → native QGIS. No mocks."""
    qgis_path = os.environ.get('GEOSPACE_QGIS_EXECUTABLE') or shutil.which('qgis_process')
    assert qgis_path and Path(qgis_path).is_file(), 'set GEOSPACE_QGIS_EXECUTABLE'
    assert shutil.which('node'), 'the standalone gateway needs Node'
    gis_port, web_port = _port(), _port()
    while web_port == gis_port:
        web_port = _port()
    url = f'http://127.0.0.1:{gis_port}'
    web = f'http://127.0.0.1:{web_port}'
    env = {**os.environ, 'PYTHONPATH':str(ROOT/'backend'), 'GEOSPACE_STATE_DIR':str(tmp_path/'gis'),
           'QT_QPA_PLATFORM':'offscreen','GEOSPACE_QGIS_EXECUTABLE':str(qgis_path),
           'GEOSPACE_BACKEND_URL':url, 'GEOSPACE_HOME':str(tmp_path/'web'),
           'GEOSPACE_PORT':str(web_port), 'GEOSPACE_HOST':'127.0.0.1', 'GEOSPACE_ACCESS_TOKEN':''}
    processes = []
    with (tmp_path/'services.log').open('w+') as log, httpx.Client(timeout=65,trust_env=False) as http:
        try:
            for cmd in ([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(gis_port)],
                        [shutil.which('node'),'apps/geospace-web/scripts/start.mjs']):
                processes.append(subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT))
            for _ in range(120):
                try:
                    if http.get(url+'/health').json()['status']=='ok' and http.get(web+'/api/geospace/status').json().get('state')=='ready':
                        break
                except (httpx.TransportError,ValueError,KeyError):
                    pass
                assert all(p.poll() is None for p in processes), (tmp_path/'services.log').read_text()[-1000:]
                time.sleep(.25)
            else:
                pytest.fail('isolated services not ready: '+(tmp_path/'services.log').read_text()[-1000:])
            def call(method, path, body=None):
                packet={'method':method,'path':path}
                if body is not None:
                    packet['body']=body
                r=http.post(web+'/api/geospace/request',json=packet)
                assert r.is_success, (method,path,r.text[:1000])
                response=r.json()
                assert 200<=response['status']<300, (method,path,response)
                return response['data']
            project=call('POST','/v1/projects',{'name':'Synthetic hybrid oracle'})
            root='/v1/projects/'+project['id']
            layers,refs=_fixture_layers(call,root)
            geometries={}; traces={}
            for provider in ('qgis','python'):
                graph=_graph(layers['stations'], layers['region'], provider)
                valid=call('POST',root+'/models/validate',{'graph':graph,'probe_engines':True})
                assert valid['valid'], valid.get('issues')
                reviewed=valid['engine_plan']
                assert [reviewed[n]['implementation_id'] for n in ('selected','buffer','clip')]==['python',provider,'python']
                if provider=='qgis':
                    assert reviewed['buffer']['availability']=='runtime_checked' and reviewed['buffer']['version_source']=='qgis_catalog'
                model=call('POST',root+'/models',{'graph':graph})
                submitted=call('POST',root+'/model-runs',{'model_id':model['id'],'revision':model['revision'],
                               'request_key':'hybrid-'+provider,'expected_inputs':refs})
                path=root+'/model-runs/'+submitted['id']
                for _ in range(250):
                    run=call('GET',path)
                    if run['status'] not in ('queued','running','cancelling'):
                        break
                    time.sleep(.15)
                assert run['status']=='succeeded',run
                assert len(run['outputs'])==1
                assert all(run['resolved_inputs'][k]==v for k,v in refs.items())
                receipts={s['id']:s['execution'] for s in run['steps'] if s['kind']=='tool'}
                for id,receipt in receipts.items():
                    assert receipt['engine_version'] and receipt['implementation_id']==reviewed[id]['implementation_id']
                    assert receipt['tool_version']==reviewed[id]['tool_version']==run['tool_versions'][id]
                    assert receipt['location']=='gis-service'
                    assert receipt['version_source']==('qgis_result' if id=='buffer' and provider=='qgis' else 'worker_interpreter')
                if provider=='qgis':
                    assert receipts['buffer']['algorithm_id']=='native:buffer'
                    assert receipts['buffer']['engine_version']==reviewed['buffer']['engine_version']
                buffer=call('GET','/v1/artifacts/'+receipts['buffer']['artifact_id'])
                assert buffer['metadata']['calculation_crs']=='EPSG:32650' and len(buffer['features'])==2
                assert receipts['clip']['artifact_id']==run['outputs'][0]['artifact_id']
                art=call('GET','/v1/artifacts/'+run['outputs'][0]['artifact_id'])
                assert len(art['features'])==2
                to_metric=Transformer.from_crs(4326,32650,always_xy=True)
                def metric_polygon(feature):
                    assert feature['geometry']['type']=='Polygon'
                    rings=[[to_metric.transform(*coord[:2]) for coord in ring] for ring in feature['geometry']['coordinates']]
                    return Polygon(rings[0],rings[1:])
                geoms={f['properties']['station']:metric_polygon(f) for f in art['features']}
                assert {f['id'] for f in art['features']}==set(geoms)=={'A','B'}
                assert all(g.is_valid and g.geom_type=='Polygon' for g in geoms.values())
                for id,fraction in [('A',.5),('B',1)]:
                    assert geoms[id].area==pytest.approx(fraction*math.pi*100**2,rel=.001)
                geometries[provider]=geoms
                traces[provider]={id:{k:r[k] for k in ('implementation_id','tool_version','engine_version','version_source','algorithm_id')}
                                  for id,r in receipts.items()}
                assert call('GET',path)['steps']==run['steps']
            differences={k:{'area_diff_m2':abs(g.area-geometries['python'][k].area),
                         'hausdorff_m':g.hausdorff_distance(geometries['python'][k])} for k,g in geometries['qgis'].items()}
            assert all(v['area_diff_m2']<=1 and v['hausdorff_m']<=.1 for v in differences.values())
            print(json.dumps({'gateway':'loopback','areas_m2':{k:g.area for k,g in geometries['qgis'].items()},
                              'differences':differences,'engine_receipts':traces},ensure_ascii=False))
        finally:
            for p in reversed(processes):
                if p.poll() is None:
                    p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill();p.wait(timeout=5)
