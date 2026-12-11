import os
from typing import Optional, List
from dotenv import load_dotenv
from .config_manager import load_config, update_config

load_dotenv()

class DeepSeekConfig:
    """Configuration for DeepSeek API client."""
    
    # Available DeepSeek models
    MODELS = [
        "deepseek-chat",
        "deepseek-coder",
        "deepseek-llm-67b-chat",
        "deepseek-llm-7b-chat",
        "deepseek-reasoner",
    ]
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        default_model: Optional[str] = None,
    ):
        """Resolve each setting as: argument > environment variable > config file > default.

        Creating a config never writes the config file; see config_manager.
        """
        config = load_config()

        self.api_key = api_key or config.get("api_key")
        self.base_url = base_url or config.get("base_url")
        self.timeout = float(timeout if timeout is not None else config.get("timeout", 30.0))
        self.max_retries = int(max_retries if max_retries is not None else config.get("max_retries", 3))
        self.default_model = default_model or config.get("default_model") or "deepseek-chat"

        # Validate that the default model is in the list of available models
        if self.default_model not in self.MODELS:
            self.default_model = "deepseek-chat"  # Fallback to default model

        if not self.api_key:
            raise ValueError("DeepSeek API key must be set via argument or DEEPSEEK_API_KEY env var.")

    def get_available_models(self) -> List[str]:
        """Return a list of available models."""
        return self.MODELS
        
    def set_default_model(self, model: str) -> bool:
        """Set the default model and save it to the configuration file.
        
        Args:
            model: The model name to set as default
            
        Returns:
            True if successful, False if the model is not valid
        """
        if model in self.MODELS:
            self.default_model = model
            update_config("default_model", model)
            return True
        return False 