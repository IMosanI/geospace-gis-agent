"""Durable headless pipelines. The worker loop owns advancement, HTTP only waits."""
from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from .reference_paths import substitute
from .registry import ToolError, get_registration
from .schemas import StrictModel
from .workspace_models import TaskCreate
from .workspace_store import now, version

ACTIVE = ('queued', 'running', 'cancelling')
MAX_CONCURRENT_STEP_TASKS = 2


class PipelineNode(StrictModel):
    id: str
    tool_id: str
    tool_version: str
    implementation_id: str | None
    input: dict[str, Any]
    refs: dict[str, str]
    publish: bool
    output_name: str
    task_id: str | None = None
    status: str = 'pending'
    error: str | None = None


class PipelineRun(StrictModel):
    pipeline_id: str
    project_id: str
    name: str
    use_cache: bool
    steps: list[PipelineNode]
    created_at: datetime
    updated_at: datetime
    status: Literal['running', 'cancelling', 'cancelled', 'succeeded', 'failed'] = 'running'
    failed_step: str | None = None
    error: str | None = None


def _load(c, project_id, pipeline_id):
    row = c.execute(
        'SELECT record FROM gis_pipeline_runs WHERE project_id=? AND id=?',
        (project_id, pipeline_id),
    ).fetchone()
    if row is None:
        raise ToolError('pipeline not found in project', 404)
    try:
        return PipelineRun.model_validate_json(row[0])
    except ValueError as exc:
        raise ToolError('管线记录无法读取，请检查服务版本和数据备份', 409) from exc


def _save(c, run):
    run.updated_at = now()
    c.execute('UPDATE gis_pipeline_runs SET status=?, record=? WHERE id=? AND project_id=?',
              (run.status, run.model_dump_json(), run.pipeline_id, run.project_id))


def _retry(c, project_id, request_key, fingerprint):
    if request_key is None:
        return None
    row = c.execute(
        'SELECT request_hash, id FROM gis_pipeline_runs WHERE project_id=? AND request_key=?',
        (project_id, request_key),
    ).fetchone()
    if row is None:
        return None
    if row[0] != fingerprint:
        raise ToolError('pipeline request_key already belongs to different input', 409)
    return row[1]


def previous_run(repo, project_id, payload):
    # A retry may arrive after published layers have changed the name resolution.
    # Match the original user request before resolving any shorthands again.
    fingerprint = version(payload.model_dump(mode='json', exclude={'wait_seconds', 'dry_run', 'request_key'}))
    with repo.store._connect() as c:
        return fingerprint, _retry(c, project_id, payload.request_key, fingerprint)


def create_pipeline(repo, project_id, payload, plan, fingerprint):
    nodes = []
    for sid in plan['order']:
        step = plan['by_id'][sid]
        spec = plan['registrations'][sid].spec
        nodes.append(PipelineNode(
            id=sid, tool_id=step.tool_id, tool_version=spec.version,
            implementation_id=step.implementation_id, input=plan['resolved_inputs'][sid],
            refs=plan['step_refs'][sid], publish=step.publish, output_name=step.output_name or spec.name,
        ))
    ts = now()
    run = PipelineRun(
        pipeline_id=f'pipe-{uuid4()}', project_id=project_id, name=payload.name, steps=nodes,
        use_cache=payload.use_cache, created_at=ts, updated_at=ts,
    )
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        existing = _retry(c, project_id, payload.request_key, fingerprint)
        if existing:
            return existing
        repo._project(c, project_id)
        # First task creation, cached publications and run state commit together.
        _advance(repo, c, run)
        c.execute(
            'INSERT INTO gis_pipeline_runs(id,project_id,request_key,request_hash,status,record) VALUES (?,?,?,?,?,?)',
            (run.pipeline_id, project_id, payload.request_key, fingerprint, run.status, run.model_dump_json()),
        )
    return run.pipeline_id


def _stop(repo, c, run):
    """Fence unstarted nodes before signalling existing task leases."""
    waiting = False
    for node in run.steps:
        if not node.task_id:
            if node.status == 'pending':
                node.status = 'skipped'
            continue
        task = repo._task(c, run.project_id, node.task_id)
        if task.status in ('queued', 'running'):
            task.status = 'cancelled' if task.status == 'queued' else 'cancelling'
            repo._save_task(c, task, 'pipeline stopped')
        node.status, node.error = task.status, task.error
        waiting |= task.status in ACTIVE
    # A worker can finish between the last scheduler tick and a cancellation.
    # Published outputs must keep their successful receipt in that case.
    if all(node.status == 'succeeded' for node in run.steps):
        run.status = 'succeeded'
    else:
        run.status = 'cancelling' if waiting else ('failed' if run.failed_step else 'cancelled')


