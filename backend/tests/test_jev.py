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
    run_count_before = len(main._runs)
    response = TestClient(main.app).post("/v1/decisions/tool", json={"goal": "生成一幅地图"})
    assert response.status_code == 200
    assert response.json()["choice"] == "unsupported"
    assert response.json()["decision_scope"] == "registered_tool_selection"
    assert len(main._runs) == run_count_before
