"""Compile bounded task graphs before writes, then execute registered tools."""

from datetime import datetime, timezone
from pydantic import TypeAdapter
from uuid import uuid4

from .data import describe_collection
from .registry import ToolError, dispatch, get_registration, resolve_source, SourceState, resolve_reference
from .resource_models import RasterRef
from .schemas import DataRef, NodeRef, StepRecord, WorkflowRecord, WorkflowRequest
from .reference_paths import entries, substitute

MAX_WORKFLOW_BYTES = 128 * 1024
def geometry_output(output_kind):
    return bool(output_kind) and set(output_kind.split("|")) <= {"Feature", "FeatureCollection"}



def compile_workflow(graph: WorkflowRequest, store, *, warnings=None):
    from .extensions import require_tool
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes):
        raise ValueError("node ids must be unique")
    output_id = graph.output_node_id or graph.nodes[-1].id
    if output_id not in nodes:
        raise ValueError("output_node_id does not exist")
    dependencies, references, registrations = {}, {}, {}
    for node in graph.nodes:
        registration = get_registration(node.tool_id)
        if registration is None:
            raise ValueError("unknown tool_id: " + node.tool_id)
        require_tool(node.tool_id, store)
        if registration.provider=="postgis":raise ValueError("database operations require the project task API; import their snapshot before a legacy workflow")
        registrations[node.id] = registration
        deps = set(node.depends_on)
        if len(deps) != len(node.depends_on):
            raise ValueError("duplicate explicit dependency: " + node.id)
        raw = dict(node.input)
        refs = {}
        for path, slot, value in entries(registration, raw):
            if isinstance(value, dict) and "node_id" in value:
                reference = NodeRef.model_validate({'node_id': value['node_id']})
                refs[path] = reference.node_id
                deps.add(reference.node_id)
        raw = substitute(raw, refs, lambda _: {'kind':'artifact','id':'compile-placeholder'})
        # Strict input models reject unknown arguments and NodeRefs anywhere
        # except the declared slots. Ordinary query values are never evaluated.
        data = registration.model.model_validate(raw)
        for dep in deps:
            if dep not in nodes:
                raise ValueError("missing dependency: " + dep)
        for slot in registration.reference_slots:
            if slot not in refs and getattr(data, slot, None) is not None:
                reference = getattr(data, slot)
                resolve_reference(store, reference, registration.reference_types.get(slot,"geometry"))
        for slot in registration.reference_lists:
            for index, reference in enumerate(getattr(data,slot,[]) or []):
                if f'{slot}:{index}' not in refs:
                    resolve_reference(store,reference,registration.reference_types.get(slot,'geometry'))
        if getattr(data, "dataset_id", None) is not None:
            resolve_source(store, DataRef(kind="dataset", id=data.dataset_id))
        dependencies[node.id], references[node.id] = deps, refs
    order, remaining = [], dict(dependencies)
    while remaining:
        ready = [node.id for node in graph.nodes if node.id in remaining and not remaining[node.id]]
        if not ready:
            raise ValueError("workflow contains a dependency cycle")
        for node_id in ready:
            order.append(node_id)
            remaining.pop(node_id)
        for deps in remaining.values():
            deps.difference_update(ready)
    # Propagate exact results of cheap, read-only queries when their sources
    # are known. Validate fields, filtered mask types and regional resource
    # limits before any tool run is saved. Geometry calculations stay runtime.
    states, kinds_by_node = {}, {}
    for node_id in order:
        node, registration = nodes[node_id], registrations[node_id]
        raw = dict(node.input)
        sources = {}
        for slot in registration.reference_slots:
            if slot in references[node_id]:
                upstream = references[node_id][slot]
                expected=registration.reference_types.get(slot,'geometry')
                kind=kinds_by_node[upstream]
                if not (kind=='RasterResult' if expected=='raster' else geometry_output(kind)):
                    raise ValueError('incompatible output type cannot feed '+node_id+'.'+slot)
                sources[slot] = states[upstream]
                raw[slot] = {"kind": "artifact", "id": "compile-placeholder"}
            elif raw.get(slot) is not None:
                descriptor, collection, _ = resolve_reference(store, TypeAdapter(registration.model.model_fields[slot].annotation).validate_python(raw[slot]), registration.reference_types.get(slot,"geometry"))
                sources[slot] = SourceState(descriptor, None if registration.reference_types.get(slot)=="raster" else collection)
        if node.input.get("dataset_id") is not None:
            descriptor, collection, _ = resolve_source(store, DataRef(kind="dataset", id=node.input["dataset_id"]))
            sources["source"] = SourceState(descriptor, collection)
        raw = substitute(raw, references[node_id], lambda _: {'kind':'artifact','id':'compile-placeholder'})
        data = registration.model.model_validate(raw)
        for slot in registration.reference_lists:
            sources[slot] = []
            for index, reference in enumerate(getattr(data, slot, []) or []):
                kind = registration.reference_types.get(slot, 'geometry')
                upstream = references[node_id].get(f'{slot}:{index}')
                if upstream is not None:
                    output = kinds_by_node[upstream]
                    if not (output == 'RasterResult' if kind == 'raster' else geometry_output(output)):
                        raise ValueError('incompatible output type cannot feed '+node_id+'.'+slot)
                    sources[slot].append(states[upstream])
                    continue
                descriptor, collection, _ = resolve_reference(store, reference, kind)
                sources[slot].append(SourceState(descriptor, None if kind == 'raster' else collection))
        kinds_by_node[node_id] = registration.spec.output_kind
        if node.tool_id == 'qgis.run':
            from .model_builder.processing import describe
            from .qgis_processing.executor import validate
            contract, kinds_by_node[node_id] = describe(raw)
            def descriptors(slot):
                return [(None if f'{slot}:{i}' in references[node_id] else state.descriptor, None, None)
                        for i, state in enumerate(sources[slot])]
            validate(data, contract, descriptors('sources'), descriptors('rasters'), planning=True)
            if data.algorithm_id in ('native:fixgeometries','native:dissolve','native:zonalstatisticsfb','native:clip','native:reprojectlayer'):
                index = int(data.bindings['INPUT'].split(':')[1])
                parent = sources['sources'][index].descriptor
                states[node_id] = SourceState(parent.model_copy(update={'fields': []}), fields_known=False)
                continue
            if kinds_by_node[node_id] == 'RasterResult' and sources['rasters']:
                # Grid and output validity are confirmed against the published artifact.
                parent = sources['rasters'][0].descriptor
                states[node_id] = SourceState(parent.model_copy(update={'count': 1}), fields_known=False)
                continue
        if registration.preflight is not None:
            state = registration.preflight(data, sources)
            states[node_id] = state if isinstance(state, SourceState) else SourceState(*state)
            if warnings is not None and node.tool_id == 'raster.index':
                from .spectral_tools import index_band_warnings
                # Upstream contracts can inherit names from an input even
                # when the tool changes the band order or the pixel meaning.
                descriptor = None if 'source' in references[node_id] else sources['source'].descriptor
                warnings.extend({'node_id': node_id, **item} for item in index_band_warnings(data, descriptor))
        else:
            # Unknown geometry details are conservative; no mask/field promises.
            kinds = ["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"] if geometry_output(kinds_by_node[node_id]) else []
            states[node_id] = SourceState(describe_collection("Extension output contract", {"type": "FeatureCollection", "features": []}).model_copy(update={"geometry_types": kinds}), fields_known=False)
    return order, references, output_id


