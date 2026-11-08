"""Local process runner; durable GIS metadata outlives every UI and Agent."""

import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from .workspace_store import WorkspaceStore
from .worker_process import spawn_worker
from .task_diagnostics import TaskLog


class TaskRunner:
    def __init__(self, repository: WorkspaceStore, *, concurrency=2, timeout=180):
        self.repository = repository
        self.concurrency = concurrency
        self.timeout = timeout
        self._stop = threading.Event()
        self._thread = None
        self._start_lock = threading.Lock()
        self._broker = None
        from .model_builder.store import ModelRepository
        self.models = ModelRepository(repository)

    def start(self):
        with self._start_lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, name="geospace-gis-tasks", daemon=True)
                self._thread.start()
        return self

    @staticmethod
    def _terminate(process):
        if process.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
            process.wait(timeout=0.5)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            if process.poll() is None:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
                process.wait(timeout=1)

    def _loop(self):
        active = {}
        try:
            while not self._stop.is_set():
                try:
                    for task_id, (task, token, process, started, log) in list(active.items()):
                        if process.poll() is not None:
                            log.finish("worker_exited", exit_code=process.poll())
                            self.repository.settle(task.project_id, task_id, token, "failed", "GIS worker exited without committing a result")
                            if task.request.tool_id=='python.run':
                                from .python_gis import cleanup
                                cleanup(self.repository.store,task_id)
                            del active[task_id]
                        elif not self.repository.heartbeat(task_id, token):
                            self._terminate(process)
                            log.finish("cancelled")
                            self.repository.settle(task.project_id, task_id, token, "cancelled")
                            if task.request.tool_id=='python.run':
                                from .python_gis import cleanup
                                cleanup(self.repository.store,task_id)
                            del active[task_id]
                        elif time.monotonic() - started > (min(self.timeout,task.request.input.get('timeout',30)) if task.request.tool_id=='python.run' else self.timeout):
                            self._terminate(process)
                            log.finish("timeout")
                            self.repository.settle(task.project_id, task_id, token, "failed", "GIS worker exceeded execution timeout")
                            if task.request.tool_id=='python.run':
                                from .python_gis import cleanup
                                cleanup(self.repository.store,task_id)
                            del active[task_id]
                    self.repository.recover_leases()
                    from .model_builder.runtime import advance_models
                    advance_models(self.models)
                    while len(active) < self.concurrency and not self._stop.is_set():
                        claimed = self.repository.claim_task()
                        if claimed is None:
                            break
                        task, token = claimed
                        env = os.environ.copy()
                        backend = str(Path(__file__).resolve().parents[1])
                        env["PYTHONPATH"] = backend + os.pathsep + env.get("PYTHONPATH", "")
                        log=TaskLog(self.repository.store,task)
                        try:
                            from .registry import get_registration
                            registration=get_registration(task.request.tool_id)
                            if registration is not None and registration.provider=="postgis":
                                if self._broker is None:
                                    from .database.broker import DatabaseBroker
                                    self._broker=DatabaseBroker(self.repository)
                                env["GEOSPACE_TASK_BROKER"]=self._broker.origin
                            else:env.pop("GEOSPACE_TASK_BROKER",None)
                            process = spawn_worker([sys.executable, "-X", "utf8", "-m", "app.task_worker", str(self.repository.store.path.resolve()), task.project_id, task.id, token],
                                cwd=backend, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                            log.start(process.stdout)
                        except OSError as error:
                            log.finish("start_failed", error_type=type(error).__name__)
                            self.repository.settle(task.project_id, task.id, token, "failed", "GIS worker could not start")
                            continue
                        active[task.id] = (task, token, process, time.monotonic(), log)
                except sqlite3.OperationalError:
                    # A temporary writer lock must not strand durable jobs.
                    # Lease expiry fences any worker whose heartbeat was delayed.
                    self._stop.wait(0.25)
                self._stop.wait(0.15)
        finally:
            for task, token, process, _, log in active.values():
                try:
                    self._terminate(process)
                    log.finish("service_stopped")
                finally:
                    try:
                        # Requeue validated computations, never publication side effects.
                        self.repository.settle(task.project_id, task.id, token, 'failed' if task.request.tool_id=='python.run' else 'queued', 'Python执行因服务停止而中断；请检查后重新提交。' if task.request.tool_id=='python.run' else None)
                        if task.request.tool_id=='python.run':
                            from .python_gis import cleanup
                            cleanup(self.repository.store,task.id)
                    except sqlite3.Error:
                        # The expired durable lease remains the recovery path.
                        pass

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=6)
        if self._broker is not None:
            self._broker.stop();self._broker=None


_runners = {}
_lock = threading.Lock()


def runner_for(store):
    key = str(store.path.resolve())
    with _lock:
        runner = _runners.get(key)
        if runner is None or (runner._thread is not None and not runner._thread.is_alive()):
            runner = TaskRunner(WorkspaceStore(store)).start()
            _runners[key] = runner
        return runner


def stop_all():
    with _lock:
        runners = list(_runners.values())
        _runners.clear()
    for runner in runners:
        runner.stop()
