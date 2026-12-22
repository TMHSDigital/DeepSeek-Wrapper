import os
import re
from typing import Optional

_KEYS = re.compile(r"(?is)bearer\s.*|sk-[a-z0-9_-]{6,}")


def without_key(text: str) -> str:
    """An error text with every API key in it taken out: some name the header they could not send."""
    text = _KEYS.sub("[key hidden]", text)
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    return text.replace(key, "[key hidden]") if len(key) > 7 else text


class DeepSeekAPIError(Exception):
    """Raised for API errors from DeepSeek.

    ``status_code`` is the HTTP status when the error came from an HTTP
    response, and ``None`` for transport errors and unexpected failures.
    """

    def __init__(self, message: str = "", status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code

    @property
    def retryable(self) -> bool:
        """Whether retrying the same request could succeed.

        Client errors (4xx) are final, except 429 (rate limited).
        """
        if self.status_code is None:
            return True
        return self.status_code == 429 or self.status_code >= 500


class DeepSeekAuthError(DeepSeekAPIError):
    """Raised for authentication errors from DeepSeek."""

    def __init__(self, message: str = "Invalid or missing API key.", status_code: Optional[int] = 401):
        super().__init__(message, status_code)

    @property
    def retryable(self) -> bool:
        return False
