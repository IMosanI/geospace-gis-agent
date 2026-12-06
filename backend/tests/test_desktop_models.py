"""Desktop geographic modeling interop tests: QGIS (.model3) & ArcGIS Pro (.atbx / ArcPy .py)."""

import ast
import base64
from io import BytesIO
import json
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

from app.data import describe_collection
from app.main import app
from app.raster_core import describe as describe_raster
from app.model_builder.compiler import compile_model
from app.model_builder.desktop_interop import (
    MAX_MODEL3_BYTES,
    export_arcgis_atbx,
    export_arcpy_script,
    export_qgis_model3,
    parse_arcgis_atbx,
    parse_qgis_model3,
)
from app.model_builder.models import ModelGraph
from app.registry import ToolError
from app.workspace_models import LayerCreate, ProjectCreate, ResourceRef
from app.workspace_store import WorkspaceStore


SAMPLE_MODEL3 = """<!DOCTYPE model>
<Option type="Map">
  <Option name="model_name" type="QString" value="SuitabilityBuffer"/>
  <Option name="model_group" type="QString" value="GeoSpace"/>
  <Option name="parameterDefinitions" type="Map">
    <Option name="roads" type="Map">
      <Option name="description" type="QString" value="Roads Vector"/>
      <Option name="name" type="QString" value="roads"/>
      <Option name="parameter_type" type="QString" value="vector"/>
    </Option>
    <Option name="study_area" type="Map">
      <Option name="description" type="QString" value="Study Area"/>
      <Option name="name" type="QString" value="study_area"/>
      <Option name="parameter_type" type="QString" value="vector"/>
    </Option>
    <Option name="dem" type="Map">
      <Option name="description" type="QString" value="DEM Raster"/>
      <Option name="name" type="QString" value="dem"/>
      <Option name="parameter_type" type="QString" value="raster"/>
    </Option>
    <Option name="buf_dist" type="Map">
      <Option name="description" type="QString" value="Buffer Radius"/>
      <Option name="name" type="QString" value="buf_dist"/>
      <Option name="parameter_type" type="QString" value="distance"/>
      <Option name="default" type="double" value="250.0"/>
    </Option>
  </Option>
  <Option name="parameters" type="Map">
    <Option name="roads" type="Map">
      <Option name="component_pos_x" type="double" value="-240"/>
      <Option name="component_pos_y" type="double" value="-120"/>
      <Option name="name" type="QString" value="roads"/>
    </Option>
    <Option name="study_area" type="Map">
      <Option name="component_pos_x" type="double" value="-240"/>
      <Option name="component_pos_y" type="double" value="40"/>
      <Option name="name" type="QString" value="study_area"/>
    </Option>
    <Option name="dem" type="Map">
      <Option name="component_pos_x" type="double" value="-240"/>
      <Option name="component_pos_y" type="double" value="220"/>
      <Option name="name" type="QString" value="dem"/>
    </Option>
    <Option name="buf_dist" type="Map">
      <Option name="component_pos_x" type="double" value="-120"/>
      <Option name="component_pos_y" type="double" value="-220"/>
      <Option name="name" type="QString" value="buf_dist"/>
    </Option>
  </Option>
  <Option name="groupBoxes" type="Map">
    <Option name="grp-vec" type="Map">
      <Option name="description" type="QString" value="Vector Prep"/>
      <Option name="color" type="QString" value="65,130,220,180"/>
      <Option name="component_pos_x" type="double" value="60"/>
      <Option name="component_pos_y" type="double" value="-40"/>
      <Option name="component_width" type="double" value="540"/>
      <Option name="component_height" type="double" value="320"/>
    </Option>
  </Option>
  <Option name="children" type="Map">
    <Option name="native:buffer_1" type="Map">
      <Option name="active" type="bool" value="true"/>
      <Option name="alg_id" type="QString" value="native:buffer"/>
      <Option name="description" type="QString" value="Road Buffer"/>
      <Option name="component_pos_x" type="double" value="40"/>
      <Option name="component_pos_y" type="double" value="-120"/>
      <Option name="outputs" type="Map"/>
      <Option name="params" type="Map">
        <Option name="INPUT" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="2"/>
            <Option name="parameter_name" type="QString" value="roads"/>
          </Option>
        </Option>
        <Option name="DISTANCE" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="2"/>
            <Option name="parameter_name" type="QString" value="buf_dist"/>
          </Option>
        </Option>
        <Option name="DISSOLVE" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="0"/>
            <Option name="static_value" type="bool" value="true"/>
          </Option>
        </Option>
      </Option>
    </Option>
    <Option name="native:clip_1" type="Map">
      <Option name="active" type="bool" value="true"/>
      <Option name="alg_id" type="QString" value="native:clip"/>
      <Option name="description" type="QString" value="Clipped Buffer"/>
      <Option name="component_pos_x" type="double" value="320"/>
      <Option name="component_pos_y" type="double" value="-40"/>
      <Option name="outputs" type="Map">
        <Option name="OUTPUT" type="Map">
          <Option name="name" type="QString" value="Clipped Output"/>
          <Option name="component_pos_x" type="double" value="580"/>
          <Option name="component_pos_y" type="double" value="-40"/>
        </Option>
      </Option>
      <Option name="params" type="Map">
        <Option name="INPUT" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="1"/>
            <Option name="child_id" type="QString" value="native:buffer_1"/>
            <Option name="output_name" type="QString" value="OUTPUT"/>
          </Option>
        </Option>
        <Option name="OVERLAY" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="2"/>
            <Option name="parameter_name" type="QString" value="study_area"/>
          </Option>
        </Option>
      </Option>
    </Option>
    <Option name="native:slope_1" type="Map">
      <Option name="active" type="bool" value="true"/>
      <Option name="alg_id" type="QString" value="native:slope"/>
      <Option name="description" type="QString" value="Terrain Slope"/>
      <Option name="component_pos_x" type="double" value="80"/>
      <Option name="component_pos_y" type="double" value="220"/>
      <Option name="outputs" type="Map">
        <Option name="OUTPUT" type="Map">
          <Option name="name" type="QString" value="Slope Raster"/>
          <Option name="component_pos_x" type="double" value="360"/>
          <Option name="component_pos_y" type="double" value="220"/>
        </Option>
      </Option>
      <Option name="params" type="Map">
        <Option name="INPUT" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="2"/>
            <Option name="parameter_name" type="QString" value="dem"/>
          </Option>
        </Option>
        <Option name="Z_FACTOR" type="List">
          <Option type="Map">
            <Option name="source" type="int" value="0"/>
            <Option name="static_value" type="double" value="1.5"/>
          </Option>
        </Option>
      </Option>
    </Option>
  </Option>
</Option>
"""


