"""Research export deliberately packages only the selected raster lineage."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.raster_core import opened
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore, version
from generate_browser_raster_goldens import attach, source_blob
from test_project_packages import destination, import_package, pack, publish, unpack


@pytest.mark.parametrize('legacy', [False, True], ids=['spatial-2.2', 'summary-2.0'])
def test_water_research_rebinds_and_recomputes_without_history(isolated_store,tmp_path,legacy):
    source=WorkspaceStore(isolated_store)
    pid=source.create_project(ProjectCreate(name='private-project')).id
    y,x=np.indices((32,32))
    shape=(x-16)**2+(y-16)**2<90
    pixels=np.stack([2+6*shape,8-6*shape]).astype(float)
    pixels[:,0,0]=-9999
    ref,_=attach(source,pid,source_blob(pixels,crs='EPSG:32650'))
    publish(source,pid,'first','raster.index',dict(source=ref,index='MNDWI',band_a=1,band_b=2))
    index=source.list_tasks(pid)[0]
    publish(source,pid,'second','raster.otsu',dict(source={'kind':'artifact','id':index.artifact_id},bins=128))
    task=source.list_tasks(pid)[0]
    original=isolated_store.get_artifact(task.artifact_id)[0]
    with TestClient(app) as api:
        path=f'/v1/projects/{pid}/package?format=research'
        assert api.get(path).status_code==422
        assert api.get(path+'&task_id='+index.id).status_code==422
        response=api.get(path+'&task_id='+task.id)
        assert response.status_code==200,response.text
        package=response.content
        manifest,files=unpack(package)
        assert len(files)==1 and manifest['scope']=='water-research'
        assert manifest['version']=='2.2.0'
        assert manifest['recipe']['mask_signature']['selected_count']==int(shape.sum())
        assert b'private-project' not in package
        assert manifest['recipe']['expected_count']==int(shape.sum())
        manifest['recipe']['otsu_parameters']['bins']=64
        target=WorkspaceStore(destination(tmp_path))
        bad=import_package(api,pack(manifest,files),'tamper')
        assert bad.status_code==422,bad.text
        assert not target.list_projects()
        if legacy:
            manifest,files=unpack(package)
            manifest['recipe'].pop('mask_signature')
            manifest['recipe_sha256']=version(manifest['recipe'])
            # Even a correctly rehashed 2.2 package may not silently lose its signature.
            assert import_package(api,pack(manifest,files),'missing-mask').status_code==422
            assert not target.list_projects()
            manifest['version']='2.0.0'
            package=pack(manifest,files)
        result=import_package(api,package)
        assert result.status_code==201,result.text
        saved=result.json()
        assert import_package(api,package).json()['reused']
        mid=saved['summary']['research_model_id']
        new=saved['project']['id']
        assert not target.list_tasks(new)
        assert len(target.get_project(new).layers)==1
        base=f'/v1/projects/{new}/model-runs'
        run=api.post(base,json={'model_id':mid,'request_key':'recalculate','revision':1})
        assert run.status_code==202,run.text
        done=api.get(base+'/'+run.json()['id']+'/wait?timeout=20').json()
        assert done['status']=='succeeded',done
        verification=api.post(base+'/'+done['id']+'/verify',json={'node_id':'result'}).json()
        assert verification['definition_matches']
        if legacy:
            assert verification['status']=='summary_only' and verification['exact_match'] is None
            assert verification['summary']['selected_count']==int(shape.sum())
            assert 'foreground_match' not in verification
        else:
            assert verification['exact_match']
            assert verification['validity_match'] and verification['foreground_match']
        output=next(t for t in target.list_tasks(new) if t.request.tool_id=='raster.otsu')
        assert output.artifact_id!=task.artifact_id
        actual=target.store.get_artifact(output.artifact_id)[0]
        assert actual['metadata']['selected_count']==int(shape.sum())
        assert actual['metadata']['bins']==128
        # Band descriptions include the source name, anonymized in the export.
        # Compare actual grid, validity and every class value independently.
        assert actual['metadata']['otsu_threshold']==original['metadata']['otsu_threshold']
        for field in ('crs','transform','width','height'):
            assert actual['raster'][field]==original['raster'][field]
        with opened(isolated_store.get_raster(original['raster']['id'])[1]) as a, \
             opened(target.store.get_raster(actual['raster']['id'])[1]) as b:
            np.testing.assert_array_equal(a.read_masks(),b.read_masks())
            np.testing.assert_array_equal(a.read(),b.read())
            assert a.descriptions!=b.descriptions
