"""Settings file handling.

Precedence for every setting, highest first:
constructor argument (DeepSeekConfig only) > environment variable >
config file > built-in default.

The config file is ``$DEEPSEEK_CONFIG_FILE`` if set, otherwise
``config.json`` in the current working directory. It is only written when
a setting is changed explicitly (``update_config``), never on load, and
writes merge into the file's existing contents.
"""
import os
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# Overrides the config file location when set (tests use this).
DEFAULT_CONFIG_FILE: Optional[str] = None

# Default configuration values
DEFAULT_CONFIG = {
    "api_key": None,
    "base_url": "https://api.deepseek.com/v1",
    "default_model": "deepseek-flash",
    "timeout": 30.0,
    "max_retries": 3,
    "extract_answer_only": False  # Added setting to control answer extraction
}

# Environment variables for each setting; the first one that is set wins.
ENV_VARS = {
    "api_key": ("DEEPSEEK_API_KEY",),
    "base_url": ("DEEPSEEK_BASE_URL", "DEEPSEEK_API_BASE_URL"),  # second is the legacy name
    "default_model": ("DEEPSEEK_DEFAULT_MODEL",),
}


def config_file_path(config_file: Optional[str] = None) -> str:
    """Resolve which config file to use."""
    return (
        config_file
        or DEFAULT_CONFIG_FILE
        or os.getenv("DEEPSEEK_CONFIG_FILE")
        or os.path.join(os.getcwd(), "config.json")
    )


# path -> ((mtime_ns, size), parsed contents); avoids re-reading on every request
_file_cache: Dict[str, Any] = {}


def _read_file(path: str) -> Dict[str, Any]:
    try:
        st = os.stat(path)
    except OSError:
        _file_cache.pop(path, None)
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    cached = _file_cache.get(path)
    if cached and cached[0] == stamp:
        return dict(cached[1])
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data = data if isinstance(data, dict) else {}
    except Exception as e:
        logger.error(f"Error loading config file {path}: {str(e)}")
        return {}
    _file_cache[path] = (stamp, data)
    return dict(data)


def load_config(config_file: Optional[str] = None) -> Dict[str, Any]:
    """
    Load the effective configuration: defaults, then the file, then env vars.

    Args:
        config_file: Path to the config file. If None, uses config_file_path().

    Returns:
        Dictionary containing configuration values.
    """
    config = DEFAULT_CONFIG.copy()
    config.update(_read_file(config_file_path(config_file)))
    for key, names in ENV_VARS.items():
        for name in names:
            if os.getenv(name):
                config[key] = os.getenv(name)
                break
    return config


def save_config(config: Dict[str, Any], config_file: Optional[str] = None) -> bool:
    """
    Write the given settings into the config file, keeping keys it already has.

    The API key is never written.

    Args:
        config: Dictionary containing configuration values.
        config_file: Path to the config file. If None, uses config_file_path().

    Returns:
        True if successful, False otherwise.
    """
    path = config_file_path(config_file)
    try:
        data = _read_file(path)
        data.update({k: v for k, v in config.items() if k != "api_key"})
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        _file_cache.pop(path, None)
        logger.info(f"Saved configuration to {path}")
        return True
    except Exception as e:
        logger.error(f"Error saving config file {path}: {str(e)}")
        return False


def update_config(key: str, value: Any, config_file: Optional[str] = None) -> bool:
    """
    Update a specific configuration value in the config file.

    Args:
        key: Configuration key to update.
        value: New value to set.
        config_file: Path to the config file. If None, uses config_file_path().

    Returns:
        True if successful, False otherwise.
    """
    return save_config({key: value}, config_file)


def get_config_value(key: str, config_file: Optional[str] = None) -> Any:
    """
    Get a specific configuration value.

    Args:
        key: Configuration key to retrieve.
        config_file: Path to the config file. If None, uses config_file_path().

    Returns:
        The value for the specified key, or None if the key doesn't exist.
    """
    return load_config(config_file).get(key)
