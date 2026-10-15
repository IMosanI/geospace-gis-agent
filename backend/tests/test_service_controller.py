import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest

source=Path(__file__).resolve().parents[2]/'scripts/gis_service.py'
spec=importlib.util.spec_from_file_location('gis_controller',source)
controller=importlib.util.module_from_spec(spec);spec.loader.exec_module(controller)


def config(tmp_path):
    return SimpleNamespace(host='127.0.0.1',port=18768,state_dir=str(tmp_path/'数据 with spaces'),qgis_executable=None)


def test_explicit_state_and_no_shell_preserve_paths(tmp_path):
    args=config(tmp_path);env=controller.child_environment(args,str(uuid4()))
    assert env['GEOSPACE_STATE_DIR']==str(Path(args.state_dir).resolve())
    assert controller.command(args)[-3:]==['--port','18768','--no-access-log']
    assert not Path(args.state_dir).exists()
    assert controller.origin_for(SimpleNamespace(host='::1',port=1234))=='http://[::1]:1234'


@pytest.mark.parametrize('host,port',[('0.0.0.0',18768),('example.com',18768),('127.0.0.1',0),('127.0.0.1',65536)])
def test_remote_or_invalid_origins_rejected(host,port):
    with pytest.raises(controller.ControlError):controller.origin_for(SimpleNamespace(host=host,port=port))


def test_stop_never_signals_wrong_or_stale_identity(tmp_path,monkeypatch):
    args=config(tmp_path);receipt=controller.receipt_path(args);receipt.parent.mkdir(parents=True)
    record={'service':'geospace-gis','pid':12345,'instance_id':str(uuid4()),'origin':'http://127.0.0.1:18768'}
    receipt.write_text(json.dumps(record))
    def unexpected(*args):raise AssertionError('must not signal other process')
    monkeypatch.setattr(controller.os,'kill',unexpected)
    monkeypatch.setattr(controller,'direct_json',lambda *args,**kwargs:{'runtime':{'pid':12345,'instance_id':str(uuid4())}})
    with pytest.raises(controller.ControlError,match='不匹配'):controller.stop(args)
    def offline(*args,**kwargs):raise OSError('offline')
    monkeypatch.setattr(controller,'direct_json',offline)
    with pytest.raises(controller.ControlError,match='未发送'):controller.stop(args)
    receipt.write_text('{}')
    with pytest.raises(controller.ControlError):controller.stop(args)


def test_stop_signals_only_verified_receipt_and_preserves_data(tmp_path,monkeypatch):
    args=config(tmp_path);receipt=controller.receipt_path(args);receipt.parent.mkdir(parents=True)
    instance=str(uuid4());record={'service':'geospace-gis','pid':12345,'instance_id':instance,'origin':'http://127.0.0.1:18768'};receipt.write_text(json.dumps(record))
    data=Path(args.state_dir)/'geospace.sqlite3';data.write_bytes(b'preserved')
    called=[]
    def check(*args,**kwargs):
        if called:raise OSError('closed')
        return {'runtime':{'pid':12345,'instance_id':instance}}
    monkeypatch.setattr(controller,'direct_json',check);monkeypatch.setattr(controller.os,'kill',lambda *args:called.append(args))
    assert controller.stop(args)['state']=='stop_requested'
    assert called==[(12345,controller.signal.SIGTERM)]
    assert data.read_bytes()==b'preserved' and receipt.exists()


def test_start_rejects_other_state_before_launching(tmp_path,monkeypatch):
    args=config(tmp_path);monkeypatch.setattr(controller,'ensure_environment',lambda _args:None)
    monkeypatch.setattr(controller,'direct_json',lambda *args,**kwargs:{'runtime':{'pid':999,'instance_id':str(uuid4())},'ready':True})
    with pytest.raises(controller.ControlError):controller.start(args)


def test_start_existing_owned_service_returns_pid_for_wsl_keepalive(tmp_path,monkeypatch):
    args=config(tmp_path);receipt=controller.receipt_path(args);receipt.parent.mkdir(parents=True)
    instance=str(uuid4());record={'service':'geospace-gis','pid':12345,'instance_id':instance,'origin':'http://127.0.0.1:18768'}
    receipt.write_text(json.dumps(record))
    monkeypatch.setattr(controller,'ensure_environment',lambda _args:None)
    monkeypatch.setattr(controller,'direct_json',lambda *args,**kwargs:{'runtime':{'pid':12345,'instance_id':instance},'ready':True,'service_version':'0.10.0'})
    def unexpected(*args,**kwargs):raise AssertionError('must not launch a duplicate service')
    monkeypatch.setattr(controller.subprocess,'Popen',unexpected)
    result=controller.start(args)
    assert result['state']=='already_running' and result['pid']==12345
    assert json.loads(receipt.read_text())==record


def test_active_port_is_not_reused_or_terminated(tmp_path,monkeypatch):
    import socket
    args=config(tmp_path)
    monkeypatch.setattr(controller,'ensure_environment',lambda _args:None)
    def offline(*args,**kwargs):raise OSError('not a GIS service')
    monkeypatch.setattr(controller,'direct_json',offline)
    def unexpected(*args,**kwargs):raise AssertionError('must not start or terminate a process')
    monkeypatch.setattr(controller.subprocess,'Popen',unexpected)
    with socket.socket() as owner:
        owner.bind(('127.0.0.1',0));owner.listen(1);args.port=owner.getsockname()[1]
        with pytest.raises(controller.ControlError,match='占用'):controller.start(args)
        assert owner.getsockname()[1]==args.port
