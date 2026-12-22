import json
import os

import pytest
from dotenv import dotenv_values


@pytest.fixture(autouse=True)
def _keep_process_env(monkeypatch):
    # save_api_keys copies saved values into os.environ; undo that after each test.
    for key in ("SEARCH_API_KEY", "SEARCH_ENGINE_ID", "OPENWEATHERMAP_API_KEY", "DEEPSEEK_BASE_URL"):
        monkeypatch.delenv(key, raising=False)


def _env_file(web_app):
    if not os.path.exists(web_app.ENV_FILE):
        return {}
    return dotenv_values(web_app.ENV_FILE)


def test_save_api_keys_writes_allowed_keys(web_app, web_client):
    resp = web_client.post("/save_api_keys", json={"SEARCH_ENGINE_ID": 'abc "123" #x'})

    assert resp.status_code == 200
    assert _env_file(web_app) == {"SEARCH_ENGINE_ID": 'abc "123" #x'}


def test_save_api_keys_refuses_unknown_keys(web_app, web_client):
    resp = web_client.post("/save_api_keys", json={"DEEPSEEK_BASE_URL": "http://example.invalid"})

    assert resp.status_code == 400
    assert _env_file(web_app) == {}


def test_save_api_keys_refuses_multiline_values(web_app, web_client):
    resp = web_client.post("/save_api_keys", json={"SEARCH_ENGINE_ID": "abc\nOTHER=1"})

    assert resp.status_code == 400
    assert _env_file(web_app) == {}


@pytest.mark.parametrize("path", ["/save_api_keys", "/api/save-api-keys", "/api/set-config", "/api/set-model"])
def test_settings_routes_require_json(web_client, path):
    resp = web_client.post(path, content=json.dumps({"key": "extract_answer_only", "value": True}),
                           headers={"Content-Type": "text/plain"})

    assert resp.status_code == 415


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://other.example", "Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "http://other.example"},
    ],
)
def test_requests_from_other_sites_are_refused(web_app, web_client, headers):
    resp = web_client.post("/save_api_keys", json={"SEARCH_ENGINE_ID": "abc"}, headers=headers)
    assert resp.status_code == 403
    assert _env_file(web_app) == {}

    resp = web_client.post("/chat/stream", json={"user_message": "hi"}, headers=headers)
    assert resp.status_code == 403


def test_requests_from_own_pages_are_allowed(web_client):
    headers = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}
    resp = web_client.post("/api/set-config", json={"key": "extract_answer_only", "value": True}, headers=headers)

    assert resp.status_code == 200


def test_unknown_host_is_refused(web_client):
    resp = web_client.get("/api/key-status", headers={"Host": "other.example:8000"})

    assert resp.status_code == 400


@pytest.mark.parametrize(
    "payload",
    [{"key": "base_url", "value": "http://example.invalid"}, {"key": "extract_answer_only", "value": "yes"}],
)
def test_set_config_only_accepts_known_settings(web_app, web_client, payload):
    resp = web_client.post("/api/set-config", json=payload)

    assert resp.status_code == 400
    from deepseek_wrapper.config_manager import load_config

    assert load_config().get("base_url") != "http://example.invalid"


@pytest.mark.parametrize("path", ["/test-weather", "/api/test-weather"])
def test_diagnostic_routes_are_not_served(web_client, path):
    assert web_client.get(path).status_code == 404


