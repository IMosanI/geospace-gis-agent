"""Missing sources remain visible and recover without altering analysis history."""
import copy
from app.workspace_models import ProjectCreate, ProjectUpdate, LayerUpdate, ResourceRef
from test_workspace_api import api, repo, dataset_layer, buffer_request
from test_large_rasters import upload, tiff_bytes


def bind(api, project, layer, resource, **changes):
    return api.post(f'/v1/projects/{project.id}/layers/{layer.id}/rebind', json={
        'revision': project.revision, 'expected_resource': layer.resource.model_dump(),
        'resource': resource, **changes})


def test_missing_layer_keeps_healthy_context_and_rebind_preserves_layer(api, repo):
    project = repo.create_project(ProjectCreate(name='Recovery'))
    lost, desc, body = dataset_layer(repo, project.id, 'Missing points')
    healthy, _, _ = dataset_layer(repo, project.id, 'Healthy points')
    project = repo.get_project(project.id)
    project = repo.update_layer(project.id, lost.id, LayerUpdate(revision=project.revision,
        visible=False, style={'color':'#cc8844','opacity':.6,'outline':'#445566','width':3}))
    before = copy.deepcopy(project.model_dump(mode='json'))
    ref = api.get(f'/v1/projects/{project.id}/references').json()['references'][0]
    # The queued task retains its immutable dataset reference across recovery.
    task = repo.create_task(project.id, buffer_request(input={'source':{'kind':'dataset','id':desc.id},'distance':100,'unit':'m'}))
    with repo.store._connect() as c:
        c.execute('DELETE FROM datasets WHERE id=?', (desc.id,))
    status = api.get(f'/v1/projects/{project.id}/resource-status').json()['layers']
    assert [entry['status'] for entry in status] == ['missing','ready']
    context = api.get(f'/v1/projects/{project.id}/context')
    assert context.status_code == 200
    assert context.json()['layers'][0]['availability'] == 'missing'
    refs = api.get(f'/v1/projects/{project.id}/references').json()
    assert [item['id'] for item in refs['references']] == [healthy.id]
    assert refs['unavailable'][0]['id'] == lost.id
    # Import an identical file as an independent catalog resource.
    from app.data import describe_collection
    replacement = describe_collection('Relocated', body)
    repo.store.save_dataset(replacement,body)
    resource = {'kind':'dataset','id':replacement.id,'version':replacement.version}
    reply = bind(api, project, lost, resource)
    assert reply.status_code == 200, reply.text
    recovered = reply.json()
    for key in ('id','name','visible','style','created_at'):
        assert recovered['layers'][0][key] == before['layers'][0][key]
    assert [layer['id'] for layer in recovered['layers']] == [lost.id,healthy.id]
    assert recovered['view'] == before['view']
    assert recovered['layers'][0]['source_revision'] == 1
    assert repo.get_task(project.id,task.id).request == task.request
    stale = api.post(f'/v1/projects/{project.id}/references/resolve',json={key:ref[key] for key in ('type','id','version')})
    assert stale.status_code == 409
    current = api.get(f'/v1/projects/{project.id}/references').json()['references'][0]
    assert current['resource']['id'] == replacement.id
    assert current['version'] != ref['version']
    resolved=api.post(f'/v1/projects/{project.id}/references/resolve',json={key:current[key] for key in ('type','id','version')})
    assert resolved.status_code == 200
    assert api.get(f'/v1/projects/{project.id}/layers/{lost.id}/content').json()['geojson'] == body


def test_rebind_rejects_races_foreign_layer_missing_resource_and_wrong_kind(api, repo):
    project = repo.create_project(ProjectCreate(name='Guarded'))
    layer, desc, _ = dataset_layer(repo,project.id)
    project = repo.get_project(project.id)
    resource = layer.resource.model_dump()
    assert bind(api,project,layer,resource,revision=project.revision-1).status_code == 409
    assert bind(api,project,layer,resource,expected_resource={**resource,'id':'changed'}).status_code == 409
    assert bind(api,project,layer,{**resource,'id':'not-found'}).status_code == 404
    other = repo.create_project(ProjectCreate(name='Other'))
    assert bind(api,other,layer,resource).status_code == 404
    blob,_ = tiff_bytes(width=16,height=16)
    upload_id=upload(api,blob)
    raster=api.post('/v1/files/uploads/'+upload_id+'/finalize',json={'name':'Raster'}).json()['resource']
    assert bind(api,project,layer,raster).status_code == 422
    assert repo.get_project(project.id).revision == project.revision
    assert repo.get_project(project.id).layers[0].resource == layer.resource


def test_managed_file_loss_and_size_change_are_reported_and_recoverable(api, repo):
    from app.workspace_models import LayerCreate
    project=repo.create_project(ProjectCreate(name='Missing TIFF'))
    blob,_=tiff_bytes(width=16,height=16)
    upload_id=upload(api,blob)
    raster=api.post('/v1/files/uploads/'+upload_id+'/finalize',json={'name':'Original TIFF'}).json()['resource']
    project=repo.add_layer(project.id,LayerCreate(name='Imagery',resource=ResourceRef.model_validate(raster)))
    layer=project.layers[0]
    _,handle=repo.store.get_raster(raster['id'])
    handle.path.write_bytes(b'changed')
    assert api.get(f'/v1/projects/{project.id}/resource-status').json()['layers'][0]['status']=='version_mismatch'
    handle.path.unlink()
    assert api.get(f'/v1/projects/{project.id}/resource-status').json()['layers'][0]['status']=='missing'
    assert api.get(f'/v1/projects/{project.id}/layers/{layer.id}/content').status_code==404
    upload_id=upload(api,blob)
    new=api.post('/v1/files/uploads/'+upload_id+'/finalize',json={'name':'Recovered TIFF'}).json()['resource']
    reply=bind(api,project,layer,new)
    assert reply.status_code==200,reply.text
    assert api.get(f'/v1/projects/{project.id}/resource-status').json()['layers'][0]['status']=='ready'
    assert api.get(f'/v1/projects/{project.id}/layers/{layer.id}/content').json()['descriptor']['id']==new['id']
