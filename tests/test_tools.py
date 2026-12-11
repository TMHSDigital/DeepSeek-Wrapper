from unittest.mock import MagicMock, patch

import pytest

from deepseek_wrapper.tools import EmailTool, WeatherTool


@pytest.fixture
def email(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    return EmailTool(username="bot@example.com", password="pw", template_dir=str(tmp_path))


def test_email_dry_run_sends_nothing(email):
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = email.run(action="send_email", to="a@example.com, b@example.com", subject="Hi", body="Hello")

    smtp.assert_not_called()
    assert result.success
    assert result.content["status"] == "success"
    assert "[DRY RUN]" in result.content["message"]
    assert result.content["recipients"] == ["a@example.com", "b@example.com"]


@pytest.mark.parametrize("to", ["not-an-address", "a@example.com, b@", "a@example"])
def test_email_rejects_invalid_recipients(email, to):
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = email.run(action="send_email", to=to, subject="Hi", body="Hello")

    smtp.assert_not_called()
    assert result.content["status"] == "error"
    assert "Invalid email address" in result.content["message"]


def test_email_without_credentials_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("EMAIL_USERNAME", raising=False)
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    tool = EmailTool(template_dir=str(tmp_path))

    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = tool.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    smtp.assert_not_called()
    assert "credentials not configured" in result.content["message"]


def test_email_sends_through_smtp_when_not_dry_run(email, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    server = MagicMock()
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value = server
        result = email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    assert result.content["status"] == "success"
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("bot@example.com", "pw")
    server.send_message.assert_called_once()


@pytest.mark.parametrize("forecast_days", [0, 2])
def test_weather_without_key_makes_no_request(monkeypatch, forecast_days):
    monkeypatch.delenv("OPENWEATHERMAP_API_KEY", raising=False)
    tool = WeatherTool()

    with patch("deepseek_wrapper.tools.weather.requests.get") as get:
        result = tool.run(location="Paris", forecast_days=forecast_days)

    get.assert_not_called()
    assert not result.success
    assert result.error == "No OpenWeatherMap API key configured"
    assert tool.get_cache_stats()["size"] == 0


def test_weather_rejected_key_returns_uncached_error():
    tool = WeatherTool(api_key="test")
    response = MagicMock(status_code=401)

    with patch(
        "deepseek_wrapper.tools.weather.requests.get", return_value=response
    ) as get:
        result = tool.run(location="Paris")

    get.assert_called_once()
    assert not result.success
    assert result.error == "Invalid API key for weather service"
    assert tool.get_cache_stats()["size"] == 0


def test_weather_checks_configured_key_on_first_run():
    tool = WeatherTool(api_key="test")
    response = MagicMock(status_code=200)
    response.json.return_value = {"name": "Paris", "main": {"temp": 12}}

    with patch(
        "deepseek_wrapper.tools.weather.requests.get", return_value=response
    ) as get:
        result = tool.run(location="Paris")
        cached = tool.run(location="Paris")

    assert [call.kwargs["params"]["q"] for call in get.call_args_list] == [
        "London",
        "Paris",
    ]
    assert result.success
    assert result.content["location"] == "Paris"
    assert result.content["temperature"] == "12 °C"
    assert cached is result


@pytest.mark.parametrize(
    "status, message",
    [(401, "Invalid API key"), (404, "not found"), (429, "Rate limit")],
)
def test_weather_maps_http_errors(status, message):
    tool = WeatherTool(api_key="test", retry_delay=0, retry_attempts=0)
    validation = MagicMock(status_code=200)
    response = MagicMock(status_code=status)
    response.json.return_value = {"message": "x"}

    with patch(
        "deepseek_wrapper.tools.weather.requests.get",
        side_effect=[validation, response],
    ) as get:
        result = tool.run(location="Paris", forecast_days=1)

    assert get.call_count == 2
    assert not result.success
    assert message in result.error
    assert tool.get_cache_stats()["size"] == 0
