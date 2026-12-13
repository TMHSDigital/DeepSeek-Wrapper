"""Weather tool forecast path: parsing, location forms and retries (#45)."""
import datetime
from unittest.mock import MagicMock, patch

import pytest
import requests

from deepseek_wrapper.tools import WeatherTool

GET = "deepseek_wrapper.tools.weather.requests.get"


def _tool(**kwargs):
    with patch.object(WeatherTool, "_validate_api_key", lambda self: None):
        tool = WeatherTool(api_key="test-key", use_cache=False, retry_delay=0, **kwargs)
    tool._test_api_key = lambda: True
    return tool


def _response(status, payload=None):
    response = MagicMock(status_code=status, headers={})
    response.json.return_value = payload or {}
    return response


def _slot(day, hour, temp, description, humidity=50, wind=2.0):
    dt = int(datetime.datetime(2026, 3, day, hour).timestamp())
    return {
        "dt": dt,
        "main": {"temp": temp, "temp_min": temp, "temp_max": temp, "humidity": humidity},
        "weather": [{"description": description, "icon": "01d"}],
        "wind": {"speed": wind},
        "clouds": {"all": 10},
    }


FORECAST = {
    "city": {"name": "Paris", "country": "FR"},
    "list": [
        _slot(2, 9, 5.0, "clear sky", humidity=40, wind=1.0),
        _slot(2, 12, 9.0, "clear sky", humidity=60, wind=3.0),
        _slot(2, 15, 7.0, "light rain"),
        _slot(3, 9, 4.0, "overcast clouds"),
        _slot(3, 12, 8.0, "overcast clouds"),
    ],
}


def test_forecast_groups_slots_by_day():
    with patch(GET, return_value=_response(200, FORECAST)):
        data = _tool().run(location="Paris", forecast_days=2).content

    assert data["success"] is True
    assert (data["location"], data["country"], data["forecast_days"]) == ("Paris", "FR", 2)
    first, second = data["forecast"]
    assert first["date"] == "2026-03-02"
    assert first["day_name"] == "Monday"
    assert (first["min_temp"], first["max_temp"]) == ("5.0 °C", "9.0 °C")
    assert first["description"] == "Clear sky"
    assert len(first["details"]) == 3
    assert second["description"] == "Overcast clouds"


def test_forecast_returns_only_the_requested_days():
    with patch(GET, return_value=_response(200, FORECAST)):
        data = _tool().run(location="Paris", forecast_days=1).content

    assert [d["date"] for d in data["forecast"]] == ["2026-03-02"]


def test_forecast_uses_imperial_labels():
    with patch(GET, return_value=_response(200, FORECAST)) as get:
        data = _tool().run(location="Paris", forecast_days=1, units="imperial").content

    assert data["forecast"][0]["max_temp"] == "9.0 °F"
    assert data["forecast"][0]["wind"].endswith("mph")
    assert get.call_args.kwargs["params"]["units"] == "imperial"


@pytest.mark.parametrize("location, expected", [
    ("48.85,2.35", {"lat": "48.85", "lon": "2.35"}),
    ("94103", {"zip": "94103,US"}),
    ("10115,DE", {"zip": "10115,DE"}),
    ("Paris,FR", {"q": "Paris,FR"}),
    ("Paris", {"q": "Paris"}),
])
def test_forecast_location_forms(location, expected):
    with patch(GET, return_value=_response(200, FORECAST)) as get:
        _tool()._get_forecast(location, 1, "metric")

    params = get.call_args.kwargs["params"]
    assert expected.items() <= params.items()


def test_forecast_unknown_location_is_not_retried():
    with patch(GET, return_value=_response(404)) as get:
        with pytest.raises(Exception, match="not found"):
            _tool()._get_forecast("Nowhere", 1, "metric")
    assert get.call_count == 1


def test_forecast_rejected_key_is_not_retried():
    tool = _tool()
    with patch(GET, return_value=_response(401)) as get:
        with pytest.raises(Exception, match="Invalid API key"):
            tool._get_forecast("Paris", 1, "metric")
    assert get.call_count == 1
    assert tool.has_valid_api_key is False


def test_forecast_rate_limit_is_retried_then_reported():
    with patch(GET, return_value=_response(429)) as get:
        with pytest.raises(Exception, match="Rate limit"):
            _tool(retry_attempts=2)._get_forecast("Paris", 1, "metric")
    assert get.call_count == 3


def test_forecast_recovers_after_a_server_error():
    with patch(GET, side_effect=[_response(500, {"message": "busy"}), _response(200, FORECAST)]) as get:
        data = _tool(retry_attempts=1)._get_forecast("Paris", 1, "metric")
    assert get.call_count == 2
    assert data["success"] is True


def test_forecast_connection_errors_are_reported_after_retries():
    tool = _tool(retry_attempts=1)
    with patch(GET, side_effect=requests.exceptions.ConnectionError()) as get:
        with pytest.raises(Exception, match="Connection error"):
            tool._get_forecast("Paris", 1, "metric")
    assert get.call_count == 2
    assert tool.network_error_count == 2
