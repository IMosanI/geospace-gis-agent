"""Desktop style file (.qml & .lyrx) import/export, roundtrip, validation, and security tests."""

import base64
import json
from types import SimpleNamespace
from xml.etree import ElementTree

from fastapi.testclient import TestClient
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app import workspace_api
from app.main import app
from app.style_files import MAX_STYLE_FILE_BYTES
from app.workspace_models import LayerCreate, LayerStyle, ProjectCreate, RasterDisplay, ResourceRef, VectorClassification
from app.workspace_store import WorkspaceStore


@pytest.fixture
def env(isolated_store, monkeypatch):
    repo = WorkspaceStore(isolated_store)
    monkeypatch.setattr(workspace_api, 'runner_for', lambda store: SimpleNamespace(repository=repo))
    with TestClient(app) as client:
        yield client, repo, isolated_store


def test_vector_qml_and_lyrx_roundtrip_and_graceful_field_fallback(env):
    client, repo, _ = env
    proj = repo.create_project(ProjectCreate(name='Style Lab'))
    geo = {
        'type': 'FeatureCollection',
        'features': [
            {'type': 'Feature', 'properties': {'name': 'A', 'score': 10}, 'geometry': {'type': 'Point', 'coordinates': [114.1, 22.3]}},
            {'type': 'Feature', 'properties': {'name': 'B', 'score': 40}, 'geometry': {'type': 'Point', 'coordinates': [114.2, 22.4]}},
        ],
    }
    ds = client.post('/v1/datasets', json={'name': 'Sites', 'geojson': geo}).json()
    lyr = repo.add_layer(
        proj.id,
        LayerCreate(
            name='监测点',
            resource=ResourceRef(kind='dataset', id=ds['id'], version=ds['version']),
            style=LayerStyle(
                color='#2563eb',
                point_color='#2563eb',
                outline='#ffffff',
                point_radius=7,
                width=2,
                opacity=0.8,
                classification=VectorClassification(field='score', method='quantile', classes=4, palette='warm'),
            ),
        ),
    ).layers[0]
    proj = repo.get_project(proj.id)

    # Export .qml & verify XML
    qml_exp = client.post(f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/export', json={'format': 'qml'})
    assert qml_exp.status_code == 200, qml_exp.text
    qml_text = qml_exp.json()['content']
    assert ElementTree.fromstring(qml_text).tag == 'qgis'
    assert 'graduatedSymbol' in qml_text and 'score' in qml_text

    # Export .lyrx & verify CIM v3 JSON
    lyrx_exp = client.post(f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/export', json={'format': 'lyrx'})
    assert lyrx_exp.status_code == 200, lyrx_exp.text
    lyrx_doc = json.loads(lyrx_exp.json()['content'])
    assert lyrx_doc['type'] == 'CIMLayerDocument'
    assert lyrx_doc['layerDefinitions'][0]['transparency'] == pytest.approx(20.0)
    assert lyrx_doc['layerDefinitions'][0]['renderer']['type'] == 'CIMClassBreaksRenderer'

    # Modify style cleanly via external .lyrx with CIMHSVColor and missing field fallback
    hsv_lyrx = {
        'type': 'CIMLayerDocument',
        'version': '3.3.0',
        'layerDefinitions': [{
            'type': 'CIMFeatureLayer',
            'name': 'HSV Layer',
            'transparency': 25.0,
            'renderer': {
                'type': 'CIMClassBreaksRenderer',
                'field': 'nonexistent_numeric_field',
                'classificationMethod': 'Quantile',
                'breaks': [
                    {'upperBound': 10, 'symbol': {'type': 'CIMSymbolReference', 'symbol': {'type': 'CIMPolygonSymbol', 'symbolLayers': [{'type': 'CIMSolidFill', 'color': {'type': 'CIMHSVColor', 'values': [0, 100, 100, 100]}}]}}},
                    {'upperBound': 20, 'symbol': {'type': 'CIMSymbolReference', 'symbol': {'type': 'CIMPolygonSymbol', 'symbolLayers': [{'type': 'CIMSolidFill', 'color': {'type': 'CIMHSVColor', 'values': [120, 100, 100, 100]}}]}}},
                ],
            },
        }],
    }
    imp = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        json={'revision': proj.revision, 'filename': 'custom.lyrx', 'content': json.dumps(hsv_lyrx)},
    )
    assert imp.status_code == 200, imp.text
    updated = imp.json()['layer']
    # Nonexistent field clears classification cleanly with warning while applying HSV red & 0.75 opacity!
    assert updated['style']['classification'] is None
    assert updated['style']['color'] == '#ff0000'
    assert updated['style']['opacity'] == pytest.approx(0.75)
    assert any('分级字段' in w for w in imp.json()['warnings'])

    # Stale revision rejected 409; re-import exported .qml succeeds with fresh revision
    stale = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        json={'revision': proj.revision, 'filename': 'orig.qml', 'content': qml_text},
    )
    assert stale.status_code == 409
    fresh_rev = imp.json()['project']['revision']
    restored = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        json={'revision': fresh_rev, 'filename': 'orig.qml', 'content': qml_text},
    )
    assert restored.status_code == 200
    assert restored.json()['layer']['style']['classification']['field'] == 'score'
    assert restored.json()['layer']['style']['classification']['palette'] == 'warm'


