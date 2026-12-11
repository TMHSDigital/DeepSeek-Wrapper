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

    # The stateful GET route keeps the same check for regenerate.
    resp = web_client.get("/chat/stream", params={"regenerate": "true"}, headers=headers)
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