def _make_sample_project_layers(isolated_store, tmp_path):
    repo = WorkspaceStore(isolated_store)
    p = repo.create_project(ProjectCreate(name='Desktop Interop Test Project'))
    pts = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'name': 'r'}, 'geometry': {'type': 'Point', 'coordinates': [114.17, 22.32]}}]}
    poly = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'name': 'm'}, 'geometry': {'type': 'Polygon', 'coordinates': [[[114.0, 22.0], [115.0, 22.0], [115.0, 23.0], [114.0, 23.0], [114.0, 22.0]]]}}]}
    d1 = describe_collection('Roads', pts)
    d2 = describe_collection('Study Area', poly)
    repo.store.save_dataset(d1, pts)
    repo.store.save_dataset(d2, poly)

    tif_path = tmp_path / 'dem.tif'
    data = np.linspace(10.0, 120.0, 100, dtype=np.float32).reshape(10, 10)
    with rasterio.open(
        tif_path, 'w', driver='GTiff', width=10, height=10, count=1,
        dtype='float32', crs='EPSG:32650', transform=from_bounds(0, 0, 100, 100, 10, 10), nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)
    blob = tif_path.read_bytes()
    rdesc = describe_raster(blob, 'DEM', provenance={'kind': 'uploaded_geotiff'})
    repo.store.save_raster(rdesc, blob)

    p = repo.add_layer(p.id, LayerCreate(name='Roads', resource=ResourceRef(kind='dataset', id=d1.id, version=d1.version)))
    p = repo.add_layer(p.id, LayerCreate(name='Study Area', resource=ResourceRef(kind='dataset', id=d2.id, version=d2.version)))
    p = repo.add_layer(p.id, LayerCreate(name='DEM', resource=ResourceRef(kind='raster', id=rdesc.id, version=rdesc.version)))
    return repo, p


