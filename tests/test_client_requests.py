import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import CalculatorTool


@pytest.fixture
def client():
    c = DeepSeekClient()
    c.config.base_url = "https://api.example.invalid/v1"
    c.config.default_model = "deepseek-chat"
    return c


def ok(body):
    return httpx.Response(200, json=body, request=httpx.Request("POST", "https://api.example.invalid"))


def test_generate_text_payload(client):
    with patch.object(client._client, "post", return_value=ok({"choices": [{"text": "hi"}]})) as post:
        assert client.generate_text("Say hi", temperature=0.2) == "hi"

    url = post.call_args.args[0]
    payload = post.call_args.kwargs["json"]
    assert url == "https://api.example.invalid/v1/completions"
    assert payload == {"model": "deepseek-chat", "prompt": "Say hi", "max_tokens": 1024, "temperature": 0.2}


@pytest.mark.asyncio
async def test_async_chat_payload(client):
    messages = [{"role": "user", "content": "hi"}]
    reply = ok({"choices": [{"message": {"content": "hello"}}]})
    with patch.object(client._async_client, "post", AsyncMock(return_value=reply)) as post:
        assert await client.async_chat_completion(messages, model="deepseek-reasoner", max_tokens=50) == "hello"

    assert post.call_args.args[0] == "https://api.example.invalid/v1/chat/completions"
    assert post.call_args.kwargs["json"] == {"model": "deepseek-reasoner", "messages": messages, "max_tokens": 50}


def test_sync_tool_round_trip(client):
    client.register_tool(CalculatorTool())
    replies = ['calculator(expression="6*7")', "The answer is 42."]
    with patch.object(client, "chat_completion", side_effect=lambda *a, **k: replies.pop(0)) as completion:
        answer, usage = client.chat_completion_with_tools([{"role": "user", "content": "6*7?"}])

    assert answer == "The answer is 42."
    assert usage == [{"name": "calculator", "arguments": {"expression": "6*7"}}]
    second_call_messages = completion.call_args_list[1].args[0]
    assert "42" in second_call_messages[-1]["content"]
    assert second_call_messages[-2] == {"role": "assistant", "content": 'calculator(expression="6*7")'}


def test_tool_choice_none_makes_one_call(client):
    client.register_tool(CalculatorTool())
    with patch.object(client, "chat_completion", return_value='calculator(expression="1+1")') as completion:
        answer, usage = client.chat_completion_with_tools([{"role": "user", "content": "x"}], tool_choice="none")

    assert completion.call_count == 1 and usage == []


def test_explicit_tool_list_accepts_names(client):
    client.register_tool(CalculatorTool())
    with patch.object(client, "chat_completion", return_value="plain answer") as completion:
        client.chat_completion_with_tools([{"role": "user", "content": "x"}], tools=["calculator"])

    system = completion.call_args.args[0][0]
    assert system["role"] == "system" and "calculator" in system["content"]


def test_headers_follow_the_current_api_key(client):
    client.config.api_key = "rotated-key"
    with patch.object(client._client, "post", return_value=ok({"choices": [{"text": "x"}]})) as post:
        client.generate_text("hi")

    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer rotated-key"


def test_context_managers_close_both_clients():
    with DeepSeekClient() as c:
        pass
    assert c._client.is_closed


@pytest.mark.asyncio
async def test_async_context_manager_closes_both_clients():
    async with DeepSeekClient() as c:
        pass
    assert c._client.is_closed and c._async_client.is_closed


def test_unused_completions_route_is_gone(web_client):
    assert web_client.post("/completions", data={"prompt": "x"}).status_code in (404, 405)


def test_clients_share_one_verifying_tls_context(monkeypatch):
    import ssl
    from deepseek_wrapper import client as client_module

    seen = []
    monkeypatch.setattr(client_module.httpx, "Client", lambda **kw: seen.append(kw["verify"]) or MagicMock())
    monkeypatch.setattr(client_module.httpx, "AsyncClient", lambda **kw: seen.append(kw["verify"]) or MagicMock())
    DeepSeekClient()
    DeepSeekClient()

    assert len(seen) == 4 and all(ctx is seen[0] for ctx in seen)
    assert isinstance(seen[0], ssl.SSLContext)
    assert seen[0].verify_mode == ssl.CERT_REQUIRED and seen[0].check_hostname


