"""Current-weather error handling and key validation in the weather and web search tools (#102)."""
from unittest.mock import MagicMock, patch

import pytest
import requests

from deepseek_wrapper.tools import WeatherTool, WebSearchTool

WEATHER_GET = "deepseek_wrapper.tools.weather.requests.get"
SEARCH_GET = "deepseek_wrapper.tools.web_search.requests.get"

CURRENT = {
    "name": "Paris", "sys": {"country": "FR"},
    "weather": [{"description": "clear sky", "id": 800, "icon": "01d"}],
    "main": {"temp": 21.0, "feels_like": 20.0, "humidity": 40, "pressure": 1015},
    "wind": {"speed": 2.0, "deg": 180}, "clouds": {"all": 0}, "dt": 1_700_000_000,
}


def response(status, payload=None, text=""):
    r = MagicMock(status_code=status, headers={}, text=text)
    if isinstance(payload, Exception):
        r.json.side_effect = payload
    else:
        r.json.return_value = payload or {}
    return r


def weather(retries=2):
    tool = WeatherTool(api_key="a" * 32, use_cache=False, retry_attempts=retries, retry_delay=0)
    tool.has_valid_api_key = True
    tool.last_api_validation = 10**12
    return tool


# --- weather: _get_current_weather -------------------------------------------

def test_current_weather_401_marks_the_key_invalid_without_retrying(no_sleep):
    tool = weather()
    with patch(WEATHER_GET, return_value=response(401)) as get:
        with pytest.raises(Exception, match="Invalid API key"):
            tool._get_current_weather("Paris", "metric")
    assert get.call_count == 1 and tool.has_valid_api_key is False


def test_current_weather_404_is_not_retried(no_sleep):
    with patch(WEATHER_GET, return_value=response(404)) as get:
        with pytest.raises(Exception, match="Location 'Nowhere' not found"):
            weather()._get_current_weather("Nowhere", "metric")
    assert get.call_count == 1


def test_current_weather_429_is_retried_then_succeeds(no_sleep):
    with patch(WEATHER_GET, side_effect=[response(429), response(200, CURRENT)]) as get:
        data = weather()._get_current_weather("Paris", "metric")
    assert get.call_count == 2 and data["location"] == "Paris"


def test_current_weather_429_gives_up_after_the_retries(no_sleep):
    with patch(WEATHER_GET, return_value=response(429)) as get:
        with pytest.raises(Exception, match="Rate limit"):
            weather(retries=2)._get_current_weather("Paris", "metric")
    assert get.call_count == 3


def test_current_weather_500_is_retried_then_succeeds(no_sleep):
    with patch(WEATHER_GET, side_effect=[response(500, ValueError("no json"), text="oops"),
                                         response(200, CURRENT)]) as get:
        data = weather()._get_current_weather("Paris", "metric")
    assert get.call_count == 2 and data["location"] == "Paris"


def test_current_weather_timeouts_are_retried_then_reported(no_sleep):
    with patch(WEATHER_GET, side_effect=requests.exceptions.Timeout()) as get:
        with pytest.raises(Exception, match="timed out after multiple attempts"):
            weather(retries=2)._get_current_weather("Paris", "metric")
    assert get.call_count == 3


def test_current_weather_connection_error_then_success(no_sleep):
    with patch(WEATHER_GET, side_effect=[requests.exceptions.ConnectionError(), response(200, CURRENT)]):
        assert weather()._get_current_weather("Paris", "metric")["location"] == "Paris"


@pytest.mark.parametrize("location, expected", [
    ("48.85,2.35", {"lat": "48.85", "lon": "2.35"}),
    ("94103", {"zip": "94103,US"}),
    ("Paris", {"q": "Paris"}),
])
def test_current_weather_location_forms(location, expected):
    with patch(WEATHER_GET, return_value=response(200, CURRENT)) as get:
        weather()._get_current_weather(location, "metric")
    assert expected.items() <= get.call_args.kwargs["params"].items()


# --- weather: _test_api_key ---------------------------------------------------

def fresh_weather():
    return WeatherTool(api_key="a" * 32, use_cache=False)


