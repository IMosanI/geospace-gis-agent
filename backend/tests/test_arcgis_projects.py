"""ArcGIS Pro (.mapx, .aprx, portable .arcgis.zip) import/export, optional ArcPy bridge, and security tests."""

from io import BytesIO
import json
from types import SimpleNamespace
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from pyogrio import raw
from pyproj import CRS, Transformer
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point

from app import workspace_api
from app.arcgis_projects import MAX_MAPX_BYTES
from app.arcpy_engine import bridge as arcpy_bridge
from app.layer_resources import project_availability
from app.main import app
from app.workspace_models import LayerCreate, LayerStyle, MapView, ProjectCreate, ProjectUpdate, RasterDisplay, ResourceRef, VectorClassification
from app.workspace_store import WorkspaceStore


@pytest.fixture
def api(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        yield client, repo


def _import_zip(client, blob, key='arcgis-zip-1', name=None):
    return client.post(
        '/v1/project-packages/import',
        content=blob,
        params={'name': name} if name is not None else None,
        headers={'content-type': 'application/zip', 'X-Geospace-Request-Key': key},
    )


def _sample_mapx(*, password_conn="SERVER=db.internal;DATABASE=gis;USER=sa;PASSWORD=top_secret_pw"):
    return {
        'type': 'CIMMapDocument',
        'version': '3.3.0',
        'mapDefinition': {
            'type': 'CIMMap',
            'name': '大湾区土地调查',
            'spatialReference': {'wkid': 3857, 'latestWkid': 3857},
            'defaultViewingExtent': {
                'xmin': 12690000, 'ymin': 2535000, 'xmax': 12720000, 'ymax': 2560000,
                'spatialReference': {'wkid': 3857, 'latestWkid': 3857},
            },
            'layers': ['CIMPATH=map/sat.json', 'CIMPATH=map/grp.json', 'CIMPATH=map/sde.json', 'CIMPATH=map/wms.json'],
        },
        'layerDefinitions': [
            {
                'type': 'CIMTiledServiceLayer',
                'uRI': 'CIMPATH=map/sat.json',
                'name': 'World Imagery',
                'visibility': True,
                'serviceConnection': {'url': 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'},
            },
            {
                'type': 'CIMGroupLayer',
                'uRI': 'CIMPATH=map/grp.json',
                'name': 'Hidden Group',
                'visibility': False,
                'layers': ['CIMPATH=map/pts.json', 'CIMPATH=map/img.json'],
            },
            {
                'type': 'CIMFeatureLayer',
                'uRI': 'CIMPATH=map/pts.json',
                'name': '样本点',
                'visibility': True,
                'transparency': 20.0,
                'featureTable': {'dataConnection': {'workspaceConnectionString': 'DATABASE=.\\data\\field.gdb', 'dataset': 'stations'}},
                'renderer': {
                    'type': 'CIMClassBreaksRenderer',
                    'field': 'score',
                    'classificationMethod': 'Quantile',
                    'colorRamp': {'name': 'viridis', 'type': 'CIMMultipartColorRamp', 'colorRamps': []},
                    'breaks': [
                        {'upperBound': 50, 'symbol': {'type': 'CIMSymbolReference', 'symbol': {'type': 'CIMPointSymbol', 'symbolLayers': [{'type': 'CIMVectorMarker', 'size': 8, 'markerGraphics': [{'symbol': {'symbolLayers': [{'type': 'CIMSolidFill', 'color': {'type': 'CIMRGBColor', 'values': [68, 1, 84, 100]}}]}}]}]}}},
                        {'upperBound': 100, 'symbol': {'type': 'CIMSymbolReference', 'symbol': {'type': 'CIMPointSymbol', 'symbolLayers': [{'type': 'CIMVectorMarker', 'size': 8}]}}},
                    ],
                },
            },
            {
                'type': 'CIMRasterLayer',
                'uRI': 'CIMPATH=map/img.json',
                'name': '卫星影像',
                'visibility': True,
                'dataConnection': {'workspaceConnectionString': 'DATABASE=.\\raster', 'dataset': 'scene.tif'},
                'colorizer': {'type': 'CIMRasterRGBColorizer', 'redBandIndex': 2, 'greenBandIndex': 1, 'blueBandIndex': 0, 'stretchType': 'PercentMinimumMaximum'},
            },
            {
                'type': 'CIMFeatureLayer',
                'uRI': 'CIMPATH=map/sde.json',
                'name': '企业SDE图层',
                'visibility': True,
                'featureTable': {'dataConnection': {'workspaceConnectionString': password_conn, 'workspaceFactory': 'SDE', 'dataset': 'parcels'}},
                'renderer': {'type': 'CIMSimpleRenderer', 'symbol': {'type': 'CIMSymbolReference', 'symbol': {'type': 'CIMPolygonSymbol', 'symbolLayers': [{'type': 'CIMSolidFill', 'color': {'type': 'CIMRGBColor', 'values': [16, 185, 129, 100]}}, {'type': 'CIMSolidStroke', 'width': 2.0, 'color': {'type': 'CIMRGBColor', 'values': [6, 78, 59, 100]}}]}}},
            },
            {
                'type': 'CIMWMSServiceLayer',
                'uRI': 'CIMPATH=map/wms.json',
                'name': '公共WMS',
                'visibility': True,
                'serviceConnection': {'url': 'https://ows.terrestris.de/osm/service', 'wmsVersion': '1.3.0', 'layers': ['OSM-WMS']},
            },
        ],
    }


def test_mapx_standalone_import_maps_styles_basemap_wms_sanitizes_creds_and_idempotency(api):
    client, repo = api
    doc = _sample_mapx()
    res = client.post(
        '/v1/project-packages/arcgis',
        json={'request_key': 'mapx-1', 'content': json.dumps(doc), 'filename': 'survey.mapx'},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body['format'] == 'arcgis-mapx'
    assert body['summary'] == {'layers': 4, 'resources': 1, 'missing_resources': 3, 'external_resources': 1}
    assert any('top_secret_pw' not in w for w in body['warnings'])

    project = repo.get_project(body['project']['id'])
    assert project.name == '大湾区土地调查'
    assert project.view.crs == 'EPSG:3857'
    assert project.view.basemap == 'satellite'
    assert [l.name for l in project.layers] == ['样本点', '卫星影像', '企业SDE图层', '公共WMS']

    pts, img, sde, wms = project.layers
    assert pts.visible is False  # group visibility inherited
    assert pts.style.classification.field == 'score'
    assert pts.style.classification.method == 'quantile'
    assert pts.style.classification.palette == 'viridis'
    assert pts.style.opacity == pytest.approx(0.8)
    assert pts.legacy_source.origin == 'arcgis' and pts.legacy_source.layer == 'stations'

    # 0-based CIM bands [2, 1, 0] -> 1-based [3, 2, 1]
    assert img.style.raster.mode == 'rgb'
    assert (img.style.raster.red, img.style.raster.green, img.style.raster.blue) == (3, 2, 1)
    assert img.style.raster.stretch == 'percentile'

    # Credentials stripped
    assert 'top_secret_pw' not in sde.legacy_source.path
    assert 'PASSWORD=***' in sde.legacy_source.path or 'password=***' in sde.legacy_source.path.lower()

    statuses = project_availability(repo, project.id)['layers']
    assert [s['status'] for s in statuses] == ['missing', 'missing', 'missing', 'disconnected']
    assert statuses[0]['reason'].startswith('ArcGIS Pro 源文件：')

    # Idempotent replay & conflict 409 & oversize 413
    replay = client.post(
        '/v1/project-packages/arcgis',
        json={'request_key': 'mapx-1', 'content': json.dumps(doc), 'filename': 'survey.mapx'},
    )
    assert replay.status_code == 201 and replay.json()['reused'] is True
    conflict = client.post(
        '/v1/project-packages/arcgis',
        json={'request_key': 'mapx-1', 'content': json.dumps(doc), 'name': '不同名字'},
    )
    assert conflict.status_code == 409
    assert client.post('/v1/project-packages/arcgis', content=b'x' * (MAX_MAPX_BYTES + 65 * 1024)).status_code == 413


def test_aprx_open_source_and_optional_arcpy_bridge(api, monkeypatch):
    client, repo = api
    doc = _sample_mapx()
    aprx_buf = BytesIO()
    with zipfile.ZipFile(aprx_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('GISProject.xml', '<CIMProject><Title>Pro OPC Project</Title></CIMProject>')
        zf.writestr('Maps/Map1/Map1.json', json.dumps(doc['mapDefinition']))
        for i, ldef in enumerate(doc['layerDefinitions']):
            zf.writestr(f'Maps/Map1/Layer_{i}.json', json.dumps(ldef))

    # 1. Pure open-source OPC parser without ArcPy installed
    monkeypatch.setattr(arcpy_bridge, 'executable', lambda: None)
    r_open = _import_zip(client, aprx_buf.getvalue(), key='aprx-open-1', name='开源解析APRX')
    assert r_open.status_code == 201, r_open.text
    assert r_open.json()['format'] == 'arcgis-aprx'
    assert len(r_open.json()['project']['layers']) == 4

    # 2. Mocked native ArcPy bridge
    monkeypatch.setattr(arcpy_bridge, 'executable', lambda: 'C:/ArcGIS/Pro/python.exe')
    monkeypatch.setattr(
        arcpy_bridge,
        'inspect_aprx',
        lambda path: {
            'version': '3.3',
            'maps': [{
                'name': 'ArcPy原生地图',
                'wkid': 4326,
                'layers': [
                    {'name': '原生要素', 'visible': True, 'is_feature': True, 'datasource': 'E:/ProData/demo.gdb/parcels', 'cim': doc['layerDefinitions'][2]},
                ],
            }],
        },
    )
    r_arcpy = _import_zip(client, aprx_buf.getvalue(), key='aprx-native-1')
    assert r_arcpy.status_code == 201, r_arcpy.text
    assert r_arcpy.json()['project']['name'] == 'ArcPy原生地图'
    assert r_arcpy.json()['project']['layers'][0]['style']['classification']['field'] == 'score'


def test_arcgis_portable_export_roundtrip_with_fgdb_tif_lyrx_and_wms(api):
    client, repo = api
    proj = repo.create_project(ProjectCreate(name='ArcGIS双向工程'))
    proj = repo.update_project(proj.id, ProjectUpdate(revision=proj.revision, view=MapView(center=(114.17, 22.32), zoom=11, basemap='osm', crs='EPSG:3857')))

    geo = {
        'type': 'FeatureCollection',
        'features': [
            {'type': 'Feature', 'properties': {'name': '片区A', 'density': 12.5}, 'geometry': {'type': 'Point', 'coordinates': [114.17, 22.32]}},
            {'type': 'Feature', 'properties': {'name': '片区B', 'density': 45.0}, 'geometry': {'type': 'Point', 'coordinates': [114.18, 22.33]}},
        ],
    }
    ds = client.post('/v1/datasets', json={'name': '监测点', 'geojson': geo}).json()
    repo.add_layer(
        proj.id,
        LayerCreate(
            name='监测点图层',
            resource=ResourceRef(kind='dataset', id=ds['id'], version=ds['version']),
            style=LayerStyle(
                color='#e11d48',
                point_color='#e11d48',
                outline='#ffffff',
                point_radius=6,
                opacity=0.85,
                classification=VectorClassification(field='density', method='equal_interval', classes=3, palette='blues'),
            ),
        ),
    )

    with MemoryFile() as mem:
        with mem.open(driver='GTiff', width=3, height=3, count=1, dtype='float32', crs='EPSG:3857', transform=from_origin(12700000, 2550000, 100, 100)) as rds:
            rds.write(np.arange(9, dtype='float32').reshape(1, 3, 3))
        tif_bytes = mem.read()
    import base64
    ras = client.post('/v1/files/import', json={'filename': 'dem.tif', 'content_base64': base64.b64encode(tif_bytes).decode()}).json()
    repo.add_layer(
        proj.id,
        LayerCreate(
            name='高程栅格',
            visible=False,
            resource=ResourceRef(kind='raster', id=ras['resource']['id'], version=ras['resource']['version']),
            style=LayerStyle(opacity=0.75, raster=RasterDisplay(mode='single', band=1, palette='terrain', stretch='manual', minimum=0.0, maximum=8.0)),
        ),
    )

    # Export as .arcgis.zip
    exported = client.get(f'/v1/projects/{proj.id}/package', params={'format': 'arcgis'})
    assert exported.status_code == 200, exported.text
    assert '.arcgis.zip' in exported.headers['content-disposition']

    with zipfile.ZipFile(BytesIO(exported.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith('.mapx') for n in names)
        assert any(n.startswith('data/project.gdb/') and n.lower().endswith('a00000001.gdbtable') for n in names)
        assert 'data/r000.tif' in names
        assert sum(n.startswith('styles/') and n.endswith('.lyrx') for n in names) == 2

    # Roundtrip re-import via /v1/project-packages/import!
    reimported = _import_zip(client, exported.content, key='arcgis-rt-1', name='往返恢复ArcGIS工程')
    assert reimported.status_code == 201, reimported.text
    body = reimported.json()
    assert body['format'] == 'arcgis-bundle'
    assert body['summary'] == {'layers': 2, 'resources': 2, 'missing_resources': 0}
    restored = repo.get_project(body['project']['id'])
    assert restored.view.basemap == 'osm'
    assert [l.name for l in restored.layers] == ['监测点图层', '高程栅格']
    assert restored.layers[0].style.classification.field == 'density'
    assert restored.layers[1].visible is False
    assert restored.layers[1].style.raster.palette == 'terrain'
    assert [s['status'] for s in project_availability(repo, restored.id)['layers']] == ['ready', 'ready']
