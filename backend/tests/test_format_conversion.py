"""Tests for multi-format spatial export, stateless conversion, and vector.rasterize."""
import base64
from io import BytesIO
import json
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app import main
from app.store import Store, get_store
from app.workspace_store import WorkspaceStore


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path / 'test.db')
    main.app.dependency_overrides[get_store] = lambda: store
    client = TestClient(main.app)
    try:
        yield client, store, tmp_path
    finally:
        main.app.dependency_overrides.clear()


def _create_project(client: TestClient, name: str = 'Conversion Lab') -> dict:
    res = client.post('/v1/projects', json={'name': name})
    assert res.status_code == 201, res.text
    return res.json()


def _make_geotiff(
    values: np.ndarray,
    *,
    crs: str = 'EPSG:32650',
    bounds: tuple[float, float, float, float] = (400000.0, 3200000.0, 401000.0, 3201000.0),
    nodata=None,
) -> bytes:
    if values.ndim == 2:
        values = values[np.newaxis, :, :]
    count, height, width = values.shape
    west, south, east, north = bounds
    transform = from_origin(west, north, (east - west) / width, (north - south) / height)
    with MemoryFile() as mf:
        with mf.open(
            driver='GTiff',
            width=width,
            height=height,
            count=count,
            dtype=values.dtype,
            crs=crs,
            transform=transform,
            nodata=nodata,
        ) as ds:
            ds.write(values)
            for i in range(1, count + 1):
                ds.set_band_description(i, f'Band_{i}')
        return mf.read()


def _polygon_fc() -> dict:
    return {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'id': 'p1',
                'geometry': {
                    'type': 'Polygon',
                    'coordinates': [[[116.0, 29.0], [116.02, 29.0], [116.02, 29.02], [116.0, 29.02], [116.0, 29.0]]],
                },
                'properties': {'name': '鄱阳湖A', 'area_ha': 125.5, 'rank': 1, 'active': True},
            },
            {
                'type': 'Feature',
                'id': 'p2',
                'geometry': {
                    'type': 'MultiPolygon',
                    'coordinates': [[[[116.03, 29.0], [116.05, 29.0], [116.05, 29.02], [116.03, 29.02], [116.03, 29.0]]]],
                },
                'properties': {'name': '鄱阳湖B', 'area_ha': 88.0, 'rank': 2, 'active': False},
            },
        ],
    }


def _point_fc() -> dict:
    return {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': [116.01, 29.01]},
                'properties': {'name': 'Station 1', 'elevation': 18},
            },
            {
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': [116.04, 29.03]},
                'properties': {'name': 'Station 2', 'elevation': 24},
            },
        ],
    }


def test_list_supported_formats(env):
    client, _, _ = env
    res = client.get('/v1/formats')
    assert res.status_code == 200
    body = res.json()
    assert {'geojson', 'geojsonseq', 'gpkg', 'shapefile', 'filegdb', 'fgb', 'kml', 'gml', 'gpx', 'csv'} <= set(body['export']['vector'])
    assert {'gtiff', 'cog', 'asc', 'img', 'jp2', 'png', 'jpeg'} <= set(body['export']['raster'])
    assert '.gpkg' in body['import']['vector']
    assert '.tif' in body['import']['raster']


