"""Durable DAG coordinator; every computation uses the existing leased worker."""
from copy import deepcopy
from uuid import uuid4
from pydantic import ValidationError
from ..registry import ToolError, get_registration
from ..workspace_models import LayerRecord, ResourceRef, TaskCreate
from ..workspace_store import now, version
from ..reference_paths import entries, substitute
from .engine_plan import observe

ACTIVE = ('queued','running','cancelling')
MAX_PARALLEL_STEPS = 2


def fail_run(models, c, run, message):
    run.error = message
    waiting = False
    for step in run.steps:
        step.waiting_reason = None
        if step.task_id:
            task = models.repo._task(c, run.project_id, step.task_id)
            observe(c, step, task)
            if task.status in ('queued', 'running'):
                task.status = 'cancelled' if task.status == 'queued' else 'cancelling'
                models.repo._save_task(c, task, 'another model branch failed')
            step.status = task.status
            waiting = waiting or task.status in ACTIVE
        elif step.status == 'pending':
            step.status = 'skipped'; step.error = message
    run.status = 'cancelling' if waiting else 'failed'


def advance_models(models, *, batch=False):
    repo=models.repo
    # Each transition and task/output publication shares one SQLite transaction.
    # Two coordinators can run concurrently without scheduling duplicate work.
    progressed=False
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        rows=c.execute("SELECT record FROM gis_model_runs WHERE status IN ('queued','running','cancelling') ORDER BY rowid LIMIT 100").fetchall()
        from .models import ModelRun
        for row in rows:
            run=ModelRun.model_validate_json(row[0]);before=run.model_dump_json()
            try: advance_run(models,c,run,batch=batch)
            except (ToolError,ValueError,ValidationError) as error:
                fail_run(models,c,run,str(error)[:1000])
            if run.model_dump_json()!=before:
                models.save_run_in(c,run)
                progressed=True
    return progressed


def _refresh_waiting_reasons(run, steps, tools_done):
    for step in run.steps:
        if step.status != 'pending':
            continue
        dependencies = [edge.source for edge in run.graph.edges if edge.target == step.id]
        if any(steps[parent].status != 'succeeded' for parent in dependencies) or (step.kind == 'output' and not tools_done):
            step.waiting_reason = 'dependencies'
        elif step.kind == 'tool':
            step.waiting_reason = 'capacity'
        else:
            step.waiting_reason = None


def advance_run(models,c,run,*,batch=False):
    repo=models.repo;steps={step.id:step for step in run.steps};nodes={node.id:node for node in run.graph.nodes}
    if run.status=='cancelling':
        waiting=False
        for step in run.steps:
            step.waiting_reason=None
            if step.task_id:
                task=repo._task(c,run.project_id,step.task_id)
                observe(c, step, task)
                step.status=task.status;step.error=task.error
                waiting=waiting or task.status in ACTIVE
            elif step.status=='pending':step.status='skipped'
        if not waiting:run.status='failed' if run.error else 'cancelled'
        return
    run.status='running'
    active=0
    # Refresh every branch before admitting dependency-ready work.
    for step in run.steps:
        if step.task_id:
            task=repo._task(c,run.project_id,step.task_id)
            observe(c, step, task)
            step.status=task.status;step.error=task.error
            step.waiting_reason=('browser' if task.execution and task.execution.get('location')=='browser' else 'service') if task.status=='queued' else None
            if task.status in ('failed','cancelled'):
                fail_run(models,c,run,'节点 '+(nodes[step.id].label or step.id)+'：'+(task.error or task.status))
                return
            if task.status in ACTIVE:active+=1

    iterations = (len(run.order) + 1) if batch else 1
    for _ in range(iterations):
        tools_done=all(step.status=='succeeded' for step in run.steps if step.kind=='tool')
        selected=None
        for id in run.order:
            step=steps[id]
            if step.status!='pending':continue
            dependencies=[edge.source for edge in run.graph.edges if edge.target==id]
            if any(steps[parent].status!='succeeded' for parent in dependencies) or step.kind=='output' and not tools_done:
                continue
            if step.kind=='tool' and active>=MAX_PARALLEL_STEPS:
                continue
            step.waiting_reason=None
            selected=step
            break
        if selected is None:
            break
        node=nodes[selected.id]
        if node.kind=='input':
            repo.resource_info(run.resolved_inputs[node.id]);selected.status='succeeded'
        elif node.kind=='param':
            selected.status='succeeded'
        elif node.kind=='tool':
            reg=get_registration(node.tool_id)
            if reg is None or reg.spec.version!=run.tool_versions[node.id]:raise ToolError('工具版本已变化，请重新验证模型')
            refs={path:value['node_id'] for path,_,value in entries(reg,run.tool_inputs[node.id]) if isinstance(value,dict) and 'node_id' in value}
            def resolve(upstream_id):
                upstream=steps[upstream_id]
                task=repo._task(c,run.project_id,upstream.task_id)
                if task.status!='succeeded' or not task.artifact_id:raise ToolError('上游节点尚未产生有效成果')
                return {'kind':'artifact','id':task.artifact_id}
            raw=substitute(run.tool_inputs[node.id],refs,resolve)
            allowed={(ref.kind,ref.id) for ref in run.resolved_inputs.values()}
            for step in run.steps:
                if step.task_id:
                    task=repo._task(c,run.project_id,step.task_id)
                    if task.status=='succeeded' and task.artifact_id:allowed.add(('artifact',task.artifact_id))
            # Freeze the registered implementation selected at submission. Older
            # records without a plan keep their original default-selection behavior.
            plan = run.engine_plan.get(node.id)
            implementation = plan.implementation_id if plan else node.implementation_id
            task=repo._create_task_in(c,run.project_id,TaskCreate(use_cache=node.tool_id in ('qgis.run','raster.clip_mask'),request_key='model-'+run.id+'-'+node.id,tool_id=node.tool_id,input=raw,output_name=node.label or reg.spec.name,implementation_id=implementation),model_run_id=run.id,model_artifacts=allowed)
            selected.task_id=task.id;selected.status=task.status
            if (task.execution or {}).get('cache_hit'):
                selected.cached_artifact_id = task.artifact_id
            if task.status in ACTIVE:
                active+=1
                selected.waiting_reason='browser' if task.execution and task.execution.get('location')=='browser' else 'service'
        else:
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
                if kind == 'vector':
                    from ..layer_styles import next_vector_style
                    layer.style = next_vector_style(project.layers)
                project.layers.insert(0, layer);repo._save_project(c,project);entry['layer_id']=layer.id
            run.outputs.append(entry);selected.status='succeeded'

    tools_done=all(step.status=='succeeded' for step in run.steps if step.kind=='tool')
    _refresh_waiting_reasons(run, steps, tools_done)
    if all(step.status=='succeeded' for step in run.steps):
        run.status='succeeded'