def _advance(repo, c, run):
    if run.status == 'cancelling':
        _stop(repo, c, run)
        return
    records = {}
    for node in run.steps:
        if node.task_id:
            task = repo._task(c, run.project_id, node.task_id)
            records[node.id] = task
            node.status, node.error = task.status, task.error
            if task.status in ('failed', 'cancelled', 'cancelling'):
                run.failed_step = node.id
                run.error = task.error or task.status
                _stop(repo, c, run)
                return

    active = sum(t.status in ACTIVE for t in records.values())
    # Nodes are stored in topological order. Cache hits can release their children
    # in this same transaction, with no dependence on a waiting HTTP client.
    for node in run.steps:
        if active >= MAX_CONCURRENT_STEP_TASKS:
            break
        if node.status != 'pending' or any(
            parent not in records or records[parent].status != 'succeeded' for parent in node.refs.values()
        ):
            continue
        try:
            registration = get_registration(node.tool_id)
            if registration is None or registration.spec.version != node.tool_version:
                raise ToolError('工具版本已变化，请重新验证管线')
            def upstream(parent):
                artifact = records[parent].artifact_id
                if not artifact:
                    raise ToolError('上游步骤未生成可用的成果')
                return {'kind': 'artifact', 'id': artifact}

            data = substitute(node.input, node.refs, upstream)
            task = repo._create_task_in(c, run.project_id, TaskCreate(
                request_key=f'{run.pipeline_id}-{node.id}', tool_id=node.tool_id,
                implementation_id=node.implementation_id, input=data, output_name=node.output_name,
                publish_layer=node.publish, use_cache=run.use_cache,
            ))
        except (ToolError, ValueError) as exc:
            node.status = 'failed'
            node.error = str(exc)[:1000] if isinstance(exc, ToolError) else '步骤输入校验失败'
            run.failed_step, run.error = node.id, node.error
            _stop(repo, c, run)
            return
        node.task_id, node.status = task.id, task.status
        records[node.id] = task
        active += task.status in ACTIVE
    if all(n.status == 'succeeded' for n in run.steps):
        run.status = 'succeeded'


def advance_pipelines(repo):
    """Serialize each transition with task creation, cancellation and publication."""
    with repo.store._connect() as c:
        live = c.execute(
            "SELECT project_id,id FROM gis_pipeline_runs WHERE status IN ('running','cancelling')"
        ).fetchall()
    changed = False
    for project_id, key in live:
        with repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                run = _load(c, project_id, key)
            except ToolError:
                # Quarantine unreadable rows without logging user inputs or
                # preventing unrelated tasks from running after an upgrade.
                c.execute("UPDATE gis_pipeline_runs SET status='failed' WHERE project_id=? AND id=?",
                          (project_id, key))
                continue
            if run.status not in ACTIVE:
                continue
            before = run.model_dump_json()
            _advance(repo, c, run)
            if run.model_dump_json() != before:
                _save(c, run)
                changed = True
    return changed


def cancel_pipeline(repo, project_id, pipeline_id):
    with repo.store._connect() as c:
        c.execute('BEGIN IMMEDIATE')
        run = _load(c, project_id, pipeline_id)
        if run.status == 'running':
            _stop(repo, c, run)
            _save(c, run)
    return run


def get_pipeline(repo, project_id, pipeline_id):
    with repo.store._connect() as c:
        return _load(c, project_id, pipeline_id)


def list_pipelines(repo, project_id):
    with repo.store._connect() as c:
        repo._project(c, project_id)
        rows = c.execute("""
            SELECT id, CASE WHEN json_valid(record) THEN json_extract(record,'$.name') END, status, CASE WHEN json_valid(record) THEN json_extract(record,'$.created_at') END,
                   CASE WHEN json_valid(record) THEN json_extract(record,'$.updated_at') END
            FROM gis_pipeline_runs WHERE project_id=? ORDER BY rowid DESC LIMIT 100
        """, (project_id,)).fetchall()
    return [dict(zip(('pipeline_id', 'name', 'status', 'created_at', 'updated_at'), row)) for row in rows]