def test_session_secret_comes_from_env(web_app, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET_KEY", "configured-value")
    assert web_app.session_secret() == "configured-value"


def test_session_secret_is_random_when_unset(web_app, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET_KEY", raising=False)
    first, second = web_app.session_secret(), web_app.session_secret()

    assert first != second
    assert len(first) >= 32


def test_saving_a_wolfram_app_id_registers_the_tool(web_app, web_client, monkeypatch):
    # setenv records the original state, so the value the route writes to os.environ is undone.
    monkeypatch.setenv("WOLFRAM_ALPHA_APP_ID", "")
    registry = web_app.client._tool_registry
    original = registry.get_tool("wolfram_alpha")
    if original:
        registry.unregister("wolfram_alpha")
    try:
        resp = web_client.post("/save_api_keys", json={"WOLFRAM_ALPHA_APP_ID": "test-app"})
        assert resp.status_code == 200
        assert "wolfram_alpha" in web_app.client.list_tools()
    finally:
        if "wolfram_alpha" in web_app.client.list_tools():
            registry.unregister("wolfram_alpha")
        if original:
            registry.register(original)


def test_wolfram_tool_is_registered_at_startup_when_configured(tmp_path):
    import subprocess
    import sys

    env = dict(os.environ, DEEPSEEK_API_KEY="test-key", WOLFRAM_ALPHA_APP_ID="test-app",
               DEEPSEEK_CONFIG_FILE=str(tmp_path / "config.json"), UPLOAD_DIR=str(tmp_path / "uploads"))
    code = "import deepseek_wrapper.web as w; print('wolfram_alpha' in w.client.list_tools())"
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().splitlines()[-1] == "True", out.stderr[-500:]


def test_non_ascii_values_survive_saving(web_app, web_client, monkeypatch):
    monkeypatch.setenv("EMAIL_PASSWORD", "")  # restored after the test; the route sets it
    resp = web_client.post("/save_api_keys", json={"EMAIL_PASSWORD": "pässwörd-日本"})
    assert resp.status_code == 200
    assert _env_file(web_app)["EMAIL_PASSWORD"] == "pässwörd-日本"
    # Saving again re-reads the file, which must not fail on the non-ASCII value.
    assert web_client.post("/save_api_keys", json={"SEARCH_ENGINE_ID": "abc"}).status_code == 200
    assert _env_file(web_app)["EMAIL_PASSWORD"] == "pässwörd-日本"


@pytest.mark.parametrize("path", ["/api/set-model", "/api/set-config", "/save_api_keys"])
@pytest.mark.parametrize("body", ["[]", '"text"', "1", "null"])
def test_settings_routes_reject_non_object_json(web_client, path, body):
    resp = web_client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "Expected a JSON object"


def _set_env(monkeypatch, **values):
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_saving_only_the_email_password_updates_the_email_tool(web_app, web_client, monkeypatch):
    _set_env(monkeypatch, EMAIL_SMTP_SERVER="smtp.example.com", EMAIL_USERNAME="me@example.com",
             EMAIL_PASSWORD="old")
    web_app.register_configured_tools(web_app.client)
    assert web_app.client._tool_registry.get_tool("email").password == "old"

    assert web_client.post("/save_api_keys", json={"EMAIL_PASSWORD": "new"}).status_code == 200

    assert web_app.client._tool_registry.get_tool("email").password == "new"


def test_saving_the_search_engine_id_updates_web_search(web_app, web_client, monkeypatch):
    _set_env(monkeypatch, SEARCH_API_KEY="key", SEARCH_ENGINE_ID="old")
    web_app.register_configured_tools(web_app.client)

    assert web_client.post("/save_api_keys", json={"SEARCH_ENGINE_ID": "new"}).status_code == 200

    assert web_app.client._tool_registry.get_tool("web_search").search_engine_id == "new"


def test_saving_unrelated_settings_leaves_other_tools_alone(web_app, web_client, monkeypatch):
    _set_env(monkeypatch, SEARCH_API_KEY="key", SEARCH_ENGINE_ID="id", WOLFRAM_ALPHA_APP_ID="app")
    web_app.register_configured_tools(web_app.client)
    search = web_app.client._tool_registry.get_tool("web_search")

    assert web_client.post("/save_api_keys", json={"WOLFRAM_ALPHA_APP_ID": "app2"}).status_code == 200

    assert web_app.client._tool_registry.get_tool("web_search") is search


def test_saving_keys_keeps_the_rest_of_the_env_file(web_app, tmp_path, monkeypatch):
    env = tmp_path / "keep.env"
    env.write_text("# DeepSeek\nDEEPSEEK_API_KEY=dummy\n\n# Weather\nOPENWEATHERMAP_API_KEY=old\nLOG_LEVEL=INFO",
                   encoding="utf-8")
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))

    web_app.update_env_file({"OPENWEATHERMAP_API_KEY": "new", "SEARCH_API_KEY": "abc"})

    assert env.read_text(encoding="utf-8").splitlines() == [
        "# DeepSeek", "DEEPSEEK_API_KEY=dummy", "", "# Weather",
        'OPENWEATHERMAP_API_KEY="new"', "LOG_LEVEL=INFO", 'SEARCH_API_KEY="abc"',
    ]


@pytest.mark.parametrize("port", ["58 7", "abc", "0", "70000", "²"])
def test_an_invalid_smtp_port_is_refused_and_not_saved(web_app, web_client, monkeypatch, port):
    for key in ("EMAIL_USERNAME", "EMAIL_PASSWORD", "EMAIL_SMTP_PORT"):
        monkeypatch.delenv(key, raising=False)

    response = web_client.post("/save_api_keys", json={
        "EMAIL_USERNAME": "me@example.com", "EMAIL_PASSWORD": "pw", "EMAIL_SMTP_PORT": port})

    assert response.status_code == 400
    assert _env_file(web_app) == {}
    assert os.getenv("EMAIL_SMTP_PORT") is None


