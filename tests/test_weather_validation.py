"""A fresh WeatherTool with a key validates it and then calls the API (#74)."""
from unittest.mock import MagicMock, patch

from deepseek_wrapper.tools import WeatherTool

GET = "deepseek_wrapper.tools.weather.requests.get"

CURRENT = {
    "name": "Paris", "sys": {"country": "FR"},
    "weather": [{"description": "clear sky", "id": 800, "icon": "01d"}],
    "main": {"temp": 21.0, "feels_like": 20.0, "humidity": 40, "pressure": 1015},
    "wind": {"speed": 2.0, "deg": 180}, "clouds": {"all": 0}, "dt": 1_700_000_000,
}


def _response(status, payload=None):
    response = MagicMock(status_code=status, headers={})
    response.json.return_value = payload or {}
    return response


def _tool():
    return WeatherTool(api_key="a" * 32, use_cache=False, retry_attempts=0)


def test_fresh_tool_with_a_key_returns_real_weather():
    tool = _tool()
    with patch(GET, return_value=_response(200, CURRENT)) as get:
        result = tool.run(location="Paris")
    assert result.success
    assert str(result.content.get("temperature")).startswith("21.0")
    assert "error" not in result.content
    weather_calls = [c for c in get.call_args_list if c.args[0].endswith("/data/2.5/weather")]
    assert len(weather_calls) == 2  # one validation request, one weather request


def test_validation_is_not_repeated_within_the_ttl():
    tool = _tool()
    with patch(GET, return_value=_response(200, CURRENT)) as get:
        tool.run(location="Paris")
        tool.run(location="Paris")
    assert get.call_count == 3  # validation once, then one request per run


def test_rejected_key_is_marked_invalid():
    tool = WeatherTool(api_key="a" * 32, use_cache=True, retry_attempts=0)
    with patch(GET, return_value=_response(401)) as get:
        result = tool.run(location="Paris")
    assert not result.success
    assert result.error == "Invalid API key for weather service"
    assert tool.get_cache_stats()["size"] == 0
    assert tool.has_valid_api_key is False
    assert get.call_count == 1  # no weather request with a rejected key


def test_api_errors_are_failed_results_and_not_cached():
    import requests
    tool = WeatherTool(api_key="a" * 32, use_cache=True, retry_attempts=0)
    tool.has_valid_api_key = True
    tool.last_api_validation = 10**12  # validation already done
    with patch(GET, side_effect=requests.exceptions.ConnectionError("down")) as get:
        first = tool.run(location="X")
        second = tool.run(location="X")
    assert first.success is False and second.success is False
    assert get.call_count == 2  # the failure was not served from the cache (#76)


def _validated_tool():
    tool = WeatherTool(api_key="a" * 32, use_cache=False, retry_attempts=0)
    tool.has_valid_api_key = True
    tool.last_api_validation = 10**12
    return tool


def test_sunrise_and_sunset_use_the_city_time_zone():
    # Tokyo (UTC+9): sunrise 2025-12-11T21:40Z is 06:40 local, sunset 2025-12-12T07:30Z is 16:30.
    payload = dict(CURRENT, name="Tokyo", timezone=32400,
                   sys={"country": "JP", "sunrise": 1_765_489_200, "sunset": 1_765_524_600})
    with patch(GET, return_value=_response(200, payload)):
        result = _validated_tool().run(location="Tokyo")
    assert result.content["sunrise"] == "06:40"
    assert result.content["sunset"] == "16:30"


def test_forecast_days_follow_the_city_time_zone():
    # 2026-03-10T20:00Z and 2026-03-11T02:00Z are the same day (Mar 11) in Tokyo.
    slot = {"main": {"temp": 10, "temp_min": 10, "temp_max": 10, "humidity": 50},
            "weather": [{"description": "clear", "icon": "01d"}], "wind": {"speed": 1}, "clouds": {"all": 0}}
    payload = {"city": {"name": "Tokyo", "country": "JP", "timezone": 32400},
               "list": [dict(slot, dt=1_773_172_800), dict(slot, dt=1_773_194_400)]}
    with patch(GET, return_value=_response(200, payload)):
        result = _validated_tool().run(location="Tokyo", forecast_days=2)
    days = [d["date"] for d in result.content["forecast"]]
    assert days == ["2026-03-11"]
