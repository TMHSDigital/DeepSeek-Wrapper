import os

import pytest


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
    if hasattr(web, "ENV_FILE"):
        monkeypatch.setattr(web, "ENV_FILE", str(tmp_path / ".env"))
    return web


@pytest.fixture
def web_client(web_app):
    from fastapi.testclient import TestClient

    return TestClient(web_app.app, base_url="http://localhost")
