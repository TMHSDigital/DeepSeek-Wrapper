import json

import pytest

from deepseek_wrapper import DeepSeekConfig, config_manager


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "settings" / "config.json"
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(path))
    for name in ("DEEPSEEK_BASE_URL", "DEEPSEEK_API_BASE_URL", "DEEPSEEK_DEFAULT_MODEL", "DEEPSEEK_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-key")
    return path


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_creating_a_config_does_not_write_the_file(config_file):
    DeepSeekConfig()
    assert not config_file.exists()

    write(config_file, {"default_model": "deepseek-reasoner", "custom": 1})
    before = config_file.read_text()
    DeepSeekConfig()
    assert config_file.read_text() == before


def test_precedence_argument_env_file_default(config_file, monkeypatch):
    assert DeepSeekConfig().default_model == "deepseek-chat"  # default

    write(config_file, {"default_model": "deepseek-reasoner", "base_url": "https://file.example/v1", "timeout": 12})
    cfg = DeepSeekConfig()
    assert (cfg.default_model, cfg.base_url, cfg.timeout) == ("deepseek-reasoner", "https://file.example/v1", 12.0)

    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", "deepseek-coder")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")
    cfg = DeepSeekConfig()
    assert (cfg.default_model, cfg.base_url) == ("deepseek-coder", "https://env.example/v1")

    cfg = DeepSeekConfig(default_model="deepseek-chat", base_url="https://arg.example/v1", timeout=30.0)
    assert (cfg.default_model, cfg.base_url, cfg.timeout) == ("deepseek-chat", "https://arg.example/v1", 30.0)


def test_legacy_base_url_variable_still_works(config_file, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_BASE_URL", "https://legacy.example/v1")
    assert DeepSeekConfig().base_url == "https://legacy.example/v1"


def test_update_merges_and_never_writes_env_values_or_key(config_file, monkeypatch):
    write(config_file, {"extract_answer_only": True, "custom": "kept"})
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")

    assert config_manager.update_config("default_model", "deepseek-reasoner")

    assert json.loads(config_file.read_text()) == {
        "extract_answer_only": True,
        "custom": "kept",
        "default_model": "deepseek-reasoner",
    }


def test_set_default_model_persists(config_file):
    cfg = DeepSeekConfig()
    assert cfg.set_default_model("deepseek-reasoner")

    assert json.loads(config_file.read_text()) == {"default_model": "deepseek-reasoner"}
    assert DeepSeekConfig().default_model == "deepseek-reasoner"


def test_config_file_location(tmp_path, monkeypatch):
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", None)
    monkeypatch.delenv("DEEPSEEK_CONFIG_FILE", raising=False)
    monkeypatch.chdir(tmp_path)
    assert config_manager.config_file_path() == str(tmp_path / "config.json")

    monkeypatch.setenv("DEEPSEEK_CONFIG_FILE", str(tmp_path / "elsewhere.json"))
    assert config_manager.config_file_path() == str(tmp_path / "elsewhere.json")
