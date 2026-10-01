"""Compile bounded task graphs before writes, then execute registered tools."""

from datetime import datetime, timezone
from uuid import uuid4

from .data import describe_collection, query_collection
from .geometry import polygon_mask, regional_crs
from .registry import ToolError, dispatch, get_registration, resolve_source
from .schemas import DataRef, DatasetField, NodeRef, StepRecord, WorkflowRecord, WorkflowRequest

MAX_WORKFLOW_BYTES = 128 * 1024
GEOMETRY_OUTPUTS = {"Feature", "FeatureCollection", "Feature|FeatureCollection"}


def compile_workflow(graph: WorkflowRequest, store):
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
        registrations[node.id] = registration
        deps = set(node.depends_on)
        if len(deps) != len(node.depends_on):
            raise ValueError("duplicate explicit dependency: " + node.id)
        raw = dict(node.input)
        refs = {}
        for slot in registration.reference_slots:
            value = raw.get(slot)
            if isinstance(value, dict) and "node_id" in value:
                reference = NodeRef.model_validate(value)
                refs[slot] = reference.node_id
                deps.add(reference.node_id)
                raw[slot] = {"kind": "artifact", "id": "compile-placeholder"}
        # Strict input models reject unknown arguments and NodeRefs anywhere
        # except the declared slots. Ordinary query values are never evaluated.
        data = registration.model.model_validate(raw)
        for dep in deps:
            if dep not in nodes:
                raise ValueError("missing dependency: " + dep)
        for slot in registration.reference_slots:
            if slot not in refs and getattr(data, slot, None) is not None:
                reference = getattr(data, slot)
                _, collection, _ = resolve_source(store, reference)
                if slot == "right":
                    polygon_mask(collection)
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
    states = {}
    for node_id in order:
        node, registration = nodes[node_id], registrations[node_id]
        raw = dict(node.input)
        sources = {}
        for slot in registration.reference_slots:
            if slot in references[node_id]:
                upstream = references[node_id][slot]
                if registrations[upstream].spec.output_kind not in GEOMETRY_OUTPUTS:
                    raise ValueError("non-geometry output cannot feed " + node_id + "." + slot)
                sources[slot] = states[upstream]
                raw[slot] = {"kind": "artifact", "id": "compile-placeholder"}
            elif raw.get(slot) is not None:
                descriptor, collection, _ = resolve_source(store, DataRef.model_validate(raw[slot]))
                sources[slot] = (descriptor, collection)
        if node.input.get("dataset_id") is not None:
            descriptor, collection, _ = resolve_source(store, DataRef(kind="dataset", id=node.input["dataset_id"]))
            sources["source"] = (descriptor, collection)
        data = registration.model.model_validate(raw)
        if node.tool_id == "vector.buffer":
            if "source" not in sources:
                # A single-point buffer always produces one polygon with the
                # documented metric properties, inferred without calculating.
                fields = [DatasetField(name=name, type=kind) for name, kind in [("tool_id", "string"), ("center", "mixed"), ("distance_m", "number"), ("source_crs", "string"), ("output_crs", "string"), ("calculation_crs", "string"), ("area_m2", "number")]]
                states[node_id] = (describe_collection("Point buffer contract", {"type": "FeatureCollection", "features": []}).model_copy(update={"feature_count": 1, "geometry_types": ["Polygon"], "fields": fields}), None)
            else:
                descriptor, collection = sources["source"]
                if collection is not None:
                    regional_crs(collection, data.distance * (1000 if data.unit == "km" else 1))
                states[node_id] = (descriptor.model_copy(update={"geometry_types": ["Polygon", "MultiPolygon"] if descriptor.feature_count else [], "fields": [] if data.dissolve else descriptor.fields}), None)
        elif node.tool_id == "data.describe":
            states[node_id] = sources["source"]
        elif node.tool_id == "vector.intersection":
            mask_descriptor, mask = sources["right"]
            if set(mask_descriptor.geometry_types) - {"Polygon", "MultiPolygon"}:
                raise ValueError("right reference must produce Polygon/MultiPolygon masks")
            if mask is not None:
                polygon_mask(mask)
            descriptor, _ = sources["left"]
            states[node_id] = (descriptor.model_copy(update={"geometry_types": ["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"]}), None)
        elif node.tool_id == "vector.query":
            descriptor, collection = sources["source"]
            if collection is not None:
                result = query_collection(descriptor, collection, data)
                states[node_id] = (describe_collection("Query preflight", result), result)
            else:
                fields = {field.name: field.type for field in descriptor.fields}
                if data.field is not None:
                    if data.field not in fields:
                        raise ValueError("unknown field: " + data.field)
                    required = "number" if data.operator in ("gte", "lte") else "string" if data.operator == "contains" else None
                    if required and fields[data.field] not in (required, "mixed"):
                        raise ValueError(data.operator + " requires a field containing " + required + " values")
                states[node_id] = (descriptor, None)
        else:
            # Developer-registered extensions still compile through their own
            # strict input model. Unknown geometric details stay conservative;
            # a custom output cannot promise a polygon mask without a contract.
            kinds = ["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"] if registration.spec.output_kind in GEOMETRY_OUTPUTS else []
            states[node_id] = (describe_collection("Extension output contract", {"type": "FeatureCollection", "features": []}).model_copy(update={"geometry_types": kinds}), None)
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
        raw = dict(node.input)
        for slot, upstream in references[node_id].items():
            raw[slot] = {"kind": "artifact", "id": by_id[upstream].artifact_id}
        step.status = "running"
        record.execution_order.append(node_id)
        store.save_workflow(record)
        run = dispatch(node.tool_id, raw, store, graph.context, persist_failure=True)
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
