import os
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# Default configuration values
DEFAULT_CONFIG = {
    "api_key": None,
    "base_url": "https://api.deepseek.com/v1",
    "default_model": "deepseek-chat",
    "timeout": 30.0,
    "max_retries": 3,
    "extract_answer_only": False  # Added setting to control answer extraction
}

def _config_path(config_file: Optional[str] = None) -> str:
    return os.path.abspath(config_file or os.getenv("DEEPSEEK_CONFIG_FILE") or "config.json")


def _load_saved_config(config_file: str) -> Dict[str, Any]:
    try:
        with open(config_file, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.error("Error loading config file %s: %s", config_file, e)
        return {}


def load_config(config_file: Optional[str] = None) -> Dict[str, Any]:
    """Read configuration without writing it. Environment overrides the file."""
    config = {**DEFAULT_CONFIG, **_load_saved_config(_config_path(config_file))}
    overrides = {
        "api_key": os.getenv("DEEPSEEK_API_KEY"),
        "base_url": os.getenv("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_API_BASE_URL"),
        "default_model": os.getenv("DEEPSEEK_DEFAULT_MODEL"),
    }
    config.update({key: value for key, value in overrides.items() if value})
    return config


def save_config(config: Dict[str, Any], config_file: Optional[str] = None) -> bool:
    """
    Save configuration to a JSON file.
    
    Args:
        config: Dictionary containing configuration values.
        config_file: Path to the config file. If None, uses the default path.
        
    Returns:
        True if successful, False otherwise.
    """
    config_file = _config_path(config_file)
    
    try:
        # Create directory if it doesn't exist
        os.makedirs(os.path.dirname(config_file), exist_ok=True)
        
        # Don't save API key to config file for security reasons
        save_config = config.copy()
        if "api_key" in save_config:
            save_config["api_key"] = None
            
        with open(config_file, "w", encoding="utf-8") as f:
            json.dump(save_config, f, indent=2)
            
        logger.info(f"Saved configuration to {config_file}")
        return True
    except Exception as e:
        logger.error(f"Error saving config file {config_file}: {str(e)}")
        return False

def update_config(key: str, value: Any, config_file: Optional[str] = None) -> bool:
    """
    Update a specific configuration value and save it.
    
    Args:
        key: Configuration key to update.
        value: New value to set.
        config_file: Path to the config file. If None, uses the default path.
        
    Returns:
        True if successful, False otherwise.
    """
    config_file = _config_path(config_file)
    config = _load_saved_config(config_file)
    config[key] = value
    return save_config(config, config_file)

def get_config_value(key: str, config_file: Optional[str] = None) -> Any:
    """
    Get a specific configuration value.
    
    Args:
        key: Configuration key to retrieve.
        config_file: Path to the config file. If None, uses the default path.
        
    Returns:
        The value for the specified key, or None if the key doesn't exist.
    """
    config = load_config(config_file)
    return config.get(key)
