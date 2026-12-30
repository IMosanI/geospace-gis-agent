"""Project-owned model revisions and idempotent immutable run snapshots."""
from uuid import uuid4
from ..registry import ToolError
from ..workspace_store import now, version
from .models import ModelRecord, ModelRun, ModelStep, input_snapshot
from .compiler import compile_model

def reviewed_inputs_match(graph, reviewed, resolved):
    """Accept compiler aliases for a reviewed wired input, never a hidden fixed port.

    The compiler freezes both an input node and its concrete downstream tool
    port(s). The desktop UI reviews node IDs, not compiler implementation keys.
    An independently fixed reference—even to a reviewed resource—is not a
    reviewed wire, and cannot acquire consent merely by sharing the same value.
    """
    inputs = {n.id for n in graph.nodes if n.kind == 'input'}
    tools = {n.id for n in graph.nodes if n.kind == 'tool'}
    if inputs != set(reviewed):
        return False
    expected = dict(reviewed)
    for edge in graph.edges:
        if edge.source in inputs and edge.target in tools:
            ref = reviewed[edge.source]
            alias = 'fixed:' + edge.target + ':' + edge.target_port + ':' + ref['id']
            if alias in resolved:
                expected[alias] = ref
    return expected == resolved


def input_review(graph, resolved):
    """Bind validation to this graph and every concrete resource, including fixed ports."""
    receipt = {'expected_input_digest': version({'graph': graph.model_dump(mode='json'), 'inputs': resolved})}
    nodes = {n.id: resolved[n.id] for n in graph.nodes if n.kind == 'input'}
    if reviewed_inputs_match(graph, nodes, resolved):
        receipt['expected_inputs'] = nodes
    return receipt


