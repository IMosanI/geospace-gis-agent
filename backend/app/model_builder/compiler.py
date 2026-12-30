"""Compile project-bound graphs using the registered tool preflight contract."""
from pydantic import ValidationError
from ..registry import ToolError, get_registration, list_tools, iter_references
from types import SimpleNamespace
from ..schemas import WorkflowNode
from ..workflows import compile_workflow, geometry_output
from ..workspace_models import ResourceRef
from copy import deepcopy
from ..reference_paths import entries, read, write, binding, substitute

class GraphError(ToolError):
    def __init__(self, message, node_id=None):
        super().__init__(message)
        self.node_id = node_id


def output_type(kind):
    return 'vector' if geometry_output(kind) else 'raster' if kind == 'RasterResult' else 'document'


def _resolve_schema_node(schema, node):
    if not isinstance(node, dict):
        return {}
    if '$ref' in node:
        ref_name = node['$ref'].rsplit('/', 1)[-1]
        base = _resolve_schema_node(schema, (schema.get('$defs') or {}).get(ref_name))
        return {**base, **{k: v for k, v in node.items() if k != '$ref'}}
    if 'anyOf' in node:
        branch = next((item for item in node['anyOf'] if item.get('type') != 'null'), None)
        base = _resolve_schema_node(schema, branch)
        return {**base, **{k: v for k, v in node.items() if k != 'anyOf'}}
    return node


def _param_port_types(reg, target_port):
    schema = reg.spec.input_schema or {}
    props = schema.get('properties') or {}
    if target_port not in props:
        raise ValueError('未知参数端口：' + target_port)
    if target_port in reg.reference_slots or target_port in reg.reference_lists:
        raise ValueError('数据端口不能连接共享参数：' + target_port)
    if 'source' in props and target_port in ('geometry', 'coordinate', 'dataset_id'):
        raise ValueError('未知参数端口：' + target_port)
    if reg.spec.id == 'vector.query' and target_port == 'value':
        return {'number', 'integer', 'string', 'boolean'}
    resolved = _resolve_schema_node(schema, props[target_port])
    kind = resolved.get('type')
    if kind == 'integer':
        return {'integer'}
    if kind == 'number':
        return {'number', 'integer'}
    if kind == 'string':
        return {'string'}
    if kind == 'boolean':
        return {'boolean'}
    raise ValueError('该参数不支持共享参数连接：' + target_port)


def model_catalog(store=None):
    tools, excluded = [], []
    for spec in list_tools(store):
        registration = get_registration(spec.id)
        if registration.provider == 'postgis' or spec.id in ('python.run','python.env'):
            excluded.append({'id': spec.id, 'reason': 'Database and script tools require dedicated execution.'})
            continue
        schema = spec.input_schema
        tools.append({**spec.model_dump(mode='json'), 'output_type': output_type(spec.output_kind),
            'ports': [{'name': slot, 'kind': 'cloud' if registration.reference_types.get(slot) == 'resource' else 'raster' if registration.reference_types.get(slot) == 'raster' else 'vector',
                       'required': slot in schema.get('required', [])} for slot in registration.reference_slots],
            'reference_lists': list(registration.reference_lists),
            'reference_list_types': {slot:'raster' if registration.reference_types.get(slot)=='raster' else 'vector' for slot in registration.reference_lists}})
    return {'tools': tools, 'excluded': excluded, 'graph_version': 1}


