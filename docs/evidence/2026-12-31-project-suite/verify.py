"""Check the two Emeishan delivery archives without a running GeoSpace server."""
import argparse
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from pyproj import Transformer
from rasterio.io import MemoryFile
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial.distance import cdist


def verify(project, results):
    manifest = json.loads(project.read('manifest.json'))
    assert len(manifest['project']['layers']) == 17
    paths = {r['key']: r['path'] for r in manifest['resources']}
    layers = {l['name']: paths[l['resource_key']] for l in manifest['project']['layers']}

    def features(name):
        return json.loads(project.read(layers[name]))['features']

    sites, places, roads = map(features, ['备选站点', '居民点', '道路'])
    assert (len(sites), len(places), len(roads)) == (3, 354, 1690)
    coordinates = [f['geometry']['coordinates'] for f in sites + places]
    transform = Transformer.from_crs(4326, 32648, always_xy=True)

    def xy(points):
        return np.array(transform.transform(*np.asarray(points).T)).T

    # Undirected segments, retaining a single copy of coincident edges.
    edges, vertices = {}, {}
    for f in roads:
        geom = f['geometry']
        parts = geom['coordinates']
        for part in ([parts] if geom['type'] == 'LineString' else parts):
            ids = [vertices.setdefault(tuple(point), len(vertices)) for point in part]
            lengths = np.linalg.norm(np.diff(xy(part), axis=0), axis=1)
            for u, v, length in zip(ids, ids[1:], lengths):
                if u != v:
                    edges[min(u, v), max(u, v)] = length
    graph = csr_matrix((list(edges.values()), tuple(zip(*edges))), shape=(len(vertices),) * 2)
    nodes, points = xy(list(vertices)), xy(coordinates)
    nearest = np.array([cdist([pt], nodes).argmin() for pt in points])
    access = np.linalg.norm(nodes[nearest] - points, axis=1)
    assert np.all(access[:3] <= 1000)
    cost = dijkstra(graph, directed=False, indices=nearest[:3])[:, nearest[3:]]
    cost[:, access[3:] > 1000] = np.inf
    minutes = cost * 60 / 40000
    table = io.StringIO(results.read('逐站逐村路径.csv').decode('utf-8-sig'))
    rows = list(csv.DictReader(table))
    assert len(rows) == len({(r['origin'], r['destination']) for r in rows}) == cost.size
    errors = []
    for row in rows:
        i, j = int(row['origin']) - 1, int(row['destination']) - 1
        assert 0 <= i < 3 and 0 <= j < 354
        assert row['sid'] == places[j]['properties']['sid']
        assert row['covered'] == str(bool(minutes[i, j] <= 15))
        reachable = np.isfinite(cost[i, j])
        assert row['reachable'] == str(bool(reachable))
        assert row['status'] == ('outside_snap' if access[j + 3] > 1000 else
                                 'reachable' if reachable else 'disconnected')
        if reachable:
            errors.append(abs(float(row['distance_m']) - cost[i, j]))
            assert abs(float(row['minutes']) - minutes[i, j]) <= .0000051
    assert max(errors) < .00051
    best = minutes.min(axis=0)
    counts = [int((best <= t).sum()) for t in (5, 10, 15, 20, 30)]
    assert counts == [40, 105, 207, 258, 268]
    for name, mask in [
        ('15 分钟内可达', best <= 15),
        ('超过 15 分钟', np.isfinite(best) & (best > 15)),
        ('距路网过远', access[3:] > 1000),
        ('路网不连通', ~np.isfinite(best) & (access[3:] <= 1000)),
    ]:
        assert {f['properties']['sid'] for f in features(name)} == {
            f['properties']['sid'] for f, yes in zip(places, mask) if yes
        }
    print(f'{len(rows)} OD pairs, {len(errors)} reachable, max error {max(errors):.7f} m')
    print('Coverage by time limit', counts)

    with MemoryFile(project.read(layers['海拔'])) as memory, memory.open() as ds:
        assert ds.crs.to_epsg() == 32648 and ds.shape == (1001, 867)
        assert ds.read(1, masked=True).count() == 330509
        height = np.ma.array(list(ds.sample(points[3:], masked=True))).astype(float).filled(np.nan).ravel()
    observed = np.array([f['properties']['elevation_1'] for f in features('村落高程')], float)
    np.testing.assert_allclose(observed, height, equal_nan=True)
    valid = np.isfinite(height)
    assert valid.sum() == 353
    locations, height = points[3:][valid], height[valid]
    # Full distance matrix for the 353 valid observations, excluding the diagonal.
    distances = cdist(locations, locations)
    np.fill_diagonal(distances, np.inf)
    idx = distances.argsort()[:, :8]
    z = height - height.mean()
    moran = (z[idx[:, :6]].sum(axis=1) @ z) / (6 * (z @ z))
    weights = 1 / np.take_along_axis(distances, idx, axis=1)**2
    residual = (weights * height[idx]).sum(axis=1) / weights.sum(axis=1) - height
    mae, rmse = np.abs(residual).mean(), np.sqrt(np.mean(residual**2))
    statistics = json.loads(results.read('高程空间统计.geojson'))['metadata']
    interpolation = json.loads(results.read('高程插值-统计.json'))
    np.testing.assert_allclose([moran, mae, rmse], [
        statistics['moran_i'], interpolation['loocv_mae'], interpolation['loocv_rmse']
    ], rtol=1e-10)
    print(f'PASS  Moran I {moran:.8f}, RMSE {rmse:.5f} m, MAE {mae:.5f} m')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='Directory containing both zip files')
    root = parser.parse_args().directory
    with ZipFile(root / '峨眉山三站联合方案.geospace.zip') as project, \
            ZipFile(root / '峨眉山三站联合方案-分析成果.zip') as results:
        verify(project, results)
