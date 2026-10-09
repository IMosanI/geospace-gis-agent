"""Readonly SQL, connection ownership, secret separation and task lease tests."""
import json,threading,time
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import pytest,psycopg
from fastapi.testclient import TestClient
from app.main import app
from app import workspace_api
from app.registry import ToolError,dispatch,get_registration
from app.database.models import DatabaseConnect,ConnectionInput
from app.database.sql_policy import readonly,where_expression
from app.database.manager import DatabaseManager,manager_for,public_scalar,bounded
from app.database import storage
from app.database.broker import DatabaseBroker
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate,TaskCreate
from app.task_runtime import TaskRunner
from app.store import Store

@pytest.mark.parametrize('statement',[
 'SELECT * FROM public.points','SELECT name, ST_AsGeoJSON(geom) AS geometry FROM points WHERE population > 5',
 'SELECT COUNT(*) AS count, AVG(value) AS average FROM points','SELECT value::integer FROM points',
 'WITH source AS (SELECT * FROM points) SELECT * FROM source', 'SELECT 1 UNION SELECT 2',
 "SELECT name FROM points WHERE name ILIKE 'abc%'",'SELECT ST_DWithin(geom, ST_SetSRID(ST_MakePoint(0,0),4326),5) FROM points',
])
def test_readonly_select_policy_accepts_supported_queries(statement):assert readonly(statement)

@pytest.mark.parametrize('statement',[
 'DELETE FROM points','SELECT 1; SELECT 2','SELECT * INTO saved FROM points','SELECT * FROM points FOR UPDATE',
 'WITH x AS (DELETE FROM points RETURNING *) SELECT * FROM x','SELECT pg_read_file(\'/etc/passwd\')',
 "SELECT dblink('a','b')",'SELECT pg_sleep(1)','SELECT nextval(\'ids\')','SELECT evil.st_buffer(geom, 3) FROM points',
 'SELECT x::regclass FROM points','SELECT x::mytype FROM points','SELECT x::public.mytype FROM points',
 'SELECT * FROM pg_catalog.pg_authid','SELECT * FROM information_schema.tables','SELECT * FROM pg_tables',
 'COPY points TO STDOUT','SELECT my_function()','SELECT * FROM db.public.points',
])
def test_readonly_select_policy_rejects_write_catalog_code_or_unapproved_function(statement):
 with pytest.raises(ToolError):readonly(statement)

@pytest.mark.parametrize('statement',['value > 5 ORDER BY value','value > 5 LIMIT 1','EXISTS (SELECT 1 FROM other)','value=1; DELETE FROM points','value=1 GROUP BY value','value > 5 HAVING false','value > 5 WINDOW custom_window AS (ORDER BY value)'])
def test_export_where_is_a_condition_only(statement):
 with pytest.raises(ToolError):where_expression(statement,'public','points')

def test_export_where_preserves_quoted_literals():
 assert "O''Brien" in where_expression("name = 'O''Brien'",'public','points')

def test_numeric_identifiers_are_preserved_without_web_rounding():
 from decimal import Decimal
 assert public_scalar(2**62)==str(2**62)
 assert public_scalar(Decimal('0.1234567890123456789012345'))=='0.1234567890123456789012345'
 assert public_scalar(Decimal('12.25'))==12.25
 with pytest.raises(ToolError):bounded({'value':'x'*(2*1024*1024)})

@pytest.fixture
def workspace(isolated_store):return WorkspaceStore(isolated_store)

@pytest.fixture
def record(workspace):
 project=workspace.create_project(ProjectCreate(name='Database unit fixture'))
 saved={'id':'unit-connection','project_id':project.id,'version':'public-config-version','name':'Unit','host':'127.0.0.1','port':5432,'dbname':'fixture','user':'readonly','sslmode':'disable'}
 storage.put(workspace.store,saved)
 return project,saved

