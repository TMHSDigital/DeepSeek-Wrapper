import json

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import Tool


class EchoTool(Tool):
    name = "echo"
    description = "Echo the text back."
    parameters = {"text": {"type": "string", "description": "Text to echo"}}
    required_params = ["text"]

    def _run(self, text):
        return {"echoed": text}


def sse(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def delta(**fields):
    return {"choices": [{"delta": fields, "finish_reason": None}]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    c = DeepSeekClient()
    c.register_tool(EchoTool())
    return c


def use_transport(client, responses):
    """Serve the given responses in order and record each request payload."""
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return responses.pop(0)

    client._async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return requests


async def collect(gen):
    return [event async for event in gen]


@pytest.mark.asyncio
async def test_tool_round_trip_while_streaming(client):
    requests = use_transport(client, [
        sse(
            delta(tool_calls=[{"index": 0, "id": "call_1", "type": "function",
                               "function": {"name": "echo", "arguments": '{"te'}}]),
            delta(tool_calls=[{"index": 0, "function": {"arguments": 'xt": "hi"}'}}]),
        ),
        sse(delta(content="The tool said "), delta(content="hi.")),
    ])
    messages = [{"role": "user", "content": "echo hi"}]

    events = await collect(client.async_chat_completion_stream_with_tools(messages))

    assert [e["type"] for e in events] == ["tool_call", "tool_result", "content", "content"]
    assert events[1]["success"] is True
    assert events[0]["arguments"] == {"text": "hi"}  # shown under the reply (#109)
    assert "".join(e["text"] for e in events if e["type"] == "content") == "The tool said hi."
    assert requests[0]["tools"][0]["function"]["name"] == "echo"
    second = requests[1]["messages"]
    assert second[-2]["tool_calls"][0]["function"] == {"name": "echo", "arguments": '{"text": "hi"}'}
    assert second[-1]["role"] == "tool" and second[-1]["tool_call_id"] == "call_1"
    assert json.loads(second[-1]["content"]) == {"echoed": "hi"}
    assert messages == [{"role": "user", "content": "echo hi"}]


@pytest.mark.asyncio
async def test_plain_answer_needs_one_request(client):
    requests = use_transport(client, [sse(delta(content="Hello"))])

    events = await collect(client.async_chat_completion_stream_with_tools([{"role": "user", "content": "hi"}]))

    assert events == [{"type": "content", "text": "Hello"}]
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_falls_back_without_tools_when_rejected(client):
    rejected = httpx.Response(400, json={"error": {"message": "tools not supported"}})
    requests = use_transport(client, [rejected, sse(delta(content="ok"))])

    events = await collect(client.async_chat_completion_stream_with_tools([{"role": "user", "content": "hi"}]))

    assert events == [{"type": "content", "text": "ok"}]
    assert "tools" in requests[0] and "tools" not in requests[1]


@pytest.mark.asyncio
async def test_invalid_tool_arguments_are_reported_to_the_model(client):
    requests = use_transport(client, [
        sse(delta(tool_calls=[{"index": 0, "id": "c", "function": {"name": "echo", "arguments": "not json"}}])),
        sse(delta(content="sorry")),
    ])

    events = await collect(client.async_chat_completion_stream_with_tools([{"role": "user", "content": "x"}]))

    assert events[1] == {"type": "tool_result", "name": "echo", "success": False}
    assert "Invalid arguments" in requests[1]["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_tool_rounds_are_limited(client):
    call = sse(delta(tool_calls=[{"index": 0, "id": "c", "function": {"name": "echo", "arguments": '{"text": "a"}'}}]))
    requests = use_transport(client, [call, call, sse(delta(content="done"))])

    events = await collect(client.async_chat_completion_stream_with_tools(
        [{"role": "user", "content": "x"}], max_tool_rounds=2))

    assert events[-1] == {"type": "content", "text": "done"}
    assert "tools" not in requests[2]


def test_web_stream_uses_tools(web_app, web_client, monkeypatch):
    async def fake_with_tools(messages, **kwargs):
        yield {"type": "tool_call", "name": "calculator"}
        yield {"type": "tool_result", "name": "calculator", "success": True}
        yield {"type": "content", "text": "4"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: ["calculator"])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_with_tools", fake_with_tools)

    resp = web_client.get("/chat/stream", params={"user_message": "2+2?"})
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]

    assert {"type": "tool_call", "name": "calculator"} in events
    assert events[-1]["type"] == "complete" and events[-1]["message"]["content"] == "4"


@pytest.mark.asyncio
async def test_reasoning_is_sent_back_with_the_tool_call_turn(client):
    requests = use_transport(client, [
        sse(
            delta(reasoning_content="I should "),
            delta(reasoning_content="echo it."),
            delta(tool_calls=[{"index": 0, "id": "call_1", "type": "function",
                               "function": {"name": "echo", "arguments": '{"text": "hi"}'}}]),
        ),
        sse(delta(content="done")),
    ])

    await collect(client.async_chat_completion_stream_with_tools([{"role": "user", "content": "echo hi"}]))

    assistant = [m for m in requests[1]["messages"] if m["role"] == "assistant"]
    assert assistant[-1]["reasoning_content"] == "I should echo it."
    assert assistant[-1]["tool_calls"][0]["function"]["name"] == "echo"


@pytest.mark.asyncio
async def test_no_reasoning_field_without_reasoning(client):
    requests = use_transport(client, [
        sse(delta(tool_calls=[{"index": 0, "id": "call_1", "type": "function",
                               "function": {"name": "echo", "arguments": '{"text": "hi"}'}}])),
        sse(delta(content="done")),
    ])

    await collect(client.async_chat_completion_stream_with_tools([{"role": "user", "content": "echo hi"}]))

    assistant = [m for m in requests[1]["messages"] if m["role"] == "assistant"]
    assert "reasoning_content" not in assistant[-1]


@pytest.mark.asyncio
async def test_finish_reason_is_reported(client):
    use_transport(client, [sse(delta(content="Half a"),
                               {"choices": [{"delta": {}, "finish_reason": "length"}]})])
    events = await collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))
    assert {"type": "finish", "reason": "length"} in events


@pytest.mark.asyncio
async def test_a_stream_closed_before_it_finished_is_an_error(client):
    from deepseek_wrapper.errors import DeepSeekAPIError
    cut = httpx.Response(200, text=f"data: {json.dumps(delta(content='Half'))}\n\n",
                         headers={"content-type": "text/event-stream"})
    use_transport(client, [cut])
    with pytest.raises(DeepSeekAPIError, match="closed before the reply was complete"):
        await collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))


@pytest.mark.asyncio
async def test_usage_is_requested_and_reported(client):
    requests = use_transport(client, [sse(delta(content="Hi"),
                                          {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 3}})])
    events = await collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))
    assert requests[0]["stream_options"] == {"include_usage": True}
    assert {"type": "usage", "prompt_tokens": 12, "completion_tokens": 3} in events
