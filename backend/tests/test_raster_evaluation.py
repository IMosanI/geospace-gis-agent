import copy
import numpy as np
import pytest
from pydantic import ValidationError
from test_raster_grid import save, run
from test_model_builder import drain
from app.raster_evaluation import Weighted
from app.registry import ToolError
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate,LayerCreate,ResourceRef
from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
from app.model_builder.store import ModelRepository
from app.model_builder.compiler import compile_model,GraphError
from app.schemas import WorkflowRequest
from app.workflows import compile_workflow,execute_workflow


def test_normalize_calibration_direction_and_common_zero_mask(isolated_store):
    source=save(isolated_store,[[1,2],[3,-9999]],scale=2,offset=10)
    mask=save(isolated_store,[[-9999,0],[0,0]])
    artifact,values,valid,_=run(isolated_store,'normalize',{'source':source,'mask':mask,'direction':'negative'})
    np.testing.assert_array_equal(valid,[[False,True],[True,False]])
    np.testing.assert_array_equal(values[valid],[1,0])
    assert artifact['metadata']['source_minimum']==14 and artifact['metadata']['source_maximum']==16
    assert len(artifact['metadata']['sources'])==2


def test_constant_and_empty_domains_explicit(isolated_store):
    source=save(isolated_store,np.full((2,2),7))
    _,values,valid,_=run(isolated_store,'normalize',{'source':source})
    assert valid.all() and (values==0).all()
    with pytest.raises(ToolError,match='常量'):run(isolated_store,'normalize',{'source':source,'constant_policy':'error'})
    empty=save(isolated_store,np.full((2,2),-9999))
    with pytest.raises(ToolError,match='没有有效'):run(isolated_store,'normalize',{'source':source,'mask':empty})


def test_weighted_normalizes_weights_and_excludes_zero_mask(isolated_store):
    a=save(isolated_store,[[0,.2],[.4,.6]]);b=save(isolated_store,[[1,.8],[-9999,.4]]);zero=save(isolated_store,np.full((2,2),-9999))
    artifact,values,valid,_=run(isolated_store,'weighted_mean',{'rasters':[{**a,'alias':'A','weight':2.},{**b,'alias':'B','weight':6.},{**zero,'alias':'Z','weight':0.}]})
    np.testing.assert_allclose(values[valid],[.75,.65,.45],atol=1e-7)
    np.testing.assert_array_equal(valid,[[True,True],[False,True]])
    assert len(artifact['metadata']['sources'])==3
    assert artifact['metadata']['weights'][1]['normalized_weight']==.75
    assert artifact['raster']['provenance']['operation']['operation']=='weighted_mean'


@pytest.mark.parametrize('weights',[[0.,0.],[-1.,2.],[float('nan'),1.],[float('inf'),1.]])
def test_invalid_weights_rejected(weights):
    with pytest.raises(ValidationError):Weighted(rasters=[{'kind':'raster','id':str(i),'alias':'R'+str(i),'weight':w} for i,w in enumerate(weights)])


def graph_setup(store):
    repo=WorkspaceStore(store);p=repo.create_project(ProjectCreate(name='Connected weighted graph'))
    a=save(store,[[2,4],[6,8]]);b=save(store,[[10,20],[30,40]])
    for ref in [a,b]:
        d=store.get_raster(ref['id'])[0];p=repo.add_layer(p.id,LayerCreate(name=d.id,resource=ResourceRef(**ref,version=d.version)))
    graph=ModelGraph.model_validate({'name':'All connected','nodes':[
      {'id':'a','kind':'tool','tool_id':'raster.normalize','parameters':{'source':a}},
      {'id':'b','kind':'tool','tool_id':'raster.normalize','parameters':{'source':b,'direction':'negative'}},
      {'id':'weighted','kind':'tool','tool_id':'raster.weighted_mean','parameters':{'rasters':[{'alias':'P','weight':1.},{'alias':'L','weight':3.}]}},
      {'id':'out','kind':'output'}], 'edges':[
      {'id':'e1','source':'a','target':'weighted','target_port':'rasters:0'},
      {'id':'e2','source':'b','target':'weighted','target_port':'rasters:1'},
      {'id':'e3','source':'weighted','target':'out','target_port':'source'}]})
    return repo,p,graph


def test_connected_lists_compile_execute_reload_and_publish_only_final(isolated_store):
    repo,p,graph=graph_setup(isolated_store);before=graph.model_dump()
    compiled=compile_model(repo,p.id,graph)
    assert compiled['tool_inputs']['weighted']['rasters'][0]=={'alias':'P','weight':1.,'node_id':'a'}
    assert graph.model_dump()==before
    models=ModelRepository(repo);model=models.save_model(p.id,ModelSave(graph=graph))
    execution=models.create_run(p.id,ModelRunCreate(model_id=model.id,revision=1,request_key='weighted'))
    result=drain(repo,ModelRepository(WorkspaceStore(isolated_store)),execution)
    assert result.status=='succeeded' and len(result.outputs)==1
    assert len(repo.get_project(p.id).layers)==3
    artifact=isolated_store.get_artifact(result.outputs[0]['artifact_id'])[0]
    from app.raster_core import opened,band_values
    with opened(isolated_store.get_raster(artifact['raster']['id'])[1]) as ds:
        values,valid=band_values(ds,1)
    np.testing.assert_allclose(values,[[.75,7/12],[5/12,.25]],atol=1e-7);assert valid.all()


@pytest.mark.parametrize('kind',['range','duplicate','cycle','injected','fixed'])
def test_list_dependency_errors_create_no_tasks(isolated_store,kind):
    repo,p,g=graph_setup(isolated_store);raw=g.model_dump()
    if kind=='range':raw['edges'][0]['target_port']='rasters:2'
    elif kind=='duplicate':raw['edges'][1]['target_port']='rasters:0'
    elif kind=='cycle':raw['edges'].append({'id':'loop','source':'weighted','target':'a','target_port':'mask'})
    elif kind=='injected':raw['nodes'][2]['parameters']['rasters'][0]['node_id']='a'
    else:raw['nodes'][2]['parameters']['rasters'][0].update(raw['nodes'][0]['parameters']['source'])
    with pytest.raises(GraphError):compile_model(repo,p.id,ModelGraph.model_validate(raw))
    assert not repo.list_tasks(p.id)


def test_legacy_workflow_accepts_named_upstream_list_and_preserves_alias(isolated_store):
    source=save(isolated_store,[[1,2],[3,4]])
    graph=WorkflowRequest(schema_version='1.0.0',name='List workflow',nodes=[
        {'id':'n','tool_id':'raster.normalize','input':{'source':source}},
        {'id':'c','tool_id':'raster.calculator','input':{'rasters':[{'node_id':'n','alias':'N','band':1}],'expression':'N*2'}}])
    result=execute_workflow(graph,isolated_store,compile_workflow(graph,isolated_store))
    assert result.status=='succeeded'
    assert isolated_store.get_artifact(result.final_artifact_id)[0]['metadata']['variables']==['N']
