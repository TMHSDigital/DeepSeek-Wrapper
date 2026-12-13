"""#105: the weather, web search and Wolfram Alpha tools share one retry loop and one rate limiter."""
from unittest.mock import MagicMock, patch

import pytest
import requests

from deepseek_wrapper.tools import Tool, WolframAlphaTool
from deepseek_wrapper.tools.base import RetryableError

GET = "deepseek_wrapper.tools.base.requests.get"


class _Fetcher(Tool):
    name = "fetcher"
    required_params = []

    def __init__(self, **kwargs):
        super().__init__(use_cache=False)
        self.retry_attempts = kwargs.get("retry_attempts", 2)
        self.retry_delay = 1
        self.retry_backoff = 2

    def _run(self):
        return None


def _response(status):
    return MagicMock(status_code=status)


def _check(response):
    if response.status_code == 503:
        raise RetryableError("busy")
    if response.status_code != 200:
        raise ValueError(f"status {response.status_code}")


def test_retryable_responses_are_retried_with_backoff(monkeypatch):
    slept = []
    monkeypatch.setattr("deepseek_wrapper.tools.base.time.sleep", slept.append)
    with patch(GET, side_effect=[_response(503), _response(503), _response(200)]) as get:
        response = _Fetcher()._get_with_retries("https://x", {}, "svc", _check)
    assert response.status_code == 200
    assert get.call_count == 3
    assert slept == [1, 2]


def test_last_retryable_error_is_reported(no_sleep):
    with patch(GET, return_value=_response(503)) as get:
        with pytest.raises(Exception, match="busy after multiple attempts"):
            _Fetcher()._get_with_retries("https://x", {}, "svc", _check)
    assert get.call_count == 3


def test_other_check_errors_stop_at_once(no_sleep):
    with patch(GET, return_value=_response(404)) as get:
        with pytest.raises(ValueError, match="status 404"):
            _Fetcher()._get_with_retries("https://x", {}, "svc", _check)
    assert get.call_count == 1


def test_network_errors_are_counted_and_retried(no_sleep):
    tool = _Fetcher()
    side_effect = [requests.exceptions.Timeout(), requests.exceptions.ConnectionError(), _response(200)]
    with patch(GET, side_effect=side_effect):
        tool._get_with_retries("https://x", {}, "svc", _check)
    assert tool.network_error_count == 2


def test_other_request_errors_are_not_retried(no_sleep):
    with patch(GET, side_effect=requests.exceptions.InvalidURL("https://x?key=secret")) as get:
        with pytest.raises(Exception) as info:
            _Fetcher()._get_with_retries("https://x", {}, "svc", _check)
    assert str(info.value) == "svc request failed (InvalidURL)"
    assert get.call_count == 1


def test_wolfram_retries_a_server_error_once(no_sleep):
    xml = (b'<queryresult success="true" error="false"><pod title="Result"><subpod title="">'
           b'<plaintext>4</plaintext></subpod></pod></queryresult>')
    ok = MagicMock(status_code=200, content=xml)
    with patch(GET, side_effect=[_response(502), ok]) as get:
        result = WolframAlphaTool(app_id="test-app", use_cache=False).run(query="2+2")
    assert result.success and result.content["texts"] == ["Result: 4"]
    assert get.call_count == 2


def test_wolfram_client_errors_are_not_retried(no_sleep):
    with patch(GET, return_value=_response(403)) as get:
        result = WolframAlphaTool(app_id="test-app", use_cache=False).run(query="2+2")
    assert not result.success and "403" in result.error
    assert get.call_count == 1


def test_a_tool_over_its_rate_limit_fails_without_a_request(no_sleep):
    tool = WolframAlphaTool(app_id="test-app", use_cache=False, rate_limit=1)
    xml = b'<queryresult success="true" error="false"></queryresult>'
    with patch(GET, return_value=MagicMock(status_code=200, content=xml)) as get:
        assert tool.run(query="1+1").success
        result = tool.run(query="2+2")
    assert not result.success and "requests per minute" in result.error
    assert get.call_count == 1
