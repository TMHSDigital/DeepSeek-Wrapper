import logging
import os
import xml.etree.ElementTree as ET
from typing import Dict, Any

from .base import RetryableError, SettingsRefused, SettingsUnchecked, Tool

logger = logging.getLogger(__name__)

class WolframAlphaTool(Tool[Dict[str, Any]]):
    """Tool for querying the Wolfram Alpha knowledge base for factual information."""
    
    name = "wolfram_alpha"
    settings = {"WOLFRAM_ALPHA_APP_ID": True}
    description = "Query Wolfram Alpha for factual information, calculations, or data"
    parameters = {
        "query": {
            "type": "string",
            "description": "The query to send to Wolfram Alpha (e.g., 'mass of earth', 'solve x^2 + 2x - 3 = 0', 'population of France')"
        },
        "units": {
            "type": "string",
            "description": "Preferred unit system ('metric' or 'imperial')",
            "enum": ["metric", "imperial"],
            "default": "metric"
        },
        "timeout": {
            "type": "integer",
            "description": "Timeout in seconds for the API call",
            "minimum": 1,
            "maximum": 30,
            "default": 10
        }
    }
    required_params = ["query"]
    
    def is_configured(self):
        return bool(self.app_id)

    def __init__(self, **kwargs):
        """Initialize the Wolfram Alpha tool with optional configuration.
        
        Args:
            app_id: Optional Wolfram Alpha App ID
            rate_limit: Maximum requests per minute (default: 5)
        """
        super().__init__(**kwargs)
        
        # Get API credentials from environment or config
        self.app_id = kwargs.get("app_id") or os.getenv("WOLFRAM_ALPHA_APP_ID")
        
        # Rate limiting
        self.rate_limit = kwargs.get("rate_limit", 5)  # requests per minute
        self.request_timestamps = []
        # One retry for timeouts, connection errors and server errors.
        self.retry_attempts = kwargs.get("retry_attempts", 1)
        self.retry_delay = kwargs.get("retry_delay", 1)  # seconds
        self.retry_backoff = kwargs.get("retry_backoff", 2)
    
    def check_settings(self) -> None:
        response = self._ask_once("https://api.wolframalpha.com/v2/query",
                                  {"input": "1+1", "appid": self.app_id, "format": "plaintext"}, "Wolfram Alpha")
        try:
            # From the Wolfram Alpha API over HTTPS; expat does not resolve external entities.
            root = ET.fromstring(response.content)  # nosec B314
        except ET.ParseError:
            root = None
        if response.status_code in (401, 403) or (root is not None and root.get("error") == "true"):
            raise SettingsRefused("Wolfram Alpha did not accept this App ID. Check that you copied all of it, or make "
                                  "a new one at developer.wolframalpha.com.")
        if response.status_code != 200 or root is None or root.tag != "queryresult":
            raise SettingsUnchecked("Wolfram Alpha could not say whether the App ID works "
                                    f"(status {response.status_code}). Try again later.")

    def _run(self, query: str, units: str = "metric", timeout: int = 10) -> Dict[str, Any]:
        """Query Wolfram Alpha for information.
        
        Args:
            query: The query to send to Wolfram Alpha
            units: Preferred unit system ('metric' or 'imperial')
            timeout: Timeout in seconds for the API call
            
        Returns:
            Dictionary containing the results and metadata
        """
        # Apply rate limiting
        self._apply_rate_limit()
        
        # Sanitize inputs
        query = query.strip()
        units = units.lower() if units in ["metric", "imperial"] else "metric"
        timeout = max(1, min(30, timeout))  # Clamp between 1 and 30
        
        self.logger.info(f"Querying Wolfram Alpha (units: {units})")
        
        # Failures raise, so Tool.run reports them as failed results.
        if not self.app_id:
            raise RuntimeError("Wolfram Alpha is not configured: set WOLFRAM_ALPHA_APP_ID")
        return self._query_wolfram_api(query, units, timeout)
    
    def _query_wolfram_api(self, query: str, units: str, timeout: int) -> Dict[str, Any]:
        """Query the Wolfram Alpha API and process the response."""
        # Use the Full Results API for detailed response
        base_url = "https://api.wolframalpha.com/v2/query"
        
        params = {
            "input": query,
            "appid": self.app_id,
            "format": "plaintext",
            "output": "xml",
            "units": units,
            "podtimeout": "2",  # Pod computation timeout
            "formattimeout": "4"  # Formatting timeout
        }
        
        def check(response):
            if response.status_code == 200:
                return
            error = f"Wolfram Alpha API returned status code {response.status_code}"
            if response.status_code >= 500 or response.status_code == 429:
                raise RetryableError(error)
            raise Exception(error)

        response = self._get_with_retries(base_url, params, "Wolfram Alpha", check, timeout=timeout)
        
        # Parse XML response
        # The XML comes from the Wolfram Alpha API over HTTPS; Python's expat parser
        # does not resolve external entities.
        root = ET.fromstring(response.content)  # nosec B314
        
        # Check if query was successful
        success = root.get('success') == 'true'
        error = root.get('error') == 'true'
        
        if error:
            error_msg = root.find('.//error/msg')
            error_text = error_msg.text if error_msg is not None else "Unknown error"
            raise Exception(f"Wolfram Alpha error: {error_text}")
        
        # Extract pods and their contents
        pods = []
        texts = []
        
        for pod in root.findall('.//pod'):
            pod_title = pod.get('title', '')
            pod_data = {
                "title": pod_title,
                "subpods": []
            }
            
            for subpod in pod.findall('.//subpod'):
                plaintext_elem = subpod.find('.//plaintext')
                if plaintext_elem is not None and plaintext_elem.text:
                    text = plaintext_elem.text.strip()
                    if text:
                        pod_data["subpods"].append({
                            "text": text,
                            "title": subpod.get('title', '')
                        })
                        texts.append(f"{pod_title}: {text}")
            
            if pod_data["subpods"]:
                pods.append(pod_data)
        
        # Create the result structure
        result = {
            "query": query,
            "success": success,
            "pods": pods,
            "texts": texts,
            "units": units
        }
        
        return result
