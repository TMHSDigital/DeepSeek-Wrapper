from unittest.mock import MagicMock, patch

import pytest

from deepseek_wrapper.tools import EmailTool, WeatherTool


@pytest.fixture
def email(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    return EmailTool(username="bot@example.com", password="pw", template_dir=str(tmp_path),
                     allowed_recipients="@example.com")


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
    assert not result.success
    assert "Invalid email address" in result.error


def test_email_without_credentials_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("EMAIL_USERNAME", raising=False)
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    tool = EmailTool(template_dir=str(tmp_path))

    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = tool.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    smtp.assert_not_called()
    assert not result.success
    assert "credentials not configured" in result.error


def test_email_sends_through_smtp_when_not_dry_run(email, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    server = MagicMock()
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value = server
        result = email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    assert result.content["status"] == "success"
    assert smtp.call_args.kwargs["timeout"] == 30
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


@pytest.mark.parametrize("status, message", [(401, "Invalid API key"), (404, "not found"), (429, "Rate limit")])
def test_weather_maps_http_errors(status, message):
    response = MagicMock(status_code=status)
    response.json.return_value = {"message": "x"}
    with patch.object(WeatherTool, "_validate_api_key", lambda self: None):
        tool = WeatherTool(api_key="test", retry_delay=0, retry_attempts=0)
    with patch("deepseek_wrapper.tools.weather.requests.get", return_value=response):
        with pytest.raises(Exception, match=message):
            tool._get_forecast("Paris", 1, "metric")


def test_date_time_is_not_cached():
    from unittest.mock import patch

    from deepseek_wrapper.tools import DateTimeTool

    tool = DateTimeTool()
    assert tool.use_cache is False
    with patch.object(DateTimeTool, "_run", side_effect=["first", "second"]):
        assert tool.run(timezone="UTC").content == "first"
        assert tool.run(timezone="UTC").content == "second"


def test_email_send_failure_is_reported_as_failure(email, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP", side_effect=OSError("unreachable")):
        result = email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    assert not result.success
    assert "unreachable" in result.error


def test_wolfram_without_app_id_is_a_failure(monkeypatch):
    from deepseek_wrapper.tools import WolframAlphaTool

    monkeypatch.delenv("WOLFRAM_ALPHA_APP_ID", raising=False)
    with patch("deepseek_wrapper.tools.wolfram_alpha.requests.get") as get:
        result = WolframAlphaTool(use_cache=False).run(query="2+2")
    assert not result.success
    assert "WOLFRAM_ALPHA_APP_ID" in result.error
    get.assert_not_called()


def test_wolfram_api_error_is_a_failure():
    from deepseek_wrapper.tools import WolframAlphaTool

    response = MagicMock(status_code=500)
    with patch("deepseek_wrapper.tools.wolfram_alpha.requests.get", return_value=response):
        result = WolframAlphaTool(app_id="test-app", use_cache=False).run(query="2+2")
    assert not result.success
    assert "500" in result.error


def test_wolfram_parses_pods():
    from deepseek_wrapper.tools import WolframAlphaTool

    xml = (b'<queryresult success="true" error="false"><pod title="Result"><subpod title="">'
           b'<plaintext>4</plaintext></subpod></pod></queryresult>')
    response = MagicMock(status_code=200, content=xml)
    with patch("deepseek_wrapper.tools.wolfram_alpha.requests.get", return_value=response):
        result = WolframAlphaTool(app_id="test-app", use_cache=False).run(query="2+2")
    assert result.success
    assert result.content["texts"] == ["Result: 4"]


def test_date_time_unknown_timezone_is_a_failure():
    from deepseek_wrapper.tools import DateTimeTool

    result = DateTimeTool().run(timezone="Mars/Olympus")
    assert not result.success
    assert "Unknown timezone" in result.error


def _send(tool, to):
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = tool.run(action="send_email", to=to, subject="Hi", body="Hello")
    return result, smtp


def test_email_goes_only_to_the_own_address_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    monkeypatch.delenv("EMAIL_ALLOWED_RECIPIENTS", raising=False)
    tool = EmailTool(username="me@example.com", password="pw", template_dir=str(tmp_path))

    assert _send(tool, "me@example.com")[0].success
    result, smtp = _send(tool, "someone@elsewhere.test")
    assert not result.success
    assert "Recipient not allowed" in result.error
    smtp.assert_not_called()


def test_any_disallowed_recipient_blocks_the_whole_message(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    tool = EmailTool(username="me@example.com", password="pw", template_dir=str(tmp_path))
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = tool.run(action="send_email", to="me@example.com", bcc="other@elsewhere.test",
                          subject="Hi", body="Hello")
    assert not result.success
    smtp.assert_not_called()


def test_allowed_recipients_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    monkeypatch.setenv("EMAIL_ALLOWED_RECIPIENTS", "team@corp.test, @partner.test")
    tool = EmailTool(username="me@example.com", password="pw", template_dir=str(tmp_path))

    assert _send(tool, "Team@Corp.test")[0].success
    assert _send(tool, "anyone@partner.test")[0].success
    assert not _send(tool, "me@example.com")[0].success  # an explicit list replaces the default
    assert not _send(tool, "x@corp.test")[0].success


def test_identical_emails_are_each_sent(email, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    server = MagicMock()
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value = server
        for _ in range(2):
            result = email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")
            assert result.success

    assert server.send_message.call_count == 2
    assert email.sent_count == 2


@pytest.mark.parametrize("value", ["True", "TRUE", "1", "yes", " on ", "", "ture", "true  # comment"])
def test_email_dry_run_values(email, monkeypatch, value):
    monkeypatch.setenv("EMAIL_DRY_RUN", value)
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        result = email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")

    assert result.success and "[DRY RUN]" in result.content["message"]
    smtp.assert_not_called()


def test_email_daily_limit_resets_on_a_new_day(email, monkeypatch):
    import datetime
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    email.rate_limit = 1
    email.sent_count = 1
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP"):
        assert not email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello").success
        email.sent_date = datetime.date.today() - datetime.timedelta(days=1)
        assert email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello").success
    assert email.sent_count == 1


def test_email_bcc_recipients_are_in_the_envelope_not_the_headers(email, monkeypatch):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    server = MagicMock()
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value = server
        result = email.run(action="send_email", to="a@example.com", cc="c@example.com",
                           bcc="b@example.com", subject="Hi", body="Hello")

    assert result.content["status"] == "success"
    msg = server.send_message.call_args.args[0]
    envelope = server.send_message.call_args.kwargs["to_addrs"]
    assert set(envelope) == {"a@example.com", "c@example.com", "b@example.com"}
    assert msg["Bcc"] is None
    assert msg["To"] == "a@example.com" and msg["Cc"] == "c@example.com"


@pytest.mark.parametrize("value", ["false", "FALSE", "0", "no", " off "])
def test_email_sends_only_when_dry_run_is_explicitly_off(email, monkeypatch, value):
    monkeypatch.setenv("EMAIL_DRY_RUN", value)
    from deepseek_wrapper.tools.email_tool import is_dry_run
    assert is_dry_run() is False


def test_email_dry_run_is_the_default(monkeypatch):
    monkeypatch.delenv("EMAIL_DRY_RUN", raising=False)
    from deepseek_wrapper.tools.email_tool import is_dry_run
    assert is_dry_run() is True


def test_port_465_uses_implicit_tls(monkeypatch, tmp_path):
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    tool = EmailTool(username="bot@example.com", password="pw", smtp_port=465, template_dir=str(tmp_path),
                     allowed_recipients="@example.com")
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP_SSL") as ssl_smtp, \
            patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as plain:
        server = ssl_smtp.return_value.__enter__.return_value
        result = tool.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")
    assert result.content["status"] == "success"
    plain.assert_not_called()
    server.starttls.assert_not_called()


def test_save_draft_is_no_longer_offered():
    assert "save_draft" not in EmailTool.parameters["action"]["enum"]


def test_tool_failures_keep_addresses_and_places_out_of_the_log(email, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    result = email.run(action="send_email", to="stranger@elsewhere.test", subject="Hi", body="Hello")
    assert not result.success and "stranger@elsewhere.test" in result.error  # the model still sees why
    assert "stranger@elsewhere.test" not in caplog.text


def test_smtp_errors_are_logged_without_recipients(email, monkeypatch, caplog):
    import logging
    import smtplib
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value.send_message.side_effect = smtplib.SMTPRecipientsRefused(
            {"a@example.com": (550, b"no such user")})
        email.run(action="send_email", to="a@example.com", subject="Hi", body="Hello")
    assert "a@example.com" not in caplog.text
