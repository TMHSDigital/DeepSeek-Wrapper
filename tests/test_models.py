"""Model names: current defaults, retired names, and the API's model list."""
import json

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.config import DeepSeekConfig


def _client_with(handler):
    client = DeepSeekClient(DeepSeekConfig(base_url="https://api.test/v1"))
    client._client = httpx.Client(transport=httpx.MockTransport(handler))
    return client


def _models_response(*ids):
    return httpx.Response(200, json={"object": "list", "data": [{"id": i, "object": "model"} for i in ids]})


def test_default_model_is_a_current_one():
    cfg = DeepSeekConfig()
    assert cfg.default_model == "deepseek-flash"
    assert cfg.default_model not in DeepSeekConfig.RETIRED_MODELS


@pytest.mark.parametrize("retired", sorted(DeepSeekConfig.RETIRED_MODELS))
def test_retired_model_names_are_replaced(retired, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", retired)
    assert DeepSeekConfig().default_model == "deepseek-flash"
    assert not DeepSeekConfig().set_default_model(retired)


def test_other_model_ids_are_used_as_given(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", "deepseek-future-model")
    assert DeepSeekConfig().default_model == "deepseek-future-model"


def test_model_list_comes_from_the_api(real_model_fetch):
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url), request.headers["authorization"]))
        return _models_response("deepseek-flash", "deepseek-v4-pro", "deepseek-next")

    client = _client_with(handler)
    assert client.get_available_models() == ["deepseek-flash", "deepseek-v4-pro", "deepseek-next"]
    assert client.get_available_models() == ["deepseek-flash", "deepseek-v4-pro", "deepseek-next"]
    assert calls == [("GET", "https://api.test/v1/models", "Bearer test-key")]  # cached


@pytest.mark.parametrize("response", [
    httpx.Response(500, json={"error": {"message": "down"}}),
    httpx.Response(200, json={"object": "list", "data": []}),
    httpx.Response(200, text="not json"),
], ids=["server-error", "empty-list", "bad-json"])
def test_model_list_falls_back_when_the_api_fails(real_model_fetch, response):
    client = _client_with(lambda request: response)
    assert client.get_available_models() == DeepSeekConfig.MODELS


def test_selecting_a_model_checks_the_api_list(real_model_fetch):
    client = _client_with(lambda request: _models_response("deepseek-flash", "deepseek-next"))
    assert client.set_default_model("deepseek-next")
    assert client.get_default_model() == "deepseek-next"
    assert not client.set_default_model("deepseek-v4-pro")  # not offered by this API
    assert client.get_default_model() == "deepseek-next"


def test_models_route_lists_api_models(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app.client, "_fetch_models", lambda: ["deepseek-flash", "deepseek-next"])
    monkeypatch.setattr(web_app.client, "_models_cache", None)
    data = web_client.get("/api/models").json()
    assert data["models"] == ["deepseek-flash", "deepseek-next"]


def test_model_picker_inserts_names_as_text(web_client):
    script = web_client.get("/static/settings-modal.js").text
    assert '<div class="model-option-name">${model}</div>' not in script
    assert "querySelector('.model-option-name').textContent = model" in script


def test_a_failed_model_list_is_not_asked_for_again_right_away(real_model_fetch, caplog):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(404, json={"error": {"message": "no such route"}})

    client = _client_with(handler)
    first = client.get_available_models()
    second = client.get_available_models()

    assert first == second == client.config.get_available_models()
    assert len(calls) == 1
    assert "404" in caplog.text or "no such route" in caplog.text
