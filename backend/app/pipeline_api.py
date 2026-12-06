"""Declarative ephemeral multi-step project pipelines with preflight and caching."""
from copy import deepcopy
import json
import time
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError

from .model_builder.models import NodeId
from .preflight import preflight_task, resolve_layer_shorthands
from .reference_paths import entries, substitute
from .registry import ToolError, get_registration
from .schemas import StrictModel
from .task_runtime import runner_for
from .workflows import geometry_output
from .workspace_api import Repo, _notify_runner
from .workspace_models import Identifier, Name, TaskCreate

router = APIRouter(tags=['Declarative GIS pipelines'])
MAX_CONCURRENT_STEP_TASKS = 2


class PipelineStep(StrictModel):
    id: NodeId
    tool_id: Identifier
    implementation_id: Identifier | None = None
    input: dict[str, Any]
    output_name: Name | None = None
    publish: bool = Field(default=False, strict=True)


class PipelineRequest(StrictModel):
    name: Name = 'Pipeline'
    request_key: Identifier | None = None
    use_cache: bool = Field(default=True, strict=True)
    dry_run: bool = Field(default=False, strict=True)
    wait_seconds: int = Field(default=60, ge=0, le=60, strict=True)
    steps: list[PipelineStep] = Field(min_length=1, max_length=24)


def _strip_ref_keys(value):
    return {k: v for k, v in value.items() if k not in ('step', 'layer', 'layer_id', 'kind', 'id', 'version')}


def _compile_pipeline(repo, project_id: str, request: PipelineRequest):
    project = repo.get_project(project_id)
    by_id = {step.id: step for step in request.steps}
    if len(by_id) != len(request.steps):
        return None, [{'code': 'duplicate_step_id', 'message': 'Pipeline step IDs must be unique.'}]

    issues: list[dict[str, Any]] = []
    deps: dict[str, set[str]] = {}
    step_refs: dict[str, dict[str, str]] = {}
    resolved_inputs: dict[str, dict[str, Any]] = {}
    registrations = {}

    for step in request.steps:
        if step.tool_id == 'python.run':
            issues.append({'code': 'headless_unsupported', 'step_id': step.id, 'message': 'python.run scripts require interactive human confirmation and cannot execute inside a pipeline.'})
            continue
        if step.implementation_id and step.implementation_id.startswith('browser'):
            issues.append({'code': 'headless_unsupported', 'step_id': step.id, 'message': f'Browser implementation "{step.implementation_id}" is not allowed in headless pipelines.'})
            continue
        reg = get_registration(step.tool_id)
        if reg is None:
            issues.append({'code': 'unknown_tool', 'step_id': step.id, 'message': f'Unknown tool_id "{step.tool_id}"'})
            continue
        registrations[step.id] = reg

        try:
            normalized_input, _ = resolve_layer_shorthands(step.input, project)
        except ToolError as error:
            issues.append({'code': 'layer_resolution_error', 'step_id': step.id, 'message': str(error)})
            continue

        refs: dict[str, str] = {}
        step_deps: set[str] = set()
        for path, _slot, val in entries(reg, normalized_input):
            if isinstance(val, dict) and isinstance(val.get('step'), str):
                target = val['step'].strip()
                if target not in by_id:
                    issues.append({'code': 'unknown_step_ref', 'step_id': step.id, 'field': path, 'message': f'Unknown upstream step "{target}"'})
                elif target == step.id:
                    issues.append({'code': 'self_dependency', 'step_id': step.id, 'field': path, 'message': 'Step cannot reference itself'})
                else:
                    refs[path] = target
                    step_deps.add(target)

        deps[step.id] = step_deps
        step_refs[step.id] = refs
        resolved_inputs[step.id] = normalized_input

    if issues:
        return None, issues

    # Topological sort + cycle check
    order: list[str] = []
    remaining = {sid: set(sdeps) for sid, sdeps in deps.items()}
    while remaining:
        ready = [step.id for step in request.steps if step.id in remaining and not remaining[step.id]]
        if not ready:
            return None, [{'code': 'dependency_cycle', 'message': 'Pipeline steps contain a circular dependency.'}]
        for sid in ready:
            order.append(sid)
            remaining.pop(sid)
        for sdeps in remaining.values():
            sdeps.difference_update(ready)

    # Edge type compatibility + synchronous preflight for root (static-input) steps
    compiled_steps = []
    for sid in order:
        step = by_id[sid]
        reg = registrations[sid]
        refs = step_refs[sid]
        raw_copy = deepcopy(resolved_inputs[sid])

        for path, upstream_id in refs.items():
            upstream_reg = registrations[upstream_id]
            slot_name = path.partition(':')[0]
            expected = reg.reference_types.get(slot_name, 'geometry')
            out_kind = upstream_reg.spec.output_kind
            compatible = (out_kind == 'RasterResult') if expected == 'raster' else geometry_output(out_kind)
            if not compatible:
                issues.append({
                    'code': 'incompatible_step_output',
                    'step_id': sid,
                    'field': path,
                    'message': f'Upstream step "{upstream_id}" ({out_kind}) cannot feed "{sid}.{path}" (expected {expected}).',
                })

        if refs:
            # Validate static schema shape using type-compatible artifact placeholder.
            placeholder_input = deepcopy(raw_copy)
            for path in refs:
                slot, sep, idx = path.partition(':')
                prev = placeholder_input[slot][int(idx)] if sep else placeholder_input[slot]
                stub = {**_strip_ref_keys(prev), 'kind': 'artifact', 'id': 'pipeline-placeholder'}
                if sep:
                    placeholder_input[slot][int(idx)] = stub
                else:
                    placeholder_input[slot] = stub
            try:
                reg.model.model_validate(placeholder_input)
            except ValidationError as error:
                for err in error.errors(include_context=False, include_input=False):
                    issues.append({
                        'code': 'validation_error',
                        'step_id': sid,
                        'field': '.'.join(str(p) for p in err.get('loc', ())),
                        'message': err.get('msg', 'invalid input'),
                    })
            compiled_steps.append({
                'id': sid,
                'tool_id': step.tool_id,
                'depends_on': sorted(deps[sid]),
                'publish': step.publish,
                'cache_hit': False,
            })
        else:
            pf = preflight_task(
                repo,
                project_id,
                tool_id=step.tool_id,
                raw_input=raw_copy,
                implementation_id=step.implementation_id,
                use_cache=request.use_cache,
            )
            if not pf['valid']:
                for iss in pf['issues']:
                    issues.append({'step_id': sid, **iss})
            else:
                resolved_inputs[sid] = pf['resolved_input']
                compiled_steps.append({
                    'id': sid,
                    'tool_id': step.tool_id,
                    'depends_on': [],
                    'publish': step.publish,
                    'cache_hit': pf['cache_hit'],
                })

    if issues:
        return None, issues

    return {
        'order': order,
        'by_id': by_id,
        'deps': deps,
        'step_refs': step_refs,
        'resolved_inputs': resolved_inputs,
        'registrations': registrations,
        'compiled_steps': compiled_steps,
    }, []


