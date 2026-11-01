"""Compile project-bound graphs using the registered tool preflight contract."""
from pydantic import ValidationError
from ..registry import ToolError, get_registration, list_tools, iter_references
from types import SimpleNamespace
from ..schemas import WorkflowNode
from ..workflows import compile_workflow, geometry_output
from ..workspace_models import ResourceRef

class GraphError(ToolError):
    def __init__(self, message, node_id=None):
        super().__init__(message)
        self.node_id = node_id


def output_type(kind):
    return 'vector' if geometry_output(kind) else 'raster' if kind == 'RasterResult' else 'document'


def model_catalog(store=None):
    tools, excluded = [], []
    for spec in list_tools(store):
        registration = get_registration(spec.id)
        if registration.provider == 'postgis' or spec.id in ('qgis.run','python.run','python.env'):
            excluded.append({'id': spec.id, 'reason': 'Import a database snapshot first; dynamic QGIS ports use the dedicated tool window.'})
            continue
        schema = spec.input_schema
        tools.append({**spec.model_dump(mode='json'), 'output_type': output_type(spec.output_kind),
            'ports': [{'name': slot, 'kind': 'cloud' if registration.reference_types.get(slot) == 'resource' else 'raster' if registration.reference_types.get(slot) == 'raster' else 'vector',
                       'required': slot in schema.get('required', [])} for slot in registration.reference_slots],
            'reference_lists': list(registration.reference_lists)})
    return {'tools': tools, 'excluded': excluded, 'graph_version': 1}


