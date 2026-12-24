"""Local process runner with warm worker reuse and event-driven wakeups."""

import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from .workspace_store import WorkspaceStore
from .worker_process import spawn_worker, spawn_warm_worker
from .task_diagnostics import TaskLog

_ORIGINAL_SPAWN_WORKER = spawn_worker
_WARM_IDLE_TTL = 180.0
_WARM_MAX_JOBS = 50


class _WarmWorker:
    def __init__(self, process, wake_callback):
        self.process = process
        self.wake_callback = wake_callback
        self.jobs_run = 0
        self.last_used = time.monotonic()
        self.dead = False
        self.reply = None
        self.job_done = threading.Event()
        self._reader = threading.Thread(target=self._read_loop, name="geospace-warm-reader", daemon=True)
        self._reader.start()

    def _read_loop(self):
        try:
            stream = self.process.stdout
            if stream is None:
                return
            for raw in stream:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("done"):
                    self.reply = msg
                    self.job_done.set()
                    self.wake_callback()
        except Exception:
            pass
        finally:
            self.dead = True
            self.job_done.set()
            self.wake_callback()

    def dispatch(self, db_path, project_id, task_id, token):
        self.reply = None
        self.job_done.clear()
        payload = json.dumps(
            {"db": db_path, "project_id": project_id, "task_id": task_id, "token": token},
            ensure_ascii=False,
        )
        self.process.stdin.write((payload + "\n").encode("utf-8"))
        self.process.stdin.flush()
        self.jobs_run += 1
        self.last_used = time.monotonic()


