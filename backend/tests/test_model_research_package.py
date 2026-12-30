"""Real model package export/import and re-execution in a fresh project store."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import shape

from app.main import app
from app.model_builder.models import ModelGraph, ModelSave
from app.model_builder.store import ModelRepository
from app.raster_core import opened
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore, version
from app.data import describe_collection
from test_project_packages import destination, import_package, pack, unpack
from generate_browser_raster_goldens import attach, source_blob


def graph(layer_id, spectral):
    tools = ([('index', 'raster.index', {'index':'MNDWI','band_a':1,'band_b':2}),
              ('mask', 'raster.otsu', {'bins':128})] if spectral else
             [('buffer','vector.buffer',{'distance':100,'unit':'m','dissolve':False})])
    nodes = [{'id':'input','kind':'input','layer_id':layer_id}]+[
        {'id':id,'kind':'tool','tool_id':tool,'parameters':params} for id,tool,params in tools]+[{'id':'out','kind':'output'}]
    edges = [{'id':f'e{i}','source':a['id'],'target':b['id'],'target_port':'source'}
             for i,(a,b) in enumerate(zip(nodes,nodes[1:]))]
    return ModelGraph.model_validate({'name':'Optical workflow' if spectral else 'Six-point buffers',
                              'nodes':nodes,'edges':edges,'notes':[{'id':'private','text':'/home/owner/private-chat.txt'}]})


def create_source(repo, spectral):
    p = repo.create_project(ProjectCreate(name='Secret research project'))
    if spectral:
        scene=np.array([np.where(np.indices((32,32))[1]<16,8,2), np.where(np.indices((32,32))[1]<16,2,8)],dtype=float)
        scene[:,0,0]=-9999
        _, binding=attach(repo,p.id,source_blob(scene,crs='EPSG:32650'))
        lid=binding['layer_id']
    else:
        fc=json.loads((Path(__file__).parents[2]/'examples'/'demo-facilities.geojson').read_text())
        desc=describe_collection('Research points',fc)
        desc.provenance={'local_path':'/home/owner/hidden.geojson','token':'not-exported'}
        repo.store.save_dataset(desc, fc)
        lid=repo.add_layer(p.id,LayerCreate(name='points',resource=ResourceRef(kind='dataset',id=desc.id,version=desc.version))).layers[0].id
    model=ModelRepository(repo).save_model(p.id,ModelSave(graph=graph(lid,spectral)))
    return p.id, model


def run(api, pid, model_id, key, revision=1):
    path=f'/v1/projects/{pid}/model-runs'
    r=api.post(path,json={'model_id':model_id,'revision':revision,'request_key':key})
    assert r.status_code==202,r.text
    for _ in range(3):
        done=api.get(path+'/'+r.json()['id']+'/wait?timeout=60').json()
        if done['status'] not in ('queued','running'):break
    assert done['status']=='succeeded',done
    return done


@pytest.mark.parametrize('spectral',[False,True])
def test_hashed_model_roundtrip_and_independent_output_equality(isolated_store,tmp_path,spectral):
    source=WorkspaceStore(isolated_store)
    pid,model=create_source(source,spectral)
    with TestClient(app) as api:
        attached_layer=source.get_project(pid).layers[0]
        digest=version([[attached_layer.id,attached_layer.resource.kind,attached_layer.resource.id,attached_layer.resource.version]])
        route=f'/v1/projects/{pid}/package?format=research&model_id={model.id}&model_revision=1&input_digest={digest}'
        assert api.get(route).status_code==422
        assert api.get(route.replace('model_revision=1','model_revision=2')+'&include_inputs=true').status_code==409
        assert api.get(route.replace(digest,'0'*64)+'&include_inputs=true').status_code==409
        assert api.get(route+'&task_id='+'x'+'&include_inputs=true').status_code==422
        resp=api.get(route+'&include_inputs=true')
        assert resp.status_code==200,resp.text
        package=resp.content
        manifest,files=unpack(package)
        assert manifest['scope']=='model-research' and manifest['version']=='2.1.0'
        assert len(files)==1
        recipe=manifest['recipe']
        assert not recipe['graph']['notes'] and recipe['bindings'][0]['sha256']==manifest['resources'][0]['sha256']
        assert 'hidden.geojson' not in str(manifest) and 'not-exported' not in str(manifest)
        assert b'Secret research project' not in package
        assert 'private-chat.txt' not in str(manifest)
        assert len(recipe['tool_versions'])==(2 if spectral else 1)
        assert recipe['reference_outputs']==[]

        # Execute original; then import into a separate empty store.
        run(api,pid,model.id,'original')
        old=source.store.get_artifact(next(t for t in source.list_tasks(pid) if t.request.tool_id==('raster.otsu' if spectral else 'vector.buffer')).artifact_id)[0]
        with_reference=api.get(route+'&include_inputs=true')
        assert with_reference.status_code==200,with_reference.text
        package=with_reference.content
        manifest,files=unpack(package)
        summary=manifest['recipe']['reference_outputs']
        assert len(summary)==1 and summary[0]['node_id']=='out'
        if spectral:
            assert summary[0]['selected_count']==511 and summary[0]['band1_valid_count']==1023
            assert manifest['version']=='2.2.0' and len(files)==1
            assert summary[0]['mask_signature']['crs']=='EPSG:32650'
            assert len(summary[0]['mask_signature']['foreground_sha256'])==64
        else:
            assert summary[0]['feature_count']==6
            assert manifest['version']=='2.1.0' and 'mask_signature' not in summary[0]
        target=WorkspaceStore(destination(tmp_path))
        for mutation in ('param','blob','binding','descriptor','external','version','path','fixed'):
            m=copy.deepcopy(manifest)
            f=copy.copy(files)
            tool=next(n for n in m['recipe']['graph']['nodes'] if n['kind']=='tool')
            if mutation=='param':
                tool['parameters']['invalid']=True # retain old hash
            elif mutation=='blob':
                path=next(iter(files)); f[path]=bytes([files[path][0]^1])+files[path][1:]
            elif mutation=='binding':
                m['recipe']['bindings'][0]['sha256']='0'*64
            elif mutation=='descriptor':
                m['resources'][0]['descriptor']['name']='changed metadata'
            elif mutation=='external':
                tool['tool_id']='python.run'
            elif mutation=='version':
                m['recipe']['tool_versions'][tool['id']]='0.0.0'
            elif mutation=='path':
                tool['parameters']['path']='/home/user/private.tif'
            else:
                tool['parameters']['source']={'kind':'dataset','id':'foreign'}
            if mutation!='param':
                m['recipe_sha256']=version(m['recipe'])
            bad=import_package(api,pack(m,f),'bad-'+mutation)
            assert bad.status_code==(409 if mutation=='version' else 422),(mutation,bad.status_code,bad.text)
            assert not target.list_projects(),mutation
        result=import_package(api,package)
        assert result.status_code==201,result.text
        receipt=result.json();new=receipt['project']['id'];new_model=receipt['summary']['research_model_id']
        assert import_package(api,package).json()['reused']
        assert not target.list_tasks(new)
        assert len(target.get_project(new).layers)==1
        graph2=ModelRepository(target).get_model(new,new_model).graph
        assert graph2.notes and '参考摘要' in graph2.notes[0].title
        assert graph2.nodes[0].layer_id!=model.graph.nodes[0].layer_id
        assert graph2.nodes[0].layer_id==target.get_project(new).layers[0].id
        replay=run(api,new,new_model,'recalculate')
        fresh=target.store.get_artifact(next(t for t in target.list_tasks(new) if t.request.tool_id==('raster.otsu' if spectral else 'vector.buffer')).artifact_id)[0]
        if spectral:
            route=f"/v1/projects/{new}/model-runs/{replay['id']}/verify"
            verified=api.post(route,json={'node_id':'out'}).json()
            assert verified['status']=='equal' and verified['exact_match'] and verified['definition_matches']
            assert verified['reference']==verified['candidate'] and 'difference_png' not in verified
            with opened(source.store.get_raster(old['raster']['id'])[1]) as a,opened(target.store.get_raster(fresh['raster']['id'])[1]) as b:
                assert (a.crs,a.transform,a.shape)==(b.crs,b.transform,b.shape)
                np.testing.assert_array_equal(a.read_masks(),b.read_masks())
                np.testing.assert_array_equal(a.read(),b.read())
            assert fresh['metadata']['selected_count']==old['metadata']['selected_count']==511  # the first water pixel is explicitly NoData
            # A presentation edit must not change the scientific definition.
            graph2.notes[0].text='Changing the human note cannot change the comparison'
            graph2.nodes[1].position.x=123
            models=ModelRepository(target)
            models.save_model(new,ModelSave(graph=graph2,revision=1),new_model)
            cosmetic=run(api,new,new_model,'moved',2)
            moved=api.post(route.replace(replay['id'],cosmetic['id']),json={'node_id':'out'}).json()
            assert moved['exact_match'] and moved['definition_matches']
            graph2.nodes[2].parameters['direction']='below'
            models.save_model(new,ModelSave(graph=graph2,revision=2),new_model)
            inverted=run(api,new,new_model,'inverted',3)
            changed=api.post(route.replace(replay['id'],inverted['id']),json={'node_id':'out'}).json()
            assert not changed['exact_match'] and not changed['definition_matches'] and changed['validity_match']
            # A historical verification uses the run snapshot, including after a model edit.
            assert api.post(route,json={'node_id':'out'}).json()==verified
            for key,value in [('selected_count', 0), ('crs', '/local/private.tif'),
                              ('transform',[0,0,0,0,0,0]), ('validity_sha256','invalid')]:
                bad=copy.deepcopy(manifest)
                bad['recipe']['reference_outputs'][0]['mask_signature'][key]=value
                bad['recipe_sha256']=version(bad['recipe'])
                assert import_package(api,pack(bad,files),'signature-'+key).status_code==422
            legacy=copy.deepcopy(manifest)
            legacy['recipe']['reference_outputs'][0].pop('mask_signature')
            legacy['recipe_sha256']=version(legacy['recipe'])
            assert import_package(api,pack(legacy,files),'missing').status_code==422
            legacy['version']='2.1.0'
            older=import_package(api,pack(legacy,files),'legacy').json()
            old_pid=older['project']['id']
            old_run=run(api,old_pid,older['summary']['research_model_id'],'legacy-rerun')
            result=api.post(f"/v1/projects/{old_pid}/model-runs/{old_run['id']}/verify",json={'node_id':'out'}).json()
            assert result['status']=='summary_only' and result['exact_match'] is None
            assert result['summary']['selected_count']==511
        else:
            assert len(fresh['features'])==len(old['features'])==6
            for before,after in zip(old['features'],fresh['features']):
                assert shape(before['geometry']).equals_exact(shape(after['geometry']), 1e-12)

def test_fraction_semantics_survive_sanitization_and_must_match_actual_tiff():
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    from app.raster_core import describe
    from app.registry import ToolError
    from app.model_research_package import sanitized_descriptor,check_raster_metadata
    with MemoryFile() as mem:
        with mem.open(driver='GTiff',width=2,height=2,count=1,crs='EPSG:32650',
                      transform=from_origin(400000,3200000,100,100),dtype='float32') as ds:
            ds.write(np.array([[.1,.5],[.8,1]],np.float32),1)
            ds.set_band_description(1,'Interpolated binary proportion (continuous)')
            ds.update_tags(GEOSPACE_SEMANTICS='interpolated_binary_fraction',
                           GEOSPACE_RESAMPLING='bilinear',GEOSPACE_SOURCE_ROLE='binary_analytical_mask')
        blob=mem.read()
    desc=describe(blob,'Water fraction')
    sanitized=sanitized_descriptor(desc,'raster','研究输入 1')
    assert sanitized.provenance['spectral']['continuous_semantics']=='interpolated_binary_fraction'
    fake=sanitized.model_copy(update={'provenance':{'spectral':{}}})
    with opened(blob) as ds:
        check_raster_metadata(ds,sanitized)
        with pytest.raises(ToolError,match='语义'):
            check_raster_metadata(ds,fake)
    plain=source_blob([[[0,1],[0,1]]],crs='EPSG:32650')
    with opened(plain) as ds:
        with pytest.raises(ToolError,match='语义'):
            check_raster_metadata(ds,sanitized)

def test_same_model_revision_cannot_export_rebound_data_without_new_consent(isolated_store):
    repo=WorkspaceStore(isolated_store)
    pid,model=create_source(repo,False)
    p=repo.get_project(pid);layer=p.layers[0]
    old_digest=version([[layer.id,layer.resource.kind,layer.resource.id,layer.resource.version]])
    replacement={'type':'FeatureCollection','features':[{'type':'Feature','geometry':{'type':'Point','coordinates':[110.5,28.6]},'properties':{}}]}
    desc=describe_collection('Other data',replacement)
    repo.store.save_dataset(desc,replacement)
    newref=ResourceRef(kind='dataset',id=desc.id,version=desc.version)
    path=f'/v1/projects/{pid}/package?format=research&model_id={model.id}&model_revision=1&include_inputs=true&input_digest='
    with TestClient(app) as api:
        assert api.get(path+old_digest).status_code==200
        response=api.post(f'/v1/projects/{pid}/layers/{layer.id}/rebind',json={
            'revision':p.revision,'expected_resource':layer.resource.model_dump(mode='json'),
            'resource':newref.model_dump(mode='json')})
        assert response.status_code==200,response.text
        assert ModelRepository(repo).get_model(pid,model.id).revision==1
        rejected=api.get(path+old_digest)
        assert rejected.status_code==409 and '版本' in rejected.text and 'zip' not in rejected.headers.get('content-type','')
        new_digest=version([[layer.id,newref.kind,newref.id,newref.version]])
        approved=api.get(path+new_digest)
        assert approved.status_code==200,approved.text
        manifest,files=unpack(approved.content)
        assert manifest['resources'][0]['sha256']==newref.version.removeprefix('sha256:')
        assert len(json.loads(next(iter(files.values())))['features'])==1