@pytest.fixture
def api(monkeypatch):
 monkeypatch.setattr(workspace_api,'runner_for',lambda store:SimpleNamespace(repository=WorkspaceStore(store)))
 with TestClient(app) as client:yield client

def test_connection_is_project_owned_not_a_map_layer(workspace,record):
 project,saved=record;other=workspace.create_project(ProjectCreate(name='Other'))
 request=TaskCreate(request_key='db-scope',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}})
 assert workspace.create_task(project.id,request).status=='queued'
 with pytest.raises(ToolError,match='belong'):workspace.create_task(other.id,request)
 context=workspace.project_context(project.id)
 assert context['connections'][0]['connected'] is False and context['layers']==[]

def test_tasks_and_legacy_run_never_accept_password(workspace,record,api):
 project,saved=record
 response=api.post('/v1/projects/'+project.id+'/tasks',json={'request_key':'no-secret','tool_id':'db.query','input':{'connection':{'kind':'connection','id':saved['id']},'sql':'SELECT 1','password':'synthetic-only-secret'}})
 assert response.status_code==422 and 'synthetic-only-secret' not in response.text
 assert not workspace.list_tasks(project.id)
 response=api.post('/v1/runs',json={'tool_id':'db.status','input':{'connection':{'kind':'connection','id':saved['id']}}})
 assert response.status_code==422 and 'project task API' in response.text
 assert not workspace.store.list_runs()

def test_connection_validation_does_not_echo_secret(api,workspace):
 project=workspace.create_project(ProjectCreate(name='Secret validation'))
 payload={'name':'test','host':'localhost','port':'bad','dbname':'fixture','user':'readonly','password':'synthetic-secret-never-echoed','sslmode':'disable'}
 response=api.post('/v1/projects/'+project.id+'/connections',json=payload)
 assert response.status_code==422 and 'synthetic-secret-never-echoed' not in response.text

def test_wrong_database_host_is_rejected_before_network(isolated_store,monkeypatch):
 monkeypatch.setattr(psycopg,'connect',lambda **kw:pytest.fail('must not connect'))
 with pytest.raises(ToolError,match='not allowed'):DatabaseManager().connect(isolated_store,'p',DatabaseConnect(name='t',host='not-allowed.invalid',dbname='db',user='u',password='synthetic'))

def test_connection_error_is_sanitized(isolated_store,monkeypatch):
 def fail(**kwargs):raise psycopg.OperationalError('synthetic-secret-dsn')
 monkeypatch.setattr(psycopg,'connect',fail)
 with pytest.raises(ToolError) as caught:DatabaseManager().connect(isolated_store,'p',DatabaseConnect(name='t',dbname='db',user='u',password='synthetic-secret-dsn'))
 assert 'synthetic-secret-dsn' not in str(caught.value)

def test_restart_requires_reconnection_but_keeps_metadata(workspace,record):
 project,saved=record;manager=manager_for(workspace.store);manager._credentials[saved['id']]={'password':'synthetic'}
 reopened=Store(workspace.store.path,recover_workflows=False)
 assert storage.get(reopened,saved['id'],project.id)['version']==saved['version']
 assert not manager_for(reopened).connected(saved['id'])
 assert 'password' not in workspace.project_context(project.id)['connections'][0]
 with pytest.raises(ToolError,match='expired'):manager_for(reopened).credentials(saved['id'])

def test_reconnect_cannot_change_project(workspace,record):
 project,saved=record;other=workspace.create_project(ProjectCreate(name='other'))
 with pytest.raises(ToolError):storage.put(workspace.store,{**saved,'project_id':other.id},replace=True)
 assert storage.get(workspace.store,saved['id'])['project_id']==project.id

def test_connection_limit_is_atomic(workspace,record):
 project,saved=record
 for i in range(15):storage.put(workspace.store,{**saved,'id':'extra-'+str(i)})
 with pytest.raises(ToolError,match='16'):storage.put(workspace.store,{**saved,'id':'overflow'})
 assert len(storage.list_connections(workspace.store,project.id))==16

