from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app
from app.raster_core import describe
from app.terrain_tiles import HALF_WORLD, terrain_tile
from app.workspace_models import LayerCreate, LayerStyle, MapView, ProjectCreate, ResourceRef, VectorClassification, VectorExtrusion
from app.workspace_store import WorkspaceStore


def dem(unit='ft'):
    grid = from_origin(-HALF_WORLD/2, HALF_WORLD/2, HALF_WORLD/512, HALF_WORLD/512)
    raw = np.full((256,256), 75, dtype='int16')
    raw[:64] = -30
    raw[128:140] = -999
    with MemoryFile() as mem:
        with mem.open(driver='GTiff', width=256, height=256, count=1, dtype=raw.dtype,
                      crs='EPSG:3857', transform=grid, nodata=-999) as ds:
            ds.write(raw, 1)
            ds.scales, ds.offsets, ds.units = (2,), (-10,), (unit,)
        return mem.read()


def heights(data):
    rgb = np.asarray(Image.open(BytesIO(data))).astype(float)
    return rgb[:,:,0]*256 + rgb[:,:,1] + rgb[:,:,2]/256 - 32768


def test_dem_tiles_encode_calibrated_metres_mask_and_bounds():
    data = dem()
    pixels = heights(terrain_tile(data, 2, 1, 1))
    assert np.allclose(pixels[:64], (-30*2-10)*.3048, atol=.5/256)
    assert np.allclose(pixels[160:], (75*2-10)*.3048, atol=.5/256)
    assert np.all(pixels[128:140] == 0)
    assert not heights(terrain_tile(data, 1, 1, 1)).any()
    with pytest.raises(ValueError, match='单位'):
        terrain_tile(dem('seconds'), 1, 0, 0)


def test_dem_tiles_reference_base_plane_and_clamp():
    blob = dem('m')
    shifted = heights(terrain_tile(blob, 2, 1, 1, base_elevation=100))
    # Raw -30*2-10 = -70 -> -170; raw 75*2-10 = 140 -> +40; nodata remains flush at 0.
    assert np.allclose(shifted[:64], -170.0, atol=.5/256)
    assert np.allclose(shifted[160:], 40.0, atol=.5/256)
    assert np.all(shifted[128:140] == 0)
    clamped = heights(terrain_tile(blob, 2, 1, 1, base_elevation=100, clamp_below_base=True))
    assert np.all(clamped[:64] == 0)
    assert np.allclose(clamped[160:], 40.0, atol=.5/256)
    with pytest.raises(ValueError, match='基准平面'):
        terrain_tile(blob, 2, 1, 1, base_elevation=20000)


@pytest.mark.parametrize('xyz', [(-1,0,0),(23,0,0),(5,32,0),(2,0,-1)])
def test_invalid_dem_tiles(xyz):
    with pytest.raises(ValueError, match='coordinates'):
        terrain_tile(dem(), *xyz)


def test_tile_http_project_membership_and_resource_match(isolated_store):
    repo = WorkspaceStore(isolated_store)
    project, other = [repo.create_project(ProjectCreate(name=n)) for n in ('terrain','other')]
    blob = dem('m')
    descriptor = describe(blob, 'Test DEM')
    isolated_store.save_raster(descriptor,blob)
    source = ResourceRef(kind='raster',id=descriptor.id,version=descriptor.version)
    project = repo.add_layer(project.id,LayerCreate(name='DEM',resource=source))
    path = f'/v1/projects/{project.id}/layers/{project.layers[0].id}/terrain/{descriptor.id}/2/1/1.png'
    with TestClient(app) as c:
        response = c.get(path)
        assert response.status_code == 200, response.text[:200] if response.status_code != 200 else ''
        assert heights(response.content)[20,80] == -70
        shifted_resp = c.get(path + '?base=100&clamp=1')
        assert shifted_resp.status_code == 200
        shifted_px = heights(shifted_resp.content)
        assert shifted_px[20, 80] == 0
        assert shifted_px[200, 80] == 40
        assert c.get(path.replace(project.id,other.id)).status_code == 404
        assert c.get(path.replace(descriptor.id,'stale')).status_code == 409


def test_vertical_import_keeps_original_z_while_planar_validation_stays_strict():
    from app.data import validate_geometry, describe_collection
    line = {'type':'LineString','coordinates':[[23,60,-10],[23,60,125]]}
    wall = {'type':'Polygon','coordinates':[[[23,60,10],[23,60.01,10],[23,60.01,125],[23,60,125],[23,60,10]]]}
    for g in [line,wall]:
        with pytest.raises(ValueError, match='topology'):
            validate_geometry(g)
        fc = {'type':'FeatureCollection','features':[{'type':'Feature','geometry':g,'properties':{}}]}
        assert describe_collection('3D survey',fc).feature_count == 1
    wall['coordinates'][0][1],wall['coordinates'][0][2] = wall['coordinates'][0][2],wall['coordinates'][0][1]
    with pytest.raises(ValueError, match='topology'):
        validate_geometry(wall, allow_vertical=True)


def test_height_exaggeration_for_existing_views_and_invalid_settings():
    view = MapView.model_validate({'mode': '3d'})
    assert view.vertical_exaggeration == 1.0
    assert view.elevation_base == 0.0
    assert view.elevation_clamp_base is False
    for value in (0, 0.5, 1, 2.5, 5, 20.0):
        assert MapView(vertical_exaggeration=value).vertical_exaggeration == float(value)
    assert MapView(elevation_base=-500.5, elevation_clamp_base=True).elevation_base == -500.5
    for field, bad in (
        ('vertical_exaggeration', -0.1),
        ('vertical_exaggeration', 20.1),
        ('vertical_exaggeration', True),
        ('vertical_exaggeration', float('nan')),
        ('elevation_base', -12001),
        ('elevation_base', 12001),
        ('elevation_base', True),
        ('elevation_clamp_base', 1),
    ):
        with pytest.raises(ValueError):
            MapView(**{field: bad})


def test_vector_extrusion_contract_and_layer_validation(isolated_store):
    from app.data import describe_collection
    combined = LayerStyle(
        classification=VectorClassification(field='floors'),
        extrusion=VectorExtrusion(enabled=True, mode='upward', height_mode='field', height_field='floors', height_scale=3.2),
    )
    assert combined.extrusion is not None and combined.classification is not None
    with pytest.raises(ValueError, match='vector layer'):
        LayerStyle.model_validate({'raster': {'mode': 'single'}, 'extrusion': {'enabled': True}})
    with pytest.raises(ValueError, match='height_field'):
        VectorExtrusion(enabled=True, height_mode='field', height_field=None)

    repo = WorkspaceStore(isolated_store)
    p = repo.create_project(ProjectCreate(name='Extrusion'))
    fc = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {'floors': 6, 'name': 'A'},
         'geometry': {'type': 'Polygon', 'coordinates': [[[104, 30], [104.01, 30], [104.01, 30.01], [104, 30.01], [104, 30]]]}}
    ]}
    desc = describe_collection('Buildings', fc)
    isolated_store.save_dataset(desc, fc)
    ref = ResourceRef(kind='dataset', id=desc.id, version=desc.version)
    p = repo.add_layer(p.id, LayerCreate(name='Buildings', resource=ref, style=combined))
    assert p.layers[0].style.extrusion.height_field == 'floors'
    bad = LayerStyle(extrusion=VectorExtrusion(enabled=True, height_mode='field', height_field='name'))
    with pytest.raises(Exception, match='可用数值'):
        repo.add_layer(p.id, LayerCreate(name='Bad', resource=ref, style=bad))