class ModelRepository:
    def __init__(self, repo):
        self.repo = repo
        with repo.store._connect() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS gis_models(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gis_model_runs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,request_key TEXT NOT NULL,request_hash TEXT NOT NULL,status TEXT NOT NULL,record TEXT NOT NULL,UNIQUE(project_id,request_key));
                CREATE INDEX IF NOT EXISTS gis_model_runs_queue ON gis_model_runs(status);
            ''')

    def _model(self, c, project_id, model_id):
        row = c.execute('SELECT record FROM gis_models WHERE project_id=? AND id=?',(project_id,model_id)).fetchone()
        if row is None: raise ToolError('model not found in project',404)
        return ModelRecord.model_validate_json(row[0])

    def list_models(self, project_id):
        with self.repo.store._connect() as c:
            self.repo._project(c,project_id)
            return [ModelRecord.model_validate_json(row[0]) for row in c.execute('SELECT record FROM gis_models WHERE project_id=? ORDER BY rowid DESC LIMIT 100',(project_id,))]

    def get_model(self, project_id, model_id):
        with self.repo.store._connect() as c: return self._model(c,project_id,model_id)

    def save_model(self, project_id, request, model_id=None):
        with self.repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE')
            project = self.repo._project(c,project_id)
            snapshot = input_snapshot(project, request.graph)
            if model_id is None:
                if request.revision is not None: raise ToolError('new model cannot have a revision')
                if c.execute('SELECT COUNT(*) FROM gis_models WHERE project_id=?',(project_id,)).fetchone()[0]>=100: raise ToolError('project supports at most 100 saved models',413)
                model = ModelRecord(id=str(uuid4()),project_id=project_id,graph=request.graph,created_at=now(),updated_at=now(),saved_inputs=snapshot)
                c.execute('INSERT INTO gis_models VALUES (?,?,?)',(model.id,project_id,model.model_dump_json()))
            else:
                model = self._model(c,project_id,model_id)
                if request.revision != model.revision: raise ToolError('模型已被修改，请重新载入后保存',409)
                model.graph=request.graph;model.revision+=1;model.updated_at=now()
                model.saved_inputs = snapshot
                c.execute('UPDATE gis_models SET record=? WHERE id=?',(model.model_dump_json(),model.id))
            return model

    def delete_model(self, project_id, model_id, revision):
        with self.repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE');model=self._model(c,project_id,model_id)
            if model.revision != revision: raise ToolError('模型已被修改，请重新载入后删除',409)
            c.execute('DELETE FROM gis_models WHERE id=?',(model_id,))
        return {'deleted':model_id}

    def create_run(self, project_id, request):
        fingerprint = version(request.model_dump(mode='json',exclude={'request_key'},exclude_none=True))
        # Populate installed metadata before taking SQLite's writer lock. The
        # transaction below still checks revision, input versions and admission.
        with self.repo.store._connect() as read:
            previous = read.execute('SELECT 1 FROM gis_model_runs WHERE project_id=? AND request_key=?',
                                    (project_id, request.request_key)).fetchone()
            draft = None if previous else self._model(read, project_id, request.model_id)
        if draft and draft.revision == request.revision:
            from ..extensions import require_tool
            from .processing import describe
            for node in draft.graph.nodes:
                if getattr(node, 'tool_id', None) == 'qgis.run':
                    require_tool('qgis.run', self.repo.store)
                    describe(node.parameters)
        with self.repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE');project = self.repo._project(c,project_id)
            existing=c.execute('SELECT request_hash,record FROM gis_model_runs WHERE project_id=? AND request_key=?',(project_id,request.request_key)).fetchone()
            if existing:
                if existing[0]!=fingerprint:raise ToolError('model request_key belongs to different input',409)
                return ModelRun.model_validate_json(existing[1])
            model=self._model(c,project_id,request.model_id)
            if request.revision!=model.revision:raise ToolError('模型版本已变化，请重新载入',409)
            if c.execute("SELECT COUNT(*) FROM gis_model_runs WHERE project_id=? AND status IN ('queued','running','cancelling')",(project_id,)).fetchone()[0]>=4:raise ToolError('本工程最多同时执行 4 个模型',429)
            reviewed = None
            if request.expected_inputs is not None:
                reviewed = {node: ref.model_dump(mode='json') for node, ref in request.expected_inputs.items()}
                by_layer = {layer.id: layer.resource.model_dump(mode='json') for layer in project.layers}
                current = {n.id: by_layer.get(n.layer_id) for n in model.graph.nodes if n.kind == 'input'}
                if current != reviewed:
                    # Reject even if the new binding is missing or would now
                    # fail tool/geometry preflight for a different reason.
                    raise ToolError('输入绑定已变化，请重新核对模型输入和版本', 409)
            compiled=compile_model(self.repo,project_id,model.graph)
            if reviewed is not None and not reviewed_inputs_match(model.graph, reviewed, compiled['resolved_inputs']):
                raise ToolError('模型包含未审核的固定输入，请重新检查模型连线', 409)
            if request.expected_input_digest is not None:
                current = input_review(model.graph, compiled['resolved_inputs'])
                if current['expected_input_digest'] != request.expected_input_digest:
                    raise ToolError('模型或输入版本已变化，请重新检查并确认', 409)
            run=ModelRun(id=str(uuid4()),project_id=project_id,model_id=model.id,revision=model.revision,status='queued',created_at=now(),updated_at=now(),graph=model.graph,research_reference=model.research_reference,steps=[ModelStep(id=node.id,kind=node.kind) for node in model.graph.nodes],**compiled)
            c.execute('INSERT INTO gis_model_runs VALUES (?,?,?,?,?,?)',(run.id,project_id,request.request_key,fingerprint,run.status,run.model_dump_json()))
            return run

    def _run(self,c,project_id,run_id):
        row=c.execute('SELECT record FROM gis_model_runs WHERE project_id=? AND id=?',(project_id,run_id)).fetchone()
        if row is None:raise ToolError('model run not found in project',404)
        return ModelRun.model_validate_json(row[0])

    def get_run(self,project_id,run_id):
        with self.repo.store._connect() as c:return self._run(c,project_id,run_id)

    def list_runs(self,project_id):
        with self.repo.store._connect() as c:
            self.repo._project(c,project_id)
            return [ModelRun.model_validate_json(row[0]) for row in c.execute('SELECT record FROM gis_model_runs WHERE project_id=? ORDER BY rowid DESC LIMIT 50',(project_id,))]

    def save_run_in(self,c,run):
        run.updated_at=now()
        c.execute('UPDATE gis_model_runs SET status=?,record=? WHERE id=?',(run.status,run.model_dump_json(),run.id))

    def cancel_run(self,project_id,run_id):
        with self.repo.store._connect() as c:
            c.execute('BEGIN IMMEDIATE');run=self._run(c,project_id,run_id)
            if run.status in ('queued','running'):
                run.status='cancelling'
                for step in run.steps:
                    if step.task_id:
                        task=self.repo._task(c,project_id,step.task_id)
                        if task.status in ('queued','running'):
                            task.status='cancelled' if task.status=='queued' else 'cancelling'
                            self.repo._save_task(c,task,'model cancellation requested')
                self.save_run_in(c,run)
            return run