def _build_atbx_zip(tool_defs: dict[str, tuple[dict, dict | None]]) -> bytes:
    buf = BytesIO()
    toolbox_content = {
        'version': '1.0',
        'displayname': 'Sample Toolbox',
        'alias': 'sampletb',
        'toolsets': {'': {'tools': list(tool_defs.keys())}},
    }
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('toolbox.content', json.dumps(toolbox_content))
        for slug, (content, rc) in tool_defs.items():
            zf.writestr(f'{slug}.tool/tool.content', json.dumps(content))
            if rc is not None:
                zf.writestr(f'{slug}.tool/tool.content.rc', json.dumps(rc))
    return buf.getvalue()


def test_qgis_model3_import_compile_and_roundtrip(isolated_store, tmp_path):
    res = parse_qgis_model3(SAMPLE_MODEL3, 'suitability.model3')
    assert res['format'] == 'qgis_model3'
    assert res['summary']['mapped_tools'] == 3
    assert res['summary']['unmapped_tools'] == 0
    graph = ModelGraph.model_validate(res['graph'])
    assert graph.name == 'SuitabilityBuffer'
    assert len(graph.groups) == 1
    assert graph.groups[0].color == 'blue'
    assert all(n.position.x >= 40 and n.position.y >= 40 for n in graph.nodes)

    inputs = [n for n in graph.nodes if n.kind == 'input']
    assert len(inputs) == 3
    assert all(n.layer_id is None for n in inputs)

    buf_node = next(n for n in graph.nodes if n.kind == 'tool' and n.tool_id == 'vector.buffer')
    assert 'distance' not in buf_node.parameters  # wired to ParamNode without duplicate conflict
    assert buf_node.parameters['dissolve'] is True

    slope_node = next(n for n in graph.nodes if n.kind == 'tool' and n.tool_id == 'terrain.slope')
    assert slope_node.parameters['elevation_unit'] == 'm'
    assert slope_node.parameters['z_factor'] == 1.5

    # Bind real project layers and run full GeoSpace compiler validation
    repo, proj = _make_sample_project_layers(isolated_store, tmp_path)
    layer_by_label = {'Roads Vector': proj.layers[0].id, 'Study Area': proj.layers[1].id, 'DEM Raster': proj.layers[2].id}
    bound = graph.model_copy(deep=True)
    for n in bound.nodes:
        if n.kind == 'input':
            n.layer_id = layer_by_label[n.label]
    compiled = compile_model(repo, proj.id, bound)
    assert len(compiled['order']) == len(bound.nodes)

    # Export to QGIS .model3 and re-import
    exported = export_qgis_model3(bound)
    assert exported['format'] == 'qgis_model3'
    assert exported['filename'].endswith('.model3')
    assert exported['warnings'] == []
    reimported = parse_qgis_model3(exported['content_text'], exported['filename'])
    rt_graph = ModelGraph.model_validate(reimported['graph'])
    assert sorted(n.tool_id for n in rt_graph.nodes if n.kind == 'tool') == ['terrain.slope', 'vector.buffer', 'vector.intersection']
    assert len(rt_graph.edges) == len(graph.edges)
    assert len(rt_graph.groups) == 1


