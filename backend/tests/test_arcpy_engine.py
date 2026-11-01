"""ArcPy remains optional; protocol/lineage tested without proprietary imports."""
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.arcpy_engine import bridge
from app.registry import ToolError
from app.implementations import choose
from app.schemas import BufferInput
from app.data import describe_collection


def test_unconfigured_provider_and_unknown_implementation(monkeypatch):
    monkeypatch.delenv('GEOSPACE_ARCPY_PYTHON',raising=False)
    with TestClient(app) as client:
        value=client.get('/v1/providers/arcpy/status').json()
        assert value['configured'] is False and len(value['tools'])==4
    with pytest.raises(ToolError,match='GEOSPACE_ARCPY_PYTHON'):bridge.invoke({'operation':'status'})
    with pytest.raises(ToolError,match='not registered'):choose('vector.query','arcpy',None,None)

@pytest.mark.parametrize('response',[
    SimpleNamespace(returncode=1,stdout='',stderr='private vendor path'),
    SimpleNamespace(returncode=0,stdout='GEOSPACE_ARCPY_RESULT:bad',stderr=''),
    SimpleNamespace(returncode=0,stdout='GEOSPACE_ARCPY_RESULT:'+json.dumps({'ok':False,'error_type':'ExecuteError','gp_error_codes':['000210']}),stderr='private path')])
def test_vendor_errors_are_bounded(monkeypatch,response):
    monkeypatch.setattr(bridge,'executable',lambda:Path('/mnt/e/fake.exe'));monkeypatch.setattr(bridge,'external',str)
    monkeypatch.setattr(bridge.subprocess,'run',lambda *args,**kwargs:response)
    with pytest.raises(ToolError) as error:bridge.invoke({'operation':'status'})
    assert 'private' not in str(error.value)


def test_vector_identity_survives_vendor_field_schema_and_reordering(monkeypatch,isolated_store):
    geo={'type':'FeatureCollection','features':[{'type':'Feature','id':'A','properties':{'long original name':'甲','value':None},'geometry':{'type':'Point','coordinates':[114,22]}},{'type':'Feature','id':'B','properties':{'long original name':'乙','value':42},'geometry':{'type':'Point','coordinates':[114.001,22]}}]}
    descriptor=describe_collection('Source',geo);isolated_store.save_dataset(descriptor,geo)
    def invoke(request):
        value=json.loads(Path(request['source']).read_text());value['features'].reverse()
        Path(request['output']).write_text(json.dumps(value));return {'version':'synthetic protocol fixture'}
    monkeypatch.setattr(bridge,'invoke',invoke);monkeypatch.setattr(bridge,'path_for',str)
    result,_=bridge.execute_vector('vector.buffer',BufferInput(source={'kind':'dataset','id':descriptor.id},distance=100,unit='m',dissolve=False),isolated_store)
    assert [(v['id'],v['properties']) for v in result['features']]==[(v['id'],v['properties']) for v in reversed(geo['features'])]


def test_vector_missing_lineage_is_rejected(monkeypatch,isolated_store):
    geo={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[114,22]}}]}
    descriptor=describe_collection('Source',geo);isolated_store.save_dataset(descriptor,geo)
    def invoke(request):Path(request['output']).write_text(json.dumps(geo));return {}
    monkeypatch.setattr(bridge,'invoke',invoke);monkeypatch.setattr(bridge,'path_for',str)
    with pytest.raises(ToolError,match='identity'):bridge.execute_vector('vector.buffer',BufferInput(source={'kind':'dataset','id':descriptor.id},distance=100,unit='m',dissolve=False),isolated_store)

def test_empty_mask_never_invokes_vendor(monkeypatch,isolated_store):
    from app.schemas import IntersectionInput
    a={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[114,22]}}]};b={'type':'FeatureCollection','features':[]}
    refs=[]
    for name,geo in [('a',a),('b',b)]:
        desc=describe_collection(name,geo);isolated_store.save_dataset(desc,geo);refs.append({'kind':'dataset','id':desc.id})
    monkeypatch.setattr(bridge,'invoke',lambda *args:pytest.fail('empty mask invoked vendor'))
    result,_=bridge.execute_vector('vector.intersection',IntersectionInput(left=refs[0],right=refs[1]),isolated_store)
    assert result['features']==[]
