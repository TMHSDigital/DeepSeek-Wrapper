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

    write(config_file, {"default_model": "deepseek-v4-pro", "custom": 1})
    before = config_file.read_text()
    DeepSeekConfig()
    assert config_file.read_text() == before


def test_precedence_argument_env_file_default(config_file, monkeypatch):
    assert DeepSeekConfig().default_model == "deepseek-flash"  # default

    write(config_file, {"default_model": "deepseek-v4-pro", "base_url": "https://file.example/v1", "timeout": 12})
    cfg = DeepSeekConfig()
    assert (cfg.default_model, cfg.base_url, cfg.timeout) == ("deepseek-v4-pro", "https://file.example/v1", 12.0)

    monkeypatch.setenv("DEEPSEEK_DEFAULT_MODEL", "deepseek-env-model")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")
    cfg = DeepSeekConfig()
    assert (cfg.default_model, cfg.base_url) == ("deepseek-env-model", "https://env.example/v1")

    cfg = DeepSeekConfig(default_model="deepseek-flash", base_url="https://arg.example/v1", timeout=30.0)
    assert (cfg.default_model, cfg.base_url, cfg.timeout) == ("deepseek-flash", "https://arg.example/v1", 30.0)


def test_legacy_base_url_variable_still_works(config_file, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_BASE_URL", "https://legacy.example/v1")
    assert DeepSeekConfig().base_url == "https://legacy.example/v1"


def test_update_merges_and_never_writes_env_values_or_key(config_file, monkeypatch):
    write(config_file, {"extract_answer_only": True, "custom": "kept"})
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")

    assert config_manager.update_config("default_model", "deepseek-v4-pro")

    assert json.loads(config_file.read_text()) == {
        "extract_answer_only": True,
        "custom": "kept",
        "default_model": "deepseek-v4-pro",
    }


def test_set_default_model_persists(config_file):
    cfg = DeepSeekConfig()
    assert cfg.set_default_model("deepseek-v4-pro")

    assert json.loads(config_file.read_text()) == {"default_model": "deepseek-v4-pro"}
    assert DeepSeekConfig().default_model == "deepseek-v4-pro"


def test_config_file_location(tmp_path, monkeypatch):
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", None)
    monkeypatch.delenv("DEEPSEEK_CONFIG_FILE", raising=False)
    monkeypatch.chdir(tmp_path)
    assert config_manager.config_file_path() == str(tmp_path / "config.json")

    monkeypatch.setenv("DEEPSEEK_CONFIG_FILE", str(tmp_path / "elsewhere.json"))
    assert config_manager.config_file_path() == str(tmp_path / "elsewhere.json")


def test_unparseable_config_file_is_not_overwritten(config_file):
    config_file.parent.mkdir(parents=True, exist_ok=True)
    broken = '{"default_model": "my-model", "timeout": 120,}'
    config_file.write_text(broken)

    assert config_manager.update_config("extract_answer_only", True) is False
    assert config_file.read_text() == broken


def test_config_writes_leave_no_temp_files(config_file):
    write(config_file, {"custom": 1})
    assert config_manager.update_config("default_model", "m") is True
    assert json.loads(config_file.read_text()) == {"custom": 1, "default_model": "m"}
    assert [p.name for p in config_file.parent.iterdir()] == ["config.json"]


@pytest.mark.parametrize("content", ["[]", '"text"', "3"])
def test_config_file_that_is_not_an_object_is_ignored_and_kept(config_file, content):
    """#145: valid JSON of the wrong shape is treated like an unreadable file."""
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(content)

    assert config_manager.load_config()["default_model"] == config_manager.DEFAULT_CONFIG["default_model"]
    assert config_manager.update_config("extract_answer_only", True) is False
    assert config_file.read_text() == content


def test_a_failed_config_write_keeps_the_old_file(config_file, monkeypatch):
    """#145"""
    write(config_file, {"custom": 1})
    before = config_file.read_text()

    def fail(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(config_manager.os, "replace", fail)
    assert config_manager.update_config("default_model", "m") is False
    assert config_file.read_text() == before
    assert [p.name for p in config_file.parent.iterdir()] == ["config.json"]


@pytest.mark.parametrize("bad", ["thirty", None, 0, -5, True])
def test_invalid_timeout_falls_back_to_default(config_file, bad):
    write(config_file, {"timeout": bad, "max_retries": "x"})
    config = DeepSeekConfig()
    assert config.timeout == 30.0
    assert config.max_retries == 3