def test_qgis_model3_degrades_unmapped_and_expressions_and_blocks_unsafe_xml():
    xml = """<Option type="Map">
      <Option name="model_name" type="QString" value="MixedModel"/>
      <Option name="parameterDefinitions" type="Map">
        <Option name="pts" type="Map">
          <Option name="description" type="QString" value="Points"/>
          <Option name="parameter_type" type="QString" value="vector"/>
        </Option>
      </Option>
      <Option name="children" type="Map">
        <Option name="native:buffer_1" type="Map">
          <Option name="alg_id" type="QString" value="native:buffer"/>
          <Option name="description" type="QString" value="ExprBuffer"/>
          <Option name="params" type="Map">
            <Option name="INPUT" type="List"><Option type="Map"><Option name="source" type="int" value="2"/><Option name="parameter_name" type="QString" value="pts"/></Option></Option>
            <Option name="DISTANCE" type="List"><Option type="Map"><Option name="source" type="int" value="3"/><Option name="expression" type="QString" value="@map_scale * 0.01"/></Option></Option>
          </Option>
        </Option>
        <Option name="saga:wetness_1" type="Map">
          <Option name="alg_id" type="QString" value="saga:twi"/>
          <Option name="description" type="QString" value="SAGA Wetness"/>
          <Option name="params" type="Map"/>
        </Option>
      </Option>
    </Option>"""
    res = parse_qgis_model3(xml, 'mixed.model3')
    assert res['summary']['mapped_tools'] == 1
    assert res['summary']['unmapped_tools'] == 1
    assert len(res['warnings']) >= 2
    assert any('saga:twi' in n['text'] for n in res['graph']['notes'])
    assert any('@map_scale' in n['text'] for n in res['graph']['notes'])

    for bad_xml in [
        '<!DOCTYPE model [<!ENTITY xxe "boom">]><Option type="Map"/>',
        '<!DOCTYPE model SYSTEM "http://evil.invalid/model.dtd"><Option type="Map"/>',
        '<!ENTITY foo "bar"><Option type="Map"/>',
        '<notanoption/>',
    ]:
        with pytest.raises(ToolError):
            parse_qgis_model3(bad_xml, 'bad.model3')

    oversize = '<Option type="Map">' + ('a' * (MAX_MODEL3_BYTES + 64)) + '</Option>'
    with pytest.raises(ToolError):
        parse_qgis_model3(oversize, 'big.model3')


