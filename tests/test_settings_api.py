"""The server side of the Settings page: the DeepSeek key, the tools, replies and automatic deletion."""
import json
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from deepseek_wrapper.client import DeepSeekClient
from deepseek_wrapper.config import DeepSeekConfig
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError

KEY = "sk-made-up-0123456789"


@pytest.fixture(autouse=True)
def _keep_env(monkeypatch):
    """Saving copies values into os.environ; undo that after each test."""
    before = dict(os.environ)
    for name in list(os.environ):
        if name.startswith(("EMAIL_", "SEARCH_", "OPENWEATHERMAP_", "WOLFRAM_")):
            del os.environ[name]
    os.environ["EMAIL_DRY_RUN"] = "true"
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.fixture
def deepseek(web_app, monkeypatch):
    """A stand-in for DeepSeek that knows some keys; ``asked`` lists the keys it was asked about."""
    fake = SimpleNamespace(good={"test-key", KEY}, asked=[], down=False,
                           balance={"balance_infos": [{"currency": "USD", "total_balance": "1011.024"}]})

    def fetch(self):
        fake.asked.append(self.config.api_key)
        if fake.down:
            raise DeepSeekAPIError("no route to " + self.config.api_key)
        if self.config.api_key not in fake.good:
            raise DeepSeekAuthError("wrong key " + self.config.api_key, status_code=401)
        return ["deepseek-flash", "deepseek-v4-pro"]

    monkeypatch.setattr(DeepSeekClient, "_fetch_models", fetch)
    monkeypatch.setattr(DeepSeekClient, "account_balance", lambda self: fake.balance)
    monkeypatch.setattr(web_app, "client", DeepSeekClient(DeepSeekConfig(api_key="test-key")))
    return fake


@pytest.fixture
def service(monkeypatch):
    """Answers the tools' requests with ``status`` and ``body``."""
    fake = SimpleNamespace(status=200, body=b"<queryresult success='true' error='false'/>", asked=[], error=None)

    def get(url, params=None, **kwargs):
        fake.asked.append((url, params))
        assert kwargs["allow_redirects"] is False
        if fake.error:
            raise fake.error
        return SimpleNamespace(status_code=fake.status, content=fake.body, text=fake.body.decode(),
                               json=lambda: json.loads(fake.body))

    monkeypatch.setattr("deepseek_wrapper.tools.base.requests.get", get)
    return fake


def env_text(web_app):
    path = Path(web_app.ENV_FILE)
    return path.read_text(encoding="utf-8") if path.exists() else ""


# The DeepSeek key

def test_a_new_key_is_tested_and_then_used(web_app, local_client, deepseek):
    body = local_client.post("/api/deepseek-key", json={"api_key": f" {KEY} "}).json()
    assert body["key"]["state"] == "works" and body["key"]["balance"] == "1,011.02 USD"
    assert deepseek.asked == [KEY]
    assert web_app.client.config.api_key == KEY and KEY in env_text(web_app)


@pytest.mark.parametrize("down, status, words", [(False, 400, "refused"), (True, 502, "could not be asked")])
def test_a_key_that_fails_the_test_leaves_the_old_one(web_app, local_client, deepseek, caplog, down, status, words):
    caplog.set_level(logging.DEBUG)
    before, deepseek.down = web_app.client, down
    resp = local_client.post("/api/deepseek-key", json={"api_key": "sk-wrong-9876543210"})
    assert resp.status_code == status
    assert words in resp.json()["error"] and "still in use" in resp.json()["error"]
    assert web_app.client is before and os.environ["DEEPSEEK_API_KEY"] == "test-key"
    assert env_text(web_app) == ""
    assert "9876543210" not in resp.text + caplog.text and "3210" not in caplog.text


def test_the_old_key_stays_when_the_new_one_cannot_be_stored(web_app, local_client, deepseek, monkeypatch):
    def full(*args):
        raise OSError("disk full")

    before = web_app.client
    monkeypatch.setattr(web_app, "write_file_atomically", full)
    assert local_client.post("/api/deepseek-key", json={"api_key": KEY}).status_code == 409
    assert web_app.client is before and os.environ["DEEPSEEK_API_KEY"] == "test-key"


