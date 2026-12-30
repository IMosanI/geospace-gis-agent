"""Exercise the project API with isolated storage and deterministic Overpass responses."""
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
import pytest
import shapely

from app import public_vectors as osm, public_vector_api as vectors
from app.main import app
from app.extensions import request_extension

BOUNDS = [114, 25, 116, 27]


def way(n, pts, **tags):
    return {'id': n, 'type': 'way', 'tags': tags, 'geometry': [{'lon': x, 'lat': y} for x, y in pts]}


def relation():
    outer = [way(5, [(114, 25), (114, 27), (116, 27)]), way(6, [(114, 25), (116, 25), (116, 27)])]
    hole = way(7, [(114.5, 25.5), (115, 25.5), (115, 26), (114.5, 26), (114.5, 25.5)])
    return {'id': 40, 'type': 'relation', 'tags': {'name': '测试市', 'admin_level': '5', 'boundary': 'administrative'},
            'members': [dict(w, role='outer') for w in outer] + [dict(hole, role='inner')],
            'bounds': dict(minlon=114, minlat=25, maxlon=116, maxlat=27)}


@pytest.fixture()
def service(monkeypatch):
    from time import monotonic
    queue, queries = [], []

    class Fake:
        clock = staticmethod(monotonic)

        def get_json(self, url, budget):
            assert url.split('?')[0] == 'https://overpass-api.de/api/interpreter'
            queries.append(parse_qs(urlsplit(url).query)['data'][0])
            row = queue.pop(0)
            return row if isinstance(row, dict) else {'elements': row, 'osm3s': {'timestamp_osm_base': '2026-12-19T10:00:00Z'}}
    monkeypatch.setattr(osm, 'transport', Fake)
    with TestClient(app) as client:
        pid = client.post('/v1/projects', json={'name': '测试工程'}).json()['id']
        yield client, '/v1/projects/' + pid, queue, queries


def test_scoped_search_preview_import_and_replay(service):
    client, project, queue, queries = service
    prefix = project + '/vectors/'
    for action in ('search', 'preview', 'import'):
        assert request_extension('POST', prefix + action) == 'data.online'
    queue.extend([[relation()], [relation()]])
    search = client.post(prefix + 'search', json={'place': '测试市'}).json()
    assert search['places'][0]['relation_id'] == 40 and search['places'][0]['bbox'] == BOUNDS
    preview = client.post(prefix + 'preview', json={'relation_id': 40, 'category': 'boundary'}).json()
    assert preview['feature_count'] == 1 and preview['sketch']['path'].count('Z') == 2
    assert not client.get(project).json()['layers']
    other = client.post('/v1/projects', json={'name': '其他工程'}).json()['id']
    body = {'preview_id': preview['preview_id'], 'name': '城市边界'}
    assert client.post('/v1/projects/' + other + '/vectors/import', json=body).status_code == 410
    imported = client.post(prefix + 'import', json=body).json()
    assert imported['descriptor']['provenance']['query']['relation_id'] == 40
    assert 'ODbL' in imported['descriptor']['provenance']['attribution']
    assert client.post(prefix + 'import', json=body).json() == imported
    assert client.post(prefix + 'import', json=dict(body, name='其他')).status_code == 409
    assert len(client.get(project).json()['layers']) == 1 and len(queries) == 2
    data = client.get(project + '/layers/' + imported['layer_id'] + '/content').json()
    assert shapely.geometry.shape(data['geojson']['features'][0]['geometry']).area == 3.75


def test_parent_level_and_provenance(service):
    client, project, queue, queries = service
    queue.extend([[relation()], [relation()], [relation()]])
    assert client.post(project + '/vectors/search', json={'parent_id': 77}).json()['places'][0]['admin_level'] == '5'
    preview = client.post(project + '/vectors/preview', json={'relation_id': 77, 'category': 'districts', 'admin_level': 5}).json()
    assert 'rel(r:"subarea")' in queries[-1] and '["admin_level"="5"]' in queries[-1]
    assert preview['admin_levels'] == {'5': 1}


@pytest.mark.parametrize('category,expected', [('roads', 'highway'), ('waterways', 'waterway')])
def test_line_clipping_and_coordinate_order(service, category, expected):
    client, project, queue, queries = service
    queue.append([way(9, [(113, 26), (115, 26), (117, 26)], **{expected: 'test'})])
    preview = client.post(project + '/vectors/preview', json={'bbox': BOUNDS, 'category': category}).json()
    assert expected in queries[0] and '(25.00000000,114.00000000,27.00000000,116.00000000)' in queries[0]
    assert preview['bbox'] == [114, 26, 116, 26]
    assert preview['geometry_types'] == ['LineString']


