"""Resolve Processing sockets from installed metadata, never from graph claims."""
from ..providers import qgis
from ..qgis_processing.contract import compile_contract
from ..registry import ToolError


def describe(raw):
    algorithm = raw.get('algorithm_id')
    if not isinstance(algorithm, str) or not algorithm.startswith('native:'):
        raise ToolError('请选择已安装的原生 QGIS 算法')
    contract = compile_contract(qgis.algorithm_help(algorithm))
    if not contract['supported']:
        raise ToolError('仅供浏览 · ' + ', '.join(contract['reasons']))
    key = raw.get('output_parameter', 'OUTPUT')
    output = contract['outputs'].get(key) if isinstance(key, str) else None
    if not output:
        raise ToolError('请选择有效的 QGIS 空间输出')
    return contract, 'RasterResult' if output['kind'] == 'raster' else 'FeatureCollection'


def model_node(algorithm, contract):
    """A path-free draft for MCP and the assistant. Empty rows are wire targets."""
    data = dict(algorithm_id=algorithm, sources=[], rasters=[], bindings={}, parameters={},
                output_parameter=next(iter(contract['outputs'])))
    for name, item in contract['parameters'].items():
        if item['optional']:
            continue
        if item['kind'] == 'resource':
            multiple = item['resource_kind'] == 'multiple'
            kind = item['allowed_resource_kinds'][0] if multiple else item['resource_kind']
            rows = data['sources' if kind == 'vector' else 'rasters']
            ref = f'{kind}:{len(rows)}'
            rows.append({})
            data['bindings'][name] = [ref] if multiple else ref
        elif item.get('default') is not None:
            data['parameters'][name] = item['default']
    return dict(id='processing', kind='tool', tool_id='qgis.run', implementation_id='qgis',
                label=algorithm, parameters=data)
