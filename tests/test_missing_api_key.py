"""#134: the web UI starts without DEEPSEEK_API_KEY and asks for it."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[1] / "src")


def test_app_starts_without_an_api_key(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    env.update(PYTHONPATH=SRC, DEEPSEEK_CONFIG_FILE=str(tmp_path / "config.json"),
               UPLOAD_DIR=str(tmp_path / "uploads"))
    code = "import deepseek_wrapper.web as w; print(w.client is None)"
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("True")
    assert "No DeepSeek API key is set" in result.stderr


@pytest.fixture
def keyless(web_app, monkeypatch):
    monkeypatch.setattr(web_app, "client", None)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    return web_app


def test_page_asks_for_the_key(keyless, web_client):
    page = web_client.get("/").text
    assert 'id="api-key-form"' in page
    assert "api-key.js" in page
    assert web_client.get("/api/key-status").json()["DEEPSEEK_API_KEY"] is False


def test_page_does_not_ask_when_a_key_is_set(web_client):
    assert 'id="api-key-form"' not in web_client.get("/").text
    assert web_client.get("/api/key-status").json()["DEEPSEEK_API_KEY"] is True


def test_chat_without_a_key_explains_what_to_do(keyless, web_client):
    resp = web_client.get("/chat/stream", params={"user_message": "hi"})
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "error"
    assert "No DeepSeek API key is set" in events[-1]["error"]


@pytest.mark.parametrize("value", ["", "   ", "has space", "a${OTHER}b", "x\ny", 42, "k" * 513])
def test_bad_keys_are_refused(keyless, web_client, value):
    resp = web_client.post("/api/deepseek-key", json={"api_key": value})
    assert resp.status_code == 400
    assert keyless.client is None


def test_saving_a_key_starts_the_client(keyless, web_client):
    resp = web_client.post("/api/deepseek-key", json={"api_key": "sk-test-0123456789"})

    assert resp.status_code == 200 and resp.json()["success"]
    assert keyless.client is not None
    assert keyless.client.config.api_key == "sk-test-0123456789"
    assert 'DEEPSEEK_API_KEY="sk-test-0123456789"' in Path(keyless.ENV_FILE).read_text(encoding="utf-8")
    assert 'id="api-key-form"' not in web_client.get("/").text
    # The key is never echoed back.
    assert "sk-test" not in resp.text


def test_an_existing_key_cannot_be_replaced_from_the_page(web_app, web_client):
    before = web_app.client
    resp = web_client.post("/api/deepseek-key", json={"api_key": "sk-other-0123456789"})
    assert resp.status_code == 409
    assert web_app.client is before
    assert not Path(web_app.ENV_FILE).exists()


def test_other_sites_cannot_set_the_key(keyless, web_client):
    resp = web_client.post("/api/deepseek-key", json={"api_key": "sk-test-0123456789"},
                           headers={"Sec-Fetch-Site": "cross-site"})
    assert resp.status_code == 403
    assert keyless.client is None


@pytest.mark.parametrize("method, path", [("get", "/api/models"), ("get", "/api/tool-status"),
                                          ("post", "/api/clear-caches"), ("post", "/api/set-model")])
def test_client_routes_say_the_key_is_missing(keyless, web_client, method, path):
    kwargs = {"json": {"model": "deepseek-flash"}} if method == "post" else {}
    resp = getattr(web_client, method)(path, **kwargs)
    assert resp.status_code == 503
    assert resp.json()["needs_api_key"] is True


def test_key_must_be_sent_as_json(keyless, web_client):
    resp = web_client.post("/api/deepseek-key", content="api_key=sk-test-0123456789",
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert resp.status_code == 415
    assert keyless.client is None


@pytest.mark.parametrize("body", ["{not json", "[]", '"sk-test-0123456789"'])
def test_malformed_key_requests_are_refused(keyless, web_client, body):
    resp = web_client.post("/api/deepseek-key", content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    assert keyless.client is None
