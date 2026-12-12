import time
import logging
import requests
from typing import Dict, Any, List
import os

from .base import Tool

logger = logging.getLogger(__name__)

QUOTA_REASONS = {"dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}


def is_quota_error(response) -> bool:
    """True when a Google API error response says a quota or rate limit was reached."""
    try:
        error = (response.json() or {}).get("error") or {}
    except Exception:
        return False
    reasons = {e.get("reason") for e in error.get("errors") or [] if isinstance(e, dict)}
    details = {d.get("reason") for d in error.get("details") or [] if isinstance(d, dict)}
    return bool((reasons | details) & QUOTA_REASONS) or "quota" in str(error.get("message", "")).lower()


class WebSearchTool(Tool[Dict[str, Any]]):
    """Tool for searching the web for information."""
    
    name = "web_search"
    settings = {"SEARCH_API_KEY": True, "SEARCH_ENGINE_ID": True}
    description = "Search the web for real-time information on a given query"
    parameters = {
        "query": {
            "type": "string",
            "description": "The search query to look up information for"
        },
        "num_results": {
            "type": "integer",
            "description": "Number of search results to return (1-10)",
            "minimum": 1,
            "maximum": 10,
            "default": 3
        },
        "safe_search": {
            "type": "boolean", 
            "description": "Whether to enable safe search filtering",
            "default": True
        }
    }
    required_params = ["query"]
    
    def __init__(self, **kwargs):
        """Initialize the web search tool with optional configuration.
        
        Args:
            api_key: Optional API key for search service
            search_engine_id: Optional search engine ID for custom search
            rate_limit: Maximum requests per minute (default: 10)
        """
        super().__init__(**kwargs)
        
        # Get API keys from environment or config
        self.api_key = kwargs.get("api_key") or os.getenv("SEARCH_API_KEY")
        self.search_engine_id = kwargs.get("search_engine_id") or os.getenv("SEARCH_ENGINE_ID")
        
        # Validate API credentials
        self._validate_api_credentials()
        
        # Rate limiting
        self.rate_limit = kwargs.get("rate_limit", 10)  # requests per minute
        self.request_timestamps = []
        
        # Last API validation time
        self.last_api_validation = None
        self.api_validation_ttl = 3600  # Re-validate API key once per hour
        
        # Network status
        self.network_error_count = 0
        self.last_network_error = None
        
        # Retry settings
        self.retry_attempts = kwargs.get("retry_attempts", 3)
        self.retry_delay = kwargs.get("retry_delay", 1)  # seconds
        self.retry_backoff = kwargs.get("retry_backoff", 2)  # exponential backoff multiplier
        
    def _validate_api_credentials(self):
        """Validate API credentials and log appropriate warnings."""
        self.has_valid_credentials = False
        
        if not self.api_key:
            logger.warning("WebSearchTool: No API key configured (SEARCH_API_KEY not set)")
        elif len(self.api_key) < 10:  # Simple length check for likely invalid keys
            logger.warning(f"WebSearchTool: API key looks suspicious (length: {len(self.api_key)})")
        
        if not self.search_engine_id:
            logger.warning("WebSearchTool: No search engine ID configured (SEARCH_ENGINE_ID not set)")
        
        # Check if we have all required credentials
        if self.api_key and self.search_engine_id:
            self.has_valid_credentials = True
            logger.info("WebSearchTool: Valid API credentials detected")
            
            # Basic key format validation for Google API keys
            if not self.api_key.startswith("AIza"):
                logger.warning("WebSearchTool: API key doesn't match expected Google API key format")
        
        # Schedule a validation on first use
        self.last_api_validation = None
    
    def _test_api_key(self) -> bool:
        """Test the API key with a simple API call to validate it works.
        
        Returns:
            bool: True if the API key is valid, False otherwise
        """
        current_time = time.time()
        
        # Skip validation if we've validated recently
        if (self.last_api_validation and 
            current_time - self.last_api_validation < self.api_validation_ttl):
            return self.has_valid_credentials
        
        if not self.api_key or not self.search_engine_id:
            self.has_valid_credentials = False
            return False
        
        try:
            # Use a simple, quick API call to test the key
            test_url = "https://www.googleapis.com/customsearch/v1"
            params = {
                "key": self.api_key,
                "cx": self.search_engine_id,
                "q": "test",  # Simple query that will always work
                "num": 1  # Just get one result to minimize quota usage
            }
            
            response = requests.get(test_url, params=params, timeout=5)
            
            if response.status_code == 200:
                self.has_valid_credentials = True
                self.logger.info("WebSearchTool: API key validated successfully")
            elif response.status_code == 400:
                error_data = response.json()
                if 'error' in error_data:
                    error_reason = error_data['error'].get('message', 'Unknown error')
                    self.logger.error(f"WebSearchTool: API key validation error (400): {error_reason}")
                    if 'API key' in error_reason:
                        self.has_valid_credentials = False
            elif response.status_code == 403 and is_quota_error(response):
                # Out of quota for now: the key itself is fine.
                self.logger.warning("WebSearchTool: search quota exceeded during key validation")
            elif response.status_code == 403:
                self.has_valid_credentials = False
                self.logger.error("WebSearchTool: API key validation error (403): Forbidden - likely API key restrictions")
            else:
                # Other error codes might not indicate an invalid key
                self.logger.warning(f"WebSearchTool: API key validation returned status code {response.status_code}")
            
            # Update last validation time regardless of result
            self.last_api_validation = current_time
            
            return self.has_valid_credentials
        except Exception as e:
            # Only the type: the error text can contain the request URL with the key.
            self.logger.error("WebSearchTool: Error validating API key (%s)", type(e).__name__)
            # Network errors don't necessarily mean the key is invalid,
            # so we don't change the existing validation status
            self.last_api_validation = current_time
            return self.has_valid_credentials
    
    def _run(self, query: str, num_results: int = 3, safe_search: bool = True) -> Dict[str, Any]:
        """Search the web for information.
        
        Args:
            query: The search query to look up
            num_results: Number of search results to return (1-10)
            safe_search: Whether to enable safe search filtering
            
        Returns:
            Dictionary containing search results and metadata
        """
        # Apply rate limiting
        self._apply_rate_limit()
        
        # Sanitize inputs
        query = query.strip()
        num_results = max(1, min(10, num_results))  # Clamp between 1 and 10
        
        # Log the search attempt
        self.logger.info(f"Searching the web (max results: {num_results})")
        
        # Validate credentials on first use or if validation has expired
        if (not self.last_api_validation or
                time.time() - self.last_api_validation > self.api_validation_ttl):
            self._test_api_key()

        # Without working credentials there is nothing real to return. Raise so
        # Tool.run reports a failed result instead of invented search results.
        if not self.has_valid_credentials:
            raise RuntimeError(
                "Web search is not available: SEARCH_API_KEY and SEARCH_ENGINE_ID "
                "must be set to valid Google Custom Search credentials"
            )

        # Errors from the search request propagate to Tool.run as a failure.
        results = self._perform_real_search(query, num_results, safe_search)

        # Reset network error count on success
        self.network_error_count = 0
        self.last_network_error = None

        return {
            "query": query,
            "results": results,
            "num_results": len(results),
            "timestamp": time.time()
        }

    def _perform_real_search(self, query: str, num_results: int, safe_search: bool) -> List[Dict[str, str]]:
        """Perform a real search using an external API."""
        # Google Custom Search API example
        url = "https://www.googleapis.com/customsearch/v1"
        params = {
            "key": self.api_key,
            "cx": self.search_engine_id,
            "q": query,
            "num": num_results,
            "safe": "active" if safe_search else "off"
        }
        
        response = None
        last_error = None
        
        for attempt in range(self.retry_attempts + 1):
            try:
                response = requests.get(url, params=params, timeout=10)
                
                # Log rate limit information if available in headers
                if 'X-RateLimit-Limit' in response.headers:
                    self.logger.info(f"Search API rate limits - "
                                    f"Limit: {response.headers.get('X-RateLimit-Limit')}, "
                                    f"Remaining: {response.headers.get('X-RateLimit-Remaining')}")
                
                if response.status_code == 200:
                    break
                
                elif response.status_code == 400:
                    error_data = response.json()
                    if 'error' in error_data:
                        error_reason = error_data['error'].get('message', 'Unknown error')
                        self.logger.error(f"Search API error (400): {error_reason}")
                        # Check for invalid API key
                        if 'API key' in error_reason:
                            self.has_valid_credentials = False
                            self.logger.error("Invalid API key detected, disabling real search")
                    last_error = f"Search API error: {error_reason if 'error_reason' in locals() else 'Bad Request'}"
                    break  # Don't retry on invalid key or bad request
                
                elif response.status_code == 403 and is_quota_error(response):
                    self.logger.warning("Search API quota exceeded (403)")
                    last_error = "Search quota exceeded; try again later"
                    break  # Retrying now would hit the same quota
                    
                elif response.status_code == 403:
                    self.logger.error("Search API error (403): Forbidden - likely API key restrictions")
                    self.has_valid_credentials = False
                    last_error = "Search API access forbidden (restricted or invalid key)"
                    break  # Don't retry on forbidden
                    
                elif response.status_code == 429:
                    # Rate limit hit - always retry with backoff
                    self.logger.warning("Search API rate limit hit (429)")
                    if attempt < self.retry_attempts:
                        sleep_time = self.retry_delay * (self.retry_backoff ** attempt)
                        self.logger.info(f"Retrying in {sleep_time}s (attempt {attempt+1}/{self.retry_attempts})")
                        time.sleep(sleep_time)
                        continue
                    last_error = "Search API rate limit exceeded"
                    break
                
                else:
                    # Other error - retry with backoff
                    error_msg = f"Search API returned status code {response.status_code}"
                    try:
                        error_data = response.json()
                        if 'error' in error_data and 'message' in error_data['error']:
                            error_msg += f": {error_data['error']['message']}"
                    except:
                        if response.text:
                            error_msg += f": {response.text}"
                    
                    if attempt < self.retry_attempts:
                        sleep_time = self.retry_delay * (self.retry_backoff ** attempt)
                        self.logger.warning(f"{error_msg}. Retrying in {sleep_time}s (attempt {attempt+1}/{self.retry_attempts})")
                        time.sleep(sleep_time)
                        last_error = error_msg
                        continue
                    last_error = error_msg
                    break
                
            except requests.exceptions.Timeout:
                self.network_error_count += 1
                self.last_network_error = time.time()
                
                if attempt < self.retry_attempts:
                    sleep_time = self.retry_delay * (self.retry_backoff ** attempt)
                    self.logger.info(f"Request timed out, retrying in {sleep_time} seconds (attempt {attempt+1}/{self.retry_attempts})")
                    time.sleep(sleep_time)
                    last_error = "Search request timed out, please try again"
                    continue
                last_error = "Search request timed out after multiple attempts"
                break
            
            except requests.exceptions.ConnectionError:
                self.network_error_count += 1
                self.last_network_error = time.time()
                
                if attempt < self.retry_attempts:
                    sleep_time = self.retry_delay * (self.retry_backoff ** attempt)
                    self.logger.info(f"Connection error, retrying in {sleep_time} seconds (attempt {attempt+1}/{self.retry_attempts})")
                    time.sleep(sleep_time)
                    last_error = "Connection error when accessing search service"
                    continue
                last_error = "Connection error when accessing search service after multiple attempts"
                break
            except requests.exceptions.RequestException as e:
                # Other request failures; their text holds the URL with the API key.
                last_error = f"Search request failed ({type(e).__name__})"
                break
        
        # Handle errors after all retries
        if not response or response.status_code != 200:
            if last_error:
                raise Exception(last_error)
            raise Exception("Failed to get search results")
        
        try:
            data = response.json()
        except ValueError:
            raise Exception("Invalid JSON response from search service")
        
        results = []
        
        if "items" in data:
            for item in data["items"]:
                results.append({
                    "title": item.get("title", ""),
                    "link": item.get("link", ""),
                    "snippet": item.get("snippet", ""),
                    "source": "Google Custom Search"
                })
        return results
    
    def get_status(self) -> Dict[str, Any]:
        """Get additional status information specific to the web search tool."""
        status = super().get_status()
        
        # Add web search-specific information
        status.update({
            "search_engine_id": bool(self.search_engine_id),
            "api_key_validated": self.last_api_validation is not None,
            "api_validation_age": int(time.time() - self.last_api_validation) if self.last_api_validation else None,
            "network_errors": self.network_error_count
        })
        
        if self.last_network_error:
            status["last_network_error"] = time.strftime("%Y-%m-%d %H:%M:%S", 
                                                        time.localtime(self.last_network_error))
            status["last_error_age"] = int(time.time() - self.last_network_error)
        
        return status 