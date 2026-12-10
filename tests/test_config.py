import json

import pytest

from deepseek_wrapper import DeepSeekConfig
from deepseek_wrapper.config_manager import load_config, update_config


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEEPSEEK_CONFIG_FILE", str(path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    for name in ("DEEPSEEK_BASE_URL", "DEEPSEEK_API_BASE_URL", "DEEPSEEK_DEFAULT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    # Keep this test away from the repository's tracked config even before the fix.
    monkeypatch.setattr("deepseek_wrapper.config_manager.DEFAULT_CONFIG_FILE", str(path), raising=False)
    return path


def test_constructing_config_does_not_create_a_file(settings_file):
    DeepSeekConfig()
    assert not settings_file.exists()


def test_loading_config_preserves_saved_preferences(settings_file):
    original = '{"extract_answer_only": true, "custom": "keep", "timeout": 12}\n'
    settings_file.write_text(original, encoding="utf-8")
    assert DeepSeekConfig().timeout == 12
    assert DeepSeekConfig(timeout=30.0).timeout == 30.0
    assert settings_file.read_text(encoding="utf-8") == original
    assert load_config()["extract_answer_only"] is True


def test_model_and_url_precedence(settings_file, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", "deepseek-reasoner")
    assert DeepSeekConfig().default_model == "deepseek-reasoner"
    settings_file.write_text('{"base_url":"https://file.invalid", "default_model":"deepseek-chat"}')
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.invalid")
    config = DeepSeekConfig()
    assert config.default_model == "deepseek-reasoner"
    assert config.base_url == "https://env.invalid"
    assert DeepSeekConfig(default_model="deepseek-coder").default_model == "deepseek-coder"
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    assert DeepSeekConfig().base_url == "https://file.invalid"


def test_explicit_save_preserves_file_values_without_persisting_environment(settings_file, monkeypatch):
    settings_file.write_text('{"extract_answer_only":true,"custom":"keep"}')
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.invalid")
    assert DeepSeekConfig().set_default_model("deepseek-reasoner")
    assert update_config("extract_answer_only", False)
    assert json.loads(settings_file.read_text()) == {
        "default_model": "deepseek-reasoner", "extract_answer_only": False, "custom": "keep",
    }
