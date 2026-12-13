"""#143: error and retry paths of the synchronous streaming API (chat_completion_stream)."""
import json

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError

MESSAGES = [{"role": "user", "content": "hi"}]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("deepseek_wrapper.client.time.sleep", lambda s: None)
    c = DeepSeekClient()
    c.config.max_retries = 3
    return c


def _event(text, finish=None):
    return "data: " + json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": finish}]}) + "\n\n"


def _sse(*texts):
    body = "".join(_event(t) for t in texts[:-1]) + _event(texts[-1], "stop") + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


class _DropsAfterFirstChunk(httpx.SyncByteStream):
    def __iter__(self):
        yield _event("Hel").encode()
        raise httpx.ReadError("connection dropped")


def _use(client, responses):
    """Serve the given responses (or exceptions) in order; return the list of requests seen."""
    seen = []

    def handler(request):
        seen.append(request)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client._client = httpx.Client(transport=httpx.MockTransport(handler))
    return seen


def _texts(events):
    return [e["text"] for e in events if e["type"] == "content"]


def test_unauthorized_raises_auth_error_without_retrying(client):
    seen = _use(client, [httpx.Response(401, json={"error": {"message": "bad key"}})] * 3)

    with pytest.raises(DeepSeekAuthError):
        list(client.chat_completion_stream(MESSAGES))
    assert len(seen) == 1


def test_client_error_is_raised_with_the_api_message_and_not_retried(client):
    seen = _use(client, [httpx.Response(400, json={"error": {"message": "context too long"}})] * 3)

    with pytest.raises(DeepSeekAPIError, match="context too long"):
        list(client.chat_completion_stream(MESSAGES))
    assert len(seen) == 1


def test_transport_error_before_any_output_is_retried(client):
    seen = _use(client, [httpx.ConnectError("refused"), _sse("Hel", "lo")])

    assert _texts(list(client.chat_completion_stream(MESSAGES))) == ["Hel", "lo"]
    assert len(seen) == 2


def test_error_after_output_is_raised_not_repeated(client):
    seen = _use(client, [httpx.Response(200, stream=_DropsAfterFirstChunk(),
                                        headers={"content-type": "text/event-stream"}),
                         _sse("Hel", "lo")])
    received = []

    with pytest.raises(DeepSeekAPIError):
        for event in client.chat_completion_stream(MESSAGES):
            received.append(event)
    assert _texts(received) == ["Hel"]
    assert len(seen) == 1


def test_retries_stop_at_max_retries(client):
    client.config.max_retries = 2
    seen = _use(client, [httpx.Response(503, text="busy")] * 3)

    with pytest.raises(DeepSeekAPIError):
        list(client.chat_completion_stream(MESSAGES))
    assert len(seen) == 2
