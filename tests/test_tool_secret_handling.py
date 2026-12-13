"""A failed tool request never puts the tool's API key in the log or in what the model sees."""
import logging
from unittest.mock import patch

import pytest
import requests

from deepseek_wrapper.tools import WeatherTool, WebSearchTool, WolframAlphaTool
from deepseek_wrapper.tools.base import redact_secrets

KEY = "SECRETKEY1234567890ABCDEFGHIJKLMN"


def _error(kind=requests.exceptions.ConnectionError):
    return kind(f"HTTPSConnectionPool(host='api.example', port=443): Max retries exceeded with url: "
                f"/query?input=paris&appid={KEY}&key={KEY}&cx=engine")


@pytest.mark.parametrize("kind", [requests.exceptions.ConnectionError, requests.exceptions.InvalidURL,
                                  requests.exceptions.ChunkedEncodingError])
def test_wolfram_errors_hide_the_app_id(kind, caplog, monkeypatch, no_sleep):
    caplog.set_level(logging.DEBUG)
    monkeypatch.delenv("WOLFRAM_ALPHA_APP_ID", raising=False)
    with patch("deepseek_wrapper.tools.base.requests.get", side_effect=_error(kind)):
        result = WolframAlphaTool(app_id=KEY, use_cache=False).run(query="2+2")
    assert not result.success
    assert KEY not in result.error and KEY not in caplog.text


@pytest.mark.parametrize("kind", [requests.exceptions.ConnectionError, requests.exceptions.InvalidURL])
def test_weather_errors_hide_the_key(kind, caplog, no_sleep):
    caplog.set_level(logging.DEBUG)
    tool = WeatherTool(api_key=KEY, use_cache=False, retry_attempts=0)
    with patch("deepseek_wrapper.tools.weather.requests.get", side_effect=_error(kind)):
        result = tool.run(location="Paris")  # the key check fails first, then the request
    assert not result.success
    assert KEY not in (result.error or "") and KEY not in caplog.text


@pytest.mark.parametrize("kind", [requests.exceptions.ConnectionError, requests.exceptions.InvalidURL])
def test_search_errors_hide_the_key(kind, caplog, monkeypatch, no_sleep):
    caplog.set_level(logging.DEBUG)
    monkeypatch.delenv("SEARCH_API_KEY", raising=False)
    tool = WebSearchTool(api_key=KEY, search_engine_id="engine", use_cache=False, retry_attempts=0)
    tool.has_valid_credentials = True
    with patch("deepseek_wrapper.tools.web_search.requests.get", side_effect=_error(kind)):
        result = tool.run(query="python")
    assert not result.success
    assert KEY not in (result.error or "") and KEY not in caplog.text


def test_redact_secrets_masks_key_parameters():
    text = f"url: /v2/query?input=x&appid={KEY}&key={KEY}&cx=abc&q=keep"
    masked = redact_secrets(text)
    assert KEY not in masked and "appid=****" in masked and "q=keep" in masked
