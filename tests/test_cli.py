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


@pytest.mark.parametrize("host, shown", [("127.0.0.1", "localhost"), ("::", "localhost"),
                                         ("192.168.1.5", "192.168.1.5"), ("example.lan", "example.lan")])
def test_browser_host(host, shown):
    assert cli.browser_host(host) == shown
