from unittest.mock import MagicMock, patch

import requests

from deepseek_wrapper.tools import WeatherTool


def test_forecast_retries_after_a_timeout():
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"city": {"name": "Paris", "country": "FR"}, "list": []}

    with patch.object(WeatherTool, "_validate_api_key", lambda self: None):
        tool = WeatherTool(api_key="test", retry_delay=0)
    with patch("deepseek_wrapper.tools.weather.requests.get",
               side_effect=[requests.exceptions.Timeout(), ok]) as get:
        try:
            tool._get_forecast("Paris", 1, "metric")
        except UnboundLocalError as e:  # the retry path used to crash here
            raise AssertionError(f"retry path crashed: {e}")
        except Exception:
            pass  # an empty forecast may be rejected; only the retry matters here

    assert get.call_count == 2
