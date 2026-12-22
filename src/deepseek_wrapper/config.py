import logging
import os
from typing import Optional, List
from dotenv import find_dotenv, load_dotenv
from .config_manager import DEFAULT_CONFIG, load_config, update_config

# Settings that come from the environment itself. They win over .env at every start,
# so the web UI cannot change them for good.
SET_OUTSIDE = frozenset(name for name, value in os.environ.items() if value)

# Read .env from the working directory (or the nearest parent), not from
# wherever the package is installed.
# Values are taken literally: "${...}" in a saved setting is never expanded.
load_dotenv(find_dotenv(usecwd=True), interpolate=False)

logger = logging.getLogger(__name__)


class MissingAPIKeyError(ValueError):
    """No DeepSeek API key was given or found in DEEPSEEK_API_KEY."""


class DeepSeekConfig:
    """Configuration for DeepSeek API client."""
    
    DEFAULT_MODEL = DEFAULT_CONFIG["default_model"]

    # Current DeepSeek models. The client asks the API for its model list and
    # uses this one only when that request fails.
    MODELS = [
        "deepseek-flash",
        "deepseek-v4-pro",
    ]

    # Names DeepSeek has retired. A saved or configured one is replaced by
    # DEFAULT_MODEL, since the API no longer serves it.
    RETIRED_MODELS = frozenset({
        "deepseek-chat",
        "deepseek-reasoner",
        "deepseek-coder",
        "deepseek-llm-67b-chat",
        "deepseek-llm-7b-chat",
    })
    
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

        # A space or line break around it would make every request fail.
        self.api_key = str(api_key or config.get("api_key") or "").strip()
        # Without a trailing slash, so "{base_url}/chat/completions" is always one path.
        self.base_url = (base_url or config.get("base_url") or "").rstrip("/")
        self.timeout = float(timeout if timeout is not None else config.get("timeout", 30.0))
        self.max_retries = int(max_retries if max_retries is not None else config.get("max_retries", 3))
        self.default_model = default_model or config.get("default_model") or self.DEFAULT_MODEL

        # Any other model ID is used as given: the API decides what it serves.
        if self.default_model in self.RETIRED_MODELS:
            logger.warning("Model %r has been retired by DeepSeek; using %r instead",
                           self.default_model, self.DEFAULT_MODEL)
            self.default_model = self.DEFAULT_MODEL

        if not self.api_key:
            raise MissingAPIKeyError("DeepSeek API key must be set via argument or DEEPSEEK_API_KEY env var.")

    def get_available_models(self) -> List[str]:
        """Return the built-in list of current models (used when the API list is unavailable)."""
        return list(self.MODELS)
        
    def set_default_model(self, model: str) -> bool:
        """Set the default model and save it to the configuration file.

        The caller checks the name against the models the API offers; this
        only refuses empty and retired names.

        Args:
            model: The model name to set as default

        Returns:
            True if successful, False if the model is not valid
        """
        if model and isinstance(model, str) and model not in self.RETIRED_MODELS:
            self.default_model = model
            update_config("default_model", model)
            return True
        return False 