def test_vector_export_all_formats_and_reimport_roundtrip(env):
    client, _, _ = env
    proj = _create_project(client)

    ds_poly = client.post('/v1/datasets', json={'name': 'LakeZones', 'geojson': _polygon_fc()}).json()
    lyr_res = client.post(
        f'/v1/projects/{proj["id"]}/layers',
        json={'name': 'LakeZones', 'resource': {'kind': 'dataset', 'id': ds_poly['id'], 'version': ds_poly['version']}},
    )
    assert lyr_res.status_code == 201
    layer_id = lyr_res.json()['layers'][0]['id']

    ds_pts = client.post('/v1/datasets', json={'name': 'Stations', 'geojson': _point_fc()}).json()

    # 1. GeoJSON reprojected to EPSG:32650
    r_gj = client.post(
        f'/v1/projects/{proj["id"]}/layers/{layer_id}/export',
        json={'format': 'geojson', 'target_crs': 'EPSG:32650'},
    )
    assert r_gj.status_code == 200
    assert r_gj.headers['x-geospace-export-crs'] == 'EPSG:32650'
    gj = r_gj.json()
    assert gj['crs']['properties']['name'] == 'EPSG:32650'
    x0, y0 = gj['features'][0]['geometry']['coordinates'][0][0]
    assert 300000 < x0 < 600000 and 3000000 < y0 < 3500000

    # 2. GeoJSONSeq (NDJSON)
    r_seq = client.post(f'/v1/datasets/{ds_poly["id"]}/export', json={'format': 'geojsonseq'})
    assert r_seq.status_code == 200
    assert 'json' not in r_seq.headers['content-type']
    lines = [json.loads(line) for line in r_seq.text.strip().splitlines()]
    assert len(lines) == 2

    # 3. GPKG, Shapefile ZIP (mixed Polygon+MultiPolygon promotion), FlatGeobuf, KML, GML -> round-trip via /v1/files/import
    for fmt, ext in [
        ('gpkg', '.gpkg'),
        ('shapefile', '.zip'),
        ('filegdb', '.gdb.zip'),
        ('fgb', '.fgb'),
        ('kml', '.kml'),
        ('gml', '.gml'),
    ]:
        target_crs = 'EPSG:4547' if fmt in ('gpkg', 'shapefile', 'filegdb', 'fgb') else None
        resp = client.post(
            f'/v1/datasets/{ds_poly["id"]}/export',
            json={'format': fmt, **({'target_crs': target_crs} if target_crs else {})},
        )
        assert resp.status_code == 200, (fmt, resp.text)
        if fmt == 'shapefile':
            with zipfile.ZipFile(BytesIO(resp.content)) as zf:
                suffixes = {name.rsplit('.', 1)[-1].lower() for name in zf.namelist()}
                assert {'shp', 'shx', 'dbf', 'prj', 'cpg'} <= suffixes
        elif fmt == 'filegdb':
            with zipfile.ZipFile(BytesIO(resp.content)) as zf:
                assert any(name.lower().endswith('/a00000001.gdbtable') for name in zf.namelist())
        imp = client.post(
            '/v1/files/import',
            json={
                'filename': f'roundtrip{ext}',
                'content_base64': base64.b64encode(resp.content).decode('ascii'),
                'name': f'RT_{fmt}',
            },
        )
        assert imp.status_code == 201, (fmt, imp.text)
        assert imp.json()['descriptor']['feature_count'] == 2

    # 4. GPX + CSV (points) round-trip
    r_gpx = client.post(f'/v1/datasets/{ds_pts["id"]}/export', json={'format': 'gpx'})
    assert r_gpx.status_code == 200
    imp_gpx = client.post(
        '/v1/files/import',
        json={
            'filename': 'stations.gpx',
            'layer': 'waypoints',
            'content_base64': base64.b64encode(r_gpx.content).decode('ascii'),
        },
    )
    assert imp_gpx.status_code == 201, imp_gpx.text
    assert imp_gpx.json()['descriptor']['feature_count'] == 2

    r_csv = client.post(f'/v1/datasets/{ds_pts["id"]}/export', json={'format': 'csv', 'include_wkt': True})
    assert r_csv.status_code == 200
    csv_text = r_csv.content.decode('utf-8-sig')
    assert 'lon,lat,wkt' in csv_text and 'POINT (' in csv_text
    imp_csv = client.post(
        '/v1/files/import',
        json={
            'filename': 'stations.csv',
            'content_base64': base64.b64encode(r_csv.content).decode('ascii'),
            'source_crs': 'EPSG:4326',
            'csv': {'x_field': 'lon', 'y_field': 'lat'},
        },
    )
    assert imp_csv.status_code == 201, imp_csv.text
    assert imp_csv.json()['descriptor']['feature_count'] == 2


