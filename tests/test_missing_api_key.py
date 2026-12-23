"""#134: the web UI starts without DEEPSEEK_API_KEY and asks for it."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deepseek_wrapper.client import DeepSeekClient

NO_OUTSIDE = str(Path(__file__).resolve().parent / "no_outside")
SRC = str(Path(__file__).resolve().parents[1] / "src")


def test_app_starts_without_an_api_key(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    env.update(PYTHONPATH=os.pathsep.join([SRC, NO_OUTSIDE]), DEEPSEEK_CONFIG_FILE=str(tmp_path / "config.json"),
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
    assert 'id="enter-key"' in web_client.get("/").text
    assert web_client.get("/api/key-status").json()["DEEPSEEK_API_KEY"] is False


def test_page_does_not_ask_when_a_key_is_set(web_client):
    assert 'id="enter-key"' not in web_client.get("/").text
    assert web_client.get("/api/key-status").json()["DEEPSEEK_API_KEY"] is True


def test_chat_without_a_key_explains_what_to_do(keyless, web_client):
    resp = web_client.post("/chat/stream", json={"user_message": "hi"})
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "error"
    assert "No DeepSeek API key is set" in events[-1]["error"]


@pytest.mark.parametrize("value", ["", "   ", "has space", "a${OTHER}b", "x\ny", 42, "k" * 513])
def test_bad_keys_are_refused(keyless, local_client, value):
    resp = local_client.post("/api/deepseek-key", json={"api_key": value})
    assert resp.status_code == 400
    assert keyless.client is None


def test_saving_a_key_starts_the_client(keyless, local_client, monkeypatch):
    monkeypatch.setattr(DeepSeekClient, "_fetch_models", lambda self: ["deepseek-flash"])
    monkeypatch.setattr(DeepSeekClient, "account_balance", lambda self: None)
    resp = local_client.post("/api/deepseek-key", json={"api_key": "sk-test-0123456789"})

    assert resp.status_code == 200 and resp.json()["success"]
    assert keyless.client.config.api_key == "sk-test-0123456789"
    assert 'DEEPSEEK_API_KEY="sk-test-0123456789"' in Path(keyless.ENV_FILE).read_text(encoding="utf-8")
    assert 'id="enter-key"' not in local_client.get("/").text
    # The key is never echoed back.
    assert "sk-test" not in resp.text


def test_other_sites_cannot_set_the_key(keyless, local_client):
    resp = local_client.post("/api/deepseek-key", json={"api_key": "sk-test-0123456789"},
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


def test_key_must_be_sent_as_json(keyless, local_client):
    resp = local_client.post("/api/deepseek-key", content="api_key=sk-test-0123456789",
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert resp.status_code == 415
    assert keyless.client is None


@pytest.mark.parametrize("body", ["{not json", "[]", '"sk-test-0123456789"'])
def test_malformed_key_requests_are_refused(keyless, local_client, body):
    resp = local_client.post("/api/deepseek-key", content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    assert keyless.client is None