def test_raster_qml_lyrx_band_offset_and_security(env):
    client, repo, _ = env
    proj = repo.create_project(ProjectCreate(name='Raster Style Lab'))
    values = np.arange(3 * 4 * 4, dtype='float32').reshape(3, 4, 4)
    with MemoryFile() as mem:
        with mem.open(driver='GTiff', width=4, height=4, count=3, dtype='float32', crs='EPSG:4326', transform=from_origin(114, 23, 0.01, 0.01)) as ds:
            ds.write(values)
        tif_bytes = mem.read()
    imp_r = client.post('/v1/files/import', json={'filename': 'rgb.tif', 'content_base64': base64.b64encode(tif_bytes).decode()}).json()
    lyr = repo.add_layer(
        proj.id,
        LayerCreate(
            name='三波段遥感',
            resource=ResourceRef(kind='raster', id=imp_r['resource']['id'], version=imp_r['resource']['version']),
            style=LayerStyle(opacity=0.9, raster=RasterDisplay(mode='rgb', red=3, green=2, blue=1, stretch='percentile')),
        ),
    ).layers[0]
    proj = repo.get_project(proj.id)

    lyrx = client.post(f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/export', json={'format': 'lyrx'}).json()
    doc = json.loads(lyrx['content'])
    colorizer = doc['layerDefinitions'][0]['colorizer']
    # Verify 1-based [3, 2, 1] exported as 0-based [2, 1, 0] in CIM JSON!
    assert (colorizer['redBandIndex'], colorizer['greenBandIndex'], colorizer['blueBandIndex']) == (2, 1, 0)

    # Import QML switching to band 2 terrain stretch
    qml = '<qgis><layerOpacity>0.65</layerOpacity><pipe><rasterrenderer type="singlebandpseudocolor" band="2" classificationMin="1.0" classificationMax="40.0"><rastershader><colorrampshader><colorramp name="terrain"/></colorrampshader></rastershader></rasterrenderer></pipe></qgis>'
    ok = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        json={'revision': proj.revision, 'filename': 'dem.qml', 'content': qml},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()['layer']['style']['raster']['palette'] == 'terrain'
    assert ok.json()['layer']['style']['raster']['band'] == 2
    assert ok.json()['layer']['style']['opacity'] == pytest.approx(0.65)

    # Reject XXE DOCTYPE in .qml & oversize payload
    xxe = '<!DOCTYPE qgis [<!ENTITY x "1">]><qgis><renderer-v2 type="singleSymbol"/></qgis>'
    r_xxe = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        json={'revision': ok.json()['project']['revision'], 'filename': 'evil.qml', 'content': xxe},
    )
    assert r_xxe.status_code == 422
    r_big = client.post(
        f'/v1/projects/{proj.id}/layers/{lyr.id}/style-file/import',
        content=b'x' * (MAX_STYLE_FILE_BYTES + 65 * 1024),
    )
    assert r_big.status_code == 413
