from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    c = DeepSeekClient()
    c.config.max_retries = 3
    return c


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    import asyncio
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())


def _response(status, body=None):
    request = httpx.Request("POST", "https://api.example.invalid/chat/completions")
    return httpx.Response(status, json=body if body is not None else {"error": {"message": "x"}}, request=request)


@pytest.mark.parametrize("status, attempts", [(400, 1), (401, 1), (404, 1), (422, 1), (429, 3), (500, 3), (503, 3)])
def test_sync_retry_policy_by_status(client, status, attempts):
    with patch.object(client._client, "post", return_value=_response(status)) as post:
        with pytest.raises(DeepSeekAPIError) as info:
            client.chat_completion([{"role": "user", "content": "hi"}])

    assert post.call_count == attempts
    assert info.value.status_code == status
    assert isinstance(info.value, DeepSeekAuthError) == (status == 401)


@pytest.mark.asyncio
@pytest.mark.parametrize("status, attempts", [(401, 1), (400, 1), (500, 3)])
async def test_async_retry_policy_by_status(client, status, attempts):
    with patch.object(client._async_client, "post", AsyncMock(return_value=_response(status))) as post:
        with pytest.raises(DeepSeekAPIError) as info:
            await client.async_chat_completion([{"role": "user", "content": "hi"}])

    assert post.call_count == attempts
    assert isinstance(info.value, DeepSeekAuthError) == (status == 401)


def test_transport_errors_are_retried(client):
    with patch.object(client._client, "post", side_effect=httpx.ConnectError("down")) as post:
        with pytest.raises(DeepSeekAPIError):
            client.generate_text("hi")

    assert post.call_count == 3


def test_retry_count_follows_config(client):
    client.config.max_retries = 5
    with patch.object(client._client, "post", return_value=_response(500)) as post:
        with pytest.raises(DeepSeekAPIError):
            client.chat_completion([{"role": "user", "content": "hi"}])

    assert post.call_count == 5


def test_error_message_includes_json_error_body(client):
    with patch.object(client._client, "post", return_value=_response(400, {"error": {"message": "bad model"}})):
        with pytest.raises(DeepSeekAPIError, match="bad model"):
            client.chat_completion([{"role": "user", "content": "hi"}])


def test_success_after_transient_failure(client):
    ok = _response(200, {"choices": [{"message": {"content": "hello"}}]})
    with patch.object(client._client, "post", side_effect=[_response(500), ok]) as post:
        assert client.chat_completion([{"role": "user", "content": "hi"}]) == "hello"

    assert post.call_count == 2
