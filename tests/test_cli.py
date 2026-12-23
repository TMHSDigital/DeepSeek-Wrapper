"""`deepseek-wrapper web` starts the web UI (#135)."""
import sys
import types

import pytest

from deepseek_wrapper import __main__ as cli


def test_web_runs_one_uvicorn_worker(monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, "uvicorn", types.SimpleNamespace(run=lambda *a, **k: calls.append((a, k))))
    cli.main(["web", "--port", "9001"])
    assert calls == [(("deepseek_wrapper.web:app",), {"host": "127.0.0.1", "port": 9001, "workers": 1})]


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        cli.main([])


def test_console_script_is_declared():
    from pathlib import Path
    setup = (Path(__file__).resolve().parents[1] / "setup.py").read_text(encoding="utf-8")
    assert "deepseek-wrapper=deepseek_wrapper.__main__:main" in setup


@pytest.mark.parametrize("host, shown", [("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "127.0.0.1"),
                                         ("localhost", "127.0.0.1"), ("::", "localhost"), ("::1", "localhost"),
                                         ("192.168.1.5", "192.168.1.5"), ("example.lan", "example.lan")])
def test_browser_host(host, shown):
    assert cli.browser_host(host) == shown


@pytest.mark.parametrize("host, ticket", [("127.0.0.1", True), ("localhost", True), ("::1", False)])
def test_open_gives_a_ticket_only_to_the_address_the_app_listens_on(web_app, monkeypatch, tmp_path, host, ticket):
    """"localhost" may lead to another program, which would then hold a ticket for this app."""
    from deepseek_wrapper.local_access import LocalAccess
    tried, shown = [], []

    def connect(address, timeout):
        tried.append(address)
        if len(tried) < 3:  # the app is still starting
            raise ConnectionRefusedError
        return types.SimpleNamespace(close=lambda: None)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "deepseek_wrapper.web", web_app)
    monkeypatch.setattr(cli, "socket", types.SimpleNamespace(create_connection=connect))
    monkeypatch.setattr(cli.webbrowser, "open", shown.append)
    app = LocalAccess()
    cli.open_page(host, 8010)
    assert len(tried) == 3
    address, _, given = shown[0].partition("#local=")
    assert address == f"http://{'127.0.0.1' if ticket else 'localhost'}:8010/" and bool(given) == ticket
    if ticket:
        assert not app.use_ticket(str(tmp_path), 8010, given, "::1")
        assert app.use_ticket(str(tmp_path), 8010, given, "127.0.0.1")