def request_broker(broker,task,token,body=b''):
 request=Request(broker.origin+'/operation/'+task.id,data=body,headers={'X-Geospace-Lease':token},method='POST')
 with urlopen(request,timeout=10) as response:return json.loads(response.read())

def test_private_broker_uses_frozen_task_not_caller_body_and_checks_lease(workspace,record,monkeypatch):
 project,saved=record
 task=workspace.create_task(project.id,TaskCreate(request_key='lease',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}));task,token=workspace.claim_task()
 broker=DatabaseBroker(workspace)
 try:
  with pytest.raises(HTTPError) as caught:request_broker(broker,task,'wrong')
  assert caught.value.code==409
  with pytest.raises(HTTPError) as caught:request_broker(broker,task,token,b'{"sql":"DELETE FROM points"}')
  assert caught.value.code==400
  response=request_broker(broker,task,token)
  assert response['artifact']['connection']['id']==saved['id']
  workspace.cancel_task(project.id,task.id)
  with pytest.raises(HTTPError) as caught:request_broker(broker,task,token)
  assert caught.value.code==409
 finally:broker.stop()

def test_broker_rechecks_lease_after_database_computation(workspace,record,monkeypatch):
 project,saved=record
 task=workspace.create_task(project.id,TaskCreate(request_key='post-fence',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}));task,token=workspace.claim_task()
 def compute(*args):
  workspace.cancel_task(project.id,task.id)
  return {'type':'DatasetSummary'},[]
 monkeypatch.setattr(manager_for(workspace.store),'operate',compute)
 broker=DatabaseBroker(workspace)
 try:
  with pytest.raises(HTTPError) as caught:request_broker(broker,task,token)
  assert caught.value.code==409 and not workspace.store.list_runs()
 finally:broker.stop()

def test_real_subprocess_status_task_uses_parent_broker_without_password_files(workspace,record):
 project,saved=record
 task=workspace.create_task(project.id,TaskCreate(request_key='subprocess',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}))
 runner=TaskRunner(workspace,timeout=15).start()
 try:
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   result=workspace.get_task(project.id,task.id)
   if result.status not in ('queued','running'):break
   time.sleep(.1)
  assert result.status=='succeeded',result.error
  body=workspace.store.get_artifact(result.artifact_id)[0]
  assert body['connection']['id']==saved['id']
  run=workspace.store.get_run(result.run_id)
  assert run.implementation_id=='postgis' and run.sources[0]['version']==saved['version']
  assert 'password' not in run.model_dump_json() and not workspace.get_project(project.id).layers
 finally:runner.stop()

def test_broker_start_failure_settles_task_without_stranding_runner(workspace,record,monkeypatch):
 import app.database.broker as module
 project,saved=record
 task=workspace.create_task(project.id,TaskCreate(request_key='broker-start-fail',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}))
 def fail(*args):raise OSError('no listener available')
 monkeypatch.setattr(module,'DatabaseBroker',fail)
 runner=TaskRunner(workspace,timeout=10).start()
 try:
  deadline=time.monotonic()+5
  while time.monotonic()<deadline:
   result=workspace.get_task(project.id,task.id)
   if result.status not in ('queued','running'):break
   time.sleep(.05)
  assert result.status=='failed' and 'could not start' in result.error
  assert runner._thread.is_alive() and not workspace.store.list_runs()
 finally:runner.stop()

def test_pgservice_is_not_implicitly_read(isolated_store,monkeypatch):
 monkeypatch.setenv('PGSERVICE','user-config-not-consumed')
 monkeypatch.setattr(psycopg,'connect',lambda **kw:pytest.fail('must not read implicit service config'))
 with pytest.raises(ToolError,match='PGSERVICE'):DatabaseManager().connect(isolated_store,'p',DatabaseConnect(name='t',dbname='db',user='u',password='synthetic'))