@pytest.mark.parametrize("status, valid", [(200, True), (401, False), (500, True)])
def test_weather_key_check(status, valid):
    tool = fresh_weather()
    with patch(WEATHER_GET, return_value=response(status)):
        assert tool._test_api_key() is valid


def test_weather_key_check_keeps_the_previous_answer_on_network_errors():
    tool = fresh_weather()
    with patch(WEATHER_GET, side_effect=requests.exceptions.ConnectionError()):
        assert tool._test_api_key() is True  # provisionally valid until the API says otherwise


def test_weather_key_check_is_cached_within_the_ttl():
    tool = fresh_weather()
    with patch(WEATHER_GET, return_value=response(200)) as get:
        tool._test_api_key()
        tool._test_api_key()
    assert get.call_count == 1


# --- web search: _test_api_key ------------------------------------------------

def search_tool(monkeypatch, retries=0):
    monkeypatch.delenv("SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("SEARCH_ENGINE_ID", raising=False)
    return WebSearchTool(api_key="AIza-test-key-0000", search_engine_id="engine",
                         use_cache=False, retry_attempts=retries, retry_delay=0)


@pytest.mark.parametrize("status, payload, valid", [
    (200, {}, True),
    (400, {"error": {"message": "API key not valid"}}, False),
])
def test_search_key_check(monkeypatch, status, payload, valid):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials = True
    with patch(SEARCH_GET, return_value=response(status, payload)):
        assert tool._test_api_key() is valid


def test_search_key_check_keeps_state_for_other_400_errors(monkeypatch):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials = True
    with patch(SEARCH_GET, return_value=response(400, {"error": {"message": "Invalid value"}})):
        assert tool._test_api_key() is True


def test_search_key_check_keeps_state_on_network_errors(monkeypatch):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials = True
    with patch(SEARCH_GET, side_effect=requests.exceptions.ConnectionError()):
        assert tool._test_api_key() is True


def test_first_search_validates_once(monkeypatch, no_sleep):
    tool = search_tool(monkeypatch)
    results = {"items": [{"title": "t", "link": "https://example.com", "snippet": "s"}]}
    with patch(SEARCH_GET, return_value=response(200, results)) as get:
        tool.run(query="python")
        tool.run(query="rust")
    validations = [c for c in get.call_args_list if c.kwargs["params"].get("q") == "test"]
    assert len(validations) == 1


def test_search_503_is_retried_then_reported(monkeypatch, no_sleep):
    tool = search_tool(monkeypatch, retries=2)
    tool.has_valid_credentials, tool.last_api_validation = True, 10**12
    with patch(SEARCH_GET, return_value=response(503, {"error": {"message": "backend down"}})) as get:
        result = tool.run(query="python")
    assert not result.success and get.call_count == 3
    assert "503" in result.error


def test_search_timeouts_are_reported(monkeypatch, no_sleep):
    tool = search_tool(monkeypatch, retries=1)
    tool.has_valid_credentials, tool.last_api_validation = True, 10**12
    with patch(SEARCH_GET, side_effect=requests.exceptions.Timeout()):
        result = tool.run(query="python")
    assert not result.success and "timed out" in result.error


QUOTA = {"error": {"code": 403, "message": "Quota exceeded for quota metric 'Queries'",
                   "errors": [{"reason": "dailyLimitExceeded"}]}}


def test_a_quota_403_keeps_the_key_valid(monkeypatch):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials = True
    with patch(SEARCH_GET, return_value=response(403, QUOTA)):
        assert tool._test_api_key() is True


def test_a_quota_403_during_search_says_quota(monkeypatch, no_sleep):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials, tool.last_api_validation = True, 10**12
    with patch(SEARCH_GET, return_value=response(403, QUOTA)):
        result = tool.run(query="python")
    assert not result.success and "quota" in result.error.lower()
    assert tool.has_valid_credentials is True


def test_other_403s_still_mark_the_key_invalid(monkeypatch):
    tool = search_tool(monkeypatch)
    tool.has_valid_credentials = True
    with patch(SEARCH_GET, return_value=response(403, {"error": {"message": "API key not allowed",
                                                                  "errors": [{"reason": "forbidden"}]}})):
        assert tool._test_api_key() is False