def compile_model(repo, project_id, graph, *, probe_engines=False, warnings=None, input_names=None):
    from .engine_plan import review, probe_native
    engine_plan, probes = {}, {}
    from ..extensions import require_tool
    project = repo.get_project(project_id)
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes): raise GraphError('节点 ID 重复')
    if len({edge.id for edge in graph.edges}) != len(graph.edges): raise GraphError('连接 ID 重复')
    if len({group.id for group in graph.groups}) != len(graph.groups): raise GraphError('分组 ID 重复')
    if len({note.id for note in graph.notes}) != len(graph.notes): raise GraphError('备注 ID 重复')
    if not any(node.kind == 'output' for node in graph.nodes): raise GraphError('请添加输出节点以保存成果')
    types, inputs, raw_inputs, versions, incoming = {}, {}, {}, {}, {}
    for node in graph.nodes:
        if node.kind == 'input':
            layer = next((layer for layer in project.layers if layer.id == node.layer_id), None)
            if layer is None: raise GraphError('请选择本工程中的有效输入图层', node.id)
            info = repo.resource_info(layer.resource)
            types[node.id] = info['kind']
            if input_names is not None:
                input_names[node.id] = info.get('descriptor', {}).get('name') or layer.name
            if types[node.id] not in ('vector', 'raster'):
                raise GraphError('WMS是在线地图图层，不能作为模型分析输入', node.id)
            inputs[node.id] = layer.resource.model_dump(mode='json')
        elif node.kind == 'param':
            if node.value is None:
                raise GraphError('请填写共享参数的值', node.id)
            types[node.id] = 'param:' + node.value_type
        elif node.kind == 'tool':
            reg = get_registration(node.tool_id)
            if reg is None or reg.provider == 'postgis' or node.tool_id in ('python.run','python.env'):
                raise GraphError('工具不可用于模型画板：'+node.tool_id, node.id)
            try:
                require_tool(node.tool_id, repo.store, implementation_id=node.implementation_id)
            except ToolError as error:
                raise GraphError(str(error), node.id) from error
            kind = reg.spec.output_kind
            if node.tool_id == 'qgis.run':
                from .processing import describe
                try:
                    _, kind = describe(node.parameters)
                except ToolError as error:
                    raise GraphError(str(error), node.id) from error
            types[node.id] = output_type(kind)
            versions[node.id] = reg.spec.version
            for _, slot, value in entries(reg, node.parameters):
                if isinstance(value,dict) and 'node_id' in value:
                    raise GraphError('节点依赖必须通过画板连线，不能写入固定参数',node.id)
            raw_inputs[node.id] = deepcopy(node.parameters)
    dependencies = {node.id: set() for node in graph.nodes}
    for edge in graph.edges:
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if source is None or target is None: raise GraphError('连接引用了不存在的节点')
        if source.kind == 'output' or target.kind in ('input', 'param'): raise GraphError('输入与输出节点的连接方向错误', target.id)
        key = (edge.target, edge.target_port)
        if key in incoming: raise GraphError('同一输入端口存在多条连接', target.id)
        incoming[key] = edge.source
        dependencies[target.id].add(source.id)
        if source.kind == 'param':
            if target.kind != 'tool':
                raise GraphError('共享参数只能连接到处理工具的参数端口', target.id)
            reg = get_registration(target.tool_id)
            try: allowed_param_types = _param_port_types(reg, edge.target_port)
            except ValueError as error: raise GraphError(str(error), target.id) from error
            if source.value_type not in allowed_param_types:
                raise GraphError('参数类型不匹配，需要' + '/'.join(sorted(allowed_param_types)), target.id)
            if raw_inputs[target.id].get(edge.target_port) is not None:
                raise GraphError('参数端口同时设置了连接和固定参数', target.id)
            raw_inputs[target.id][edge.target_port] = deepcopy(source.value)
        elif target.kind == 'output':
            if edge.target_port != 'source': raise GraphError('输出节点只接受 source 端口', target.id)
        else:
            reg = get_registration(target.tool_id)
            try: slot = binding(reg, raw_inputs[target.id], edge.target_port)
            except ValueError as error: raise GraphError(str(error), target.id) from error
            expected = 'cloud' if reg.reference_types.get(slot) == 'resource' else 'raster' if reg.reference_types.get(slot) == 'raster' else 'vector'
            if types[source.id] != expected: raise GraphError('端口类型不匹配，需要'+expected, target.id)
            previous = read(raw_inputs[target.id], edge.target_port) if ':' in edge.target_port else raw_inputs[target.id].get(edge.target_port)
            if previous is not None and (':' not in edge.target_port or any(key in previous for key in ('kind','id','version','node_id'))):
                raise GraphError('输入端口同时设置了连接和固定参数', target.id)
            value = {key: value for key,value in inputs[source.id].items() if key != 'version'} if source.kind == 'input' else {'node_id': source.id}
            write(raw_inputs[target.id], edge.target_port, {**(previous or {}), **value})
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

    def freeze_port(node_id, path, ref, *, dataset=False):
        info = repo.resource_info(ref)
        key = f'fixed:{node_id}:{path}'
        inputs[key if dataset else f'{key}:{ref.id}'] = ref.model_dump(mode='json')
        # A wired port is already visible as its own input node. An independent
        # parameter may point to that same resource and still needs review.
        if (node_id, path) in incoming or warnings is None:
            return
        name = (info.get('descriptor') or {}).get('name') or next(
            (layer.name for layer in project.layers if layer.resource == ref), ref.id)
        if input_names is not None:
            input_names[key] = name
        short = ref.version.removeprefix('sha256:')[:12]
        warnings.append({'node_id': node_id, 'code': 'fixed_resource_input', 'port': path,
                         'message': f'固定输入 {path} 使用「{name}」 · 版本 {short}，请核对参数中的数据源。'})

    for node in graph.nodes:
        if node.kind != 'tool': continue
        reg = get_registration(node.tool_id)
        node_refs = {path: value['node_id'] for path, _, value in entries(reg, raw_inputs[node.id]) if isinstance(value,dict) and 'node_id' in value}
        raw = substitute(raw_inputs[node.id], node_refs, lambda _: {'kind':'artifact','id':'compile-placeholder'})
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
            from ..browser_tasks import engine_for
            browser = engine_for(node.tool_id, node.implementation_id)
            if browser is None:
                from ..implementations import choose
                # Share registration, availability and input restrictions with
                # ordinary tasks, including connected intermediate resources.
                _, chosen = choose(node.tool_id, node.implementation_id, reg.handler, data)
            else:
                chosen = browser['id']
            engine_plan[node.id] = review(node, reg, chosen, browser)
            if probe_engines:
                probe_native(engine_plan[node.id], probes)
            for path, slot, value in entries(reg, data.model_dump(mode='json')):
                if path in node_refs: continue
                actual = allowed.get((value['kind'], value['id']))
                if actual is None: raise GraphError('固定输入资源不属于本工程', node.id)
                freeze_port(node.id, path, actual)
                # DataRef versions are optional in standalone APIs; models freeze them.
                write(raw_inputs[node.id], path, value)
            dataset_id = getattr(data,'dataset_id',None)
            if dataset_id is not None:
                actual = allowed.get(('dataset', dataset_id))
                if actual is None: raise GraphError('输入数据不属于本工程',node.id)
                freeze_port(node.id, 'dataset', actual, dataset=True)
        except ValidationError as error:
            first = error.errors(include_context=False,include_input=False)[0]
            raise GraphError('参数 '+'.'.join(map(str,first['loc']))+'：'+first['msg'],node.id) from error
        except ToolError as error:
            raise GraphError(str(error), node.id) from error
    tool_nodes = [node for node in graph.nodes if node.kind == 'tool']
    if tool_nodes:
        try:
            workflow = SimpleNamespace(output_node_id=None, nodes=[WorkflowNode.model_validate({'id':node.id,'tool_id':node.tool_id,'input':raw_inputs[node.id]}) for node in tool_nodes])
            compile_workflow(workflow, repo.store, warnings=warnings)
        except (ValueError, ValidationError) as error:
            raise GraphError('模型工具预检查失败：'+str(error)[:500]) from error
    return {'order':order,'resolved_inputs':inputs,'tool_inputs':raw_inputs,'tool_versions':versions,'engine_plan':engine_plan}