def test_vector_export_validation_and_empty_collection(env):
    client, store, _ = env
    proj = _create_project(client)

    ds_poly = client.post('/v1/datasets', json={'name': 'Poly', 'geojson': _polygon_fc()}).json()
    # KML rejects non-4326
    r_kml = client.post(f'/v1/datasets/{ds_poly["id"]}/export', json={'format': 'kml', 'target_crs': 'EPSG:3857'})
    assert r_kml.status_code == 422

    # GPX rejects polygons
    r_gpx = client.post(f'/v1/datasets/{ds_poly["id"]}/export', json={'format': 'gpx'})
    assert r_gpx.status_code == 422

    # Shapefile rejects Point + Polygon mixed collection
    mixed = {
        'type': 'FeatureCollection',
        'features': [_point_fc()['features'][0], _polygon_fc()['features'][0]],
    }
    ds_mix = client.post('/v1/datasets', json={'name': 'Mixed', 'geojson': mixed}).json()
    assert client.post(f'/v1/datasets/{ds_mix["id"]}/export', json={'format': 'shapefile'}).status_code == 422
    assert client.post(f'/v1/datasets/{ds_mix["id"]}/export', json={'format': 'filegdb'}).status_code == 422

    # Empty FeatureCollection succeeds for GPKG, Shapefile, and FileGDB
    ds_empty = client.post('/v1/datasets', json={'name': 'Empty', 'geojson': {'type': 'FeatureCollection', 'features': []}}).json()
    assert client.post(f'/v1/datasets/{ds_empty["id"]}/export', json={'format': 'gpkg'}).status_code == 200
    assert client.post(f'/v1/datasets/{ds_empty["id"]}/export', json={'format': 'shapefile'}).status_code == 200
    assert client.post(f'/v1/datasets/{ds_empty["id"]}/export', json={'format': 'gdb'}).status_code == 200

    # Artifact export
    art_id = 'art-vec-1'
    with store._connect() as c:
        c.execute(
            'INSERT INTO artifacts VALUES (?, ?, ?)',
            (art_id, json.dumps({**_point_fc(), 'type': 'FeatureCollection'}), 'application/geo+json'),
        )
    r_art = client.post(f'/v1/artifacts/{art_id}/export', json={'format': 'fgb'})
    assert r_art.status_code == 200 and len(r_art.content) > 0


def test_raster_export_all_formats_and_validation(env):
    client, _, tmp_path = env
    proj = _create_project(client)

    arr = (np.arange(1, 1 + 3 * 16 * 16, dtype=np.float32).reshape(3, 16, 16) + 0.25)
    arr[0, 0, 0] = np.nan
    tif_bytes = _make_geotiff(arr, crs='EPSG:32650', nodata=np.nan)
    ras = client.post('/v1/rasters?name=MultiBand', content=tif_bytes).json()

    lyr = client.post(
        f'/v1/projects/{proj["id"]}/layers',
        json={'name': 'MultiBand', 'resource': {'kind': 'raster', 'id': ras['id'], 'version': ras['version']}},
    ).json()['layers'][0]

    # 1. Reprojected COG with LZW
    r_cog = client.post(
        f'/v1/projects/{proj["id"]}/layers/{lyr["id"]}/export',
        json={'format': 'cog', 'target_crs': 'EPSG:4326', 'compress': 'lzw', 'resampling': 'bilinear'},
    )
    assert r_cog.status_code == 200, r_cog.text
    with MemoryFile(r_cog.content) as mf, mf.open() as ds:
        assert ds.crs.to_string() == 'EPSG:4326'
        assert ds.count == 3

    # 2. Single-band ASC round-trip
    r_asc = client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'asc', 'bands': [2], 'nodata': -9999.0})
    assert r_asc.status_code == 200, r_asc.text
    assert 'ncols' in r_asc.text.lower()
    # Multi-band ASC rejected
    assert client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'asc'}).status_code == 422

    # 3. HFA (.img)
    r_img = client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'img', 'bands': [1, 2]})
    assert r_img.status_code == 200
    img_path = tmp_path / 'out.img'
    img_path.write_bytes(r_img.content)
    with rasterio.open(img_path) as ds:
        assert ds.driver == 'HFA' and ds.count == 2

    # 4. JP2: one scientific band with explicit stretch/dtype.
    assert client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'jp2'}).status_code == 422
    r_jp2 = client.post(
        f'/v1/rasters/{ras["id"]}/export',
        json={'format': 'jp2', 'bands': [1], 'dtype': 'uint16', 'stretch': 'minmax'},
    )
    assert r_jp2.status_code == 200, r_jp2.text

    # 5. PNG (percentile stretch + auto RGBA alpha for nodata hole) & JPEG
    r_png = client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'png'})
    assert r_png.status_code == 200 and r_png.content[:4] == b'\x89PNG'
    r_jpg = client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'jpeg', 'bands': [1, 2, 3], 'stretch': 'percentile'})
    assert r_jpg.status_code == 200 and r_jpg.content[:2] == b'\xff\xd8'

    # 6. Out-of-range band
    assert client.post(f'/v1/rasters/{ras["id"]}/export', json={'format': 'gtiff', 'bands': [9]}).status_code == 422