def test_explicit_connection_disables_implicit_password_file(isolated_store,monkeypatch):
 import os
 def connect(**kwargs):
  assert kwargs['passfile']==os.devnull and kwargs['password']=='synthetic'
  raise psycopg.OperationalError('synthetic connection failure')
 monkeypatch.setattr(psycopg,'connect',connect)
 with pytest.raises(ToolError):DatabaseManager().connect(isolated_store,'p',DatabaseConnect(name='t',dbname='db',user='u',password='synthetic'))

def test_custom_operator_cannot_bypass_query_or_export_function_policy():
 with pytest.raises(ToolError,match='operators'):readonly('SELECT 1 OPERATOR(public.===) 2')
 with pytest.raises(ToolError,match='operators'):where_expression('id OPERATOR(public.===) 2','public','points')

def test_near_limit_table_result_survives_real_broker_worker_transfer(workspace,record,monkeypatch):
 project,saved=record
 rows=[{str(i):'x'*12 for i in range(100)} for _ in range(1000)]
 artifact=bounded({'type':'DatasetSummary','columns':[str(i) for i in range(100)],'rows':rows,'returned_rows':1000,'truncated':False})
 compact=len(json.dumps(artifact,separators=(',',':')).encode())
 assert 1900000<compact<2*1024*1024
 monkeypatch.setattr(manager_for(workspace.store),'operate',lambda *args:(artifact,[]))
 task=workspace.create_task(project.id,TaskCreate(request_key='near-limit-transfer',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}))
 runner=TaskRunner(workspace,timeout=15).start()
 try:
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   result=workspace.get_task(project.id,task.id)
   if result.status not in ('queued','running'):break
   time.sleep(.1)
  assert result.status=='succeeded',result.error
  body=workspace.store.get_artifact(result.artifact_id)[0]
  assert body['returned_rows']==1000 and body['rows'][999]['99']=='x'*12
 finally:runner.stop()

def test_worker_broker_ignores_global_http_proxy(workspace,record,monkeypatch):
 from app.database.broker import execute
 from app.workspace_store import TaskOutputStore
 project,saved=record
 task=workspace.create_task(project.id,TaskCreate(request_key='local-ipc',tool_id='db.status',input={'connection':{'kind':'connection','id':saved['id']}}));task,token=workspace.claim_task()
 broker=DatabaseBroker(workspace)
 monkeypatch.setenv('GEOSPACE_TASK_BROKER',broker.origin)
 for name in ('HTTP_PROXY','http_proxy'):monkeypatch.setenv(name,'http://127.0.0.1:1')
 for name in ('NO_PROXY','no_proxy'):monkeypatch.setenv(name,'')
 try:
  staged=execute(ConnectionInput(connection={'kind':'connection','id':saved['id']}),TaskOutputStore(workspace,project.id,task.id,token))
  assert staged.artifact['connection']['id']==saved['id']
 finally:broker.stop()

def test_broker_redirects_are_not_followed(workspace,record,monkeypatch):
 from app.database.broker import execute
 from app.workspace_store import TaskOutputStore
 from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
 class Redirect(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_POST(self):
   self.send_response(302);self.send_header('Location','http://127.0.0.1:1/leak');self.end_headers()
 server=ThreadingHTTPServer(('127.0.0.1',0),Redirect);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
 project,saved=record
 monkeypatch.setenv('GEOSPACE_TASK_BROKER','http://127.0.0.1:'+str(server.server_port))
 try:
  with pytest.raises(ToolError,match='database task failed') as caught:execute(ConnectionInput(connection={'kind':'connection','id':saved['id']}),TaskOutputStore(workspace,project.id,'synthetic-task','synthetic-lease'))
  assert caught.value.status_code==502
 finally:server.shutdown();server.server_close();thread.join(timeout=2)