def test_arcgis_atbx_import_compile_roundtrip_and_multimodel(isolated_store, tmp_path):
    atbx = _build_atbx_zip({
        'SiteAnalysis': (
            {
                'type': 'ModelTool',
                'name': 'SiteAnalysis',
                'displayname': '$rc:title',
                'nodes': {
                    'in_pts': {'type': 'variable', 'name': 'roads', 'displayname': 'Roads', 'datatype': 'DEFeatureLayer', 'x': -100, 'y': 0},
                    'in_mask': {'type': 'variable', 'name': 'mask', 'displayname': 'Mask', 'datatype': 'DEFeatureLayer', 'x': -100, 'y': 140},
                    'in_dem': {'type': 'variable', 'name': 'dem', 'displayname': 'DEM', 'datatype': 'DERasterLayer', 'x': -100, 'y': 280},
                    'proc_buf': {'type': 'process', 'tool': 'analysis.Buffer', 'displayname': 'Buffer 500m', 'params': {'buffer_distance_or_field': '500 Meters', 'dissolve_option': 'ALL'}, 'x': 150, 'y': 0},
                    'v_buf': {'type': 'variable', 'name': 'buf_out', 'derived': True, 'x': 280, 'y': 60},
                    'proc_clip': {'type': 'process', 'tool': 'analysis.Clip', 'displayname': 'Clip Mask', 'params': {}, 'x': 420, 'y': 80},
                    'v_clip': {'type': 'variable', 'name': 'clip_out', 'displayname': 'Final Clip', 'derived': True, 'parameter': True, 'x': 680, 'y': 80},
                    'proc_slope': {'type': 'process', 'tool': 'sa.Slope', 'displayname': 'Slope Pct', 'params': {'output_measurement': 'PERCENT_RISE', 'z_factor': 2.0}, 'x': 200, 'y': 280},
                    'v_slope': {'type': 'variable', 'name': 'slope_out', 'displayname': 'Final Slope', 'derived': True, 'parameter': True, 'x': 480, 'y': 280},
                },
                'edges': [
                    {'source': 'in_pts', 'target': 'proc_buf', 'role': 'input', 'param': 'in_features'},
                    {'source': 'proc_buf', 'target': 'v_buf', 'role': 'output', 'param': 'out_feature_class'},
                    {'source': 'v_buf', 'target': 'proc_clip', 'role': 'input', 'param': 'in_features'},
                    {'source': 'in_mask', 'target': 'proc_clip', 'role': 'input', 'param': 'clip_features'},
                    {'source': 'proc_clip', 'target': 'v_clip', 'role': 'output', 'param': 'out_feature_class'},
                    {'source': 'in_dem', 'target': 'proc_slope', 'role': 'input', 'param': 'in_raster'},
                    {'source': 'proc_slope', 'target': 'v_slope', 'role': 'output', 'param': 'out_raster'},
                ],
            },
            {'map': {'title': 'ArcGIS Site Suitability'}},
        ),
        'SecondModel': (
            {
                'type': 'ModelTool',
                'name': 'SecondModel',
                'displayname': 'Raster Extract Model',
                'nodes': {
                    'r1': {'type': 'variable', 'name': 'dem', 'displayname': 'DEM', 'datatype': 'DERasterLayer', 'x': 0, 'y': 0},
                    'm1': {'type': 'variable', 'name': 'aoi', 'displayname': 'AOI', 'datatype': 'DEFeatureLayer', 'x': 0, 'y': 140},
                    'p1': {'type': 'process', 'tool': 'sa.ExtractByMask', 'displayname': 'Extract By Mask', 'x': 240, 'y': 60},
                    'o1': {'type': 'variable', 'name': 'out_r', 'displayname': 'Masked DEM', 'derived': True, 'x': 480, 'y': 60},
                },
                'edges': [
                    {'source': 'r1', 'target': 'p1', 'param': 'in_raster'},
                    {'source': 'm1', 'target': 'p1', 'param': 'in_mask_data'},
                    {'source': 'p1', 'target': 'o1', 'role': 'output'},
                ],
            },
            None,
        ),
        'HelperScript': ({'type': 'ScriptTool', 'name': 'HelperScript'}, None),
    })

    res = parse_arcgis_atbx(atbx, 'suite.atbx')
    assert res['format'] == 'arcgis_atbx'
    assert len(res['available_models']) == 2
    assert any('默认导入第一个' in w for w in res['warnings'])
    graph = ModelGraph.model_validate(res['graph'])
    assert graph.name == 'ArcGIS Site Suitability'

    buf = next(n for n in graph.nodes if n.kind == 'tool' and n.tool_id == 'vector.buffer')
    assert buf.parameters['distance'] == 500.0
    assert buf.parameters['unit'] == 'm'
    assert buf.parameters['dissolve'] is True

    slope = next(n for n in graph.nodes if n.kind == 'tool' and n.tool_id == 'terrain.slope')
    assert slope.parameters['unit'] == 'percent'
    assert slope.parameters['elevation_unit'] == 'm'
    assert slope.parameters['z_factor'] == 2.0

    # Bind real layers and compile
    repo, proj = _make_sample_project_layers(isolated_store, tmp_path)
    layer_by_label = {'Roads': proj.layers[0].id, 'Mask': proj.layers[1].id, 'DEM': proj.layers[2].id}
    bound = graph.model_copy(deep=True)
    for n in bound.nodes:
        if n.kind == 'input':
            n.layer_id = layer_by_label[n.label]
    compiled = compile_model(repo, proj.id, bound)
    assert len(compiled['order']) == len(bound.nodes)

    # Multi-model selection
    res2 = parse_arcgis_atbx(atbx, 'suite.atbx', model_name='SecondModel')
    assert res2['selected_model'] == 'SecondModel'
    assert any(n['tool_id'] == 'raster.clip_mask' for n in res2['graph']['nodes'] if n['kind'] == 'tool')

    # Export .atbx and re-import roundtrip
    exp = export_arcgis_atbx(bound)
    assert exp['format'] == 'arcgis_atbx'
    assert exp['filename'].endswith('.atbx')
    exp_bytes = base64.b64decode(exp['content_base64'])
    with zipfile.ZipFile(BytesIO(exp_bytes)) as zf:
        assert 'toolbox.content' in zf.namelist()
        assert any(name.endswith('.tool/tool.content') for name in zf.namelist())
    rt = parse_arcgis_atbx(exp_bytes, exp['filename'])
    assert rt['summary']['mapped_tools'] == 3