def test_a_key_from_the_environment_is_changed_there(web_app, local_client, deepseek, monkeypatch):
    monkeypatch.setattr(web_app, "SET_OUTSIDE", frozenset({"DEEPSEEK_API_KEY"}))
    resp = local_client.post("/api/deepseek-key", json={"api_key": KEY})
    assert resp.status_code == 409 and "where the app is started" in resp.json()["error"]
    assert deepseek.asked == []
    assert local_client.get("/api/settings").json()["key"]["source"] == "outside"


def test_deepseek_is_only_asked_when_the_user_asks(web_app, local_client, deepseek):
    local_client.get("/api/settings")
    assert deepseek.asked == []
    assert local_client.post("/api/deepseek-key/check", json={}).json()["key"]["balance"] == "1,011.02 USD"
    assert deepseek.asked == ["test-key"]

    deepseek.good.clear()
    key = local_client.post("/api/deepseek-key/check", json={}).json()["key"]
    assert key["state"] == "refused" and not key["balance"]


@pytest.mark.parametrize("balance", [None, {"balance_infos": []}, {"balance_infos": [{"currency": "USD"}]},
                                     {"balance_infos": [None]}])
def test_an_odd_balance_does_not_make_the_key_look_wrong(local_client, deepseek, balance):
    deepseek.balance = balance
    key = local_client.post("/api/deepseek-key/check", json={}).json()["key"]
    assert key["state"] == "works" and key["balance"] is None


def test_the_check_costs_nothing(real_model_fetch):
    """Only GET /models and GET /user/balance, which are not model calls."""
    import httpx

    from deepseek_wrapper.web import ask_about_key
    seen = []

    def answer(request):
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}]})
        return httpx.Response(200, json={"balance_infos": [{"currency": "CNY", "total_balance": "5"}]})

    client = DeepSeekClient(DeepSeekConfig(api_key="k", base_url="https://api.example/v1"))
    client._client = httpx.Client(transport=httpx.MockTransport(answer))
    assert ask_about_key(client)["balance"] == "5.00 CNY"
    assert seen == [("GET", "/v1/models"), ("GET", "/user/balance")]


# Tools

def test_save_and_test_stores_the_key_and_says_that_it_works(web_app, local_client, service):
    tool = local_client.post("/api/tools/weather", json={"OPENWEATHERMAP_API_KEY": "made-up-key"}).json()["tool"]
    assert tool["state"] == "works" and tool["fields"] == {"OPENWEATHERMAP_API_KEY": True}
    assert [params["appid"] for _, params in service.asked] == ["made-up-key"]
    assert "made-up-key" in env_text(web_app)
    assert web_app.client._tool_registry.get_tool("weather").api_key == "made-up-key"
    assert local_client.get("/api/settings").json()["tools"]["weather"]["state"] == "works"


@pytest.mark.parametrize("kind, values, status, body, state", [
    ("weather", {"OPENWEATHERMAP_API_KEY": "k-made-up"}, 401, b"{}", "refused"),
    ("weather", {"OPENWEATHERMAP_API_KEY": "k-made-up"}, 500, b"{}", "unchecked"),
    ("web_search", {"SEARCH_API_KEY": "k-made-up", "SEARCH_ENGINE_ID": "e"}, 200, b"{}", "works"),
    ("web_search", {"SEARCH_API_KEY": "k-made-up", "SEARCH_ENGINE_ID": "e"}, 400, b"{}", "refused"),
    ("web_search", {"SEARCH_API_KEY": "k-made-up", "SEARCH_ENGINE_ID": "e"}, 429, b"{}", "unchecked"),
    ("wolfram_alpha", {"WOLFRAM_ALPHA_APP_ID": "k-made-up"}, 200, b"<queryresult error='false'/>", "works"),
    ("wolfram_alpha", {"WOLFRAM_ALPHA_APP_ID": "k-made-up"}, 200, b"<queryresult error='true'/>", "refused"),
    ("wolfram_alpha", {"WOLFRAM_ALPHA_APP_ID": "k-made-up"}, 403, b"no", "refused"),
    ("wolfram_alpha", {"WOLFRAM_ALPHA_APP_ID": "k-made-up"}, 200, b"<html/>", "unchecked"),
])
def test_what_each_service_says_is_shown(local_client, service, caplog, kind, values, status, body, state):
    caplog.set_level(logging.DEBUG)
    service.status, service.body = status, body
    resp = local_client.post(f"/api/tools/{kind}", json=values)
    tool = resp.json()["tool"]
    assert tool["state"] == state and bool(tool["message"]) is (state != "works")
    assert "k-made-up" not in resp.text + caplog.text


