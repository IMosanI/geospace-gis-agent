from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.providers import qgis, qgis_environment as environment


def test_select_validates_before_save_persists_and_reset_restores_detection(isolated_store,tmp_path,monkeypatch):
    # Exercise auto-discovery even when real integration tests use an explicit QGIS.
    monkeypatch.delenv('GEOSPACE_QGIS_EXECUTABLE', raising=False)
    path=tmp_path/'QGIS with spaces'/'bin'/'qgis_process'
    path.parent.mkdir(parents=True);path.touch()
    calls=[]
    def invoke(action,**kwargs):
        calls.append(kwargs['_path']);return {'qgis_version':'4.0.3','providers':{'native':{'algorithms':{'native:buffer':{}}}}}
    monkeypatch.setattr(qgis,'invoke',invoke)
    monkeypatch.setattr(environment,'discover_paths',lambda:[str(path)])
    with TestClient(app) as client:
        status=client.get('/v1/providers/qgis/status').json()
        assert status['available'] and status['algorithm_count']==1
        reply=client.post('/v1/providers/qgis/environment',json={'path':str(path)})
        assert reply.status_code==200 and reply.json()['source']=='saved'
        assert qgis.executable(isolated_store)==path
        previous=environment.settings_path(isolated_store).read_bytes()
        assert client.post('/v1/providers/qgis/environment',json={'path':'relative/qgis_process'}).status_code==422
        assert environment.settings_path(isolated_store).read_bytes()==previous
        assert client.post('/v1/providers/qgis/environment',json={'path':None}).json()['source']=='auto'
    assert calls and all(value==path for value in calls)


def test_failed_probe_keeps_previous_preference(isolated_store,tmp_path,monkeypatch):
    path=tmp_path/'qgis_process';path.touch()
    environment.settings_path(isolated_store).write_text('{"path":"/previous/qgis_process"}')
    def fail(*args,**kwargs):
        from app.registry import ToolError
        raise ToolError('QGIS failed',422)
    monkeypatch.setattr(qgis,'invoke',fail)
    with TestClient(app) as client:
        assert client.post('/v1/providers/qgis/environment',json={'path':str(path)}).status_code==422
    assert environment.configured_path(isolated_store)==('/previous/qgis_process','saved')


def test_missing_qgis_is_optional_and_invalid_config_does_not_fall_back(isolated_store,monkeypatch):
    monkeypatch.setattr(environment,'discover_paths',lambda:[])
    monkeypatch.delenv('GEOSPACE_QGIS_EXECUTABLE',raising=False)
    assert environment.status(isolated_store)['available'] is False
    monkeypatch.setenv('GEOSPACE_QGIS_EXECUTABLE','/missing/qgis_process')
    assert qgis.executable(isolated_store) is None
