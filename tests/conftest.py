
import os
import sys

# First of all: no test, and no program a test starts, may reach another computer.
NO_OUTSIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_outside")
sys.path.insert(0, NO_OUTSIDE)
sys.modules.pop("sitecustomize", None)
import sitecustomize  # noqa: E402,F401
sys.path.remove(NO_OUTSIDE)
os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [NO_OUTSIDE, os.environ.get("PYTHONPATH")]))

import pytest  # noqa: E402

from deepseek_wrapper.client import DeepSeekClient as _Client  # noqa: E402

_REAL_FETCH_MODELS = _Client._fetch_models


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path_factory, monkeypatch):
    """Every test gets a throwaway config file and a dummy API key.

    Nothing reads or writes the developer's config.json, and no test can
    pick up a real key from the environment.
    """
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("DEEPSEEK_CONFIG_FILE", raising=False)
    from deepseek_wrapper import config_manager

    path = tmp_path_factory.mktemp("settings") / "config.json"
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(path))

    # Never ask the real API for its model list; tests that need it use
    # the real_model_fetch fixture with a mocked transport.
    from deepseek_wrapper.client import DeepSeekClient
    from deepseek_wrapper.errors import DeepSeekAPIError

    def _no_model_list(self):
        raise DeepSeekAPIError("model list disabled in tests")

    monkeypatch.setattr(DeepSeekClient, "_fetch_models", _no_model_list)


@pytest.fixture
def real_model_fetch(monkeypatch):
    """Restore DeepSeekClient._fetch_models (the autouse stub replaces it)."""
    from deepseek_wrapper.client import DeepSeekClient
    monkeypatch.setattr(DeepSeekClient, "_fetch_models", _REAL_FETCH_MODELS)


@pytest.fixture
def web_app(tmp_path, monkeypatch):
    """Load the web app with its files redirected into a temp directory.

    The config file, upload directory and .env file all point at tmp_path,
    so tests never touch the developer's own files or the real API.
    """
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    import deepseek_wrapper.web as web

    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True)
    monkeypatch.setattr(web, "UPLOAD_DIR", str(uploads))
    # TestClient's address is not local, so for it the app is one served to others: no
    # lock and no saved chats. Tests of the lock ask for a local client.
    for name in ("SAVE_CHATS", "SAVED_CHATS_DIR", "CHAT_RETENTION_DAYS", "ALLOWED_HOSTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(web, "saved_chats", web.SavedChats(str(tmp_path / "saved_chats")))
    monkeypatch.setattr(web, "ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setattr(web, "LOCAL_ACCESS_DIR", str(tmp_path))
    monkeypatch.setattr(web, "SET_OUTSIDE", frozenset())
    monkeypatch.setattr(web, "client", web.client)  # put back when a test replaces it
    monkeypatch.setattr(web, "tool_tests", {})
    monkeypatch.setattr(web, "key_check", {})
    # Saving settings can register tools on the shared client; undo that.
    shared_client = web.client
    tools = dict(shared_client._tool_registry.tools)
    yield web
    shared_client._tool_registry.tools = tools


@pytest.fixture
def web_client(web_app):
    import re

    from fastapi.testclient import TestClient

    class PageClient(TestClient):
        def page(self):
            """The chat page with the text of its own /static scripts appended.

            The page's script lives in static files, so checks on what the page
            runs look at those files too.
            """
            html = self.get("/").text
            scripts = re.findall(r'<script src="(/static/[^"]+)"', html)
            return html + "".join("\n" + self.get(src).text for src in scripts)

    return PageClient(web_app.app, base_url="http://localhost")


@pytest.fixture
def local_client(web_app):
    """A browser on the computer that runs the app, on the app's own page, with a pass for the access code."""
    from fastapi.testclient import TestClient
    shown = web_app.local_access.browser_pass(web_app.LOCAL_ACCESS_DIR)
    return TestClient(web_app.app, base_url="http://localhost", client=("127.0.0.1", 50000),
                      headers={"Origin": "http://localhost", "X-Local-Access": shown})


@pytest.fixture
def live_server(web_app, monkeypatch):
    import socket
    import threading
    import time

    import uvicorn
    from browser import REPLY

    async def fake_events(messages, **kwargs):
        yield {"type": "content", "text": REPLY}

    monkeypatch.setattr(web_app.client, "list_tools", lambda: [])
    monkeypatch.setattr(web_app.client, "async_chat_completion_stream_events", fake_events)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # Python's own event loop: uvloop, which uvicorn may bring on Linux, would get past tests/no_outside.
    server = uvicorn.Server(uvicorn.Config(web_app.app, host="127.0.0.1", port=port, log_level="warning",
                                           loop="asyncio"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            pytest.fail("test server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def opened(live_server, web_app):
    """Makes the address the launcher opens: with a ticket that shows the page is on this computer."""
    from deepseek_wrapper.local_access import page_address
    port = int(live_server.rsplit(":", 1)[1])
    return lambda path="/": page_address(live_server + path, web_app.local_access.ticket(web_app.LOCAL_ACCESS_DIR, port))


@pytest.fixture
def page(opened):
    """The chat page as the launcher opens it."""
    from browser import launch, sync_api
    with sync_api.sync_playwright() as p:
        browser = launch(p)
        pg = browser.new_context().new_page()
        pg.set_default_timeout(10000)
        pg.errors = []
        pg.on("pageerror", lambda exc: pg.errors.append(str(exc)))
        pg.goto(opened())
        pg.wait_for_selector("#user_message")
        pg.wait_for_load_state("networkidle")
        yield pg
        browser.close()


@pytest.fixture
def no_sleep(monkeypatch):
    """Skip retry backoff delays (time.sleep and asyncio.sleep)."""
    import asyncio
    import time
    from unittest.mock import AsyncMock

    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