def test_a_service_that_cannot_be_reached_is_not_called_a_wrong_key(local_client, service, caplog):
    import requests
    service.error = requests.ConnectionError("https://api.example/?appid=k-made-up")
    resp = local_client.post("/api/tools/weather", json={"OPENWEATHERMAP_API_KEY": "k-made-up"})
    assert resp.json()["tool"]["state"] == "unchecked" and "could not be reached" in resp.json()["tool"]["message"]
    assert "k-made-up" not in resp.text + caplog.text


def test_removing_a_tool_takes_its_key_out_everywhere(web_app, local_client, service):
    Path(web_app.ENV_FILE).write_text("# mine\nOTHER=1\n\nexport OPENWEATHERMAP_API_KEY='a\nb'\nLAST=2", encoding="utf-8")
    local_client.post("/api/tools/weather", json={"OPENWEATHERMAP_API_KEY": "made-up"})
    assert local_client.delete("/api/tools/weather").json()["tool"]["state"] == "off"
    assert "OPENWEATHERMAP_API_KEY" not in os.environ
    assert env_text(web_app) == "# mine\nOTHER=1\n\nLAST=2\n"
    assert web_app.client._tool_registry.get_tool("weather") is None


def test_a_tool_needs_all_its_settings(web_app, local_client, service):
    resp = local_client.post("/api/tools/web_search", json={"SEARCH_API_KEY": "k"})
    assert resp.status_code == 400 and resp.json()["field"] == "SEARCH_ENGINE_ID"
    assert env_text(web_app) == "" and service.asked == []
    assert local_client.post("/api/tools/web_search", json={"DEEPSEEK_BASE_URL": "http://x"}).status_code == 400
    assert local_client.post("/api/tools/nothing", json={}).status_code == 404
    assert local_client.post("/api/tools/weather/test", json={}).status_code == 409


# Email

@pytest.fixture
def mail(web_app, local_client, monkeypatch):
    """A saved email account whose sign-in always works."""
    from contextlib import nullcontext

    from deepseek_wrapper.tools.email_tool import EmailTool
    monkeypatch.setattr(EmailTool, "_signed_in", lambda self: nullcontext())
    values = {"EMAIL_SMTP_SERVER": "smtp.example.com", "EMAIL_USERNAME": "ines@example.com",
              "EMAIL_PASSWORD": "made-up-password"}
    resp = local_client.post("/api/tools/email", json=values)
    assert resp.json()["tool"]["state"] == "works", resp.text
    return resp.json()["tool"]


def test_real_sending_is_off_until_it_is_switched_on(web_app, local_client, mail):
    assert mail["sending"] is False and mail["fields"]["EMAIL_PASSWORD"] is True
    assert local_client.post("/api/email-sending", json={"on": True}).json()["tool"]["sending"] is True
    assert 'EMAIL_DRY_RUN="false"' in env_text(web_app)
    assert local_client.post("/api/email-sending", json={"on": "yes"}).status_code == 400

    # Removing the account also switches sending off again, for the next one.
    assert local_client.delete("/api/tools/email").json()["tool"] == {
        "state": "off", "sending": False, "message": "", "tested": None, "outside": [], "fields": {
            "EMAIL_SMTP_SERVER": "", "EMAIL_SMTP_PORT": "", "EMAIL_USERNAME": "", "EMAIL_PASSWORD": False,
            "EMAIL_ALLOWED_RECIPIENTS": ""}}
    assert local_client.post("/api/email-sending", json={"on": True}).status_code == 409


