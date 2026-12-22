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
import tempfile
import threading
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
    # Web UI replies
    "temperature": 1.0,
    "max_tokens": None,  # no limit of ours: DeepSeek decides
    "reasoning": "high",  # how long the model thinks first: one of REASONING_LEVELS
    # Keep chats on disk (see saved_chats.py), and delete them after this many days (0: never)
    "save_chats": True,
    "chat_retention_days": 0,
}

REASONING_LEVELS = ("off", "low", "high", "max")

# Largest max_tokens the web UI accepts: what the DeepSeek API allows for its current models.
MAX_TOKENS_LIMIT = 393216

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

# Serializes read-modify-write cycles on the config file.
_save_lock = threading.Lock()


class ConfigFileError(ValueError):
    """The config file exists but is not a JSON object."""


def _read_file(path: str, strict: bool = False) -> Dict[str, Any]:
    """Parsed contents of the config file ({} if it does not exist).

    An unreadable file is logged and treated as empty, unless ``strict``,
    in which case ConfigFileError is raised so that callers do not write
    over it.
    """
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
        if not isinstance(data, dict):
            raise ValueError("the top level is not a JSON object")
    except Exception as e:
        message = f"Config file {path} could not be read ({e}); using defaults"
        if strict:
            raise ConfigFileError(message) from e
        logger.error(message)
        return {}
    _file_cache[path] = (stamp, data)
    return dict(data)


def _validated(config: Dict[str, Any]) -> Dict[str, Any]:
    """Replace unusable values with the defaults, with a warning."""
    checks = {
        "timeout": lambda v: float(v) > 0,
        "max_retries": lambda v: int(v) >= 0 and float(v) == int(v),
        "temperature": lambda v: 0 <= float(v) <= 2,
        "max_tokens": lambda v: 1 <= int(v) <= MAX_TOKENS_LIMIT and float(v) == int(v),
        "reasoning": lambda v: v in REASONING_LEVELS,
        "chat_retention_days": lambda v: 0 <= float(v) < float("inf"),
    }
    for key, ok in checks.items():
        value = config.get(key)
        try:
            valid = value == DEFAULT_CONFIG[key] or (
                value is not None and not isinstance(value, bool) and ok(value))
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            logger.warning("Ignoring invalid %r value %r in the config file; using %r",
                           key, value, DEFAULT_CONFIG[key])
            config[key] = DEFAULT_CONFIG[key]
    return config


def _write_atomically(path: str, text: str) -> None:
    """Replace ``path`` with ``text`` so that a crash never leaves it half written."""
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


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
    _validated(config)
    for key, names in ENV_VARS.items():
        for name in names:
            if os.getenv(name):
                config[key] = os.getenv(name)
                break
    return config


def save_config(config: Dict[str, Any], config_file: Optional[str] = None) -> bool:
    """
    Write the given settings into the config file, keeping keys it already has.

    The API key is never written. If the existing file cannot be parsed,
    nothing is written (the file is left for the user to fix) and False is
    returned.

    Args:
        config: Dictionary containing configuration values.
        config_file: Path to the config file. If None, uses config_file_path().

    Returns:
        True if successful, False otherwise.
    """
    path = config_file_path(config_file)
    try:
        with _save_lock:
            data = _read_file(path, strict=True)
            data.update({k: v for k, v in config.items() if k != "api_key"})
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            _write_atomically(path, json.dumps(data, indent=2))
            _file_cache.pop(path, None)
        logger.info(f"Saved configuration to {path}")
        return True
    except ConfigFileError as e:
        logger.error("%s. Not saving, so the file is not overwritten.", e)
        return False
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
