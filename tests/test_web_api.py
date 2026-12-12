import json

import httpx
import pytest


def test_set_model_rejects_unknown_and_accepts_reasoner(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app.client.config, "default_model", "deepseek-flash")

    bad = web_client.post("/api/set-model", json={"model": "gpt-4"})
    assert bad.status_code == 400

    good = web_client.post("/api/set-model", json={"model": "deepseek-v4-pro"})
    assert good.status_code == 200
    assert web_client.get("/api/models").json()["current_model"] == "deepseek-v4-pro"


def test_set_config_round_trips_through_get_config(web_client):
    for value in (True, False):
        assert web_client.post("/api/set-config", json={"key": "extract_answer_only", "value": value}).status_code == 200
        config = web_client.get("/api/config").json()["config"]
        assert config["extract_answer_only"] is value
        assert "api_key" not in config


def test_key_status_reports_presence_without_values(web_client, monkeypatch):
    monkeypatch.setenv("SEARCH_API_KEY", "secret-value-123")
    status = web_client.get("/api/key-status").json()

    assert status["SEARCH_API_KEY"] is True
    assert "secret-value-123" not in json.dumps(status)


@pytest.mark.asyncio
async def test_stream_parser_handles_lines_split_across_network_chunks(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import DeepSeekClient, config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    client = DeepSeekClient()
    body = (
        'data: {"choices": [{"delta": {"content": "Hel"}}]}\n\n'
        'data: {"choices": [{"delta": {"content": "lo"}}]}\n\n'
        ": keep-alive comment\n\n"
        "data: [DONE]\n\n"
        'data: {"choices": [{"delta": {"content": "AFTER DONE"}}]}\n\n'
    )
    pieces = [body[i:i + 7] for i in range(0, len(body), 7)]  # split mid-line and mid-JSON

    class Chunked(httpx.AsyncByteStream):
        async def __aiter__(self):
            for p in pieces:
                yield p.encode()

    transport = httpx.MockTransport(lambda r: httpx.Response(200, stream=Chunked()))
    client._async_client = httpx.AsyncClient(transport=transport)

    chunks = [c async for c in client.async_chat_completion_stream([{"role": "user", "content": "hi"}])]

    assert "".join(chunks) == "Hello"


def test_generation_settings_are_saved_and_used(web_app, web_client, monkeypatch):
    assert web_client.post("/api/set-config", json={"key": "temperature", "value": 0.2}).status_code == 200
    assert web_client.post("/api/set-config", json={"key": "max_tokens", "value": 4000}).status_code == 200
    seen = {}

    async def fake_events(messages, **kwargs):
        seen.update(kwargs)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)
    web_client.get("/chat/stream", params={"user_message": "hi"})
    assert seen["temperature"] == 0.2 and seen["max_tokens"] == 4000


@pytest.mark.parametrize("key, value", [
    ("temperature", 3), ("temperature", -0.1), ("temperature", "0.5"), ("temperature", True),
    ("max_tokens", 0), ("max_tokens", 100000), ("max_tokens", 1.5),
])
def test_generation_settings_are_range_checked(web_client, key, value):
    resp = web_client.post("/api/set-config", json={"key": key, "value": value})
    assert resp.status_code == 400 and not resp.json()["success"]


def test_settings_modal_has_generation_fields(web_client):
    page = web_client.get("/").text
    assert 'id="model-temperature"' in page and 'id="model-max-tokens"' in page