def test_a_tool_page_change_also_needs_the_password_again(web_app, local_client, mail):
    for change in ({"EMAIL_SMTP_SERVER": "mail.other.test"}, {"EMAIL_SMTP_SERVER": ""}, {"EMAIL_USERNAME": "x@y.zz"},
                   {"EMAIL_SMTP_SERVER": "mail.other.test", "EMAIL_PASSWORD": ""}):
        resp = local_client.post("/api/tools/email", json=change)
        assert resp.status_code == 400 and resp.json()["field"] == "EMAIL_PASSWORD", change
    assert os.environ["EMAIL_SMTP_SERVER"] == "smtp.example.com"


def test_who_mail_may_go_to(web_app, local_client, mail):
    resp = local_client.post("/api/tools/email", json={"EMAIL_ALLOWED_RECIPIENTS": "bo@example.org , @team.test"})
    assert resp.json()["tool"]["fields"]["EMAIL_ALLOWED_RECIPIENTS"] == "bo@example.org, @team.test"
    tool = web_app.client._tool_registry.get_tool("email")
    assert tool.allowed_recipients == ["ines@example.com", "bo@example.org", "@team.test"]
    for wrong in ("*", "@", "bo", "bo@example.org; x@y.zz", "@com"):
        resp = local_client.post("/api/tools/email", json={"EMAIL_ALLOWED_RECIPIENTS": wrong})
        assert resp.status_code == 400 and "is not an email address" in resp.json()["error"], wrong
    local_client.post("/api/tools/email", json={"EMAIL_ALLOWED_RECIPIENTS": ""})
    assert web_app.client._tool_registry.get_tool("email").allowed_recipients == ["ines@example.com"]


# Replies

@pytest.fixture
def options(web_app, web_client, monkeypatch):
    """Send a message and return what the model was asked with."""
    seen = {}

    async def reply(messages, **kwargs):
        seen.update(kwargs)
        yield {"type": "content", "text": "ok"}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", reply)

    def send():
        seen.clear()
        web_client.post("/chat/stream", json={"user_message": "hi"})
        return dict(seen)
    return send


def set_config(client, key, value):
    return client.post("/api/set-config", json={"key": key, "value": value})


def test_without_a_limit_deepseek_decides(web_client, options):
    assert options()["max_tokens"] is None and options()["temperature"] == 1.0
    assert set_config(web_client, "max_tokens", 500).status_code == 200
    assert options()["max_tokens"] == 500
    assert set_config(web_client, "max_tokens", None).status_code == 200
    assert options()["max_tokens"] is None


@pytest.mark.parametrize("method", ["_request", "_stream_request"])
def test_no_limit_means_none_is_sent(method):
    client, messages = DeepSeekClient(DeepSeekConfig(api_key="k")), [{"role": "user", "content": "hi"}]
    if method == "_request":
        _, payload = client._request("chat/completions", "messages", messages, 1024, {"max_tokens": None})
    else:
        _, payload = client._stream_request(messages, None, {"max_tokens": None})
    assert "max_tokens" not in payload


@pytest.mark.parametrize("level, sent", [
    ("off", {"thinking": {"type": "disabled"}}),
    ("low", {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}),
    ("high", {}),
    ("max", {"thinking": {"type": "enabled"}, "reasoning_effort": "max"})])
def test_reasoning_levels(web_client, options, level, sent):
    assert set_config(web_client, "reasoning", level).status_code == 200
    assert {k: v for k, v in options().items() if k in ("thinking", "reasoning_effort")} == sent


@pytest.mark.parametrize("value", ["medium", "", None, 1, True, ["low"]])
def test_other_reasoning_levels_are_refused(web_client, value):
    assert set_config(web_client, "reasoning", value).status_code == 400


# Automatic deletion

