from unittest.mock import MagicMock, patch

import pytest
import requests

from deepseek_wrapper.tools import WebSearchTool


@pytest.fixture
def no_search_env(monkeypatch):
    monkeypatch.delenv("SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("SEARCH_ENGINE_ID", raising=False)


def _response(status, payload):
    response = MagicMock()
    response.status_code = status
    response.headers = {}
    response.json.return_value = payload
    response.text = ""
    return response


@pytest.mark.parametrize("kwargs", [{}, {"api_key": "AIza-test-key-0000"}], ids=["no-key", "no-engine-id"])
def test_missing_credentials_is_a_failure(no_search_env, kwargs):
    tool = WebSearchTool(use_cache=False, **kwargs)
    with patch("deepseek_wrapper.tools.web_search.requests.get") as get:
        result = tool.run(query="latest python release")
    assert not result.success
    assert "SEARCH_API_KEY" in result.error
    assert result.content is None
    get.assert_not_called()


def test_request_error_is_a_failure(no_search_env):
    tool = WebSearchTool(api_key="AIza-test-key-0000", search_engine_id="engine",
                         use_cache=False, retry_attempts=0)
    tool.last_api_validation = 10**12  # skip the validation call
    tool.has_valid_credentials = True
    with patch("deepseek_wrapper.tools.web_search.requests.get",
               side_effect=requests.exceptions.ConnectionError("down")):
        result = tool.run(query="anything")
    assert not result.success
    assert "Connection error" in result.error
    assert result.content is None


def test_forbidden_response_is_a_failure(no_search_env):
    tool = WebSearchTool(api_key="AIza-test-key-0000", search_engine_id="engine",
                         use_cache=False, retry_attempts=0)
    tool.last_api_validation = 10**12
    tool.has_valid_credentials = True
    with patch("deepseek_wrapper.tools.web_search.requests.get",
               return_value=_response(403, {})):
        result = tool.run(query="anything")
    assert not result.success
    assert "forbidden" in result.error.lower()


def test_successful_search_returns_real_items(no_search_env):
    tool = WebSearchTool(api_key="AIza-test-key-0000", search_engine_id="engine", use_cache=False)
    payload = {"items": [{"title": "Python 3.14", "link": "https://python.org", "snippet": "Released"}]}
    with patch("deepseek_wrapper.tools.web_search.requests.get",
               return_value=_response(200, payload)):
        result = tool.run(query="latest python release")
    assert result.success
    assert result.content["results"] == [
        {"title": "Python 3.14", "link": "https://python.org", "snippet": "Released",
         "source": "Google Custom Search"}
    ]
