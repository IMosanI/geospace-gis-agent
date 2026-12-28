"""Real loopback Web + GIS smoke test. Use ONLY an isolated synthetic data store.

Start the independent Web source preview, using a new --data-dir, then:
  .venv/bin/python integrations/desktop/tests/smoke_interop.py \
    --endpoint http://127.0.0.1:19097 --create-synthetic-projects
No model provider, device, account, or existing project is required. The script
creates two synthetic projects in that disposable service and does not delete
or alter any existing project.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from uuid import uuid4
import numpy as np
import rasterio
from rasterio.transform import from_origin

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from geospace_desktop import Client, DesktopError


def graph(layer_id,tool,parameters):
    return {'version':1,'name':'Synthetic '+tool,'nodes':[
        {'id':'input','kind':'input','layer_id':layer_id},
        {'id':'tool','kind':'tool','tool_id':tool,'implementation_id':'python','parameters':parameters},
        {'id':'output','kind':'output','label':'Synthetic '+tool+' result'}],
        'edges':[{'id':'e1','source':'input','target':'tool','target_port':'source'},
                 {'id':'e2','source':'tool','target':'output','target_port':'source'}]}


def run_case(client,pid,layer,tool,parameters,root):
    saved=client.api('POST',f'/v1/projects/{pid}/models',{'graph':graph(layer['id'],tool,parameters)})
    bindings=client.model_input_bindings(pid,saved['id'],saved['revision'])
    assert bindings=={'input':layer['resource']}
    stale={node:{**ref,'version':'0'*64} for node,ref in bindings.items()}
    try:client.run_saved_model(pid,saved['id'],saved['revision'],expected_inputs=stale)
    except DesktopError:pass
    else:raise AssertionError('an out-of-date receipt was accepted')
    run=client.run_saved_model(pid,saved['id'],saved['revision'],expected_inputs=bindings,timeout=120)
    assert run['status']=='succeeded'
    out=client.result_layer(pid,run,'output')
    assert out['id'] in {l['id'] for l in client.completed_outputs(pid)}
    path=client.download_layer(pid,out,root)
    return run,out,path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint',required=True)
    parser.add_argument('--create-synthetic-projects',action='store_true',required=True)
    args=parser.parse_args()
    client=Client(args.endpoint,timeout=30)
    p=client.create_project('Desktop interop synthetic '+uuid4().hex[:8]);pid=p['id']
    other=client.create_project('Desktop interop isolation '+uuid4().hex[:8])['id']
    source=Path(__file__).resolve().parents[3]/'examples'/'demo-facilities.geojson'
    current=client.import_file(pid,source,'Synthetic six points')
    layer=current['layers'][0]
    sid=str(uuid4())
    meta={'host':'qgis','host_version':'test fixture','sequence':1,'active_layer':{
        'id':'synthetic','name':'Synthetic six points','kind':'vector','crs':'EPSG:4326',
        'feature_count':6,'selected_count':2,'fields':[{'name':'capacity','type':'Integer'}],
        'geospace_layer_id':layer['id'],'geospace_resource_version':layer['resource']['version']},
        'view':{'crs':'EPSG:4326','extent':[103.9,30.5,104.2,30.8]},'capabilities':['context','model.run']}
    try:
        before=client.project(pid)
        assert client.publish_desktop_context(pid,sid,meta)['binding_state']=='matched'
        assert client.project(pid)==before
        assert client.desktop_sessions(other)==[]
        context=client.api('GET',f'/v1/projects/{pid}/context?detail=summary')
        assert context['desktop_sessions'][0]['active_layer']['selected_count']==2
        assert client.completed_outputs(pid)==[]
        with tempfile.TemporaryDirectory(prefix='geospace-desktop-smoke-') as stage:
            root=Path(stage)
            vector_run,vector_out,vector_path=run_case(client,pid,layer,'vector.buffer',{'distance':100,'unit':'m','dissolve':False},root)
            vector=json.loads(vector_path.read_text(encoding='utf-8'))
            assert len(vector['features'])==6 and all(f['geometry']['type'] in ('Polygon','MultiPolygon') for f in vector['features'])
            raster=root/'input.tif'
            grid=np.full((32,32),0.1,dtype='float32');grid[:,16:]=0.7;grid[0,0]=-9999
            aff=from_origin(500000,3400000,30,30)
            with rasterio.open(raster,'w',driver='GTiff',width=32,height=32,count=1,dtype='float32',nodata=-9999,crs='EPSG:32650',transform=aff) as ds:ds.write(grid,1)
            imported=client.import_file(pid,raster,'Synthetic bimodal raster')
            raster_layer=next(l for l in imported['layers'] if l['name']=='Synthetic bimodal raster' and l['resource']['kind']=='raster')
            raster_run,raster_out,raster_path=run_case(client,pid,raster_layer,'raster.otsu',{'band':1},root)
            with rasterio.open(raster_path) as ds:
                valid=ds.read_masks(1)>0;values=ds.read(1)
                assert ds.crs.to_epsg()==32650 and ds.transform==aff and valid.sum()==1023 and int((values[valid]==1).sum())==512
                assert set(np.unique(values[valid]))=={0,1}
            sha=hashlib.sha256(raster_path.read_bytes()).hexdigest()
            assert {x['id'] for x in client.completed_outputs(pid)}=={vector_out['id'],raster_out['id']}
            assert not client.completed_outputs(other)
            print(json.dumps({'synthetic_only':True,'session_isolation':True,'read_only_context':True,
                  'stale_review_rejected':True,'native_run_vector_features':6,
                  'native_run_raster_valid':1023,'native_run_raster_candidates':512,'raster_sha256':sha,
                  'output_isolation':True,'vector_run_status':vector_run['status'],
                  'raster_run_status':raster_run['status']},indent=2))
    finally:
        client.close_desktop_session(pid,sid)
        assert client.desktop_sessions(pid)==[]


if __name__=='__main__':main()