@pytest.fixture
def old_chats(web_app):
    """Four saved chats, last changed 1, 40, 100 and 400 days ago."""
    folder = Path(web_app.saved_chats.folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n, days in enumerate((1, 40, 100, 400)):
        chat = f"{n}" * 32
        path = folder / f"{chat}.json"
        path.write_text(json.dumps({"version": 1, "id": chat, "title": f"chat {n}", "updated": "", "messages": [
            {"role": "user", "content": "hi", "timestamp": "2026-01-01T00:00:00+00:00"}]}), encoding="utf-8")
        at = time.time() - days * 86400
        os.utime(path, (at, at))
    return lambda: len(list(folder.glob("*.json")))


def test_old_chats_are_kept_unless_the_user_switches_deletion_on(local_client, old_chats):
    body = local_client.get("/api/conversations").json()
    assert body["retention_days"] == 0 and len(body["conversations"]) == 4 and old_chats() == 4


def test_deletion_says_how_many_first_and_needs_that_number(local_client, old_chats):
    assert local_client.get("/api/chat-retention?days=90").json()["would_delete"] == 2
    assert old_chats() == 4
    for agreed in ({}, {"would_delete": 1}, {"would_delete": True}, {"would_delete": 3}):
        resp = local_client.post("/api/chat-retention", json={"days": 90, **agreed})
        assert resp.status_code == 409 and resp.json()["would_delete"] == 2
    assert local_client.get("/api/conversations").json()["retention_days"] == 0 and old_chats() == 4

    assert local_client.post("/api/chat-retention", json={"days": 90, "would_delete": 2}).json()["deleted"] == 2
    assert old_chats() == 2
    assert local_client.post("/api/chat-retention", json={"days": 0}).json()["days"] == 0
    assert local_client.get("/api/conversations").json()["retention_days"] == 0


def test_nothing_is_deleted_when_the_choice_cannot_be_saved(web_app, local_client, old_chats, monkeypatch):
    monkeypatch.setattr(web_app, "update_config", lambda *a: False)
    assert local_client.post("/api/chat-retention", json={"days": 30, "would_delete": 3}).status_code == 500
    assert old_chats() == 4


@pytest.mark.parametrize("days", [1, -30, "30", 30.5, None, True, [30]])
def test_other_times_are_refused(local_client, old_chats, days):
    assert local_client.post("/api/chat-retention", json={"days": days, "would_delete": 3}).status_code == 400
    assert old_chats() == 4


def test_a_time_set_outside_the_app_wins(web_app, local_client, old_chats, monkeypatch):
    monkeypatch.setenv("CHAT_RETENTION_DAYS", "200")
    body = local_client.get("/api/conversations").json()
    assert body["retention_locked"] and body["retention_days"] == 200 and old_chats() == 3
    assert local_client.post("/api/chat-retention", json={"days": 0}).status_code == 409


# Data saved by earlier versions

FROM_0_4_0 = {"api_key": None, "base_url": "https://api.deepseek.com/v1", "default_model": "deepseek-v4-pro",
              "timeout": 30.0, "max_retries": 3, "extract_answer_only": True, "temperature": 0.7, "max_tokens": 2048}


@pytest.mark.parametrize("saved", [FROM_0_4_0, {**FROM_0_4_0, "save_chats": False, "note": "mine"}])
def test_settings_saved_by_earlier_versions_stay(web_app, local_client, options, saved):
    path = Path(web_app.LOCAL_ACCESS_DIR) / "config.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert options()["max_tokens"] == 2048 and options()["temperature"] == 0.7
    assert local_client.get("/api/conversations").json()["saving"] is saved.get("save_chats", True)

    # The removed "Show only the final answer" does nothing, and its value stays in the file.
    assert set_config(local_client, "reasoning", "low").status_code == 200
    now = json.loads(path.read_text(encoding="utf-8"))
    assert now["extract_answer_only"] is True and now["default_model"] == "deepseek-v4-pro"
    assert now["max_tokens"] == 2048 and now.get("note") == saved.get("note")
    assert "note" not in local_client.get("/api/config").json()["config"]


def test_the_version_is_that_of_the_source_and_not_of_an_old_install(web_app):
    setup = (Path(__file__).parents[1] / "setup.py").read_text(encoding="utf-8")
    assert f'version="{web_app.package_version()}"' in setup


@pytest.mark.parametrize("password", ["pa\\", "a\\\\", "\\", "it's \\", 'say "x"\\', "a#b", "#x", "a b # c", "'q'", '"q"', "\u00e9"])
def test_any_password_leaves_the_other_settings_alone(web_app, local_client, password):
    from dotenv import dotenv_values
    before = 'EMAIL_PASSWORD="old"\nDEEPSEEK_API_KEY="sk-good"\nEMAIL_USERNAME="#me"\n# note\nOTHER=1\n'
    with open(web_app.ENV_FILE, "w", encoding="utf-8") as f:
        f.write(before)
    resp = local_client.post("/save_api_keys", json={"EMAIL_PASSWORD": password})
    now = dotenv_values(web_app.ENV_FILE, interpolate=False)
    assert resp.status_code == 200, resp.text
    assert now == {"EMAIL_PASSWORD": password, "DEEPSEEK_API_KEY": "sk-good", "EMAIL_USERNAME": "#me", "OTHER": "1"}


def test_a_value_that_cannot_be_stored_is_refused(web_app, local_client, monkeypatch):
    def save(value):
        return local_client.post("/save_api_keys", content=json.dumps({"EMAIL_PASSWORD": value}),
                                 headers={"Content-Type": "application/json"}).status_code

    assert save("\ud800") == 400
    # Whether this one can be stored depends on the version of python-dotenv.
    if save("a # b\\") == 200:
        assert web_app.read_env(open(web_app.ENV_FILE, encoding="utf-8").read()) == {"EMAIL_PASSWORD": "a # b\\"}
        os.remove(web_app.ENV_FILE)
    monkeypatch.setattr(web_app, "read_env", lambda text: {})  # nothing reads back as it was written
    assert save("plain") == 400
    assert not os.path.exists(web_app.ENV_FILE)


def test_no_visitor_sees_a_password_in_the_api_address(web_app, web_client, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://me:s3cret@gw.example:444/v1?key=hush")
    resp = web_client.get("/api/config")
    assert resp.json()["config"]["base_url"] == "https://gw.example:444/v1"
    assert "s3cret" not in resp.text and "hush" not in resp.text


def test_a_key_in_an_error_is_neither_shown_nor_logged(web_app, web_client, monkeypatch, caplog):
    import httpx

    from deepseek_wrapper import DeepSeekConfig
    assert DeepSeekConfig(api_key=" sk-made-up-key \n").api_key == "sk-made-up-key"

    async def fails(messages, **kwargs):
        raise httpx.LocalProtocolError("Illegal header value b'Bearer sk-made-up-key '")
        yield

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fails)
    shown = web_client.post("/chat/stream", json={"user_message": "hi"}).text
    shown += web_client.get("/api/export?format=json").text + web_client.get("/").text
    assert "key hidden" in shown
    assert "made-up" not in shown + caplog.text


def test_a_test_of_older_settings_does_not_speak_for_newer_ones(web_app, local_client, monkeypatch):
    monkeypatch.setenv("OPENWEATHERMAP_API_KEY", "old")

    class Slow:
        def check_settings(self):
            with web_app.settings_lock:
                web_app.write_settings({"OPENWEATHERMAP_API_KEY": "new"})

    monkeypatch.setattr(web_app, "current_tool", lambda kind: Slow())
    web_app.test_tool("weather")
    assert web_app.tool_view("weather", True)["state"] == "untested"


def test_a_key_is_kept_when_deepseek_cannot_be_reached(web_app, local_client, monkeypatch):
    import httpx

    from deepseek_wrapper import DeepSeekClient
    before = web_app.client

    def offline(self):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(DeepSeekClient, "_fetch_models", offline)
    resp = local_client.post("/api/deepseek-key", json={"api_key": "sk-new"})
    assert resp.status_code == 502 and "still in use" in resp.json()["error"]
    assert web_app.client is before
