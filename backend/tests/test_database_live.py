"""Opt-in actual PostGIS; requires two configs for an isolated test database.

No user database/credential discovery. Fixture DDL is confined to a unique
schema and only runs when dbname starts with geospace_test.
"""
import json,os,time
from pathlib import Path
from uuid import uuid4
import pytest,psycopg
from psycopg import sql
from app.database.manager import manager_for,DatabaseManager
from app.database.models import DatabaseConnect,QueryInput,TableInput,ExportInput,ConnectionInput
from app.registry import ToolError
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate,TaskCreate
from app.task_runtime import TaskRunner

@pytest.fixture
def live(isolated_store):
 paths=[os.environ.get('GEOSPACE_TEST_POSTGIS_ADMIN_CONFIG'),os.environ.get('GEOSPACE_TEST_POSTGIS_CONFIG')]
 if not all(paths):pytest.skip('isolated PostGIS configs not supplied')
 admin=json.loads(Path(paths[0]).read_text());config=json.loads(Path(paths[1]).read_text())
 if not admin['dbname'].startswith('geospace_test') or config['dbname']!=admin['dbname']:pytest.fail('only a dedicated geospace_test database is accepted')
 schema='gis_test_'+uuid4().hex[:12]
 with psycopg.connect(**admin,autocommit=True) as c:
  c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
  c.execute(sql.SQL('CREATE TABLE {}.points (id bigint PRIMARY KEY,name text,value numeric,geom geometry(Point,3857))').format(sql.Identifier(schema)))
  c.execute(sql.SQL("INSERT INTO {}.points VALUES (9007199254740993,'合成学校',12.25,ST_Transform(ST_SetSRID(ST_MakePoint(114.17,22.32),4326),3857)),(2,'合成医院',8,ST_Transform(ST_SetSRID(ST_MakePoint(114.18,22.33),4326),3857)),(3,'空几何',4,NULL)").format(sql.Identifier(schema)))
  c.execute(sql.SQL('CREATE TABLE {}.unknown (id integer PRIMARY KEY,geom geometry)').format(sql.Identifier(schema)))
  c.execute(sql.SQL('INSERT INTO {}.unknown VALUES (1,ST_MakePoint(114.17,22.32))').format(sql.Identifier(schema)))
  c.execute(sql.SQL('CREATE TABLE {}.mixed (geom geometry)').format(sql.Identifier(schema)))
  c.execute(sql.SQL('INSERT INTO {}.mixed VALUES (ST_SetSRID(ST_MakePoint(1,1),4326)),(ST_SetSRID(ST_MakePoint(2,2),3857))').format(sql.Identifier(schema)))
  c.execute(sql.SQL('CREATE TABLE {}.places (id integer PRIMARY KEY,geom geography(Point,4326))').format(sql.Identifier(schema)))
  c.execute(sql.SQL('INSERT INTO {}.places VALUES (1,ST_SetSRID(ST_MakePoint(114.17,22.32),4326)::geography)').format(sql.Identifier(schema)))
  c.execute(sql.SQL('CREATE VIEW {}.spatial_view AS SELECT name,value,geom FROM {}.points').format(sql.Identifier(schema),sql.Identifier(schema)))
  c.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(config['user'])))
  c.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}').format(sql.Identifier(schema),sql.Identifier(config['user'])))
 repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='Actual PostGIS synthetic fixture'))
 manager=manager_for(isolated_store);record=manager.connect(isolated_store,project.id,DatabaseConnect(**config))
 ref={'kind':'connection','id':record['id']}
 try:yield {'repo':repo,'project':project,'manager':manager,'record':record,'ref':ref,'schema':schema,'config':config}
 finally:
  manager.disconnect(record['id'])
  with psycopg.connect(**admin,autocommit=True) as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

def operate(live,id,model):return live['manager'].operate(live['repo'].store,live['project'].id,id,model)

