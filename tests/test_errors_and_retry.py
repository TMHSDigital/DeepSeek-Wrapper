from unittest.mock import AsyncMock, patch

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


pytestmark = pytest.mark.usefixtures("no_sleep")  # from conftest.py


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


@pytest.mark.parametrize("value, attempts", [(2, 2), (0, 3), (True, 3), ("3", 3), (None, 3)])
def test_retry_uses_the_default_for_an_unusable_max_retries(monkeypatch, value, attempts):
    """#145: retry() takes the attempt count from self.config.max_retries only when it is a whole number >= 1."""
    from types import SimpleNamespace

    from deepseek_wrapper.utils import retry

    monkeypatch.setattr("deepseek_wrapper.utils.time.sleep", lambda s: None)
    calls = []

    class Flaky:
        config = SimpleNamespace(max_retries=value)

        @retry(max_attempts=3)
        def call(self):
            calls.append(1)
            raise DeepSeekAPIError("busy", status_code=503)

    with pytest.raises(DeepSeekAPIError):
        Flaky().call()
    assert len(calls) == attempts
