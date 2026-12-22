"""Faults found in the audit of the Settings window: the server's part."""
import pytest

from deepseek_wrapper.config_manager import load_config


def test_the_reply_length_goes_up_to_the_limit_of_the_api(web_client):
    save = lambda value: web_client.post("/api/set-config", json={"key": "max_tokens", "value": value})
    assert save(393216).status_code == 200
    assert load_config()["max_tokens"] == 393216  # and it is not thrown out when the file is read
    assert save(393217).status_code == 400


@pytest.mark.parametrize("key,value,kind", [
    ("max_tokens", 2.5, "a whole number, or null for no limit"), ("temperature", "warm", "a number"), ("save_chats", 1, "true or false")])
def test_a_refused_value_is_explained_in_plain_words(web_client, key, value, kind):
    resp = web_client.post("/api/set-config", json={"key": key, "value": value})
    assert resp.status_code == 400
    assert resp.json()["error"] == f"Setting '{key}' must be {kind}"


def test_refreshing_the_model_list_asks_the_api_again(web_app, web_client, monkeypatch):
    lists = [["deepseek-flash"], ["deepseek-flash", "deepseek-next"]]
    monkeypatch.setattr(web_app.client, "_models_cache", None)
    monkeypatch.setattr(web_app.client, "_fetch_models", lambda: lists.pop(0))

    assert web_client.get("/api/models").json()["models"] == ["deepseek-flash"]
    assert web_client.get("/api/models").json()["models"] == ["deepseek-flash"]  # cached
    fresh = web_client.get("/api/models?refresh=1").json()
    assert fresh["models"] == ["deepseek-flash", "deepseek-next"] and fresh["from_api"]
    failed = web_client.get("/api/models?refresh=1").json()  # nothing left to answer with
    assert failed["success"] and not failed["from_api"]
    monkeypatch.setattr(web_app.client, "_models_cache", None)


def test_the_page_is_told_when_the_environment_sets_the_model(web_client, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_DEFAULT_MODEL", raising=False)
    assert web_client.get("/api/models").json()["set_outside"] is False
    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", "deepseek-flash")
    assert web_client.get("/api/models").json()["set_outside"] is True


def test_the_email_status_says_when_it_only_rehearses(monkeypatch):
    from deepseek_wrapper.tools.email_tool import EmailTool
    tool = EmailTool(username="me@example.com", password="x", template_dir="")
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    assert tool.get_status()["dry_run"] is True
    monkeypatch.setenv("EMAIL_DRY_RUN", "false")
    assert tool.get_status()["dry_run"] is False