def test_stateless_file_convert_does_not_persist_to_store(env):
    client, store, _ = env
    assert len(store.list_rasters()) == 0

    csv_text = 'name,lon,lat,val\nA,116.1,29.1,10\nB,116.2,29.2,20\n'
    res_gpkg = client.post(
        '/v1/files/convert',
        json={
            'upload': {
                'filename': 'pts.csv',
                'content_base64': base64.b64encode(csv_text.encode('utf-8')).decode('ascii'),
                'source_crs': 'EPSG:4326',
                'csv': {'x_field': 'lon', 'y_field': 'lat'},
            },
            'format': 'gpkg',
            'target_crs': 'EPSG:4547',
        },
    )
    assert res_gpkg.status_code == 200, res_gpkg.text
    assert res_gpkg.headers['x-geospace-export-format'] == 'gpkg'
    assert res_gpkg.headers['x-geospace-export-crs'] == 'EPSG:4547'

    # Raster file convert -> ASC
    arr = np.full((1, 8, 8), 5.0, dtype=np.float32)
    tif_bytes = _make_geotiff(arr, crs='EPSG:4326', bounds=(116.0, 29.0, 116.8, 29.8))
    res_asc = client.post(
        '/v1/files/convert',
        json={
            'upload': {
                'filename': 'dem.tif',
                'content_base64': base64.b64encode(tif_bytes).decode('ascii'),
            },
            'format': 'asc',
        },
    )
    assert res_asc.status_code == 200, res_asc.text
    assert 'ncols' in res_asc.text.lower()

    # Cross-kind conversion gives helpful 422 guidance
    cross = client.post(
        '/v1/files/convert',
        json={
            'upload': {
                'filename': 'pts.geojson',
                'content_base64': base64.b64encode(json.dumps(_point_fc()).encode('utf-8')).decode('ascii'),
            },
            'format': 'cog',
        },
    )
    assert cross.status_code == 422 and 'vector.rasterize' in cross.json()['detail']

    # Stateless convert must not persist datasets or rasters into Store
    assert store.list_rasters() == []
    with store._connect() as c:
        assert c.execute('SELECT count(*) FROM datasets').fetchone()[0] == 0