def test_actual_readonly_session_and_metadata(live):
 with live['manager'].session(live['manager'].credentials(live['record']['id'])) as c:
  assert c.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']=='on'
  assert c.execute('SHOW statement_timeout').fetchone()['statement_timeout']=='5s'
  assert c.execute('SHOW search_path').fetchone()['search_path']=='pg_catalog, public'
 tables,_=operate(live,'db.tables',ConnectionInput(connection=live['ref']))
 assert any(t['schema_name']==live['schema'] and t['table_name']=='points' for t in tables['tables'])
 artifact,_=operate(live,'db.table_info',TableInput(connection=live['ref'],schema_name=live['schema'],table='points'))
 info=artifact['table'];assert info['row_count']==3 and info['srid']==3857 and info['primary_keys']==['id']
 assert info['bounds']==pytest.approx([114.17,22.32,114.18,22.33])

def test_actual_query_limits_safe_ids_and_no_writes(live):
 artifact,sources=operate(live,'db.query',QueryInput(connection=live['ref'],sql='SELECT id,name,value FROM '+live['schema']+'.points ORDER BY id DESC',limit=1))
 assert artifact['truncated'] and artifact['returned_rows']==1
 assert artifact['rows'][0]['id']=='9007199254740993' and artifact['rows'][0]['value']==12.25
 assert sources[0]['snapshot_version']
 with pytest.raises(ToolError):operate(live,'db.query',QueryInput(connection=live['ref'],sql='DELETE FROM '+live['schema']+'.points'))
 info,_=operate(live,'db.table_info',TableInput(connection=live['ref'],schema_name=live['schema'],table='points'))
 assert info['table']['row_count']==3

def test_actual_export_transforms_once_filters_and_preserves_primary_keys(live):
 artifact,sources=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',where='value > 10'))
 assert len(artifact['features'])==1
 feature=artifact['features'][0];assert feature['geometry']['coordinates']==pytest.approx([114.17,22.32])
 assert feature['properties']['name']=='合成学校' and feature['properties']['id']=='9007199254740993'
 assert feature['id']=='["9007199254740993"]'
 assert artifact['metadata']['source_crs']=='EPSG:3857' and sources[0]['provider']=='postgis'

def test_actual_geography_and_truncation(live):
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='places'))
 assert artifact['features'][0]['geometry']['coordinates']==pytest.approx([114.17,22.32])
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',limit=1))
 assert len(artifact['features'])==1 and artifact['metadata']['truncated']

def test_actual_unknown_srid_requires_explicit_semantics(live):
 model=dict(connection=live['ref'],schema_name=live['schema'],table='unknown')
 with pytest.raises(ToolError,match='unknown'):operate(live,'db.export',ExportInput(**model))
 artifact,_=operate(live,'db.export',ExportInput(**model,source_crs='EPSG:4326'))
 assert artifact['features'][0]['geometry']['coordinates']==pytest.approx([114.17,22.32])
 with pytest.raises(ToolError,match='conflicts'):operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',source_crs='EPSG:4326'))

def test_actual_mixed_srid_is_rejected_before_export(live):
 with pytest.raises(ToolError,match='mixed'):operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='mixed',source_crs='EPSG:4326'))

def test_actual_duplicate_column_names_are_not_silently_lost(live):
 with pytest.raises(ToolError,match='unique'):operate(live,'db.query',QueryInput(connection=live['ref'],sql='SELECT 1 AS value,2 AS value'))

def test_actual_empty_result_is_a_valid_collection(live):
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',where='value > 999'))
 assert artifact['features']==[]

def test_actual_reconnect_preserves_connection_id_and_no_password_storage(live):
 store=live['repo'].store;old=live['record'];manager=live['manager'];manager.disconnect(old['id'])
 assert not manager.connected(old['id'])
 new=manager.connect(store,live['project'].id,DatabaseConnect(**live['config']),connection_id=old['id'])
 assert new['id']==old['id'] and new['created_at']==old['created_at']
 with store._connect() as c:blob=c.execute('SELECT record FROM gis_connections WHERE id=?',(old['id'],)).fetchone()[0]
 assert 'password' not in blob and live['config']['password'] not in blob

