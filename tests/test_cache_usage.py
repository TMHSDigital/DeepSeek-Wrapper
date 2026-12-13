"""#153: prompt tokens served from DeepSeek's context cache are kept and shown."""
import json

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient

MESSAGES = [{"role": "user", "content": "hi"}]


def _stream_with_usage(usage):
    chunks = [{"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]},
              {"choices": [], "usage": usage}]
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def _usage_events(usage):
    client = DeepSeekClient()
    client._client = httpx.Client(transport=httpx.MockTransport(lambda r: _stream_with_usage(usage)))
    return [e for e in client.chat_completion_stream(MESSAGES) if e["type"] == "usage"]


def test_stream_usage_keeps_cache_fields_when_reported():
    events = _usage_events({"prompt_tokens": 1300, "completion_tokens": 45,
                            "prompt_cache_hit_tokens": 1100, "prompt_cache_miss_tokens": 200})
    assert events == [{"type": "usage", "prompt_tokens": 1300, "completion_tokens": 45,
                       "prompt_cache_hit_tokens": 1100, "prompt_cache_miss_tokens": 200}]


def test_stream_usage_is_unchanged_without_cache_fields():
    assert _usage_events({"prompt_tokens": 3, "completion_tokens": 2}) == [
        {"type": "usage", "prompt_tokens": 3, "completion_tokens": 2}]


@pytest.fixture
def model(web_app, monkeypatch):
    script = {"usage": []}

    async def fake_stream(messages, **kwargs):
        yield {"type": "content", "text": "answer"}
        for usage in script["usage"]:
            yield {"type": "usage", **usage}

    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_stream)
    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    return script


def _complete(client):
    resp = client.get("/chat/stream", params={"user_message": "q"})
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "complete"
    return events[-1]["message"]


def test_cache_hits_are_summed_stored_and_shown(web_client, model):
    model["usage"] = [{"prompt_tokens": 1000, "completion_tokens": 20, "prompt_cache_hit_tokens": 900},
                      {"prompt_tokens": 300, "completion_tokens": 25, "prompt_cache_hit_tokens": 200}]

    message = _complete(web_client)

    assert message["usage"] == {"prompt_tokens": 1300, "completion_tokens": 45, "prompt_cache_hit_tokens": 1100}
    assert "1,345 tokens (1,300 in, 1,100 from cache, 45 out)" in web_client.get("/").text


def test_usage_text_is_unchanged_without_cache_hits(web_client, model):
    model["usage"] = [{"prompt_tokens": 1300, "completion_tokens": 45}]

    assert "prompt_cache_hit_tokens" not in _complete(web_client)["usage"]
    page = web_client.get("/").text
    assert "1,345 tokens (1,300 in, 45 out)" in page and "from cache" not in page


def test_import_keeps_cache_hits(web_client):
    web_client.post("/api/import", content=json.dumps([
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "a", "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                                                         "prompt_cache_hit_tokens": 8}}]),
        headers={"Content-Type": "application/json"})

    assert "12 tokens (10 in, 8 from cache, 2 out)" in web_client.get("/").text
