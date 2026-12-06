import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import jev, main


def test_jev_choice_uses_registered_candidates_and_returns_typed_result(monkeypatch):
    monkeypatch.setattr(jev, "api_key", lambda: "test-key")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["state"]["registered_gis_tools"][0]["id"] == "vector.buffer"
        assert set(payload["questions"]["tool"]["criteria"]) == {"vector.buffer", "unsupported"}
        return httpx.Response(
            200,
            json={
                "model": "jev-test-model",
                "answers": {"tool": {
                    "type": "choice", "choice": "vector.buffer", "confidence": 0.91,
                    "probabilities": {"vector.buffer": 0.96, "unsupported": 0.04},
                }},
                "usage": {"input_tokens": 100, "output_tokens": 10},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    result = jev.choose_tool(
        "请建立1公里缓冲区",
        [{"id": "vector.buffer", "description": "Metric point buffer"}],
        client,
    )
    assert result["choice"] == "vector.buffer"
    assert result["confidence"] == 0.91
    assert result["model"] == "jev-test-model"
    assert result["usage"]["input_tokens"] == 100


def test_jev_authentication_error_is_sanitized(monkeypatch):
    monkeypatch.setattr(jev, "api_key", lambda: "secret-test-key")
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(401, json={"detail": "bad key"})))
    with pytest.raises(jev.JevUnavailable, match="authentication failed") as captured:
        jev.choose_tool("Create a buffer", [{"id": "vector.buffer", "description": "Buffer"}], client)
    assert "secret-test-key" not in str(captured.value)


def test_route_endpoint_returns_decision_without_executing_tool(monkeypatch):
    monkeypatch.setattr(main, "choose_tool", lambda goal, candidates: {
        "choice": "unsupported", "confidence": 0.8,
        "probabilities": {"vector.buffer": 0.2, "unsupported": 0.8},
        "model": "jev-test-model", "usage": {"input_tokens": 50, "output_tokens": 10},
        "decision_scope": "registered_tool_selection",
    })
    run_count_before = len(TestClient(main.app).get("/v1/runs").json()["runs"])
    response = TestClient(main.app).post("/v1/decisions/tool", json={"goal": "生成一幅地图"})
    assert response.status_code == 200
    assert response.json()["choice"] == "unsupported"
    assert response.json()["decision_scope"] == "registered_tool_selection"
    assert len(TestClient(main.app).get("/v1/runs").json()["runs"]) == run_count_before


def test_route_without_source_excludes_data_tools(monkeypatch):
    captured = {}

    def choose(goal, candidates):
        captured["candidates"] = candidates
        return {
            "choice": "vector.buffer", "confidence": 1,
            "probabilities": {"vector.buffer": 1, "unsupported": 0},
            "model": "jev-test", "usage": {}, "decision_scope": "registered_tool_selection",
        }

    monkeypatch.setattr(main, "choose_tool", choose)
    response = TestClient(main.app).post("/v1/decisions/tool", json={"goal": "Create a buffer"})
    assert response.status_code == 200
    assert [t["id"] for t in captured["candidates"]] == ["vector.buffer"]


@pytest.mark.parametrize("choice", ["data.describe", "vector.query", "vector.buffer"])
def test_route_with_source_offers_real_tools_and_only_compact_metadata(monkeypatch, choice):
    client = TestClient(main.app)
    source = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "id": "private-feature-id", "geometry": {"type": "Point", "coordinates": [114, 22]},
        "properties": {"category": "private-property-value", "capacity": 123},
    }]}
    descriptor = client.post("/v1/datasets", json={"name": "Synthetic test", "geojson": source}).json()
    captured = {}

    def choose(goal, candidates, *, dataset):
        captured.update(goal=goal, candidates=candidates, dataset=dataset)
        return {
            "choice": choice, "confidence": 0.9,
            "probabilities": {"vector.buffer": 0.05, "data.describe": 0.05, "vector.query": 0.05, "unsupported": 0.05, choice: 0.85},
            "model": "jev-test", "usage": {}, "decision_scope": "registered_tool_selection",
        }

    monkeypatch.setattr(main, "choose_tool", choose)
    response = client.post("/v1/decisions/tool", json={"goal": "Find matching facilities", "dataset_id": descriptor["id"]})
    assert response.status_code == 200 and response.json()["choice"] == choice
    assert {t["id"] for t in captured["candidates"]} == {
        "vector.buffer", "data.describe", "vector.query", "map.compose",
        "vector.centroid", "vector.convex_hull", "vector.envelope", "vector.explode",
        "vector.overlay_intersection", "vector.union", "vector.identity", "vector.symmetric_difference",
        "vector.spatial_join", "vector.attribute_join", "vector.select_location", "vector.near",
        "vector.merge", "vector.simplify", "vector.smooth", "vector.extract_vertices",
        "vector.points_along", "vector.create_grid", "vector.voronoi", "vector.delaunay",
        "vector.dissolve_field", "vector.multiple_ring_buffer", "vector.summary", "vector.frequency",
        "vector.boundary", "vector.representative_point", "raster.kernel_density", "vector.rasterize",
    }
    assert captured["dataset"]["id"] == descriptor["id"]
    assert captured["dataset"]["feature_count"] == 1
    assert captured["dataset"]["fields"] == descriptor["fields"]
    sent = json.dumps(captured)
    assert "private-feature-id" not in sent and "private-property-value" not in sent
    assert "features" not in captured["dataset"]
    assert "properties" not in captured["dataset"]
    assert client.get("/v1/runs").json()["runs"] == []


