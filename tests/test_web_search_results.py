"""Web search tool: result parsing, clamping, retries and errors (#62)."""
from unittest.mock import MagicMock, patch

import pytest
import requests

from deepseek_wrapper.tools import WebSearchTool

GET = "deepseek_wrapper.tools.web_search.requests.get"


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.delenv("SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("SEARCH_ENGINE_ID", raising=False)
    t = WebSearchTool(api_key="AIza-test-key-0000", search_engine_id="engine",
                      use_cache=False, retry_attempts=2, retry_delay=0)
    t.last_api_validation = 10**12  # skip the validation request
    t.has_valid_credentials = True
    return t


def _response(status, payload=None, bad_json=False):
    response = MagicMock(status_code=status, headers={}, text="")
    if bad_json:
        response.json.side_effect = ValueError("not json")
    else:
        response.json.return_value = payload if payload is not None else {}
    return response


ITEMS = {"items": [
    {"title": "One", "link": "https://one.example", "snippet": "first"},
    {"title": "Two", "link": "https://two.example", "snippet": "second"},
    {"title": "Three", "link": "https://three.example"},
]}


def test_results_are_parsed_in_order(tool):
    with patch(GET, return_value=_response(200, ITEMS)):
        data = tool.run(query="python").content

    assert data["num_results"] == 3
    assert [r["title"] for r in data["results"]] == ["One", "Two", "Three"]
    assert data["results"][0] == {"title": "One", "link": "https://one.example",
                                  "snippet": "first", "source": "Google Custom Search"}
    assert data["results"][2]["snippet"] == ""


def test_no_items_is_an_empty_list_not_an_error(tool):
    with patch(GET, return_value=_response(200, {"searchInformation": {}})):
        result = tool.run(query="nothing")

    assert result.success
    assert result.content["results"] == []


@pytest.mark.parametrize("asked, sent", [(50, 10), (0, 1), (5, 5)])
def test_num_results_is_clamped(tool, asked, sent):
    with patch(GET, return_value=_response(200, ITEMS)) as get:
        tool.run(query="python", num_results=asked)

    assert get.call_args.kwargs["params"]["num"] == sent


def test_rate_limit_is_retried_then_reported(tool):
    with patch(GET, return_value=_response(429)) as get:
        result = tool.run(query="python")

    assert not result.success and "rate limit" in result.error
    assert get.call_count == 3


def test_forbidden_is_not_retried(tool):
    with patch(GET, return_value=_response(403)) as get:
        result = tool.run(query="python")

    assert not result.success and "forbidden" in result.error
    assert get.call_count == 1
    assert tool.has_valid_credentials is False


def test_bad_key_is_not_retried(tool):
    payload = {"error": {"message": "API key not valid. Please pass a valid API key."}}
    with patch(GET, return_value=_response(400, payload)) as get:
        result = tool.run(query="python")

    assert not result.success and "API key not valid" in result.error
    assert get.call_count == 1
    assert tool.has_valid_credentials is False


def test_timeout_then_success(tool):
    with patch(GET, side_effect=[requests.exceptions.Timeout(), _response(200, ITEMS)]) as get:
        result = tool.run(query="python")

    assert result.success and result.content["num_results"] == 3
    assert get.call_count == 2
    assert tool.network_error_count == 0  # reset after the success


def test_invalid_json_is_a_failure(tool):
    with patch(GET, return_value=_response(200, bad_json=True)):
        result = tool.run(query="python")

    assert not result.success and "Invalid JSON" in result.error