@pytest.mark.asyncio
async def test_timeouts_get_a_readable_message(client):
    from deepseek_wrapper.errors import DeepSeekAPIError
    client.config.max_retries = 1
    with patch.object(client._async_client, "post", AsyncMock(side_effect=httpx.ReadTimeout(""))):
        with pytest.raises(DeepSeekAPIError) as info:
            await client.async_chat_completion([{"role": "user", "content": "hi"}])
    assert "timed out after" in str(info.value) and "ReadTimeout" in str(info.value)


def test_connection_errors_name_the_host(client):
    from deepseek_wrapper.errors import DeepSeekAPIError
    client.config.max_retries = 1
    with patch.object(client._client, "post", side_effect=httpx.ConnectError("")):
        with pytest.raises(DeepSeekAPIError) as info:
            client.chat_completion([{"role": "user", "content": "hi"}])
    assert "api.example.invalid" in str(info.value) and "ConnectError" in str(info.value)


def test_describe_error_names_the_type_when_the_text_is_empty():
    from deepseek_wrapper.utils import describe_error
    assert describe_error(httpx.ReadTimeout("")) == "ReadTimeout"
    assert describe_error(ValueError("bad")) == "ValueError: bad"


def test_an_unreadable_response_raises_an_api_error(client):
    from deepseek_wrapper.errors import DeepSeekAPIError
    client.config.max_retries = 1
    bad = httpx.Response(200, text="<html>not json</html>", request=httpx.Request("POST", "https://api.example.invalid"))
    with patch.object(client._client, "post", return_value=bad):
        with pytest.raises(DeepSeekAPIError, match="Unreadable API response"):
            client.chat_completion([{"role": "user", "content": "hi"}])


def test_chat_completion_full_returns_reasoning_usage_and_finish_reason(client):
    from deepseek_wrapper import ChatResult
    body = {"choices": [{"message": {"content": "4", "reasoning_content": "2+2"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
    with patch.object(client._client, "post", return_value=ok(body)):
        result = client.chat_completion_full([{"role": "user", "content": "2+2?"}])
    assert isinstance(result, ChatResult)
    assert (result.content, result.reasoning, result.finish_reason) == ("4", "2+2", "stop")
    assert result.usage == {"prompt_tokens": 5, "completion_tokens": 1} and result.raw == body


def _sse(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


def test_sync_streaming_yields_the_same_events(client, monkeypatch):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return _sse({"choices": [{"delta": {"content": "Hel"}, "finish_reason": None}]},
                    {"choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]},
                    {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}})

    client._client = httpx.Client(transport=httpx.MockTransport(handler))
    events = list(client.chat_completion_stream([{"role": "user", "content": "hi"}]))

    assert [e["text"] for e in events if e["type"] == "content"] == ["Hel", "lo"]
    assert {"type": "finish", "reason": "stop"} in events
    assert {"type": "usage", "prompt_tokens": 3, "completion_tokens": 2} in events
    assert sent[0]["stream"] is True


def test_sync_streaming_retries_before_the_first_event(client, monkeypatch):
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda s: None)
    responses = [httpx.Response(503, text="busy"),
                 _sse({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})]
    client._client = httpx.Client(transport=httpx.MockTransport(lambda request: responses.pop(0)))
    client.config.max_retries = 2
    events = list(client.chat_completion_stream([{"role": "user", "content": "hi"}]))
    assert [e["text"] for e in events if e["type"] == "content"] == ["ok"]


@pytest.mark.parametrize("body", [{"error": {"message": "x"}}, {"choices": []}])
def test_a_response_without_choices_raises(client, body):
    from deepseek_wrapper.errors import DeepSeekAPIError
    client.config.max_retries = 1
    with patch.object(client._client, "post", return_value=ok(body)):
        with pytest.raises(DeepSeekAPIError, match="no choices"):
            client.chat_completion([{"role": "user", "content": "hi"}])
        with pytest.raises(DeepSeekAPIError, match="no choices"):
            client.generate_text("hi")


def test_every_method_uses_the_same_default_max_tokens(client):
    from deepseek_wrapper.client import DEFAULT_MAX_TOKENS
    _, chat = client._request("chat/completions", "messages", [], DEFAULT_MAX_TOKENS, {})
    _, stream = client._stream_request([], None, {})
    assert chat["max_tokens"] == stream["max_tokens"] == DEFAULT_MAX_TOKENS == 1024


def test_base_url_trailing_slash_is_removed():
    from deepseek_wrapper import DeepSeekConfig
    assert DeepSeekConfig(api_key="k", base_url="https://api.example/v1/").base_url == "https://api.example/v1"
