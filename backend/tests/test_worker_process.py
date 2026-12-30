"""Real process-tree checks; also runnable with the bundled Python, without pytest."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.worker_process import spawn_worker


TREE_SCRIPT = '''
import os, subprocess, sys, time
from pathlib import Path
if sys.argv[-1:] == ['--parent-gate']:
    sys.argv.pop()
    if sys.stdin.buffer.read(1) != b'1':
        raise SystemExit(1)
role, directory, mode = sys.argv[1:]
root = Path(directory)
# Publish only complete PID files, including on a busy filesystem.
pending = root / (role + '.tmp')
pending.write_text(str(os.getpid()))
pending.replace(root / (role + '.pid'))
if role != 'leaf':
    subprocess.Popen([sys.executable, __file__, 'child' if role == 'root' else 'leaf', directory, mode],
                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
if role == 'root' and mode == 'exit':
    while not (root / 'release').exists():
        time.sleep(.02)
else:
    time.sleep(60)
'''


def eventually(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError('condition did not become true before timeout')


def alive(pid):
    if sys.platform == 'darwin':
        # macOS has no /proc. A zombie has exited but may still have a PID.
        status = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'stat='],
                                capture_output=True, text=True)
        if status.returncode not in (0, 1):
            raise RuntimeError(status.stderr)
        return bool(status.stdout.strip()) and not status.stdout.strip().startswith('Z')
    if os.name != 'nt':
        try:
            return Path(f'/proc/{pid}/stat').read_text().split(') ')[1][0] != 'Z'
        except (FileNotFoundError, ProcessLookupError):
            return False
    from ctypes import wintypes
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        if ctypes.get_last_error() != 87:  # ERROR_INVALID_PARAMETER: process is gone
            raise ctypes.WinError(ctypes.get_last_error())
        return False
    try:
        return api.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT
    finally:
        api.CloseHandle(handle)


class WorkerProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='geospace-tree-')
        self.root = Path(self.temp.name)
        self.script = self.root / 'vendor_fixture.py'
        self.script.write_text(TREE_SCRIPT)
        self.addCleanup(self.temp.cleanup)

    def command(self, mode='sleep'):
        return [sys.executable, str(self.script), 'root', str(self.root), mode]

    def tree_pids(self):
        eventually(lambda: all((self.root / (role + '.pid')).exists() and
                               (self.root / (role + '.pid')).read_text() for role in ('root', 'child', 'leaf')))
        return [int((self.root / (role + '.pid')).read_text()) for role in ('root', 'child', 'leaf')]

    def assert_dead(self, pids):
        eventually(lambda: not any(alive(pid) for pid in pids))

    def test_terminate_stops_worker_child_and_grandchild(self):
        from app.task_runtime import TaskRunner
        process = spawn_worker(self.command(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            pids = self.tree_pids()
            self.assertTrue(all(alive(pid) for pid in pids))
            TaskRunner._terminate(process)
            self.assert_dead(pids)
        finally:
            TaskRunner._terminate(process)

    @unittest.skipUnless(os.name == 'nt', 'Windows Job Object lifetime')
    def test_worker_exit_closes_job_and_removes_remaining_descendants(self):
        process = spawn_worker(self.command('exit'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            pids = self.tree_pids()
            (self.root / 'release').touch()
            eventually(lambda: process.poll() is not None)
            self.assert_dead(pids)
        finally:
            process.kill()
            process.wait(timeout=5)

    @unittest.skipUnless(os.name == 'nt', 'Windows Job Object admission')
    def test_assignment_failure_never_releases_worker_or_starts_vendor(self):
        from app.worker_process import _WindowsJob
        with patch.object(_WindowsJob, 'assign', side_effect=OSError('injected assignment failure')):
            with self.assertRaisesRegex(OSError, 'assignment failure'):
                spawn_worker(self.command(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertEqual(list(self.root.glob('*.pid')), [])

    def run_task_tree(self, action):
        from app.modules import bootstrap
        from app.registry import ToolError, dispatch
        from app.store import Store
        from app.task_runtime import TaskRunner
        from app.workspace_models import ProjectCreate, TaskCreate
        from app.workspace_store import TaskOutputStore, WorkspaceStore
        bootstrap()
        repo = WorkspaceStore(Store(self.root / 'tasks.sqlite3'))
        project = repo.create_project(ProjectCreate(name='Process-tree cancellation fixture'))
        task = repo.create_task(project.id, TaskCreate(request_key='tree-task', tool_id='vector.buffer',
            input={'coordinate': [114.17, 22.32], 'distance': 100, 'unit': 'm'}))
        runner = TaskRunner(repo, timeout=2 if action == 'timeout' else 30)
        with patch('app.task_runtime.spawn_worker', side_effect=lambda command, **kw: spawn_worker(self.command(), **kw)):
            runner.start()
            try:
                pids = self.tree_pids()
                with repo.store._connect() as c:
                    token = c.execute('SELECT lease_token FROM gis_tasks WHERE id=?', (task.id,)).fetchone()[0]
                if action == 'cancel':
                    repo.cancel_task(project.id, task.id)
                elif action == 'stop':
                    runner.stop()
                expected = {'cancel': 'cancelled', 'timeout': 'failed', 'stop': 'queued'}[action]
                eventually(lambda: repo.get_task(project.id, task.id).status == expected)
                self.assert_dead(pids)
                saved = repo.get_task(project.id, task.id)
                self.assertIsNone(saved.artifact_id)
                self.assertIsNone(saved.output_layer_id)
                self.assertEqual(repo.get_project(project.id).layers, [])
                from app.task_diagnostics import read_logs
                diagnostic = read_logs(repo, project.id, task.id)['attempts']
                self.assertEqual(len(diagnostic), 1)
                reason = {'cancel':'cancelled', 'timeout':'timeout', 'stop':'service_stopped'}[action]
                self.assertIn(reason, diagnostic[0]['log'])
                with self.assertRaises(ToolError):
                    dispatch(task.request.tool_id, task.request.input,
                             TaskOutputStore(repo, project.id, task.id, token), task.request.context)
                with repo.store._connect() as c:
                    self.assertEqual(c.execute('SELECT count(*) FROM artifacts').fetchone()[0], 0)
            finally:
                runner.stop()
                self.assertFalse(runner._thread.is_alive())

    def test_cancelled_task_stops_tree_and_fences_late_results(self):
        self.run_task_tree('cancel')

    def test_timeout_stops_tree_and_fences_late_results(self):
        self.run_task_tree('timeout')

    def test_service_stop_stops_tree_and_fences_late_results(self):
        self.run_task_tree('stop')

    def test_real_worker_bootstrap_can_commit_success(self):
        from app.modules import bootstrap
        from app.store import Store
        from app.workspace_models import ProjectCreate, TaskCreate
        from app.workspace_store import WorkspaceStore
        bootstrap()
        repo = WorkspaceStore(Store(self.root / 'success.sqlite3'))
        project = repo.create_project(ProjectCreate(name='Worker bootstrap fixture'))
        task = repo.create_task(project.id, TaskCreate(request_key='real-worker', tool_id='vector.buffer',
            input={'coordinate': [114.17, 22.32], 'distance': 100, 'unit': 'm'}))
        _, token = repo.claim_task()
        # Explicit source path also exercises current code with an isolated
        # Windows embeddable Python whose _pth ignores PYTHONPATH.
        backend = str(Path(__file__).resolve().parents[1])
        bootstrap_code = f'import sys,runpy; sys.path.insert(0,{backend!r}); runpy.run_module("app.task_worker",run_name="__main__")'
        process = spawn_worker([sys.executable, '-c', bootstrap_code, str(repo.store.path), project.id, task.id, token],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(process.wait(timeout=20), 0)
            saved = repo.get_task(project.id, task.id)
            self.assertEqual(saved.status, 'succeeded', saved.error)
            self.assertIsNotNone(saved.artifact_id)
            self.assertEqual(len(repo.get_project(project.id).layers), 1)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
