from fastapi.testclient import TestClient
import pytest
from app.main import app
from app.catalog_search import ToolSearchInput, search_tools
from app.registry import list_tools
from app.schemas import GeoToolSpec, ToolLocalization

client = TestClient(app)


@pytest.mark.parametrize('query,expected', [
    ('缓冲', 'vector.buffer'), ('坡度', 'terrain.slope'), ('坡向', 'terrain.aspect'),
    ('ＢＵＦＦＥＲ', 'vector.buffer'), ('vector.buffer', 'vector.buffer'),
    ('InSAR 形变异常', 'insar.anomaly'), ('红光近红外植被指数', 'raster.ndvi'),
    ('分级设色专题地图', 'map.thematic'), ('只读 SQL 查询', 'db.query')])
def test_bilingual_or_task_search(query, expected):
    response = client.post('/v1/tools/search', json={'query': query})
    assert response.status_code == 200
    result = response.json()
    assert result['tools'][0]['id'] == expected
    assert result['tools'][0]['retrieval']['matched_terms']
    assert all('input_schema' not in tool for tool in result['tools'])
    assert result['search_strategy'] == 'lexical-v1'


def test_recall_remote_sensing_multiple_steps_and_unknown_requests():
    remote = client.post('/v1/tools/search', json={'query':'遥感'}).json()
    assert {'raster.ndvi','raster.index','raster.stats'} <= {t['id'] for t in remote['tools']}
    result = client.post('/v1/tools/search', json={'query':'请筛选学校并做一公里缓冲区'}).json()
    assert {'vector.query','vector.buffer'} <= {t['id'] for t in result['tools']}
    assert client.post('/v1/tools/search',json={'query':'烘焙曲奇'}).json()['tools'] == []
    assert client.post('/v1/tools/search',json={'query':'insarbitrary'}).json()['tools'] == []


def test_empty_query_bounds_stable_order_and_catalog_version():
    specs = list_tools()
    full = search_tools(specs, ToolSearchInput(query='   ', limit=100))
    assert [t['id'] for t in full['tools']] == [t.id for t in specs]
    bounded = search_tools(specs, ToolSearchInput(query='遥感', limit=2))
    assert bounded['matching_count'] > 2 and bounded['truncated']
    assert bounded['catalog_version'] == full['catalog_version']
    assert len(bounded['tools']) == 2
    changed = specs[0].model_copy(update={'version':'changed'})
    assert search_tools([changed,*specs[1:]],ToolSearchInput())['catalog_version'] != full['catalog_version']


def test_module_declared_localization_works_without_host_mapping(monkeypatch):
    spec = GeoToolSpec(id='extension.zonal',name='Zonal statistics',description='Summarize cells by zone.',
        version='1.0',input_schema={},output_kind='DatasetSummary',localizations={'zh-CN':ToolLocalization(name='分区统计',description='计算区域内的像元摘要',aliases=['区域统计','分区汇总'])})
    monkeypatch.setattr('app.catalog_api.list_tools',lambda store=None:[spec])
    hit=client.post('/v1/tools/search',json={'query':'请做分区汇总'}).json()
    assert [t['id'] for t in hit['tools']] == ['extension.zonal']
    assert hit['tools'][0]['localizations']['zh-CN']['name']=='分区统计'
    assert search_tools([],ToolSearchInput(query='分区汇总'))['matching_count']==0


@pytest.mark.parametrize('payload', [{'query':True},{'query':[]},{'query':'x'*501},{'limit':True},{'limit':0},{'limit':101},{'limit':1.2},{'script':'bad'},{'query':chr(0)}])
def test_search_rejects_invalid_contracts(payload):
    assert client.post('/v1/tools/search',json=payload).status_code==422


def test_request_size_and_invalid_json():
    assert client.post('/v1/tools/search',content='x'*8193).status_code==413
    assert client.post('/v1/tools/search',content='{bad').status_code==422
    assert client.get('/v1/tools/search').status_code==405