def test_jev_adapter_carries_summary_to_choice_payload(monkeypatch):
    monkeypatch.setattr(jev, "api_key", lambda: "test-key")
    summary = {"id": "data-test", "feature_count": 2, "fields": [{"name": "capacity", "type": "number"}]}

    def respond(request):
        payload = json.loads(request.content)
        assert payload["state"]["selected_dataset"] == summary
        assert set(payload["questions"]["tool"]["criteria"]) == {"data.describe", "vector.query", "unsupported"}
        return httpx.Response(200, json={"model": "jev-test", "answers": {"tool": {
            "type": "choice", "choice": "vector.query", "confidence": 0.9,
            "probabilities": {"data.describe": 0.05, "vector.query": 0.9, "unsupported": 0.05},
        }}})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    result = jev.choose_tool("Find facilities", [
        {"id": "data.describe", "description": "Summary"}, {"id": "vector.query", "description": "Query"},
    ], client, dataset=summary)
    assert result["choice"] == "vector.query"


def test_source_metadata_is_bounded_even_with_many_long_field_names(monkeypatch):
    client = TestClient(main.app)
    properties = {str(i) + "x" * 200: i for i in range(110)}
    source = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": properties,
        "geometry": {"type": "Point", "coordinates": [0, 0]}}]}
    descriptor = client.post("/v1/datasets", json={"name": "Wide test", "geojson": source}).json()

    def choose(goal, candidates, *, dataset):
        assert len(dataset["fields"]) == 100
        assert all(len(field["name"]) <= 120 for field in dataset["fields"])
        assert dataset["fields_omitted"] == 10 and dataset["field_names_truncated"] is True
        return {"choice": "unsupported", "confidence": 1, "probabilities": {"unsupported": 1},
                "model": "jev-test", "usage": {}, "decision_scope": "registered_tool_selection"}

    monkeypatch.setattr(main, "choose_tool", choose)
    assert client.post("/v1/decisions/tool", json={"goal": "Describe this", "dataset_id": descriptor["id"]}).status_code == 200


@pytest.mark.parametrize('mask_kind,primary', [('polygon',True), ('empty',True), ('point',True), ('polygon',False)])
def test_secondary_mask_gates_intersection_and_sends_only_metadata(monkeypatch,mask_kind,primary):
    client=TestClient(main.app)
    point={'type':'Feature','id':'private-source-id','properties':{'private':'secret-value'},'geometry':{'type':'Point','coordinates':[114,22]}}
    def upload(features):
        return client.post('/v1/datasets',json={'name':'Synthetic gate fixture','geojson':{'type':'FeatureCollection','features':features}}).json()['id']
    source_id=upload([point])
    polygon={**point,'geometry':{'type':'Polygon','coordinates':[[[113,21],[115,21],[115,23],[113,23],[113,21]]]}}
    mask_id=upload([] if mask_kind=='empty' else [polygon if mask_kind=='polygon' else point])
    captured={}
    def choose(goal,candidates,**metadata):
        captured.update(candidates=candidates,**metadata)
        ids=[item['id'] for item in candidates]+['unsupported']
        return {'choice':'unsupported','confidence':1,'probabilities':{id: int(id=='unsupported') for id in ids},'model':'jev-test','usage':{},'decision_scope':'registered_tool_selection'}
    monkeypatch.setattr(main,'choose_tool',choose)
    request={'goal':'Clip source by right mask','secondary_dataset_id':mask_id}
    if primary: request['dataset_id']=source_id
    response=client.post('/v1/decisions/tool',json=request)
    assert response.status_code == 200
    assert ('vector.intersection' in {item['id'] for item in captured['candidates']}) == (primary and mask_kind in ('polygon','empty'))
    if primary:
        assert captured['secondary_dataset']['id'] == mask_id
        assert captured['dataset']['id'] == source_id
    text=json.dumps(captured)
    assert 'secret-value' not in text and 'private-source-id' not in text
    assert client.get('/v1/runs').json()['runs'] == []


def test_unknown_secondary_is_404():
    assert TestClient(main.app).post('/v1/decisions/tool',json={'goal':'Clip source','secondary_dataset_id':'missing'}).status_code == 404


def test_secondary_summary_adapter_uses_metadata_state(monkeypatch):
    monkeypatch.setattr(jev,'api_key',lambda:'test-key')
    def respond(request):
        payload=json.loads(request.content)
        assert payload['state']['secondary_dataset'] == {'geometry_types':['Polygon'],'feature_count':1}
        return httpx.Response(200,json={'model':'jev-test','answers':{'tool':{'type':'choice','choice':'vector.intersection','confidence':1,'probabilities':{'vector.intersection':1,'unsupported':0}}}})
    result=jev.choose_tool('Clip source',[{'id':'vector.intersection','description':'Polygon mask clip'}],httpx.Client(transport=httpx.MockTransport(respond)),dataset={'feature_count':2},secondary_dataset={'geometry_types':['Polygon'],'feature_count':1})
    assert result['choice']=='vector.intersection'
