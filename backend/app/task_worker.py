"""One isolated GIS execution; publication is fenced by a durable lease."""

import sys
from pydantic import ValidationError

from .registry import ToolError, dispatch
from .store import Store
from .workspace_store import TaskOutputStore, WorkspaceStore


def run(path, project_id, task_id, token):
    repository = WorkspaceStore(Store(path, recover_workflows=False))
    task = repository.get_task(project_id, task_id)
    sink = TaskOutputStore(repository, project_id, task_id, token)
    try:
        dispatch(task.request.tool_id, task.request.input, sink, task.request.context,
                 task.request.prompt, persist_failure=True, admitted=True, implementation_id=task.execution['implementation_id'] if task.execution and task.execution.get('location')=='gis-service' else task.request.implementation_id)
    except (ToolError, ValueError, ValidationError) as error:
        message = str(error)[:2000] if not isinstance(error, ValidationError) else "tool input validation failed"
        repository.settle(project_id, task_id, token, "failed", message)
    except Exception as error:
        repository.settle(project_id, task_id, token, "failed", "GIS worker failed (" + type(error).__name__ + ")")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(2)
    run(*sys.argv[1:])