def test_a_valid_smtp_port_is_saved(web_app, web_client, monkeypatch):
    _set_env(monkeypatch, EMAIL_USERNAME="me@example.com", EMAIL_PASSWORD="pw", EMAIL_SMTP_PORT="587")

    assert web_client.post("/save_api_keys", json={"EMAIL_SMTP_PORT": "465", "EMAIL_PASSWORD": "pw"}).status_code == 200

    assert _env_file(web_app)["EMAIL_SMTP_PORT"] == "465"
    assert web_app.client._tool_registry.get_tool("email").smtp_port == 465


def test_a_tool_with_a_bad_setting_is_skipped_at_startup(web_app, monkeypatch, caplog):
    _set_env(monkeypatch, EMAIL_USERNAME="me@example.com", EMAIL_PASSWORD="pw", EMAIL_SMTP_PORT="not-a-port",
             WOLFRAM_ALPHA_APP_ID="app")
    web_app.client.unregister_tool("email") if web_app.client._tool_registry.get_tool("email") else None

    registered = web_app.register_configured_tools(web_app.client)

    assert "email" not in registered
    assert "wolfram_alpha" in registered
    assert web_app.client._tool_registry.get_tool("email") is None
    assert "Could not set up the email tool" in caplog.text


def test_email_templates_come_from_email_template_dir(web_app, monkeypatch, tmp_path):
    (tmp_path / "hello.txt").write_text("Hi {name}", encoding="utf-8")
    monkeypatch.setenv("EMAIL_TEMPLATE_DIR", str(tmp_path))

    tool = web_app.build_tool("email")

    assert tool.template_dir == str(tmp_path)
    assert "hello" in tool.templates


def test_email_templates_default_to_the_working_directory(web_app, monkeypatch, tmp_path):
    monkeypatch.delenv("EMAIL_TEMPLATE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    assert web_app.build_tool("email").template_dir == str(tmp_path / "email_templates")


def test_the_example_session_secret_is_not_used(web_app, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET_KEY", "change_this_to_a_random_strong_secret")

    secret = web_app.session_secret()

    assert secret != "change_this_to_a_random_strong_secret"
    assert len(secret) >= 32


def test_env_file_is_left_whole_when_writing_fails(web_app, tmp_path, monkeypatch):
    env = tmp_path / "atomic.env"
    env.write_text("OPENWEATHERMAP_API_KEY=old\n", encoding="utf-8")
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(web_app.os, "replace", fail)
    with pytest.raises(OSError):
        web_app.update_env_file({"OPENWEATHERMAP_API_KEY": "new"})

    assert env.read_text(encoding="utf-8") == "OPENWEATHERMAP_API_KEY=old\n"
    assert not list(tmp_path.glob(".env.*.tmp"))


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_a_new_env_file_is_readable_only_by_its_owner(web_app, tmp_path, monkeypatch):
    env = tmp_path / "new.env"
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))

    web_app.update_env_file({"OPENWEATHERMAP_API_KEY": "new"})

    assert env.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_an_existing_env_file_keeps_its_mode(web_app, tmp_path, monkeypatch):
    env = tmp_path / "kept.env"
    env.write_text("A=1\n", encoding="utf-8")
    env.chmod(0o640)
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))

    web_app.update_env_file({"OPENWEATHERMAP_API_KEY": "new"})

    assert env.stat().st_mode & 0o777 == 0o640


def test_web_search_needs_both_the_key_and_the_engine_id(web_app, monkeypatch):
    monkeypatch.delenv("SEARCH_ENGINE_ID", raising=False)
    _set_env(monkeypatch, SEARCH_API_KEY="key")
    if web_app.client._tool_registry.get_tool("web_search"):
        web_app.client.unregister_tool("web_search")

    assert "web_search" not in web_app.register_configured_tools(web_app.client)

    _set_env(monkeypatch, SEARCH_ENGINE_ID="cx")
    assert "web_search" in web_app.register_configured_tools(web_app.client)


def test_settings_modal_can_save_every_tool_setting(web_client):
    page = web_client.page()
    for field in ("websearch-engine-id", "wolfram-app-id", "email-smtp-port"):
        assert f'id="{field}"' in page
    script = web_client.get("/static/settings-modal.js").text
    for key in ("SEARCH_ENGINE_ID", "WOLFRAM_ALPHA_APP_ID", "EMAIL_SMTP_PORT"):
        assert f"'{key}'" in script
    # The old per-tool switches only hid the input panel; they are gone.
    assert "tool-toggle" not in page and "tool-toggle" not in script


