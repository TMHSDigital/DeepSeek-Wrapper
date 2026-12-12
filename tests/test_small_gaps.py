"""Smaller test gaps: email templates, tool-status labels, stream parsing, date/time defaults (#126)."""
import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import DateTimeTool, Tool
from deepseek_wrapper.tools.email_tool import EmailTool


# --- email templates and message headers -------------------------------------

@pytest.fixture
def templated(tmp_path, monkeypatch):
    (tmp_path / "welcome.txt").write_text("Hi {{name}}", encoding="utf-8")
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    return EmailTool(username="bot@example.com", password="pw", template_dir=str(tmp_path),
                     allowed_recipients="@example.com")


def _sent_message(tool, **kwargs):
    server = MagicMock()
    with patch("deepseek_wrapper.tools.email_tool.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value = server
        result = tool.run(**kwargs)
    return result, (server.send_message.call_args.args[0] if server.send_message.called else None)


def test_template_variables_are_filled_in(templated):
    result, msg = _sent_message(templated, action="send_template_email", template_name="welcome",
                                template_vars={"name": "Ann"}, to="a@example.com", subject="Hello")
    assert result.success
    assert msg.get_payload()[0].get_payload(decode=True).decode() == "Hi Ann"


def test_an_unknown_template_is_an_error_and_sends_nothing(templated):
    result, msg = _sent_message(templated, action="send_template_email", template_name="missing",
                                to="a@example.com", subject="Hello")
    assert not result.success and "missing" in result.error and msg is None


def test_templates_still_respect_the_recipient_allow_list(templated):
    result, msg = _sent_message(templated, action="send_template_email", template_name="welcome",
                                to="someone@elsewhere.test", subject="Hello")
    assert not result.success and msg is None


def test_get_template(templated):
    assert templated.run(action="get_template", template_name="welcome").content["template"] == "Hi {{name}}"
    assert not templated.run(action="get_template", template_name="nope").success


def test_unknown_action_is_an_error(templated):
    result = templated.run(action="delete_everything")
    assert not result.success and "Unknown action" in result.error


def test_html_body_is_sent_as_html(templated):
    _, msg = _sent_message(templated, action="send_email", to="a@example.com", subject="Hi",
                           body="<b>x</b>", is_html=True)
    assert msg.get_payload()[0].get_content_type() == "text/html"


# --- /api/tool-status labels and per-tool cache clearing ----------------------

class _Fake(Tool):
    name = "fake"

    def __init__(self, **status):
        super().__init__()
        self._extra = status

    def _run(self, x=0):
        return {"x": x}

    def get_status(self):
        return {**super().get_status(), **self._extra}


@pytest.fixture
def status_of(web_app, web_client):
    def get(tool):
        web_app.client._tool_registry.tools = {tool.name: tool}
        return web_client.get("/api/tool-status").json()["tools"][0]
    return get


@pytest.mark.parametrize("seconds, text", [(59, "59 seconds ago"), (60, "1 minutes ago"),
                                           (3599, "59 minutes ago"), (3600, "1 hours ago"),
                                           (86400, "1 days ago")])
def test_last_used_is_shown_relative(status_of, seconds, text):
    assert status_of(_Fake(last_used_seconds_ago=seconds))["last_used_relative"] == text


def test_valid_credentials_are_ready_and_unknown_tools_not_configured(status_of):
    assert status_of(_Fake(has_valid_credentials=True))["status"] == "ready"
    assert status_of(_Fake())["status"] == "not_configured"


def test_clearing_one_tools_cache(web_app, web_client):
    tool = _Fake()
    web_app.client._tool_registry.tools = {tool.name: tool}
    tool.run(x=1)
    assert len(tool.cache) == 1
    resp = web_client.post("/api/clear-caches?tool_name=fake", json={})
    assert resp.status_code == 200 and len(tool.cache) == 0


# --- stream parsing ------------------------------------------------------------

def _stream_client(monkeypatch, handler):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    client = DeepSeekClient()
    client._async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


async def _collect(gen):
    return [e async for e in gen]


@pytest.mark.asyncio
async def test_a_401_stream_raises_auth_error_after_one_request(monkeypatch):
    from deepseek_wrapper import DeepSeekAuthError
    calls = []
    client = _stream_client(monkeypatch, lambda r: calls.append(r) or httpx.Response(401, json={}))
    with pytest.raises(DeepSeekAuthError):
        await _collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_bad_lines_are_skipped_and_split_lines_are_joined(monkeypatch):
    good = json.dumps({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})

    async def body():
        yield b"data: {bad}\n\n"
        yield b'data: {"choices": []}\n\n'
        yield f"data: {good[:10]}".encode()
        yield f"{good[10:]}\n\ndata: [DONE]\n\n".encode()

    client = _stream_client(monkeypatch, lambda r: httpx.Response(200, content=body()))
    events = await _collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))
    assert [e["text"] for e in events if e["type"] == "content"] == ["ok"]


@pytest.mark.asyncio
async def test_a_read_timeout_is_retried(monkeypatch, no_sleep):
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("slow")
        good = json.dumps({"choices": [{"delta": {"content": "late"}, "finish_reason": "stop"}]})
        return httpx.Response(200, text=f"data: {good}\n\ndata: [DONE]\n\n")

    client = _stream_client(monkeypatch, handler)
    events = await _collect(client.async_chat_completion_stream_events([{"role": "user", "content": "hi"}]))
    assert len(attempts) == 2 and [e["text"] for e in events if e["type"] == "content"] == ["late"]


# --- date/time defaults ---------------------------------------------------------

def test_date_time_defaults():
    result = DateTimeTool().run()
    assert result.success
    data = json.loads(result.content)
    assert {"iso", "date", "time", "timezone", "utc"} <= set(data["current_datetime"])
    assert data["current_datetime"]["timezone"] != "local"
    assert "day_and_date" in data["formatted"]


def test_realtime_info_is_json():
    from deepseek_wrapper import get_realtime_info
    data = json.loads(get_realtime_info())
    assert len(data) >= 2
