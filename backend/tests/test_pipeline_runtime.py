"""Pipelines survive their HTTP request and retain project-level isolation."""
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from app.task_runtime import TaskRunner
from app.workspace_models import ProjectCreate
from app.workspace_store import WorkspaceStore

STEPS = [
    {'id': 'first', 'tool_id': 'vector.buffer', 'input': {
        'coordinate': [115.77, 28.92], 'distance': 100, 'unit': 'm',
    }, 'publish': True, 'output_name': 'first buffer'},
    {'id': 'next', 'tool_id': 'vector.buffer', 'input': {
        'source': {'step': 'first'}, 'distance': 50, 'unit': 'm',
    }, 'publish': True, 'output_name': 'second buffer'},
]


def submit(client, path, **opts):
    response = client.post(path, json={'steps': STEPS, 'use_cache': False, 'wait_seconds': 0, **opts})
    assert response.status_code == 200, response.text
    return response.json()


def project(repo):
    pid = repo.create_project(ProjectCreate(name='pipeline')).id
    return pid, f'/v1/projects/{pid}/pipelines'


def test_no_wait_resumes_after_service_restart_without_status_poll(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    pid, path = project(repo)
    with monkeypatch.context() as m:
        m.setattr(TaskRunner, 'start', lambda self: self)
        with TestClient(app) as client:
            result = submit(client, path, request_key='repeat')
            assert result['status'] == 'running'
            assert [s['status'] for s in result['steps']] == ['queued', 'pending']
            key = result['pipeline_id']
            assert submit(client, path, request_key='repeat')['pipeline_id'] == key
            assert len(repo.list_tasks(pid)) == 1

    with TestClient(app) as client:
        # No HTTP request should be necessary to start or maintain the scheduler.
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline and len(repo.get_project(pid).layers) != 2:
            time.sleep(0.05)
        assert len(repo.get_project(pid).layers) == 2
        final = client.get(f'{path}/{key}?wait_seconds=5').json()
        assert final['status'] == 'succeeded'
        assert [s['summary']['feature_count'] for s in final['steps']] == [1, 1]
        assert all(t['task_id'] and t['output_layer_id'] for t in final['outputs'])
        assert client.get(path).json()['pipelines'][0]['pipeline_id'] == key
        assert submit(client, path, request_key='repeat', wait_seconds=1)['steps'] == final['steps']
        assert client.post(f'{path}/{key}/cancel').json()['status'] == 'succeeded'
        assert len(repo.list_tasks(pid)) == 2
        assert len(repo.get_project(pid).layers) == 2


def test_concurrent_retry_conflict_scope_and_cancellation(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    pid, path = project(repo)
    _, other = project(repo)
    monkeypatch.setattr(TaskRunner, 'start', lambda self: self)
    with TestClient(app) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            runs = list(pool.map(lambda _: submit(client, path, request_key='r' * 128), range(4)))
        assert len({r['pipeline_id'] for r in runs}) == len(repo.list_tasks(pid)) == 1
        key = runs[0]['pipeline_id']
        assert client.post(path, json={'steps': STEPS, 'name': 'other', 'request_key': 'r' * 128}).status_code == 409
        assert client.get(f'{other}/{key}').status_code == 404
        assert client.post(f'{other}/{key}/cancel').status_code == 404
        assert client.get(other).json()['pipelines'] == []
        assert client.get(f'{path}/{key}?wait_seconds=61').status_code == 422
        for _ in range(2):
            cancelled = client.post(f'{path}/{key}/cancel').json()
            assert cancelled['status'] == 'cancelled'
            assert [s['status'] for s in cancelled['steps']] == ['cancelled', 'skipped']
        assert repo.list_tasks(pid)[0].status == 'cancelled'
        assert len(repo.list_tasks(pid)) == 1
        assert submit(client, path, request_key='r' * 128)['status'] == 'cancelled'


def test_timeout_keeps_run_and_failed_upstream_never_admits_downstream(isolated_store, monkeypatch):
    from app.pipeline_runtime import advance_pipelines
    repo = WorkspaceStore(isolated_store)
    pid, path = project(repo)
    monkeypatch.setattr(TaskRunner, 'start', lambda self: self)
    with TestClient(app) as client:
        waiting = submit(client, path, wait_seconds=1)
        assert waiting['status'] == 'running'
        task, token = repo.claim_task()
        repo.settle(pid, task.id, token, 'failed', 'upstream failed')
        assert advance_pipelines(repo)
        final = client.get(f"{path}/{waiting['pipeline_id']}").json()
        assert final['status'] == 'failed'
        assert final['failed_step'] == 'first'
        assert final['steps'][1]['status'] == 'skipped'
        assert final['error'] == 'upstream failed'
        assert len(repo.list_tasks(pid)) == 1
        assert not advance_pipelines(repo)


def test_cancel_active_task_fences_pending_dependents(isolated_store, monkeypatch):
    from app.pipeline_runtime import advance_pipelines
    repo = WorkspaceStore(isolated_store)
    pid, path = project(repo)
    monkeypatch.setattr(TaskRunner, 'start', lambda self: self)
    with TestClient(app) as client:
        key = submit(client, path)['pipeline_id']
        task, token = repo.claim_task()
        assert client.post(f'{path}/{key}/cancel').json()['status'] == 'cancelling'
        assert not repo.heartbeat(task.id, token)
        repo.settle(pid, task.id, token, 'cancelled')
        assert advance_pipelines(repo)
        assert client.get(f'{path}/{key}').json()['status'] == 'cancelled'
        assert len(repo.list_tasks(pid)) == 1
        assert not repo.get_project(pid).layers


def test_cancel_after_worker_finished_preserves_success(isolated_store, monkeypatch):
    from app.pipeline_runtime import advance_pipelines
    repo = WorkspaceStore(isolated_store)
    pid, path = project(repo)
    monkeypatch.setattr(TaskRunner, 'start', lambda self: self)
    with TestClient(app) as client:
        key = submit(client, path, steps=STEPS[:1])['pipeline_id']
        task, _ = repo.claim_task()
        with isolated_store._connect() as c:
            task.status = 'succeeded'
            repo._save_task(c, task, 'completed before cancellation')
        assert client.post(f'{path}/{key}/cancel').json()['status'] == 'succeeded'
        damaged = submit(client, path)['pipeline_id']
        with isolated_store._connect() as c:
            c.execute("UPDATE gis_pipeline_runs SET record='{}' WHERE id=?", (damaged,))
        advance_pipelines(repo)
        assert client.get(path).json()['pipelines'][0]['status'] == 'failed'
        assert client.get(f'{path}/{damaged}').status_code == 409