@pytest.mark.parametrize('category', ['buildings', 'water'])
def test_polygon_clipping_and_unclosed_ways(service, category):
    client, project, queue, queries = service
    queue.append([way(4, [(113, 25), (115, 25), (115, 26), (113, 26), (113, 25)]), way(6, [(115, 25), (115, 26)])])
    preview = client.post(project + '/vectors/preview', json={'bbox': BOUNDS, 'category': category}).json()
    assert preview['feature_count'] == 1 and preview['provenance']['skipped_invalid'] == 1
    assert preview['bbox'] == [114, 25, 115, 26] and preview['geometry_types'] == ['Polygon']


def test_point_center_and_enclave(service):
    client, project, queue, queries = service
    queue.extend([[relation()], [
        dict(id=11, type='node', lon=114.6, lat=25.6),
        dict(id=12, type='way', center=dict(lon=115.2, lat=25.6), tags={'name': '医院'}),
    ]])
    preview = client.post(project + '/vectors/preview', json={'relation_id': 40, 'category': 'poi', 'poi_type': 'hospital'}).json()
    assert '["amenity"="hospital"]' in queries[-1] and 'out center' in queries[-1]
    assert preview['feature_count'] == 1
    receipt = client.post(project + '/vectors/import', json={'preview_id': preview['preview_id']}).json()
    data = client.get(project + '/layers/' + receipt['layer_id'] + '/content').json()['geojson']['features']
    assert data[0]['properties']['location'] == 'bbox_center' and data[0]['geometry']['coordinates'] == [115.2, 25.6]


def test_malformed_incomplete_expired_and_oversize_results(service, monkeypatch):
    client, project, queue, queries = service
    for query in [{'bbox': [0, 0, 0, 2]}, {'bbox': [True, 0, 2, 2]}, {'bbox': [0, 0, 181, 2]},
                  {'relation_id': 2, 'bbox': BOUNDS}, {'bbox': BOUNDS, 'poi_type': 'x"]'}, {'endpoint': 'https://example.com'}]:
        assert client.post(project + '/vectors/preview', json={'category': 'poi', **query}).status_code == 422
    assert client.post(project + '/vectors/search', json={'place': 'x"];out;'}).status_code == 422
    assert not queries
    url = project + '/vectors/preview'
    args = {'bbox': BOUNDS, 'category': 'poi'}
    queue.extend([{'elements': [], 'remark': 'timeout'}, [], [{}] * (osm.LIMIT + 1), [dict(id=5, type='node', lon=115, lat=26)]])
    for code in [502, 404, 413]:
        assert client.post(url, json=args).status_code == code
    monkeypatch.setattr(vectors, 'TTL', 0)
    expired = client.post(url, json=args).json()
    assert client.post(project + '/vectors/import', json={'preview_id': expired['preview_id']}).status_code == 410
    assert not client.get(project).json()['layers']


def test_custom_host_restrictions_are_enforced(monkeypatch):
    monkeypatch.setenv('GEOSPACE_SOURCE_HOSTS', 'example.com')
    with pytest.raises(osm.SourceError) as e:
        osm.transport()
    assert e.value.status_code == 403


def test_alias_fallback_and_limit_message(service):
    client, project, queue, queries = service
    queue.extend([[], [relation()]])
    assert client.post(project + '/vectors/search', json={'place': '测试'}).json()['places'][0]['name'] == '测试市'
    assert '["alt_name"="测试"]' in queries[-1]
    assert client.post(project + '/vectors/preview', json={'category': 'roads', 'bbox': [0, 0, 75, 3]}).status_code == 413
    assert len(queries) == 2


def test_bounded_compression_is_opt_in_and_rejects_truncation(monkeypatch):
    from contextlib import contextmanager
    import gzip
    import io

    monkeypatch.delenv('GEOSPACE_SOURCE_HOSTS', raising=False)
    raw = b'{"elements":[],"padding":"' + b' ' * 4096 + b'"}'
    encoded = gzip.compress(raw)

    class Reply(io.BytesIO):
        status = 200

        def getheader(self, header, default=None):
            return {'Content-Type': 'application/json', 'Content-Encoding': 'gzip'}.get(header, default)

    @contextmanager
    def opener(url, addresses, timeout, headers):
        assert headers['Accept-Encoding'] == 'gzip' and 10 < timeout <= 30
        yield Reply(encoded)

    monkeypatch.setattr(osm, '_open', opener)
    http = osm.transport()
    http.default_resolver = False
    http.resolver = lambda _: ['8.8.8.8']
    budget = osm.Budget(http, len(raw))
    assert http.get_json(osm.ENDPOINT, budget)['elements'] == [] and budget.bytes_left == 0
    with pytest.raises(osm.SourceError) as over:
        http.get_json(osm.ENDPOINT, osm.Budget(http, 1024))
    assert over.value.status_code == 413
    encoded = encoded[:-1]
    with pytest.raises(osm.SourceError, match='invalid gzip'):
        http.get_json(osm.ENDPOINT, osm.Budget(http, len(raw)))
    http.json_gzip = False
    with pytest.raises(osm.SourceError, match='not supported'):
        http.get_json(osm.ENDPOINT, osm.Budget(http, len(raw)))
