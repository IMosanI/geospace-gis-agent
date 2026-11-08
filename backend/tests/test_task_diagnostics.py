import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import workspace_api
from app.workspace_models import ProjectCreate, TaskCreate
from app.workspace_store import WorkspaceStore
from app.task_diagnostics import TaskLog, LOG_LIMIT, RETAIN_ATTEMPTS, read_logs, report_exception
from app.task_diagnostics import redact
from app.task_runtime import TaskRunner


def task_fixture(store):
    repo = WorkspaceStore(store)
    project = repo.create_project(ProjectCreate(name='Diagnostic fixture'))
    task = repo.create_task(project.id, TaskCreate(request_key='diagnostics', tool_id='vector.buffer',
        input={'coordinate':[114.17,22.32], 'distance':100, 'unit':'m'}))
    return repo, project, task


def test_logs_are_bounded_redacted_and_keep_only_recent_attempts(isolated_store, monkeypatch):
    repo, project, task = task_fixture(isolated_store)
    monkeypatch.setenv('GEOSPACE_TEST_API_KEY', 'private-model-key')
    body = (b'ordinary diagnostic line\n' * 10000 +
            b'password=private-password token=private-token Bearer private-bearer\nhttps://user:private-db@host/path\nprivate-model-key\n')
    for attempt in range(1, 9):
        log = TaskLog(isolated_store, task.model_copy(update={'attempt': attempt}))
        log.start(io.BytesIO(body)); log.finish('timeout')
    result = read_logs(repo, project.id, task.id)
    assert len(result['attempts']) == RETAIN_ATTEMPTS
    for value in result['attempts']:
        assert len(value['log'].encode()) <= LOG_LIMIT
        assert 'private-' not in value['log'] and '[redacted]' in value['log']
        assert 'log_truncated' in value['log'] and 'timeout' in value['log']
    assert [value['attempt'] for value in result['attempts']] == [4,5,6,7,8]


def test_exception_report_retains_frames_without_locals_or_source_lines(capsys, monkeypatch):
    monkeypatch.setenv('MODEL_TOKEN', 'private-value')
    try:
        secret_local = 'never-serialize-this-local'
        raise RuntimeError('token=private-value')
    except RuntimeError as error:
        report_exception(error)
    output = capsys.readouterr().err
    assert 'RuntimeError' in output and 'test_task_diagnostics.py' in output
    assert secret_local not in output and 'private-value' not in output and '[redacted]' in output


def test_quoted_credentials_with_spaces_are_fully_redacted():
    text = redact('password="first secret words" api_key=\x27second secret words\x27')
    assert 'secret' not in text and 'words' not in text
    assert text.count('[redacted]') == 2


@pytest.mark.parametrize('start_failure', [False, True])
def test_runner_persists_start_or_worker_failure_diagnostics(isolated_store, monkeypatch, start_failure):
    from app.worker_process import spawn_worker
    repo, project, task = task_fixture(isolated_store)
    def spawn(command, **kwargs):
        if start_failure: raise OSError('synthetic launch failure')
        code = "import sys; (sys.stdin.buffer.read(1) if sys.argv[-1:] == ['--parent-gate'] else None); print('synthetic vendor failure', flush=True); sys.exit(3)"
        return spawn_worker([sys.executable, '-c', code], **kwargs)
    monkeypatch.setattr('app.task_runtime.spawn_worker', spawn)
    runner = TaskRunner(repo).start()
    try:
        deadline = time.monotonic() + 10
        while repo.get_task(project.id, task.id).status != 'failed' and time.monotonic() < deadline:
            time.sleep(.02)
        assert repo.get_task(project.id, task.id).status == 'failed'
        text = read_logs(repo, project.id, task.id)['attempts'][0]['log']
        assert 'start_failed' in text if start_failure else 'synthetic vendor failure' in text and 'worker_exited' in text
    finally: runner.stop()


def test_diagnostics_endpoint_enforces_project_ownership(isolated_store, monkeypatch):
    repo, project, task = task_fixture(isolated_store)
    other = repo.create_project(ProjectCreate(name='Other project'))
    log = TaskLog(isolated_store, task.model_copy(update={'attempt':1})); log.finish('start_failed')
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store:SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        assert client.get(f'/v1/projects/{project.id}/tasks/{task.id}/diagnostics').json()['attempts'][0]['attempt'] == 1
        assert client.get(f'/v1/projects/{other.id}/tasks/{task.id}/diagnostics').status_code == 404


def test_generated_client_contracts_match_backend():
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location('client_contract_generator', root/'scripts/generate_client_contracts.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    assert module.generate() == module.TARGET.read_text()