def test_arcgis_atbx_iterator_degradation_and_zip_security():
    atbx = _build_atbx_zip({
        'IterModel': ({
            'type': 'ModelTool',
            'name': 'IterModel',
            'nodes': {
                'it1': {'type': 'process', 'tool': 'IterateFeatureSelection', 'displayname': 'Iterate Features', 'x': 0, 'y': 0},
                'v_in': {'type': 'variable', 'datatype': 'DEFeatureLayer', 'name': 'parcels', 'x': 0, 'y': 160},
                'p_buf': {'type': 'process', 'tool': 'analysis.Buffer', 'params': {'buffer_distance_or_field': '%Dist%'}, 'x': 240, 'y': 160},
                'p_custom': {'type': 'process', 'tool': 'mytoolbox.CustomTool', 'x': 240, 'y': 320},
            },
            'edges': [
                {'source': 'v_in', 'target': 'p_buf', 'param': 'in_features'},
                {'source': 'it1', 'target': 'p_buf', 'role': 'precondition'},
            ],
        }, None),
    })
    res = parse_arcgis_atbx(atbx, 'iter.atbx')
    assert res['summary']['unmapped_tools'] == 2
    assert any('迭代器' in w for w in res['warnings'])
    assert any('行内变量置换' in w for w in res['warnings'])
    assert any('前置条件' in w for w in res['warnings'])
    assert len(res['graph']['notes']) == 2

    # Traversal path rejection
    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('../evil.tool/tool.content', '{}')
    with pytest.raises(ToolError):
        parse_arcgis_atbx(buf.getvalue(), 'evil.atbx')

    # Symlink rejection
    buf_sym = BytesIO()
    with zipfile.ZipFile(buf_sym, 'w') as zf:
        info = zipfile.ZipInfo('sym.tool/tool.content')
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, '/etc/passwd')
    with pytest.raises(ToolError):
        parse_arcgis_atbx(buf_sym.getvalue(), 'sym.atbx')

    # Invalid ZIP rejection
    with pytest.raises(ToolError):
        parse_arcgis_atbx(b'not-a-zip', 'bad.atbx')