def test_vector_rasterize_tool_and_preflight(env):
    client, store, _ = env
    proj = _create_project(client)

    fc = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'geometry': {'type': 'Polygon', 'coordinates': [[[116.0, 29.0], [116.5, 29.0], [116.5, 29.5], [116.0, 29.5], [116.0, 29.0]]]},
                'properties': {'score': 12.5, 'label': 'zone-1'},
            },
            {
                'type': 'Feature',
                'geometry': {'type': 'Polygon', 'coordinates': [[[116.4, 29.2], [116.9, 29.2], [116.9, 29.7], [116.4, 29.7], [116.4, 29.2]]]},
                'properties': {'score': 7.5, 'label': 'zone-2'},
            },
        ],
    }
    ds = client.post('/v1/datasets', json={'name': 'Zones', 'geojson': fc}).json()
    ref_tif = _make_geotiff(np.zeros((1, 20, 20), dtype=np.float32), crs='EPSG:4326', bounds=(116.0, 29.0, 117.0, 30.0))
    ref_ras = client.post('/v1/rasters?name=RefGrid', content=ref_tif).json()
    assert client.post(
        f'/v1/projects/{proj["id"]}/layers',
        json={'name': 'Zones', 'resource': {'kind': 'dataset', 'id': ds['id'], 'version': ds['version']}},
    ).status_code == 201
    assert client.post(
        f'/v1/projects/{proj["id"]}/layers',
        json={'name': 'RefGrid', 'resource': {'kind': 'raster', 'id': ref_ras['id'], 'version': ref_ras['version']}},
    ).status_code == 201

    # Search discovery
    s = client.post('/v1/tools/search', json={'query': '矢量转栅格 rasterize', 'limit': 5}).json()
    assert any(t['id'] == 'vector.rasterize' for t in s['tools'])

    # Preflight catches non-numeric field cleanly and passes valid params
    pf_bad = client.post(
        f'/v1/projects/{proj["id"]}/tasks/preflight',
        json={
            'tool_id': 'vector.rasterize',
            'input': {
                'source': {'kind': 'dataset', 'id': ds['id']},
                'cell_size': 0.05,
                'field': 'label',
            },
        },
    ).json()
    assert pf_bad['valid'] is False

    pf_ok = client.post(
        f'/v1/projects/{proj["id"]}/tasks/preflight',
        json={
            'tool_id': 'vector.rasterize',
            'input': {
                'source': {'kind': 'dataset', 'id': ds['id']},
                'reference': {'kind': 'raster', 'id': ref_ras['id']},
                'field': 'score',
            },
        },
    ).json()
    assert pf_ok['valid'] is True

    # Execute with reference grid & merge_alg='add' on numeric field
    task = client.post(
        f'/v1/projects/{proj["id"]}/tasks',
        json={
            'request_key': 'ras-add',
            'tool_id': 'vector.rasterize',
            'input': {
                'source': {'kind': 'dataset', 'id': ds['id']},
                'reference': {'kind': 'raster', 'id': ref_ras['id']},
                'field': 'score',
                'fill_value': 0.0,
                'merge_alg': 'add',
            },
        },
    )
    assert task.status_code == 202, task.text
    tid = task.json()['id']
    done = client.get(f'/v1/projects/{proj["id"]}/tasks/{tid}/wait?timeout=30').json()
    assert done['status'] == 'succeeded', done
    art = client.get(f'/v1/artifacts/{done["artifact_id"]}').json()
    assert art['raster']['width'] == 20 and art['raster']['height'] == 20
    # Overlap pixels have 12.5 + 7.5 = 20.0
    assert art['metadata']['maximum'] == 20.0
    assert art['metadata']['minimum'] == 0.0

    # Execute with cell_size + target_crs='EPSG:32650' + constant burn_value
    task2 = client.post(
        f'/v1/projects/{proj["id"]}/tasks',
        json={
            'request_key': 'ras-cell',
            'tool_id': 'vector.rasterize',
            'input': {
                'source': {'kind': 'dataset', 'id': ds['id']},
                'cell_size': 5000.0,
                'target_crs': 'EPSG:32650',
                'burn_value': 1.0,
            },
        },
    )
    assert task2.status_code == 202, task2.text
    done2 = client.get(f'/v1/projects/{proj["id"]}/tasks/{task2.json()["id"]}/wait?timeout=30').json()
    assert done2['status'] == 'succeeded', done2
    art2 = client.get(f'/v1/artifacts/{done2["artifact_id"]}').json()
    assert art2['raster']['crs'] == 'EPSG:32650'
    assert art2['metadata']['valid_count'] > 0



