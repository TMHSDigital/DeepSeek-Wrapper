"""#151: /healthz for containers and load balancers, and the Dockerfile HEALTHCHECK."""
import json
import re
from pathlib import Path

import pytest

from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def fresh_deep_cache(web_app, monkeypatch):
    monkeypatch.setitem(web_app._health_deep, "at", None)
    monkeypatch.setitem(web_app._health_deep, "result", None)


def test_healthz_is_ok_without_a_session_or_api_call(web_app, web_client, monkeypatch):
    calls = []
    monkeypatch.setattr(web_app.client, "_fetch_models", lambda: calls.append(1) or ["m"])

    resp = web_client.get("/healthz")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["api_key_set"] is True and body["version"]
    assert "set-cookie" not in resp.headers
    assert calls == []


def test_healthz_without_a_key_is_up_but_says_so(web_app, web_client, monkeypatch):
    monkeypatch.setattr(web_app, "client", None)
    resp = web_client.get("/healthz")
    assert resp.status_code == 200 and resp.json()["api_key_set"] is False

    deep = web_client.get("/healthz?deep=1")
    assert deep.status_code == 503 and deep.json()["api"] == "no_api_key"


@pytest.mark.parametrize("outcome, status, api", [
    (lambda: ["deepseek-flash"], 200, "ok"),
    (DeepSeekAuthError("Invalid or missing API key: secret detail"), 503, "rejected"),
    (DeepSeekAPIError("Could not connect to api.deepseek.com: ConnectError"), 503, "unreachable"),
])
def test_deep_check_reports_the_api_state_without_details(web_app, web_client, monkeypatch, outcome, status, api):
    if isinstance(outcome, Exception):
        def fetch():
            raise outcome
    else:
        fetch = outcome
    monkeypatch.setattr(web_app.client, "_fetch_models", fetch)

    resp = web_client.get("/healthz", params={"deep": "1"})

    assert resp.status_code == status
    assert resp.json()["api"] == api
    assert resp.json()["status"] == ("ok" if status == 200 else "degraded")
    assert "secret detail" not in resp.text and "ConnectError" not in resp.text


def test_deep_check_result_is_reused_for_a_while(web_app, web_client, monkeypatch):
    calls = []
    monkeypatch.setattr(web_app.client, "_fetch_models", lambda: calls.append(1) or ["m"])
    for _ in range(5):
        assert web_client.get("/healthz?deep=1").status_code == 200
    assert len(calls) == 1

    monkeypatch.setitem(web_app._health_deep, "at", web_app._health_deep["at"] - web_app.HEALTH_DEEP_TTL - 1)
    web_client.get("/healthz?deep=1")
    assert len(calls) == 2


def _healthcheck_code():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(r"HEALTHCHECK [^\n]*\\\n\s*CMD (\[[^\n]*\])", dockerfile)
    assert match, "Dockerfile has no HEALTHCHECK"
    command = json.loads(match.group(1))
    assert command[:2] == ["python", "-c"]
    return command[2]


@pytest.mark.parametrize("hosts, expected", [(None, "localhost"), ("chat.example.org, localhost", "chat.example.org")])
def test_docker_healthcheck_calls_healthz_with_an_allowed_host(monkeypatch, hosts, expected):
    import urllib.request

    seen = []

    class Response:
        status = 200

    def fake_urlopen(request, timeout):
        seen.append((request.full_url, request.get_header("Host"), timeout))
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    if hosts is None:
        monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    else:
        monkeypatch.setenv("ALLOWED_HOSTS", hosts)

    with pytest.raises(SystemExit) as exit_info:
        exec(compile(_healthcheck_code(), "<healthcheck>", "exec"), {})

    assert exit_info.value.code == 0
    assert seen == [("http://127.0.0.1:8000/healthz", expected, 4)]