def test_tool_settings_come_from_the_tool_classes(web_app):
    import re
    from pathlib import Path
    assert web_app.TOOL_SETTINGS == {
        "web_search": ({"SEARCH_API_KEY", "SEARCH_ENGINE_ID"}, ("SEARCH_API_KEY", "SEARCH_ENGINE_ID")),
        "weather": ({"OPENWEATHERMAP_API_KEY"}, ("OPENWEATHERMAP_API_KEY",)),
        "wolfram_alpha": ({"WOLFRAM_ALPHA_APP_ID"}, ("WOLFRAM_ALPHA_APP_ID",)),
        "email": ({"EMAIL_SMTP_SERVER", "EMAIL_SMTP_PORT", "EMAIL_USERNAME", "EMAIL_PASSWORD"},
                  ("EMAIL_USERNAME", "EMAIL_PASSWORD")),
    }
    assert web_app.SETTABLE_ENV_KEYS == set().union(*(r for r, _ in web_app.TOOL_SETTINGS.values()))
    # Every setting a tool reads from the environment is declared on its class.
    for cls in web_app.SETTINGS_TOOL_CLASSES.values():
        source = Path(__import__(cls.__module__, fromlist=["x"]).__file__).read_text(encoding="utf-8")
        read = set(re.findall(r'getenv\("((?:SEARCH|OPENWEATHERMAP|WOLFRAM|EMAIL_(?:SMTP|USER|PASS))[A-Z_]*)"', source))
        assert read <= set(cls.settings), (cls.name, read - set(cls.settings))


def test_non_text_values_are_refused_by_name(web_client):
    resp = web_client.post("/save_api_keys", json={"EMAIL_SMTP_PORT": 587, "SEARCH_API_KEY": "k"})
    assert resp.status_code == 400 and "EMAIL_SMTP_PORT" in resp.json()["error"]


def test_settings_modal_reports_failed_saves(web_client):
    script = web_client.get("/static/settings-modal.js").text
    save = script[script.index("window.saveSettingsModal"):script.index("// Save API keys")]
    assert "showToast('Not saved: '" in save
    assert save.index("} catch (error) {") < save.index("showToast('Settings saved successfully')")


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only attribute")
def test_a_read_only_env_file_gives_a_clear_error_and_no_leftover(web_app, web_client, tmp_path, monkeypatch):
    import stat
    env = tmp_path / "locked.env"
    env.write_text("OPENWEATHERMAP_API_KEY=old\n", encoding="utf-8")
    env.chmod(stat.S_IREAD)
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))
    try:
        resp = web_client.post("/save_api_keys", json={"OPENWEATHERMAP_API_KEY": "new"})
        assert resp.status_code == 409 and "read-only" in resp.json()["error"]
        assert env.read_text(encoding="utf-8") == "OPENWEATHERMAP_API_KEY=old\n"
        assert not list(tmp_path.glob(".env.*.tmp"))
    finally:
        env.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_session_cookie_options(web_app, monkeypatch):
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("SESSION_MAX_AGE", raising=False)
    assert web_app.session_cookie_options() == {"https_only": False, "max_age": 1209600}
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("SESSION_MAX_AGE", "3600")
    assert web_app.session_cookie_options() == {"https_only": True, "max_age": 3600}
    monkeypatch.setenv("SESSION_MAX_AGE", "soon")
    assert web_app.session_cookie_options()["max_age"] == 1209600


def test_secure_cookie_setting_marks_the_cookie_secure(monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    import deepseek_wrapper.web as web
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    reloaded = importlib.reload(web)
    try:
        resp = TestClient(reloaded.app, base_url="https://localhost").get("/")
        assert "secure" in resp.headers.get("set-cookie", "").lower()
    finally:
        monkeypatch.delenv("SESSION_COOKIE_SECURE")
        importlib.reload(web)


def test_settings_refuse_variable_references(web_client):
    resp = web_client.post("/save_api_keys", json={"EMAIL_USERNAME": "${DEEPSEEK_API_KEY}"})
    assert resp.status_code == 400 and "${" in resp.json()["error"]


def test_dollar_signs_are_kept_literally(web_app, web_client, tmp_path, monkeypatch):
    from dotenv import dotenv_values
    env = tmp_path / "dollar.env"
    monkeypatch.setattr(web_app, "ENV_FILE", str(env))
    assert web_client.post("/save_api_keys", json={"EMAIL_PASSWORD": "pa$$word"}).status_code == 200
    assert dotenv_values(str(env))["EMAIL_PASSWORD"] == "pa$$word"


def test_the_app_loads_env_without_interpolation():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "src" / "deepseek_wrapper" / "config.py").read_text(encoding="utf-8")
    assert "interpolate=False" in source