def compile_model(repo, project_id, graph):
    from ..extensions import require_tool
    project = repo.get_project(project_id)
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes): raise GraphError('节点 ID 重复')
    if len({edge.id for edge in graph.edges}) != len(graph.edges): raise GraphError('连接 ID 重复')
    if not any(node.kind == 'output' for node in graph.nodes): raise GraphError('请添加输出节点以保存成果')
    types, inputs, raw_inputs, versions, incoming = {}, {}, {}, {}, {}
    for node in graph.nodes:
        if node.kind == 'input':
            layer = next((layer for layer in project.layers if layer.id == node.layer_id), None)
            if layer is None: raise GraphError('请选择本工程中的有效输入图层', node.id)
            types[node.id] = repo.resource_info(layer.resource)['kind']
            if types[node.id] not in ('vector', 'raster'):
                raise GraphError('WMS是在线地图图层，不能作为模型分析输入', node.id)
            inputs[node.id] = layer.resource.model_dump(mode='json')
        elif node.kind == 'tool':
            reg = get_registration(node.tool_id)
            if reg is None or reg.provider == 'postgis' or node.tool_id in ('qgis.run','python.run','python.env'):
                raise GraphError('工具不可用于模型画板：'+node.tool_id, node.id)
            require_tool(node.tool_id, repo.store, implementation_id=node.implementation_id)
            from ..browser_tasks import engine_for
            engine=engine_for(node.tool_id,node.implementation_id)
            from ..arcpy_engine.bridge import TOOLS as ARCPY_TOOLS
            arcpy_supported=node.implementation_id=='arcpy' and node.tool_id in ARCPY_TOOLS
            if engine is None and not arcpy_supported and node.implementation_id not in (None,reg.provider):
                raise GraphError('模型工具执行实现不可用',node.id)
            types[node.id] = output_type(reg.spec.output_kind)
            versions[node.id] = reg.spec.version
            for slot in reg.reference_slots:
                if isinstance(node.parameters.get(slot),dict) and 'node_id' in node.parameters[slot]:
                    raise GraphError('节点依赖必须通过画板连线，不能写入固定参数',node.id)
            raw_inputs[node.id] = dict(node.parameters)
    dependencies = {node.id: set() for node in graph.nodes}
    for edge in graph.edges:
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if source is None or target is None: raise GraphError('连接引用了不存在的节点')
        if source.kind == 'output' or target.kind == 'input': raise GraphError('输入与输出节点的连接方向错误', target.id)
        key = (edge.target, edge.target_port)
        if key in incoming: raise GraphError('同一输入端口存在多条连接', target.id)
        incoming[key] = edge.source
        dependencies[target.id].add(source.id)
        if target.kind == 'output':
            if edge.target_port != 'source': raise GraphError('输出节点只接受 source 端口', target.id)
        else:
            reg = get_registration(target.tool_id)
            if edge.target_port not in reg.reference_slots: raise GraphError('未知数据端口：'+edge.target_port, target.id)
            expected = 'cloud' if reg.reference_types.get(edge.target_port) == 'resource' else 'raster' if reg.reference_types.get(edge.target_port) == 'raster' else 'vector'
            if types[source.id] != expected: raise GraphError('端口类型不匹配，需要'+expected, target.id)
            if edge.target_port in raw_inputs[target.id] and raw_inputs[target.id][edge.target_port] is not None:
                raise GraphError('输入端口同时设置了连接和固定参数', target.id)
            raw_inputs[target.id][edge.target_port] = {key: value for key,value in inputs[source.id].items() if key != 'version'} if source.kind == 'input' else {'node_id': source.id}
    order, remaining = [], {key: set(value) for key, value in dependencies.items()}
    while remaining:
        ready = [node.id for node in graph.nodes if node.id in remaining and not remaining[node.id]]
        if not ready: raise GraphError('模型包含循环依赖')
        order.extend(ready)
        for key in ready: remaining.pop(key)
        for value in remaining.values(): value.difference_update(ready)
    for node in graph.nodes:
        if node.kind == 'output' and (node.id, 'source') not in incoming: raise GraphError('输出节点需要连接一个成果', node.id)
    # Freeze all concrete resources and require explicit project membership.
    allowed = {(layer.resource.kind, layer.resource.id): layer.resource for layer in project.layers}
    from ..earthengine.storage import bindings
    allowed.update({key:ResourceRef.model_validate(value) for key,value in bindings(repo,project_id,[v.get('id') for n in graph.nodes if n.kind=='tool' for v in n.parameters.values() if isinstance(v,dict) and v.get('kind')=='gee-scene']).items()})
    for node in graph.nodes:
        if node.kind != 'tool': continue
        reg = get_registration(node.tool_id)
        raw = dict(raw_inputs[node.id])
        for slot in reg.reference_slots:
            if isinstance(raw.get(slot), dict) and 'node_id' in raw[slot]: raw[slot] = {'kind':'artifact','id':'compile-placeholder'}
        # Accept versioned resource bindings in model JSON, but do not add
        # unsupported fields to registered DataRef input contracts.
        for slot in (*reg.reference_slots, *reg.reference_lists):
            if slot in reg.reference_lists and slot in raw and not isinstance(raw[slot],list): continue
            refs = raw.get(slot, []) if slot in reg.reference_lists else [raw.get(slot)]
            for ref in refs or []:
                if isinstance(ref,dict) and 'id' in ref and 'version' in ref:
                    actual = allowed.get((ref.get('kind'),ref['id']))
                    if actual is None:raise GraphError('固定输入资源不属于本工程',node.id)
                    if ref['version'] != actual.version: raise GraphError('固定输入资源版本已失效',node.id)
            if slot in reg.reference_lists and slot in raw:
                raw[slot] = [{k:v for k,v in ref.items() if k != 'version'} if isinstance(ref,dict) else ref for ref in refs]
            elif isinstance(raw.get(slot),dict) and raw[slot].get('kind')!='gee-scene': raw[slot] = {k:v for k,v in raw[slot].items() if k != 'version'}
        try:
            data = reg.model.model_validate(raw)
            if node.implementation_id=='arcpy':
                from ..implementations import choose
                choose(node.tool_id,node.implementation_id,reg.handler,data)
            for slot, ref in iter_references(reg, data):
                if ref.id == 'compile-placeholder' and isinstance(raw_inputs[node.id].get(slot),dict) and 'node_id' in raw_inputs[node.id][slot]: continue
                actual = allowed.get((ref.kind, ref.id))
                if actual is None: raise GraphError('固定输入资源不属于本工程', node.id)
                repo.resource_info(actual)
                inputs['fixed:'+node.id+':'+slot+':'+ref.id] = actual.model_dump(mode='json')
                # DataRef versions are optional in standalone APIs; models freeze them.
                if slot in reg.reference_lists:
                    raw_inputs[node.id][slot] = [value.model_dump(mode='json') for value in getattr(data,slot)]
                else: raw_inputs[node.id][slot] = ref.model_dump(mode='json')
            dataset_id = getattr(data,'dataset_id',None)
            if dataset_id is not None:
                actual = allowed.get(('dataset', dataset_id))
                if actual is None: raise GraphError('输入数据不属于本工程',node.id)
                repo.resource_info(actual)
                inputs['fixed:'+node.id+':dataset'] = actual.model_dump(mode='json')
        except ValidationError as error:
            first = error.errors(include_context=False,include_input=False)[0]
            raise GraphError('参数 '+'.'.join(map(str,first['loc']))+'：'+first['msg'],node.id) from error
    tool_nodes = [node for node in graph.nodes if node.kind == 'tool']
    if tool_nodes:
        try:
            workflow = SimpleNamespace(output_node_id=None, nodes=[WorkflowNode.model_validate({'id':node.id,'tool_id':node.tool_id,'input':raw_inputs[node.id]}) for node in tool_nodes])
            compile_workflow(workflow, repo.store)
        except (ValueError, ValidationError) as error:
            raise GraphError('模型工具预检查失败：'+str(error)[:500]) from error
    return {'order':order,'resolved_inputs':inputs,'tool_inputs':raw_inputs,'tool_versions':versions}
