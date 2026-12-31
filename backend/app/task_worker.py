"""Isolated GIS task execution (one-shot CLI and pre-warmed worker daemon)."""

import gc
import io
import json
import os
import sys


def run(path, project_id, task_id, token):
    from pydantic import ValidationError
    from .registry import ToolError, dispatch
    from .store import Store
    from .workspace_store import TaskOutputStore, WorkspaceStore

    repository = WorkspaceStore(Store(path, recover_workflows=False))
    task = repository.get_task(project_id, task_id)
    sink = TaskOutputStore(repository, project_id, task_id, token)
    try:
        repository.validate_frozen_task(task)
        dispatch(
            task.request.tool_id,
            task.request.input,
            sink,
            task.request.context,
            task.request.prompt,
            persist_failure=True,
            admitted=True,
            implementation_id=(
                task.execution['implementation_id']
                if task.execution and task.execution.get('location') == 'gis-service'
                else task.frozen_implementation or task.request.implementation_id
            ),
        )
    except (ToolError, ValueError, ValidationError) as error:
        from .task_diagnostics import report_exception
        report_exception(error)
        message = str(error)[:2000] if not isinstance(error, ValidationError) else "tool input validation failed"
        repository.settle(project_id, task_id, token, "failed", message)
    except Exception as error:
        from .task_diagnostics import report_exception
        report_exception(error)
        repository.settle(project_id, task_id, token, "failed", "GIS worker failed (" + type(error).__name__ + ")")


def run_warm_loop():
    proto_fd = os.dup(1)
    proto_out = os.fdopen(proto_fd, 'w', encoding='utf-8', buffering=1)
    orig_stdout, orig_stderr = sys.stdout, sys.stderr
    try:
        # Redirect stdout away from the JSON control pipe before importing libraries.
        sys.stdout = sys.stderr
        from .modules import bootstrap
        bootstrap()
        # Pre-import heavy geospatial packages once for all subsequent jobs.
        for mod in ('numpy', 'shapely', 'pyproj', 'rasterio', 'matplotlib'):
            try:
                __import__(mod)
            except Exception:
                pass
        proto_out.write('{"ready":true}\n')
        proto_out.flush()

        for line in sys.stdin:
            raw = line.strip()
            if not raw:
                continue
            job = json.loads(raw)
            if job.get('stop'):
                break
            capture = io.StringIO()
            exit_code = 0
            sys.stdout = capture
            sys.stderr = capture
            try:
                run(job['db'], job['project_id'], job['task_id'], job['token'])
            except Exception as error:
                exit_code = 1
                try:
                    from .task_diagnostics import report_exception
                    report_exception(error)
                except Exception:
                    capture.write(f'Warm worker fatal error: {type(error).__name__}: {error}\n')
            finally:
                sys.stdout = orig_stdout
                sys.stderr = orig_stderr
                gc.collect()
            proto_out.write(
                json.dumps(
                    {
                        'done': True,
                        'task_id': job['task_id'],
                        'exit_code': exit_code,
                        'log': capture.getvalue()[-65536:],
                    },
                    ensure_ascii=False,
                )
                + '\n'
            )
            proto_out.flush()
            if exit_code != 0:
                raise SystemExit(1)
    finally:
        sys.stdout = orig_stdout
        sys.stderr = orig_stderr
        try:
            proto_out.close()
        except OSError:
            pass


if __name__ == "__main__":
    if sys.argv[-1:] == ['--parent-gate']:
        sys.argv.pop()
        if sys.stdin.buffer.read(1) != b'1':
            raise SystemExit(1)
    if sys.argv[1:] == ['--warm']:
        run_warm_loop()
        raise SystemExit(0)
    if len(sys.argv) != 5:
        raise SystemExit(2)
    run(*sys.argv[1:])
