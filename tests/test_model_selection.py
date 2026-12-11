import json

from deepseek_wrapper.config_manager import load_config


def _stream(client, message):
    resp = client.get("/chat/stream", params={"user_message": message})
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"


def test_selected_model_is_used_for_the_next_reply(web_app, web_client, monkeypatch):
    used = []

    async def fake_stream(messages, **kwargs):
        used.append(kwargs.get("model"))
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    original = web_app.client.get_default_model()
    try:
        _stream(web_client, "before")
        resp = web_client.post("/api/set-model", json={"model": "deepseek-reasoner"})
        assert resp.status_code == 200 and resp.json()["success"]
        _stream(web_client, "after")

        assert used == ["deepseek-chat", "deepseek-reasoner"]
        assert web_client.get("/api/models").json()["current_model"] == "deepseek-reasoner"
        assert load_config()["default_model"] == "deepseek-reasoner"
    finally:
        web_app.client.set_default_model(original)


def test_unknown_model_is_refused(web_app, web_client):
    before = web_app.client.get_default_model()
    resp = web_client.post("/api/set-model", json={"model": "not-a-model"})
    assert resp.status_code == 400
    assert web_app.client.get_default_model() == before
