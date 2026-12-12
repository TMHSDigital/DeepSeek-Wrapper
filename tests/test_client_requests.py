import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.errors import DeepSeekAPIError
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
    assert payload == {"model": "deepseek-chat", "prompt": "Say hi", "max_tokens": 256, "temperature": 0.2}


@pytest.mark.asyncio
async def test_async_chat_payload(client):
    messages = [{"role": "user", "content": "hi"}]
    reply = ok({"choices": [{"message": {"content": "hello"}}]})
    with patch.object(client._async_client, "post", AsyncMock(return_value=reply)) as post:
        assert await client.async_chat_completion(messages, model="deepseek-reasoner", max_tokens=50) == "hello"

    assert post.call_args.args[0] == "https://api.example.invalid/v1/chat/completions"
    assert post.call_args.kwargs["json"] == {"model": "deepseek-reasoner", "messages": messages, "max_tokens": 50}


def test_chat_completion_rejects_error_body_on_success(client):
    reply = ok({"error": {"message": "model unavailable"}})
    with patch.object(client._client, "post", return_value=reply) as post:
        with pytest.raises(DeepSeekAPIError, match="no choices") as exc:
            client.chat_completion([{"role": "user", "content": "hi"}])

    assert exc.value.status_code == 200
    post.assert_called_once()


@pytest.mark.asyncio
async def test_async_generate_text_rejects_empty_choices(client):
    post = AsyncMock(return_value=ok({"choices": []}))
    with patch.object(client._async_client, "post", post):
        with pytest.raises(DeepSeekAPIError, match="no choices") as exc:
            await client.async_generate_text("Say hi")

    assert exc.value.status_code == 200
    post.assert_awaited_once()


def test_malformed_chat_choice_raises_an_api_error(client):
    client.config.max_retries = 1
    reply = ok({"choices": [{}]})
    with patch.object(client._client, "post", return_value=reply):
        with pytest.raises(DeepSeekAPIError) as exc:
            client.chat_completion([{"role": "user", "content": "hi"}])

    assert isinstance(exc.value.__cause__, KeyError)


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