def execute_workflow(graph: WorkflowRequest, store, compiled):
    order, references, output_id = compiled
    record = WorkflowRecord(id=str(uuid4()), name=graph.name,
                            status="running", created_at=datetime.now(timezone.utc),
                            context=graph.context, graph=graph.model_dump(mode="json"),
                            nodes=[StepRecord(id=node.id, tool_id=node.tool_id) for node in graph.nodes])
    by_id = {step.id: step for step in record.nodes}
    requests = {node.id: node for node in graph.nodes}
    store.save_workflow(record)
    for node_id in order:
        step, node = by_id[node_id], requests[node_id]
        raw = substitute(node.input, references[node_id], lambda upstream: {'kind':'artifact','id':by_id[upstream].artifact_id})
        step.status = "running"
        record.execution_order.append(node_id)
        store.save_workflow(record)
        run = dispatch(node.tool_id, raw, store, graph.context, persist_failure=True, admitted=True)
        step.run_id, step.artifact_id, step.error = run.id, run.artifact_id, run.error
        step.status = run.status
        if run.status == "failed":
            record.status, record.error = "failed", "Node " + node_id + ": " + (run.error or "execution failed")
            for pending in record.nodes:
                if pending.status == "pending":
                    pending.status = "skipped"
                    pending.error = "skipped after node failure: " + node_id
            store.save_workflow(record)
            return record
        store.save_workflow(record)
    record.status = "succeeded"
    record.final_artifact_id = by_id[output_id].artifact_id
    store.save_workflow(record)
    return record
