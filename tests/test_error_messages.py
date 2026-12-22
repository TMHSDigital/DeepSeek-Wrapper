"""A failed reply says what happened and what to do, not a raw server answer."""
import httpx
import pytest

from deepseek_wrapper.client import DeepSeekClient
from deepseek_wrapper.config import MissingAPIKeyError
from deepseek_wrapper.error_messages import explain_error
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError


@pytest.mark.parametrize("error, what, todo", [
    (MissingAPIKeyError("x"), "No DeepSeek API key is set.", "Enter it"),
    (DeepSeekAuthError("bad"), "did not accept the API key", ".env"),
    (DeepSeekAPIError("x", 402), "out of credit", "Add credit"),
    (DeepSeekAPIError("x", 429), "too many requests", "Wait a minute"),
    (DeepSeekAPIError("maximum context length is 65536", 400), "too long", "new chat"),
    (DeepSeekAPIError("bad tool", 400), "could not accept", "bad tool"),
    (DeepSeekAPIError("busy", 503), "not available right now", "busy"),
    (DeepSeekAPIError("DeepSeek API request timed out after 30s (ReadTimeout)"), "too long to answer", "Try again"),
    (DeepSeekAPIError("Could not connect to the DeepSeek API at x"), "Could not reach", "internet"),
    (DeepSeekAPIError("The connection to the DeepSeek API closed before the reply was complete"), "dropped", "Try again"),
    (KeyError(), "Something went wrong", "KeyError"),
])
def test_each_failure_has_a_plain_explanation(error, what, todo):
    happened, action = explain_error(error)
    assert what in happened and todo in action


def test_the_client_reports_the_message_and_not_the_whole_answer(monkeypatch):
    client = DeepSeekClient()
    answer = httpx.Response(402, json={"error": {"message": "Insufficient Balance", "code": "x"}},
                            request=httpx.Request("POST", "https://api.deepseek.com"))
    monkeypatch.setattr(client._client, "post", lambda *a, **k: answer)
    with pytest.raises(DeepSeekAPIError) as raised:
        client.chat_completion([{"role": "user", "content": "hi"}])
    assert str(raised.value).endswith("(402): Insufficient Balance")