@pytest.fixture
def otsu_export(env):
    from app.raster_classification import Otsu, otsu_handler
    from app.raster_core import describe

    client, store, _ = env
    y, x = np.indices((32, 32))
    cells = ((x // 3 + y // 3) % 2).astype('float32')
    cells[0, 0] = np.nan
    blob = _make_geotiff(cells, nodata=np.nan)
    source = describe(blob, 'Index')
    store.save_raster(source, blob)
    staged = otsu_handler(Otsu(source={'kind': 'raster', 'id': source.id}), store)
    store.save_raster(*staged.raster)
    return client, f'/v1/rasters/{staged.raster[0].id}/export', cells


@pytest.mark.parametrize('fmt', ['gtiff', 'cog'])
def test_otsu_uint8_roundtrip_keeps_background_and_valid_mask(otsu_export, fmt):
    client, url, cells = otsu_export
    result = client.post(url, json={'format': fmt, 'dtype': 'uint8'})
    assert result.status_code == 200, result.text
    with MemoryFile(result.content) as mem, mem.open() as ds:
        assert ds.dtypes == ('uint8',)
        data = ds.read(1, masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(data), ~np.isfinite(cells))
        np.testing.assert_array_equal(data.compressed(), cells[np.isfinite(cells)])
    # Reimport under an unrelated filename, then try interpolating the saved classes.
    uploaded = client.post('/v1/files/import', json={
        'filename': 'result.tif', 'content_base64': base64.b64encode(result.content).decode(),
    })
    assert uploaded.status_code == 201, uploaded.text
    desc = uploaded.json()['descriptor']
    assert desc['bands'][0]['valid_count'] == 1023
    again = client.post(f'/v1/rasters/{desc["id"]}/export', json={
        'format': 'gtiff', 'target_crs': 'EPSG:3857', 'resampling': 'bilinear',
    })
    assert again.status_code == 422 and 'nearest' in again.text


def test_otsu_resampling_requires_nearest_for_reprojection(otsu_export):
    client, url, _ = otsu_export
    params = {'format': 'gtiff', 'target_crs': 'EPSG:3857'}
    for method in ('bilinear', 'cubic', 'average'):
        rejected = client.post(url, json={**params, 'resampling': method})
        assert rejected.status_code == 422 and 'nearest' in rejected.text
    result = client.post(url, json=params)
    assert result.status_code == 200, result.text
    with MemoryFile(result.content) as mem, mem.open() as ds:
        assert ds.crs.to_epsg() == 3857
        assert set(ds.read(1, masked=True).compressed()) == {0, 1}


def test_single_file_jp2_preserves_classes_validity_and_band_role(otsu_export):
    client, url, cells = otsu_export
    result = client.post(url, json={'format': 'jp2', 'dtype': 'uint8'})
    assert result.status_code == 200, result.text
    # Reopen *only* the downloaded bytes; GDAL may otherwise read .aux.xml.
    with MemoryFile(result.content) as mem, mem.open() as ds:
        assert ds.driver == 'JP2OpenJPEG' and ds.count == 1 and ds.crs.to_epsg() == 32650
        data = ds.read(1, masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(data), ~np.isfinite(cells))
        np.testing.assert_array_equal(data.compressed(), cells[np.isfinite(cells)])

    uploaded = client.post('/v1/files/import', json={'filename': 'plain.jp2',
                           'content_base64': base64.b64encode(result.content).decode()})
    assert uploaded.status_code == 201, uploaded.text
    desc = uploaded.json()['descriptor']
    assert desc['bands'][0]['valid_count'] == np.isfinite(cells).sum()
    assert desc['provenance']['spectral']['mask_indices'] == [1]
    unsafe = client.post(f'/v1/rasters/{desc["id"]}/export', json={
        'format': 'gtiff', 'target_crs': 'EPSG:3857', 'resampling': 'bilinear',
    })
    assert unsafe.status_code == 422 and 'nearest' in unsafe.text


def test_jp2_is_lossless_for_signed_bands_and_rejects_unrepresentable_masks(env):
    client, _, _ = env
    rng = np.random.default_rng(805)
    cells = rng.integers(-30000, 30001, (3, 64, 64), dtype='int16')
    cells[:, 15:21, 6:12] = -32768
    def upload(data):
        r = client.post('/v1/rasters?name=Science', content=_make_geotiff(data, nodata=-32768))
        assert r.status_code == 201, r.text
        return f'/v1/rasters/{r.json()["id"]}/export'

    result = client.post(upload(cells), json={'format': 'jp2', 'nodata': -32768})
    assert result.status_code == 200, result.text
    with MemoryFile(result.content) as mem, mem.open() as ds:
        assert ds.dtypes == ('int16',) * 3
        data = ds.read(masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(data), cells == -32768)
        np.testing.assert_array_equal(data.compressed(), cells[cells != -32768])
    cells[1, 0, 0] = -32768
    mixed = client.post(upload(cells), json={'format': 'jp2'})
    assert mixed.status_code == 422 and 'GeoTIFF' in mixed.text


@pytest.mark.parametrize('dtype', ['int16', 'uint16', 'uint32'])
def test_integer_nodata_ignores_invalid_cells_but_checks_all_rounded_bands(env, dtype):
    client, _, _ = env
    sentinel = -9999 if dtype == 'int16' else 0
    cells = np.array([[[2, np.nan], [1, 2]], [[sentinel + .1, 5], [np.nan, 255.]]], dtype='float32')
    desc = client.post('/v1/rasters?name=Science', content=_make_geotiff(cells, nodata=np.nan)).json()
    url = f'/v1/rasters/{desc["id"]}/export'
    params = {'format': 'gtiff', 'dtype': dtype}
    collision = client.post(url, json={**params, 'nodata': sentinel})
    assert collision.status_code == 422 and 'NoData' in collision.text
    result = client.post(url, json=params)
    assert result.status_code == 200, result.text
    with MemoryFile(result.content) as mem, mem.open() as ds:
        data = ds.read(masked=True)
        np.testing.assert_array_equal(np.ma.getmaskarray(data), ~np.isfinite(cells))
        np.testing.assert_array_equal(data.compressed(), np.rint(cells[np.isfinite(cells)]))


@pytest.mark.parametrize('fmt', ['gtiff', 'cog'])
def test_full_uint8_range_uses_embedded_mask_only_when_shared(env, fmt):
    client, _, _ = env
    cells = np.arange(257, dtype='int16')[None, :]
    blob = _make_geotiff(cells, nodata=256)
    desc = client.post('/v1/rasters?name=Codes', content=blob).json()
    params = {'format': fmt, 'dtype': 'uint8'}
    result = client.post(f'/v1/rasters/{desc["id"]}/export', json=params)
    assert result.status_code == 200, result.text
    with MemoryFile(result.content) as mem, mem.open() as ds:
        assert ds.nodata is None
        data = ds.read(1, masked=True)
        np.testing.assert_array_equal(data.compressed(), np.arange(256))
        assert np.ma.getmaskarray(data)[0, -1]

    mixed = np.stack([cells, cells[:, ::-1]])
    desc = client.post('/v1/rasters?name=Mixed', content=_make_geotiff(mixed, nodata=256)).json()
    rejected = client.post(f'/v1/rasters/{desc["id"]}/export', json=params)
    assert rejected.status_code == 422 and 'NoData' in rejected.text


@pytest.mark.parametrize('fmt', ['gtiff', 'cog'])
def test_binary_mask_opt_in_exports_continuous_semantics_without_qa_exemption(env, fmt):
    from app.raster_core import describe
    from app.import_projection import categorical_bands
    from rasterio.warp import reproject, Resampling
    client, store, _ = env
    # A real server-generated analytical mask with an explicit class provenance.
    binary = np.zeros((30, 40), dtype='float32')
    binary[:, 19:] = 1
    binary[0, 0] = np.nan
    blob = _make_geotiff(binary, nodata=np.nan)
    desc = describe(blob, 'Water mask', 'mask', {'operation': {
        'operation': 'otsu', 'output_semantics': 'binary mask: 1 selected by Otsu threshold, 0 unselected within valid source pixels'}})
    store.save_raster(desc, blob)
    url = f'/v1/rasters/{desc.id}/export'
    request = {'format': fmt, 'target_crs': 'EPSG:3857', 'resampling': 'bilinear'}
    assert client.post(url, json=request).status_code == 422
    yes = dict(request, binary_mask_to_continuous=True)
    result = client.post(url, json=yes)
    assert result.status_code == 200, result.text
    assert result.headers['x-geospace-raster-semantics'] == 'interpolated_binary_fraction'
    with MemoryFile(blob) as src_mem, src_mem.open() as src, MemoryFile(result.content) as out_mem, out_mem.open() as out:
        assert out.crs.to_string() == 'EPSG:3857'
        assert out.tags()['GEOSPACE_SEMANTICS'] == 'interpolated_binary_fraction'
        assert out.dtypes == ('float32',)
        values = out.read(1, masked=True)
        assert (values.compressed() > 0).any() and ((values.compressed() > 0) & (values.compressed() < 1)).any()
        assert np.all((values.compressed() >= 0) & (values.compressed() <= 1))
        # Independent direct reprojection of the original same mask.
        expected = np.full(out.shape, np.nan, dtype='float64')
        reproject(binary.astype('float64'), expected, src_transform=src.transform, src_crs=src.crs,
                  src_nodata=np.nan, dst_transform=out.transform, dst_crs=out.crs, dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
        np.testing.assert_array_equal(np.ma.getmaskarray(values), ~np.isfinite(expected))
        np.testing.assert_array_equal(values.compressed(), expected[np.isfinite(expected)].astype('float32'))
    # Even a filename containing "mask" must not turn the intentionally continuous export back into labels.
    reopened = client.post('/v1/rasters?name=Water_mask', content=result.content)
    assert reopened.status_code == 201, reopened.text
    metadata = reopened.json()
    assert metadata['role'] == 'generic'
    assert metadata['provenance']['spectral']['continuous_semantics'] == 'interpolated_binary_fraction'
    assert metadata['provenance']['spectral']['mask_indices'] == []
    new_desc, new_blob = store.get_raster(metadata['id'])
    from app.band_roles import categorical_band_role
    contradictory = new_desc.model_copy(update={'provenance': {'spectral': {
        'continuous_semantics':'interpolated_binary_fraction', 'mask_indices':[1]}}})
    assert categorical_band_role(contradictory, 1) == 'classification'
    with MemoryFile(new_blob) as mem, mem.open() as ds:
        assert not categorical_bands(ds, new_desc)
    uploaded = client.post('/v1/files/import', json={
        'filename': 'Water_mask.tif', 'content_base64': base64.b64encode(result.content).decode()})
    assert uploaded.status_code == 201, uploaded.text
    normalized = uploaded.json()['descriptor']
    assert normalized['provenance']['spectral']['continuous_semantics'] == 'interpolated_binary_fraction'
    stored_descriptor, stored_blob = store.get_raster(normalized['id'])
    with MemoryFile(stored_blob) as mem, mem.open() as ds:
        assert ds.tags()['GEOSPACE_SEMANTICS'] == 'interpolated_binary_fraction'
        assert not categorical_bands(ds, stored_descriptor)
    # Normal nearest export is still allowed, but the explicit conversion cannot truncate, stretch or overshoot.
    for bad in [dict(yes, dtype='uint8'), dict(yes, format='jp2'), dict(yes, resampling='cubic'),
                dict(yes, target_crs='EPSG:32650'), dict(yes, stretch='minmax')]:
        assert client.post(url, json=bad).status_code == 422, bad
    qa = client.post('/v1/rasters?name=QA_mask', content=blob).json()
    denied = client.post(f'/v1/rasters/{qa["id"]}/export', json=yes)
    assert denied.status_code == 422 and 'QA' in denied.text
    # The original mask remains unchanged.
    retained, original = store.get_raster(desc.id)
    assert retained.role == 'mask' and original == blob