class TaskRunner:
    def __init__(self, repository: WorkspaceStore, *, concurrency=2, timeout=180):
        self.repository = repository
        self.concurrency = concurrency
        self.timeout = timeout
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._state_cond = threading.Condition()
        self._thread = None
        self._start_lock = threading.Lock()
        self._broker = None
        self._idle_warm: list[_WarmWorker] = []
        from .model_builder.store import ModelRepository
        self.models = ModelRepository(repository)

    def notify(self):
        self._wake.set()
        with self._state_cond:
            self._state_cond.notify_all()

    def _notify_state(self):
        with self._state_cond:
            self._state_cond.notify_all()

    def wait_state_change(self, timeout: float = 1.0):
        with self._state_cond:
            self._state_cond.wait(timeout=max(0.01, timeout))

    def start(self):
        with self._start_lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._wake.clear()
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
            process.wait(timeout=2)
        except ProcessLookupError:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except ProcessLookupError:
                pass  # Exited between the timeout and the signal.
            process.wait(timeout=5)

    def _warm_pool_enabled(self):
        return (
            spawn_worker is _ORIGINAL_SPAWN_WORKER
            and os.environ.get("GEOSPACE_WARM_WORKERS", "1") != "0"
        )

    @staticmethod
    def _warm_eligible(task, registration):
        if registration is None or registration.provider != "python":
            return False
        if task.request.tool_id in ("python.run", "qgis.run"):
            return False
        impl = (
            task.execution.get("implementation_id")
            if task.execution and task.execution.get("location") == "gis-service"
            else task.request.implementation_id
        )
        return impl in (None, "python", "native")

    def _reap_idle_warm(self, *, force_all=False):
        now_t = time.monotonic()
        kept = []
        for w in self._idle_warm:
            if force_all or w.dead or w.process.poll() is not None or (now_t - w.last_used) > _WARM_IDLE_TTL:
                self._terminate(w.process)
            else:
                kept.append(w)
        self._idle_warm = kept

    def _acquire_warm_worker(self, backend, env):
        self._reap_idle_warm()
        while self._idle_warm:
            w = self._idle_warm.pop()
            if not w.dead and w.process.poll() is None and w.jobs_run < _WARM_MAX_JOBS:
                return w
            self._terminate(w.process)
        process = spawn_warm_worker(
            [sys.executable, "-X", "utf8", "-m", "app.task_worker", "--warm"],
            cwd=backend,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        return _WarmWorker(process, self._wake.set)

    def _finish_warm_worker(self, warm, log):
        process = warm.process
        reply = warm.reply or {}
        exit_code = reply.get("exit_code", process.poll() if process.poll() is not None else 1)
        captured = reply.get("log", "")
        log.start(io.BytesIO(captured.encode("utf-8", errors="replace")))
        log.finish("worker_exited", exit_code=exit_code)
        if (
            not warm.dead
            and process.poll() is None
            and exit_code == 0
            and warm.jobs_run < _WARM_MAX_JOBS
            and len(self._idle_warm) < self.concurrency
        ):
            warm.last_used = time.monotonic()
            self._idle_warm.append(warm)
        else:
            self._terminate(process)

    def _task_timeout_limit(self, task):
        if task.request.tool_id == "python.run":
            return min(self.timeout, task.request.input.get("timeout", 30))
        if task.request.tool_id.startswith("earthengine."):
            return max(self.timeout, 300)
        return self.timeout

    def _cleanup_cancelled_python(self, task):
        if task.request.tool_id == "python.run":
            from .python_gis import cleanup
            cleanup(self.repository.store, task.id)

    def _loop(self):
        active = {}
        try:
            while not self._stop.is_set():
                changed = False
                try:
                    self._reap_idle_warm()
                    for task_id, entry in list(active.items()):
                        task, token, process, started, log, warm = entry
                        finished_warm = warm is not None and warm.job_done.is_set()
                        exited_cold = warm is None and process.poll() is not None

                        if finished_warm or exited_cold:
                            if warm is not None:
                                self._finish_warm_worker(warm, log)
                            else:
                                log.finish("worker_exited", exit_code=process.poll())
                            self.repository.settle(
                                task.project_id,
                                task_id,
                                token,
                                "failed",
                                "GIS worker exited without committing a result",
                            )
                            self._cleanup_cancelled_python(task)
                            del active[task_id]
                            changed = True
                        elif not self.repository.heartbeat(task_id, token):
                            committed = self.repository.get_task(task.project_id, task_id)
                            if committed.status in ("succeeded", "failed") and warm is not None and warm.job_done.wait(timeout=0.5):
                                self._finish_warm_worker(warm, log)
                                del active[task_id]
                                changed = True
                                continue
                            self._terminate(process)
                            if warm is not None:
                                warm.dead = True
                                log.start(io.BytesIO(b""))
                            log.finish("cancelled")
                            self.repository.settle(task.project_id, task_id, token, "cancelled")
                            self._cleanup_cancelled_python(task)
                            del active[task_id]
                            changed = True
                        elif time.monotonic() - started > self._task_timeout_limit(task):
                            self._terminate(process)
                            if warm is not None:
                                warm.dead = True
                                log.start(io.BytesIO(b""))
                            log.finish("timeout")
                            self.repository.settle(task.project_id, task_id, token, "failed", "GIS worker exceeded execution timeout")
                            self._cleanup_cancelled_python(task)
                            del active[task_id]
                            changed = True

                    self.repository.recover_leases()
                    from .model_builder.runtime import advance_models
                    from .pipeline_runtime import advance_pipelines
                    if advance_pipelines(self.repository):
                        changed = True
                    if advance_models(self.models, batch=True):
                        changed = True

                    while len(active) < self.concurrency and not self._stop.is_set():
                        claimed = self.repository.claim_task()
                        if claimed is None:
                            break
                        task, token = claimed
                        env = os.environ.copy()
                        backend = str(Path(__file__).resolve().parents[1])
                        env["PYTHONPATH"] = backend + os.pathsep + env.get("PYTHONPATH", "")
                        log = TaskLog(self.repository.store, task)
                        db_path = str(self.repository.store.path.resolve())
                        try:
                            from .registry import get_registration
                            registration = get_registration(task.request.tool_id)
                            if registration is not None and registration.provider == "postgis":
                                if self._broker is None:
                                    from .database.broker import DatabaseBroker
                                    self._broker = DatabaseBroker(self.repository)
                                env["GEOSPACE_TASK_BROKER"] = self._broker.origin
                            else:
                                env.pop("GEOSPACE_TASK_BROKER", None)

                            if self._warm_pool_enabled() and self._warm_eligible(task, registration):
                                warm = self._acquire_warm_worker(backend, env)
                                warm.dispatch(db_path, task.project_id, task.id, token)
                                process = warm.process
                            else:
                                warm = None
                                process = spawn_worker(
                                    [sys.executable, "-X", "utf8", "-m", "app.task_worker", db_path, task.project_id, task.id, token],
                                    cwd=backend,
                                    env=env,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT,
                                )
                                log.start(process.stdout)
                        except OSError as error:
                            log.finish("start_failed", error_type=type(error).__name__)
                            self.repository.settle(task.project_id, task.id, token, "failed", "GIS worker could not start")
                            changed = True
                            continue
                        active[task.id] = (task, token, process, time.monotonic(), log, warm)
                        changed = True
                except sqlite3.OperationalError:
                    # A temporary writer lock must not strand durable jobs.
                    # Lease expiry fences any worker whose heartbeat was delayed.
                    self._stop.wait(0.1)

                if changed:
                    self._notify_state()

                self._wake.wait(timeout=0.15)
                self._wake.clear()
        finally:
            self._reap_idle_warm(force_all=True)
            for task, token, process, _, log, warm in active.values():
                try:
                    self._terminate(process)
                    if warm is not None:
                        log.start(io.BytesIO(b""))
                    log.finish("service_stopped")
                finally:
                    try:
                        # Requeue validated computations, never publication side effects.
                        self.repository.settle(
                            task.project_id,
                            task.id,
                            token,
                            "failed" if task.request.tool_id == "python.run" else "queued",
                            "Python执行因服务停止而中断；请检查后重新提交。" if task.request.tool_id == "python.run" else None,
                        )
                        self._cleanup_cancelled_python(task)
                    except sqlite3.Error:
                        pass
            self._notify_state()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._notify_state()
        if self._thread:
            self._thread.join(timeout=6)
        self._reap_idle_warm(force_all=True)
        if self._broker is not None:
            self._broker.stop()
            self._broker = None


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