def _compact_artifact_summary(store, artifact_id: str | None) -> dict[str, Any] | None:
    if not artifact_id:
        return None
    loaded = store.get_artifact(artifact_id)
    if loaded is None:
        return None
    body = loaded[0]
    atype = body.get('type')
    if atype in ('Feature', 'FeatureCollection'):
        feats = body.get('features') if atype == 'FeatureCollection' else [body]
        return {'type': atype, 'feature_count': len(feats or [])}
    if atype == 'RasterResult':
        ras = body.get('raster') or {}
        meta = body.get('metadata') or {}
        return {
            'type': 'RasterResult',
            'raster_id': ras.get('id'),
            'crs': ras.get('crs'),
            'bounds': ras.get('bounds'),
            'width': ras.get('width'),
            'height': ras.get('height'),
            'report': meta.get('report'),
            'selected_count': meta.get('selected_count'),
            'area_m2': meta.get('area_m2'),
            'area_km2': meta.get('area_km2'),
        }
    return {
        'type': atype,
        'title': body.get('title'),
        'format': body.get('format'),
        'report': body.get('report') or (body.get('metadata') or {}).get('report'),
    }


def _execute_pipeline(repo, project_id: str, request: PipelineRequest, plan: dict[str, Any]):
    pipeline_id = request.request_key or f'pipe-{uuid4()}'
    order = plan['order']
    by_id = plan['by_id']
    deps = plan['deps']
    step_refs = plan['step_refs']
    resolved_inputs = plan['resolved_inputs']
    registrations = plan['registrations']

    states: dict[str, str] = {sid: 'pending' for sid in order}
    task_ids: dict[str, str] = {}
    records: dict[str, Any] = {}
    outputs: list[dict[str, Any]] = []
    runner = runner_for(repo.store)
    waiter = getattr(runner, 'wait_state_change', None)
    deadline = time.monotonic() + request.wait_seconds

    while True:
        # 1. Refresh running step tasks
        active_ids: list[str] = []
        failed_sid: str | None = None
        for sid in order:
            if states[sid] in ('queued', 'running', 'cancelling'):
                t = repo.get_task(project_id, task_ids[sid])
                records[sid] = t
                states[sid] = t.status
                if t.status in ('failed', 'cancelled'):
                    failed_sid = failed_sid or sid
                elif t.status in ('queued', 'running', 'cancelling'):
                    active_ids.append(sid)

        if failed_sid is not None:
            for active_sid in active_ids:
                repo.cancel_task(project_id, task_ids[active_sid])
            _notify_runner(repo.store)
            fail_task = records[failed_sid]
            diag = None
            try:
                from .task_diagnostics import read_logs
                diag = read_logs(repo, project_id, fail_task.id)
            except Exception:
                pass
            return {
                'pipeline_id': pipeline_id,
                'name': request.name,
                'status': 'failed',
                'failed_step': failed_sid,
                'error': fail_task.error or fail_task.status,
                'diagnostics': diag,
                'steps': [
                    {
                        'id': sid,
                        'tool_id': by_id[sid].tool_id,
                        'status': states[sid],
                        'task_id': task_ids.get(sid),
                        'error': records[sid].error if sid in records else None,
                    }
                    for sid in order
                ],
            }

        # 2. Admit dependency-ready steps (cache hits resolve immediately without consuming worker slots)
        submitted_new = False
        for sid in order:
            if states[sid] != 'pending':
                continue
            if any(states[parent] != 'succeeded' for parent in deps[sid]):
                continue
            if len(active_ids) >= MAX_CONCURRENT_STEP_TASKS:
                continue

            step = by_id[sid]
            reg = registrations[sid]
            refs = step_refs[sid]
            raw_input = deepcopy(resolved_inputs[sid])
            for path, upstream_id in refs.items():
                upstream_art = records[upstream_id].artifact_id
                slot, sep, idx = path.partition(':')
                prev = raw_input[slot][int(idx)] if sep else raw_input[slot]
                resolved_ref = {**_strip_ref_keys(prev), 'kind': 'artifact', 'id': upstream_art}
                if sep:
                    raw_input[slot][int(idx)] = resolved_ref
                else:
                    raw_input[slot] = resolved_ref

            req = TaskCreate(
                request_key=f'{pipeline_id}-{sid}',
                tool_id=step.tool_id,
                implementation_id=step.implementation_id,
                input=raw_input,
                output_name=step.output_name or reg.spec.name,
                publish_layer=step.publish,
                use_cache=request.use_cache,
            )
            task = repo.create_task(project_id, req)
            task_ids[sid] = task.id
            records[sid] = task
            states[sid] = task.status
            if task.status == 'succeeded':
                submitted_new = True
            elif task.status in ('queued', 'running', 'cancelling'):
                active_ids.append(sid)
                submitted_new = True
            else:
                failed_sid = sid
                break

        if submitted_new:
            _notify_runner(repo.store)

        if failed_sid is not None:
            continue

        if all(states[sid] == 'succeeded' for sid in order):
            step_summaries = []
            for sid in order:
                t = records[sid]
                summary = _compact_artifact_summary(repo.store, t.artifact_id)
                entry = {
                    'id': sid,
                    'tool_id': by_id[sid].tool_id,
                    'status': t.status,
                    'task_id': t.id,
                    'artifact_id': t.artifact_id,
                    'output_resource': {'kind': 'artifact', 'id': t.artifact_id} if t.artifact_id else None,
                    'output_layer_id': t.output_layer_id,
                    'cache_hit': bool((t.execution or {}).get('cache_hit')),
                    'summary': summary,
                }
                step_summaries.append(entry)
                if by_id[sid].publish or t.output_layer_id or (summary and summary.get('type') == 'MapLayout'):
                    outputs.append(entry)
            return {
                'pipeline_id': pipeline_id,
                'name': request.name,
                'status': 'succeeded',
                'order': order,
                'steps': step_summaries,
                'outputs': outputs,
            }

        # Re-loop immediately if new ready steps or cache hits unlocked downstream steps
        if submitted_new and not active_ids:
            continue

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {
                'pipeline_id': pipeline_id,
                'name': request.name,
                'status': 'running',
                'order': order,
                'steps': [
                    {
                        'id': sid,
                        'tool_id': by_id[sid].tool_id,
                        'status': states[sid],
                        'task_id': task_ids.get(sid),
                        'artifact_id': records[sid].artifact_id if sid in records else None,
                        'output_layer_id': records[sid].output_layer_id if sid in records else None,
                    }
                    for sid in order
                ],
            }

        if callable(waiter):
            waiter(min(1.0, remaining))
        else:
            time.sleep(min(0.1, remaining))


@router.post('/v1/projects/{project_id}/pipelines')
async def run_pipeline(project_id: str, request: Request, repo: Repo):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1024 * 1024:
            raise HTTPException(413, 'pipeline request exceeds 1 MiB')
        body.extend(chunk)
    try:
        payload = PipelineRequest.model_validate(json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_context=False, include_input=False)) from error
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, 'pipeline request must contain valid JSON') from None

    def run_sync():
        try:
            plan, issues = _compile_pipeline(repo, project_id, payload)
        except ToolError as error:
            raise HTTPException(error.status_code, str(error)) from error
        if issues:
            return JSONResponse(status_code=422, content={'valid': False, 'issues': issues})
        if payload.dry_run:
            return {'valid': True, 'dry_run': True, 'order': plan['order'], 'steps': plan['compiled_steps']}
        return _execute_pipeline(repo, project_id, payload, plan)

    return await run_in_threadpool(run_sync)
