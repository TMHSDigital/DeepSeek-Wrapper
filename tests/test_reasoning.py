import json

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient


def sse(*deltas):
    body = "".join(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in deltas) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    return DeepSeekClient()


@pytest.mark.asyncio
async def test_reasoning_and_answer_are_separate_events(client):
    response = sse({"reasoning_content": "Let me "}, {"reasoning_content": "think."}, {"content": "Answer."})
    client._async_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response))

    events = [e async for e in client.async_chat_completion_stream_events([{"role": "user", "content": "q"}])]

    assert events == [
        {"type": "reasoning", "text": "Let me "},
        {"type": "reasoning", "text": "think."},
        {"type": "content", "text": "Answer."},
    ]


@pytest.mark.asyncio
async def test_plain_stream_still_yields_only_answer_text(client):
    response = sse({"reasoning_content": "hidden"}, {"content": "shown"})
    client._async_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response))

    chunks = [c async for c in client.async_chat_completion_stream([{"role": "user", "content": "q"}])]

    assert chunks == ["shown"]


def _events(resp):
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def test_web_stream_sends_reasoning_separately_and_never_back(web_app, web_client, monkeypatch):
    sent = []

    async def fake_events(messages, **kwargs):
        sent.append(messages)
        yield {"type": "reasoning", "text": "step <1>"}
        yield {"type": "content", "text": "The result is 4."}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)
    monkeypatch.setattr(web_app, "get_config_value", lambda key: True)  # extract_answer_only on

    events = _events(web_client.get("/chat/stream", params={"user_message": "2+2?"}))
    assert {"type": "reasoning_chunk", "chunk": "step <1>"} in events
    assert events[-1]["message"]["content"] == "The result is 4."
    assert events[-1]["message"]["reasoning"] == "step <1>"

    web_client.get("/chat/stream", params={"user_message": "next"})
    assert all("reasoning" not in m for m in sent[1])
    assert all("step <1>" not in m["content"] for m in sent[1])

    page = web_client.get("/").text
    assert "<summary>Reasoning</summary>" in page
    assert "step &lt;1&gt;" in page