def test_actual_database_export_publishes_through_real_worker(live):
 repo=live['repo'];project=live['project']
 model=ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',where='value > 10')
 task=repo.create_task(project.id,TaskCreate(request_key='actual-export',tool_id='db.export',input=model.model_dump(),output_name='合成学校数据库图层'))
 runner=TaskRunner(repo,timeout=20).start()
 try:
  deadline=time.monotonic()+20
  while time.monotonic()<deadline:
   result=repo.get_task(project.id,task.id)
   if result.status not in ('queued','running'):break
   time.sleep(.1)
  assert result.status=='succeeded',result.error
  assert result.output_layer_id and len(repo.get_project(project.id).layers)==1
  content=repo.layer_content(project.id,result.output_layer_id);assert len(content['geojson']['features'])==1
  run=repo.store.get_run(result.run_id);assert run.implementation_id=='postgis' and run.sources[0]['snapshot_version']
  assert live['config']['password'] not in run.model_dump_json()
 finally:runner.stop()

def test_actual_query_percent_literals_and_exact_decimal_survive_json_transport(live):
 statement="SELECT 'a%b' AS text,0.1234567890123456789012345::numeric AS precise WHERE 'abc' LIKE 'a%'"
 artifact,_=operate(live,'db.query',QueryInput(connection=live['ref'],sql=statement))
 assert artifact['rows'][0]=={'text':'a%b','precise':'0.1234567890123456789012345'}
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='points',where="name LIKE '合成%'"))
 assert len(artifact['features'])==2

def test_actual_oversized_row_is_rejected_without_transferring_large_value(live):
 # The fixture creates the large field; no oversized SQL is submitted.
 admin_path=os.environ['GEOSPACE_TEST_POSTGIS_ADMIN_CONFIG']
 admin=json.loads(Path(admin_path).read_text())
 with psycopg.connect(**admin,autocommit=True) as c:
  c.execute(sql.SQL('CREATE TABLE {}.large_value (value text)').format(sql.Identifier(live['schema'])))
  c.execute(sql.SQL("INSERT INTO {}.large_value VALUES (repeat('x',2200000))").format(sql.Identifier(live['schema'])))
  c.execute(sql.SQL('GRANT SELECT ON {}.large_value TO {}').format(sql.Identifier(live['schema']),sql.Identifier(live['config']['user'])))
 with pytest.raises(ToolError,match='row exceeds'):operate(live,'db.query',QueryInput(connection=live['ref'],sql='SELECT value FROM '+live['schema']+'.large_value'))

def test_actual_no_primary_key_duplicate_rows_have_distinct_result_ids(live):
 admin=json.loads(Path(os.environ['GEOSPACE_TEST_POSTGIS_ADMIN_CONFIG']).read_text())
 with psycopg.connect(**admin,autocommit=True) as c:
  c.execute(sql.SQL('CREATE TABLE {}.duplicates (geom geometry(Point,4326))').format(sql.Identifier(live['schema'])))
  c.execute(sql.SQL('INSERT INTO {}.duplicates VALUES (ST_SetSRID(ST_MakePoint(1,1),4326)),(ST_SetSRID(ST_MakePoint(1,1),4326))').format(sql.Identifier(live['schema'])))
  c.execute(sql.SQL('GRANT SELECT ON {}.duplicates TO {}').format(sql.Identifier(live['schema']),sql.Identifier(live['config']['user'])))
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='duplicates'))
 assert len(artifact['features'])==2 and artifact['features'][0]['id']!=artifact['features'][1]['id']

def test_actual_reconnect_cannot_retarget_queued_task(live):
 changed={**live['config'],'dbname':'geospace_test_other'}
 with pytest.raises(ToolError,match='identity'):live['manager'].connect(live['repo'].store,live['project'].id,DatabaseConnect(**changed),connection_id=live['record']['id'])
 assert live['manager'].connected(live['record']['id'])

def test_actual_spatial_view_exports_without_physical_table_identifiers(live):
 info,_=operate(live,'db.table_info',TableInput(connection=live['ref'],schema_name=live['schema'],table='spatial_view'))
 assert info['table']['primary_keys']==[] and info['table']['row_count']==3
 artifact,_=operate(live,'db.export',ExportInput(connection=live['ref'],schema_name=live['schema'],table='spatial_view'))
 assert len(artifact['features'])==2
 assert {f['properties']['name'] for f in artifact['features']}=={'合成学校','合成医院'}
 assert all(f['geometry']['type']=='Point' for f in artifact['features'])
