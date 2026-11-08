import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.builtin_modules.web_vector import SimplifyInput, calculate
from app.builtin_modules.vector_operations import UnaryInput
from app.data import describe_collection
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef
from app.workspace_store import WorkspaceStore
from app.browser_results import BrowserResult, publish
from app.registry import SourceState, get_registration

BODY={'type':'FeatureCollection','features':[{'type':'Feature','id':'road','properties':{'nested':[True,None,'中文']},'geometry':{'type':'MultiLineString','coordinates':[[[1,1],[2,1.01],[3,1]],[[2,2],[3,2]]]}}]}


@pytest.mark.parametrize('operation,count',[('simplify',1),('vertices',5)])
def test_service_model_contract_and_browser_publication_agree(isolated_store,operation,count):
    model=SimplifyInput if operation=='simplify' else UnaryInput
    data=model(source={'kind':'dataset','id':'source'},**({'tolerance_degrees':.1} if operation=='simplify' else {}))
    result=calculate(operation,data,BODY)
    assert result['metadata']['operation']==('simplify_degrees' if operation=='simplify' else operation)
    assert len(result['features'])==count
    assert all(feature['properties']==BODY['features'][0]['properties'] for feature in result['features'])
    repo=WorkspaceStore(isolated_store);project=repo.create_project(ProjectCreate(name='Web tools'))
    descriptor=describe_collection('Road',BODY);isolated_store.save_dataset(descriptor,BODY)
    project=repo.add_layer(project.id,LayerCreate(name='Road',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    data.source.id=descriptor.id
    registration=get_registration('vector.'+('simplify_degrees' if operation=='simplify' else operation))
    output=registration.preflight(data,{'source':SourceState(descriptor,BODY)})
    assert output.fields_known and output.descriptor.fields==descriptor.fields
    payload=BrowserResult.model_validate({'request':{'request_key':operation,'tool_id':'vector.'+('simplify_degrees' if operation=='simplify' else operation),'implementation_id':'browser-geolibre','input':data.model_dump()},'tool_version':'1.0.0','engine_version':'1.0.0','sources':{'source':{'layer_id':project.layers[0].id,'resource':project.layers[0].resource.model_dump()}},'geojson':result})
    task=publish(repo,project.id,payload)
    assert task.status=='succeeded' and task.output_layer_id
    assert publish(repo,project.id,payload).id==task.id
    # Wrong feature counts cannot be published as a new task.
    bad=payload.model_copy(deep=True);bad.request.request_key+='bad';bad.geojson['features']=[]
    from app.registry import ToolError
    with pytest.raises(ToolError,match='count'):publish(repo,project.id,bad)
    with TestClient(app) as client:
        tools=client.get('/v1/model-tools').json()['tools']
        assert any(tool['id']=='vector.'+('simplify_degrees' if operation=='simplify' else operation) for tool in tools)


def test_simplify_rejects_invalid_tolerance_and_unsupported_dimension():
    from pydantic import ValidationError
    for value in [0,-1,True,float('inf'),2]:
        with pytest.raises(ValidationError):SimplifyInput(source={'kind':'dataset','id':'s'},tolerance_degrees=value)
    bad={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[1,1]}}]}
    with pytest.raises(ValueError,match='LineString'):calculate('vertices',UnaryInput(source={'kind':'dataset','id':'s'}),bad)


def test_model_executes_simplify_then_vertices_and_publishes_only_final_output(isolated_store):
    from app.model_builder.models import ModelGraph,ModelSave,ModelRunCreate
    from app.model_builder.store import ModelRepository
    from app.model_builder.runtime import advance_models
    from app.registry import dispatch
    from app.workspace_store import TaskOutputStore
    repo=WorkspaceStore(isolated_store);models=ModelRepository(repo)
    project=repo.create_project(ProjectCreate(name='New Web tool model'))
    descriptor=describe_collection('Road',BODY);isolated_store.save_dataset(descriptor,BODY)
    project=repo.add_layer(project.id,LayerCreate(name='Road',resource=ResourceRef(kind='dataset',id=descriptor.id,version=descriptor.version)))
    graph=ModelGraph.model_validate({'name':'Line processing','nodes':[
        {'id':'input','kind':'input','layer_id':project.layers[0].id},
        {'id':'simplify','kind':'tool','tool_id':'vector.simplify_degrees','parameters':{'tolerance_degrees':.1}},
        {'id':'vertices','kind':'tool','tool_id':'vector.vertices'}, {'id':'out','kind':'output'}],
        'edges':[{'id':'e1','source':'input','target':'simplify','target_port':'source'},
                 {'id':'e2','source':'simplify','target':'vertices','target_port':'source'},
                 {'id':'e3','source':'vertices','target':'out','target_port':'source'}]})
    saved=models.save_model(project.id,ModelSave(graph=graph))
    run=models.create_run(project.id,ModelRunCreate(model_id=saved.id,revision=1,request_key='new-tools'))
    for _ in range(12):
        advance_models(models)
        while claimed:=repo.claim_task():
            task,token=claimed
            dispatch(task.request.tool_id,task.request.input,TaskOutputStore(repo,project.id,task.id,token),task.request.context)
        if models.get_run(project.id,run.id).status=='succeeded':break
    current=models.get_run(project.id,run.id)
    assert current.status=='succeeded' and len(current.outputs)==1
    assert len(repo.get_project(project.id).layers)==2