def test_arcpy_script_export_is_valid_ast_and_injection_safe():
    malicious_label = 'Road"; import subprocess; raise RuntimeError("pwned") #'
    graph = ModelGraph.model_validate({
        'version': 1,
        'name': 'Hazard"; __import__("os").system("echo hi") #',
        'nodes': [
            {'id': 'in-r', 'kind': 'input', 'label': malicious_label, 'position': {'x': 80, 'y': 80}},
            {'id': 'in-d', 'kind': 'input', 'label': 'DEM', 'position': {'x': 80, 'y': 220}},
            {'id': 'p-d', 'kind': 'param', 'label': 'Radius', 'value_type': 'number', 'value': 250.0, 'position': {'x': 80, 'y': 340}},
            {'id': 'n-buf', 'kind': 'tool', 'label': 'Buffer Step', 'tool_id': 'vector.buffer', 'parameters': {'unit': 'm', 'dissolve': True}, 'position': {'x': 360, 'y': 80}},
            {'id': 'n-slope', 'kind': 'tool', 'label': 'Slope Step', 'tool_id': 'terrain.slope', 'parameters': {'elevation_unit': 'm', 'unit': 'degree'}, 'position': {'x': 360, 'y': 220}},
            {'id': 'n-unmapped', 'kind': 'tool', 'label': 'PCA', 'tool_id': 'raster.pca', 'parameters': {}, 'position': {'x': 360, 'y': 360}},
            {'id': 'out-1', 'kind': 'output', 'label': 'Out Buf', 'position': {'x': 640, 'y': 80}},
        ],
        'edges': [
            {'id': 'e1', 'source': 'in-r', 'target': 'n-buf', 'target_port': 'source'},
            {'id': 'e2', 'source': 'p-d', 'target': 'n-buf', 'target_port': 'distance'},
            {'id': 'e3', 'source': 'n-buf', 'target': 'out-1', 'target_port': 'source'},
            {'id': 'e4', 'source': 'in-d', 'target': 'n-slope', 'target_port': 'source'},
        ],
    })
    exp = export_arcpy_script(graph)
    assert exp['format'] == 'arcpy_py'
    assert exp['filename'].endswith('_arcpy.py')
    code = exp['content_text']
    tree = ast.parse(code)
    top_imports = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert len(top_imports) == 3  # os, arcpy, arcpy.sa.* only — never injected modules
    assert 'arcpy.CheckOutExtension("Spatial")' in code
    assert 'arcpy.analysis.Buffer' in code
    assert any('raster.pca' in w for w in exp['warnings'])


def test_desktop_model_http_endpoints_and_system_feature(isolated_store):
    client = TestClient(app)
    proj = client.post('/v1/projects', json={'name': 'Model API Project'}).json()
    pid = proj['id']

    imp = client.post(
        f'/v1/projects/{pid}/models/import-desktop',
        json={'filename': 'sample.model3', 'content_text': SAMPLE_MODEL3},
    )
    assert imp.status_code == 200
    body = imp.json()
    assert body['summary']['mapped_tools'] == 3

    exp_q = client.post(
        f'/v1/projects/{pid}/models/export-desktop',
        json={'format': 'qgis_model3', 'graph': body['graph']},
    )
    assert exp_q.status_code == 200
    assert '<Option type="Map">' in exp_q.json()['content_text']

    exp_a = client.post(
        f'/v1/projects/{pid}/models/export-desktop',
        json={'format': 'arcgis_atbx', 'graph': body['graph']},
    )
    assert exp_a.status_code == 200
    atbx_b64 = exp_a.json()['content_base64']

    imp_a = client.post(
        f'/v1/projects/{pid}/models/import-desktop',
        json={'filename': 'reimport.atbx', 'content_base64': atbx_b64},
    )
    assert imp_a.status_code == 200
    assert imp_a.json()['summary']['mapped_tools'] == 3

    exp_py = client.post(
        f'/v1/projects/{pid}/models/export-desktop',
        json={'format': 'arcpy_py', 'graph': body['graph']},
    )
    assert exp_py.status_code == 200
    ast.parse(exp_py.json()['content_text'])

    assert client.post(f'/v1/projects/{pid}/models/import-desktop', json={'filename': 'bad.txt', 'content_text': 'hi'}).status_code == 400
    assert client.post('/v1/projects/missing-project/models/import-desktop', json={'filename': 'a.model3', 'content_text': SAMPLE_MODEL3}).status_code == 404

    status = client.get('/v1/system/status').json()
    assert 'desktop_model_interop' in status['features']
