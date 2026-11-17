"""Bounded scalar expressions and atomic, version-checked attribute calculations."""
import ast
from copy import deepcopy
import json
import math
import operator
from typing import Literal
from pydantic import Field, field_validator
from .schemas import StrictModel
from .workspace_models import ResourceRef
from .workspace_store import canonical, now, version
from .registry import ToolError
from .geometry import checked_collection
from .data import describe_collection


class FieldCalculation(StrictModel):
    request_key: str = Field(min_length=1, max_length=128)
    expected_resource: ResourceRef
    field: str = Field(min_length=1, max_length=100)
    field_type: Literal['number', 'string', 'boolean']
    new_field: bool = Field(default=False, strict=True)
    indices: list[int] | None = Field(default=None, min_length=1, max_length=10000)
    expression: str = Field(min_length=1, max_length=2000)
    preview: bool = Field(default=True, strict=True)

    @field_validator('field')
    @classmethod
    def field_name(cls, value):
        if value != value.strip() or any(ord(ch) < 32 for ch in value):
            raise ValueError('字段名不能有首尾空格或控制字符')
        return value

    @field_validator('indices', mode='before')
    @classmethod
    def strict_indices(cls, value):
        if value is not None:
            if not isinstance(value, list) or any(type(i) is not int or not 0 <= i < 10000 for i in value):
                raise ValueError('选择索引必须为 0～9999 的整数')
            if len(set(value)) != len(value): raise ValueError('选择索引不能重复')
            return sorted(value)
        return value


def scalar(value):
    if value is None or type(value) is bool: return value
    if type(value) in (float, int):
        if not math.isfinite(value) or abs(value) > 1e100: raise ValueError('数值超出有限范围')
        return value
    if type(value) is str and len(value) <= 10000: return value
    raise ValueError('仅支持数值、文本、布尔值和 NULL，文本最多 10000 字符')


class Expression:
    """Interpret an explicit AST subset; never execute Python code or attribute access."""
    functions = {'field', 'coalesce', 'ifelse', 'abs', 'round', 'min', 'max', 'int', 'float', 'str', 'len', 'upper', 'lower', 'concat'}
    binary = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
    compare = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}

    def __init__(self, text, fields):
        try: self.root = ast.parse(text.strip(), mode='eval').body
        except (SyntaxError, ValueError, RecursionError): raise ToolError('表达式语法无效') from None
        self.references = set()
        nodes = list(ast.walk(self.root))
        if len(nodes) > 128: raise ToolError('表达式最多 128 个语法节点')
        allowed = (ast.Constant, ast.Name, ast.Load, ast.Call, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.And, ast.Or, ast.Not, ast.UAdd, ast.USub, *self.binary, *self.compare)
        for node in nodes:
            if not isinstance(node, allowed): raise ToolError('不支持的表达式，仅允许字段、标量和列出的函数/运算符')
            if isinstance(node, ast.Name) and node.id not in self.functions | {'null', 'true', 'false', 'None', 'True', 'False'}:
                raise ToolError('未知名称：'+node.id+'；读取字段请使用 field("字段名")')
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in self.functions or node.keywords or not 1 <= len(node.args) <= 16:
                    raise ToolError('函数或参数不受支持')
                if node.func.id == 'field':
                    if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or type(node.args[0].value) is not str:
                        raise ToolError('field() 需要一个固定文本字段名')
                    name = node.args[0].value
                    if name not in fields: raise ToolError('字段不存在：'+name)
                    self.references.add(name)

    def evaluate(self, properties):
        def visit(node):
            if isinstance(node, ast.Constant): return scalar(node.value)
            if isinstance(node, ast.Name):
                if node.id in ('null', 'None'): return None
                if node.id in ('true', 'True'): return True
                if node.id in ('false', 'False'): return False
                raise ValueError('函数必须调用')
            if isinstance(node, ast.IfExp): return visit(node.body if visit(node.test) else node.orelse)
            if isinstance(node, ast.BoolOp):
                value = visit(node.values[0])
                for child in node.values[1:]:
                    if isinstance(node.op, ast.And) and not value or isinstance(node.op, ast.Or) and value: break
                    value = visit(child)
                return value
            if isinstance(node, ast.UnaryOp):
                value = visit(node.operand)
                if isinstance(node.op, ast.Not): return not value
                if type(value) not in (int, float): raise ValueError('正负号仅支持数值')
                return scalar(-value if isinstance(node.op, ast.USub) else value)
            if isinstance(node, ast.BinOp):
                left, right = visit(node.left), visit(node.right)
                if isinstance(node.op, ast.Add) and type(left) is type(right) is str: return scalar(left+right)
                if type(left) not in (int, float) or type(right) not in (int, float): raise ValueError('算术运算需要数值；空值可用 coalesce() 处理')
                return scalar(self.binary[type(node.op)](left, right))
            if isinstance(node, ast.Compare):
                left = visit(node.left)
                for op, child in zip(node.ops, node.comparators):
                    right = visit(child)
                    if not self.compare[type(op)](left, right): return False
                    left = right
                return True
            if isinstance(node, ast.Call):
                name = node.func.id
                if name == 'field': return scalar(properties.get(node.args[0].value))
                if name == 'ifelse':
                    if len(node.args) != 3: raise ValueError('ifelse() 需要 3 个参数')
                    return visit(node.args[1] if visit(node.args[0]) else node.args[2])
                if name == 'coalesce':
                    for child in node.args:
                        value = visit(child)
                        if value is not None: return value
                    return None
                args = [visit(child) for child in node.args]
                if name in ('upper', 'lower', 'len'):
                    if len(args) != 1 or type(args[0]) is not str: raise ValueError(name+'() 需要一个文本参数')
                    return scalar(len(args[0]) if name == 'len' else getattr(args[0], name)())
                if name == 'concat':
                    if any(type(arg) is not str for arg in args): raise ValueError('concat() 需要文本参数')
                    return scalar(''.join(args))
                if name in ('min', 'max'):
                    if any(type(arg) not in (int, float) for arg in args): raise ValueError(name+'() 需要数值')
                    return (min if name == 'min' else max)(args)
                if name in ('abs', 'round'):
                    if type(args[0]) not in (int, float): raise ValueError(name+'() 需要数值')
                    if name == 'round' and len(args) == 2 and (type(args[1]) is not int or not -15 <= args[1] <= 15): raise ValueError('round() 小数位需为 -15～15 的整数')
                fn = {'abs': abs, 'round': round, 'int': int, 'float': float, 'str': str}[name]
                return scalar(fn(*args))
            raise ValueError('不支持的表达式')
        return scalar(visit(self.root))


