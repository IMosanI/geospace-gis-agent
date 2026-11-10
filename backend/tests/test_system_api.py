from fastapi.testclient import TestClient
import sqlite3
from app.main import app
from app import system_api

client = TestClient(app)


def test_service_identity_capabilities_and_optional_engines(monkeypatch):
    monkeypatch.setattr(system_api,'executable',lambda:None)
    r=client.get('/v1/system/status')
    assert r.status_code==200
    data=r.json()
    assert data['service']=='geospace-gis' and data['protocol_version']==1 and data['ready']
    assert app.version==data['service_version']=='0.26.0'
    assert {'tool_search','persistent_tasks','model_builder','project_sources','project_references','browser_results','layer_resource_rebind','stac_pixels','wms','vector_classification'} <= set(data['features'])
    assert data['catalog']['tool_count']==len(client.get('/v1/tools').json()['tools'])
    assert data['checks']['storage']['readable']
    assert data['checks']['qgis']['status']=='optional_missing'
    assert not data['checks']['qgis']['execution_verified']
    assert not data['execution']['remote_workers']
    assert data['execution']['configured_concurrency']==2


def test_diagnostics_never_read_credentials_or_execute_vendor_program(monkeypatch,isolated_store):
    monkeypatch.setenv('TYPESAFE_API_KEY','private-diagnostic-test-secret')
    monkeypatch.setenv('GEOSPACE_DB_HOSTS','private-db-test.invalid')
    def unexpected(*args,**kwargs): raise AssertionError('unexpected external operation')
    monkeypatch.setattr('app.jev.api_key',unexpected)
    monkeypatch.setattr('app.providers.qgis.invoke',unexpected)
    body=client.get('/v1/system/status').text
    assert 'private-diagnostic-test' not in body and 'private-db-test' not in body
    assert str(isolated_store.path) not in body


def test_missing_packages_and_storage_are_degraded_not_hidden(monkeypatch):
    monkeypatch.setattr(system_api,'package_versions',lambda:{'rasterio':None})
    monkeypatch.setattr(system_api.os,'access',lambda *args:False)
    r=client.get('/v1/system/status').json()
    assert not r['ready']
    assert r['checks']['storage']['status']=='error'
    assert r['checks']['python_gis']['missing']==['rasterio']


def test_storage_failure_is_sanitized_without_user_data_changes(monkeypatch,isolated_store):
    def broken(*args,**kwargs): raise sqlite3.OperationalError('sensitive local path and lock')
    monkeypatch.setattr(system_api.sqlite3,'connect',broken)
    result=system_api.storage_check(isolated_store)
    assert result['status']=='error' and not result['readable']
    assert 'sensitive' not in str(result)
