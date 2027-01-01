"""Durable declarative multi-step project pipelines with preflight and caching."""
from copy import deepcopy
import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError, field_validator

from .model_builder.models import NodeId
from .preflight import preflight_task, resolve_layer_shorthands
from .reference_paths import entries
from .json_values import validate_web_json_numbers
from .pipeline_runtime import (
    ACTIVE, cancel_pipeline, create_pipeline, get_pipeline, list_pipelines, previous_run,
)
from .registry import ToolError, get_registration
from .schemas import StrictModel
from .task_runtime import runner_for
from .workflows import geometry_output
from .workspace_api import Repo, _notify_runner, call
from .workspace_models import Identifier, Name

router = APIRouter(tags=['Declarative GIS pipelines'])


class PipelineStep(StrictModel):
    id: NodeId
    tool_id: Identifier
    implementation_id: Identifier | None = None
    input: dict[str, Any]
    output_name: Name | None = None
    publish: bool = Field(default=False, strict=True)

    @field_validator('input')
    @classmethod
    def finite_input(cls, value):
        validate_web_json_numbers(value)
        return value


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
                # Freeze a type-checked input with refs ready for substitute().
                resolved_inputs[sid] = placeholder_input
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
            'area_label': meta.get('area_label'),
            'area_method': meta.get('area_method'),
            'area_m2': meta.get('area_m2'),
            'area_km2': meta.get('area_km2'),
        }
    return {
        'type': atype,
        'title': body.get('title'),
        'format': body.get('format'),
        'report': body.get('report') or (body.get('metadata') or {}).get('report'),
    }


def _receipt(repo, run):
    steps, outputs = [], []
    receipt = run.model_dump(mode='json', exclude={'steps', 'use_cache', 'project_id'})
    receipt.update(order=[node.id for node in run.steps], steps=steps)
    for node in run.steps:
        item = {'id': node.id, 'tool_id': node.tool_id, 'status': node.status, 'task_id': node.task_id,
                'depends_on': sorted(set(node.refs.values())), 'error': node.error}
        if node.task_id:
            task = repo.get_task(run.project_id, node.task_id)
            item['cache_hit'] = bool((task.execution or {}).get('cache_hit'))
            if node.status == 'succeeded':
                summary = _compact_artifact_summary(repo.store, task.artifact_id)
                item.update(
                    artifact_id=task.artifact_id,
                    output_resource=task.output_resource.model_dump() if task.output_resource else None,
                    output_kind=task.output_kind,
                    output_layer_id=task.output_layer_id, summary=summary,
                )
                if node.publish or task.output_layer_id or (summary and summary.get('type') == 'MapLayout'):
                    outputs.append(item)
        steps.append(item)
    receipt['outputs'] = outputs
    if run.failed_step:
        from .task_diagnostics import read_logs
        failed = next(node for node in run.steps if node.id == run.failed_step)
        if failed.task_id:
            try:
                receipt['diagnostics'] = read_logs(repo, run.project_id, failed.task_id)
            except (ToolError, OSError):
                receipt['diagnostics'] = None
    return receipt


def _wait(repo, project_id, pipeline_id, seconds):
    deadline = time.monotonic() + seconds
    runner = runner_for(repo.store)
    while True:
        run = get_pipeline(repo, project_id, pipeline_id)
        remaining = deadline - time.monotonic()
        if run.status not in ACTIVE or remaining <= 0:
            return _receipt(repo, run)
        runner.wait_state_change(min(1.0, remaining))


@router.get('/v1/projects/{project_id}/pipelines')
def pipelines(project_id: str, repo: Repo):
    return {'pipelines': call(list_pipelines, repo, project_id)}


@router.get('/v1/projects/{project_id}/pipelines/{pipeline_id}')
def pipeline_status(project_id: str, pipeline_id: str, repo: Repo, wait_seconds: int = Query(0, ge=0, le=60)):
    return call(_wait, repo, project_id, pipeline_id, wait_seconds)


@router.post('/v1/projects/{project_id}/pipelines/{pipeline_id}/cancel')
def pipeline_cancel(project_id: str, pipeline_id: str, repo: Repo):
    run = call(cancel_pipeline, repo, project_id, pipeline_id)
    _notify_runner(repo.store)
    return _receipt(repo, run)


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
        if not payload.dry_run:
            fingerprint, existing = call(previous_run, repo, project_id, payload)
            if existing:
                return call(_wait, repo, project_id, existing, payload.wait_seconds)
        plan, issues = call(_compile_pipeline, repo, project_id, payload)
        if issues:
            return JSONResponse(status_code=422, content={'valid': False, 'issues': issues})
        if payload.dry_run:
            return {'valid': True, 'dry_run': True, 'order': plan['order'], 'steps': plan['compiled_steps']}
        pipeline_id = call(create_pipeline, repo, project_id, payload, plan, fingerprint)
        _notify_runner(repo.store)
        return call(_wait, repo, project_id, pipeline_id, payload.wait_seconds)

    return await run_in_threadpool(run_sync)