def calculate_field(repo, project_id, layer_id, request):
    fingerprint = version({'layer_id': layer_id, **request.model_dump(mode='json', exclude={'request_key', 'preview'})})
    with repo.store._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        project = repo._project(connection, project_id)
        layer = next((item for item in project.layers if item.id == layer_id), None)
        if layer is None: raise ToolError('layer not found in project', 404)
        if not request.preview:
            connection.execute('CREATE TABLE IF NOT EXISTS gis_field_calculations (project_id TEXT, request_key TEXT, request_hash TEXT, receipt TEXT, PRIMARY KEY(project_id,request_key))')
            saved = connection.execute('SELECT request_hash,receipt FROM gis_field_calculations WHERE project_id=? AND request_key=?', (project_id, request.request_key)).fetchone()
            if saved:
                if saved[0] != fingerprint: raise ToolError('计算请求标识已用于其他内容', 409)
                return json.loads(saved[1])
        if layer.resource != request.expected_resource: raise ToolError('图层数据已变化，请关闭并重新打开字段计算器', 409)
        content = repo.layer_content(project_id, layer_id)
        if content['kind'] != 'vector': raise ToolError('字段计算仅支持矢量图层')
        collection = deepcopy(content['geojson']); features = collection['features']
        fields = {name for feature in features for name in (feature.get('properties') or {})}
        if request.new_field and request.field in fields: raise ToolError('新增字段已存在')
        if not request.new_field and request.field not in fields: raise ToolError('目标字段不存在')
        indices = list(range(len(features))) if request.indices is None else request.indices
        if not indices: raise ToolError('没有可计算的要素')
        if indices[-1] >= len(features): raise ToolError('选择索引超出图层范围')
        expression = Expression(request.expression, fields)
        rows = []
        for index in indices:
            properties = features[index].get('properties') or {}
            try:
                value = expression.evaluate(properties)
                valid = value is None or (type(value) in (float, int) if request.field_type == 'number' else type(value) is (str if request.field_type == 'string' else bool))
                if not valid: raise ValueError('结果与目标字段类型不符，请显式转换')
            except (ValueError, TypeError, ArithmeticError) as error:
                raise ToolError(f'原始序号 {index+1}：{error}') from None
            if len(rows) < 20: rows.append({'index': index, 'before': properties.get(request.field), 'after': value})
            features[index]['properties'] = {**properties, request.field: value}
        if request.new_field:
            for feature in features:
                feature['properties'] = {request.field: None, **(feature.get('properties') or {})}
        receipt = {'project_id': project_id, 'layer_id': layer_id, 'field': request.field, 'changed_count': len(indices), 'total_count': len(features), 'rows': rows, 'preview': request.preview}
        if request.preview: return receipt
        origin = {'kind': 'field_calculation', 'parent': layer.resource.model_dump(mode='json'), 'project_id': project_id, 'layer_id': layer_id, 'field': request.field, 'field_type': request.field_type, 'new_field': request.new_field, 'expression': request.expression, 'source_indices': request.indices, 'changed_count': len(indices), 'created_at': now().isoformat()}
        collection['metadata'] = {'origin': origin}
        try:
            collection = checked_collection(collection)
            if layer.style.classification:
                from .vector_style import validate_classification
                validate_classification(collection, layer.style.classification)
            descriptor = describe_collection(layer.name, collection).model_copy(update={'provenance': origin})
        except ValueError as error: raise ToolError(str(error)) from error
        repo.store._save_dataset_in(connection, descriptor, collection)
        layer.resource = ResourceRef(kind='dataset', id=descriptor.id, version=descriptor.version)
        layer.source_revision += 1
        repo._save_project(connection, project)
        receipt['resource'] = layer.resource.model_dump(mode='json')
        connection.execute('INSERT INTO gis_field_calculations VALUES (?,?,?,?)', (project_id, request.request_key, fingerprint, canonical(receipt)))
        return receipt
