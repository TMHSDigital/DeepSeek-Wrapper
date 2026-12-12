"""Output of the date/time and weather tools and the answer extractor (#45)."""
import json
from unittest.mock import MagicMock, patch

import pytest

from deepseek_wrapper.tools import DateTimeTool, WeatherTool
from deepseek_wrapper.utils.response_processor import extract_final_answer, process_model_response


@pytest.mark.parametrize("fmt, keys", [
    ("iso", {"iso", "timezone"}),
    ("date_only", {"date"}),
    ("time_only", {"time"}),
    ("unix", {"unix_timestamp"}),
])
def test_date_time_formats(fmt, keys):
    result = DateTimeTool().run(timezone="Asia/Tokyo", format=fmt)
    assert result.success
    data = json.loads(result.content)
    assert keys & set(data), data


def test_date_time_uses_the_requested_timezone():
    data = json.loads(DateTimeTool().run(timezone="Asia/Tokyo", format="iso").content)
    assert data["iso"].endswith("+09:00")


def _weather_tool():
    tool = WeatherTool(api_key="test-key-0123456789", use_cache=False, retry_attempts=0)
    tool._test_api_key = lambda: True
    return tool


def test_weather_current_conditions_are_parsed():
    payload = {
        "name": "Paris", "sys": {"country": "FR"},
        "weather": [{"description": "light rain", "id": 500, "icon": "10d"}],
        "main": {"temp": 12.5, "feels_like": 11.0, "humidity": 80, "pressure": 1012},
        "wind": {"speed": 3.1, "deg": 90}, "clouds": {"all": 75}, "dt": 1_700_000_000,
    }
    response = MagicMock(status_code=200, headers={})
    response.json.return_value = payload
    with patch("deepseek_wrapper.tools.weather.requests.get", return_value=response) as get:
        result = _weather_tool().run(location="Paris")

    assert result.success
    data = result.content
    assert (data["location"], data["country"], data["description"]) == ("Paris", "FR", "Light rain")
    assert data["temperature"] == "12.5 °C"
    assert data["humidity"] == "80%"
    assert get.call_args.kwargs["params"]["units"] == "metric"


def test_weather_imperial_units():
    payload = {"name": "Austin", "sys": {}, "weather": [{}], "main": {"temp": 70}, "wind": {"speed": 5}, "dt": 1}
    response = MagicMock(status_code=200, headers={})
    response.json.return_value = payload
    with patch("deepseek_wrapper.tools.weather.requests.get", return_value=response):
        data = _weather_tool().run(location="Austin", units="imperial").content
    assert data["temperature"] == "70 °F"
    assert data["wind_speed"] == "5 mph"


def test_answer_extraction_is_off_by_default():
    text = "Step 1: think.\nAnswer: 42"
    assert process_model_response(text, "deepseek-flash") == text


def test_extract_final_answer_finds_the_answer_line():
    assert extract_final_answer("Let me think.\n\nAnswer: 42") == "42"


@pytest.mark.parametrize("text", [
    "is 1a " * 40_000,
    "= 2 apples " * 30_000,
    "this is " * 40_000,
], ids=["many-values", "many-results", "many-words"])
def test_answer_extraction_time_stays_linear(text):
    import time
    start = time.perf_counter()
    extract_final_answer(text)

    assert time.perf_counter() - start < 1.0


def test_answer_extraction_picks_the_last_result_on_a_line():
    text = "First we drive. The speed is 60 km. So the time is 2 hours."
    assert extract_final_answer(text) == "So the time is 2 hours."


@pytest.mark.parametrize("text", [
    "Here are the results:\n\n- a\n- b",
    "I share your enthusiasm for Python.\n\nHere is a full example you can run.",
    "You answered well.\n\nNext question.",
    "Henceforth we use tabs.\n\nDone.",
])
def test_marker_words_inside_other_words_are_not_labels(text):
    assert extract_final_answer(text) == text


def test_the_last_answer_label_wins():
    text = "Answer: maybe 3\n\nRechecking.\n\nFinal answer: 4"
    assert extract_final_answer(text) == "4"
