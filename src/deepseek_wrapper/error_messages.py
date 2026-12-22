"""What the web UI says when a reply fails: what happened, then what to do about it."""
from typing import Tuple

from deepseek_wrapper.config import MissingAPIKeyError
from deepseek_wrapper.errors import DeepSeekAPIError, without_key


def explain_error(error: BaseException) -> Tuple[str, str]:
    """Return (what happened, what to do) in plain words for an error raised while answering."""
    detail = without_key(str(error)).strip()
    status = getattr(error, "status_code", None)
    if isinstance(error, MissingAPIKeyError):
        return ("No DeepSeek API key is set.",
                "Enter it in the box at the top of the page, or set DEEPSEEK_API_KEY and restart.")
    if status == 401:
        return "DeepSeek did not accept the API key.", "Check DEEPSEEK_API_KEY in the .env file, then restart the app."
    if status == 402:
        return "Your DeepSeek account is out of credit.", "Add credit at platform.deepseek.com, then try again."
    if status == 429:
        return "DeepSeek is getting too many requests from this key.", "Wait a minute, then try again."
    if status in (400, 422):
        if "context" in detail.lower() or "too long" in detail.lower():
            return "This chat is too long for the model.", "Start a new chat, or set a lower MAX_CONTEXT_TOKENS."
        return "DeepSeek could not accept this request.", f"Details: {detail}"
    if status is not None and status >= 500:
        return ("DeepSeek is not available right now.",
                f"This usually passes. Wait a moment, then try again. Details: {detail}")
    if isinstance(error, DeepSeekAPIError) and status is None:
        if "timed out" in detail:
            return ("DeepSeek took too long to answer.",
                    "Try again. If it keeps happening, raise the timeout in config.json.")
        if "Could not connect" in detail:
            return "Could not reach DeepSeek.", "Check your internet connection, then try again."
        if "closed before the reply was complete" in detail:
            return "The connection to DeepSeek dropped before the reply was finished.", "Try again."
    return "Something went wrong while answering.", f"Details: {detail or type(error).__name__}"
