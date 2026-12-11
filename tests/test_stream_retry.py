import json
from unittest.mock import AsyncMock

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.errors import DeepSeekAPIError


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager
    import asyncio

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    c = DeepSeekClient()
    c.config.max_retries = 3
    return c


def scripted(client, script):
    """Each entry is a list of chunks to yield, optionally ending in an exception."""
    calls = []

    async def fake_events(messages, **kwargs):
        calls.append(1)
        for item in script.pop(0):
            if isinstance(item, Exception):
                raise item
            yield {"type": "content", "text": item}

    client._stream_events = fake_events
    return calls


async def collect(client):
    return [c async for c in client.async_chat_completion_stream([{"role": "user", "content": "q"}])]


@pytest.mark.asyncio
async def test_failure_after_first_chunk_is_raised_not_repeated(client):
    calls = scripted(client, [["Hello ", DeepSeekAPIError("dropped")], ["Hello ", "world"]])
    received = []

    with pytest.raises(DeepSeekAPIError):
        async for chunk in client.async_chat_completion_stream([{"role": "user", "content": "q"}]):
            received.append(chunk)

    assert received == ["Hello "]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_failure_before_any_output_is_retried(client):
    calls = scripted(client, [[DeepSeekAPIError("busy", status_code=503)], ["Hello ", "world"]])

    assert await collect(client) == ["Hello ", "world"]
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_client_errors_are_not_retried(client):
    calls = scripted(client, [[DeepSeekAPIError("bad", status_code=400)], ["never"]])

    with pytest.raises(DeepSeekAPIError):
        await collect(client)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_gives_up_after_max_retries(client):
    calls = scripted(client, [[DeepSeekAPIError("busy", status_code=503)]] * 3)

    with pytest.raises(DeepSeekAPIError):
        await collect(client)
    assert len(calls) == 3


async def collect_with_tools(client):
    client.list_tools = lambda: ["date_time"]
    client._get_tools_as_functions = lambda: [{"name": "date_time", "parameters": {}}]
    events = [e async for e in client.async_chat_completion_stream_with_tools([{"role": "user", "content": "q"}])]
    return [e["text"] for e in events if e["type"] == "content"]


@pytest.mark.asyncio
async def test_tool_path_retries_before_any_output(client):
    calls = scripted(client, [[DeepSeekAPIError("busy", status_code=503)], ["Hello ", "world"]])

    assert await collect_with_tools(client) == ["Hello ", "world"]
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_tool_path_does_not_retry_after_output(client):
    calls = scripted(client, [["Hello ", DeepSeekAPIError("dropped", status_code=503)], ["again"]])

    with pytest.raises(DeepSeekAPIError):
        await collect_with_tools(client)
    assert len(calls) == 1
