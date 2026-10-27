"""Durable DAG coordinator; every computation uses the existing leased worker."""
from copy import deepcopy
from uuid import uuid4
from pydantic import ValidationError
from ..registry import ToolError, get_registration
from ..workspace_models import LayerRecord, ResourceRef, TaskCreate
from ..workspace_store import now, version

ACTIVE = ('queued','running','cancelling')


def advance_models(models):
    repo=models.repo
    # Each transition and task/output publication shares one SQLite transaction.
    # Two coordinators can run concurrently without scheduling duplicate work.
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        rows=c.execute("SELECT record FROM gis_model_runs WHERE status IN ('queued','running','cancelling') ORDER BY rowid LIMIT 100").fetchall()
        from .models import ModelRun
        for row in rows:
            run=ModelRun.model_validate_json(row[0]);before=run.model_dump_json()
            try: advance_run(models,c,run)
            except (ToolError,ValueError,ValidationError) as error:
                run.status='failed';run.error=str(error)[:1000]
                for step in run.steps:
                    if step.status in ('pending','queued'):step.status='skipped';step.error=run.error
            if run.model_dump_json()!=before:models.save_run_in(c,run)


def advance_run(models,c,run):
    repo=models.repo;steps={step.id:step for step in run.steps};nodes={node.id:node for node in run.graph.nodes}
    if run.status=='cancelling':
        waiting=False
        for step in run.steps:
            if step.task_id:
                task=repo._task(c,run.project_id,step.task_id)
                step.status=task.status;step.error=task.error
                waiting=waiting or task.status in ACTIVE
            elif step.status=='pending':step.status='skipped'
        if not waiting:run.status='cancelled'
        return
    run.status='running'
    # Refresh the single current task before advancing any dependent node.
    for step in run.steps:
        if step.task_id:
            task=repo._task(c,run.project_id,step.task_id)
            step.status=task.status;step.error=task.error
            if task.status in ('failed','cancelled'):
                run.status='failed';run.error='节点 '+(nodes[step.id].label or step.id)+'：'+(task.error or task.status)
                for pending in run.steps:
                    if pending.status=='pending':pending.status='skipped'
                return
            if task.status in ACTIVE:return
    selected=next((steps[id] for id in run.order if steps[id].status=='pending'),None)
    if selected is None:run.status='succeeded';return
    node=nodes[selected.id]
    if node.kind=='input':
        repo.resource_info(run.resolved_inputs[node.id]);selected.status='succeeded';return
    if node.kind=='tool':
        reg=get_registration(node.tool_id)
        if reg is None or reg.spec.version!=run.tool_versions[node.id]:raise ToolError('工具版本已变化，请重新验证模型')
        raw=deepcopy(run.tool_inputs[node.id])
        for slot in reg.reference_slots:
            if isinstance(raw.get(slot),dict) and 'node_id' in raw[slot]:
                upstream=steps[raw[slot]['node_id']]
                task=repo._task(c,run.project_id,upstream.task_id)
                if task.status!='succeeded' or not task.artifact_id:raise ToolError('上游节点尚未产生有效成果')
                raw[slot]={'kind':'artifact','id':task.artifact_id}
        # Only validated frozen inputs and this run's successful artifacts may
        # bypass map-layer membership for internal intermediate tasks.
        allowed={(ref.kind,ref.id) for ref in run.resolved_inputs.values()}
        for step in run.steps:
            if step.task_id:
                task=repo._task(c,run.project_id,step.task_id)
                if task.status=='succeeded' and task.artifact_id:allowed.add(('artifact',task.artifact_id))
        task=repo._create_task_in(c,run.project_id,TaskCreate(request_key='model-'+run.id+'-'+node.id,tool_id=node.tool_id,input=raw,output_name=node.label or reg.spec.name,implementation_id=node.implementation_id),model_run_id=run.id,model_artifacts=allowed)
        selected.task_id=task.id;selected.status=task.status;return
    upstream=next(edge.source for edge in run.graph.edges if edge.target==node.id and edge.target_port=='source')
    source=nodes[upstream];entry={'node_id':node.id,'name':node.label or run.graph.name}
    if source.kind=='input':
        ref=run.resolved_inputs[upstream];kind=repo.resource_info(ref)['kind']
    else:
        task=repo._task(c,run.project_id,steps[upstream].task_id)
        if task.status!='succeeded' or not task.artifact_id:raise ToolError('输出来源未完成')
        artifact=repo.store.get_artifact(task.artifact_id)
        if artifact is None:raise ToolError('输出成果不可用')
        entry.update(task_id=task.id,artifact_id=task.artifact_id)
        kind='vector' if artifact[0].get('type') in ('Feature','FeatureCollection') else 'raster' if artifact[0].get('type')=='RasterResult' else 'document'
        ref=ResourceRef(kind='artifact',id=task.artifact_id,version=version(artifact[0]))
    entry['kind']=kind
    if kind!='document':
        project=repo._project(c,run.project_id)
        if len(project.layers)>=100:raise ToolError('工程最多保存 100 个图层；请清理后重新运行')
        layer=LayerRecord(id=str(uuid4()),project_id=project.id,name=entry['name'],resource=ref,created_at=now())
        project.layers.insert(0, layer);repo._save_project(c,project);entry['layer_id']=layer.id
    run.outputs.append(entry);selected.status='succeeded'
