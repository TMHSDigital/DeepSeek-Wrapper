# Utils package for DeepSeek Wrapper 
import functools
import time
import logging
import asyncio
import inspect
from typing import Callable, Any, TypeVar
from ..errors import without_key
from .realtime import get_realtime_info


def describe_error(e: BaseException) -> str:
    """A readable message for an exception, naming its type when its text is empty."""
    text = without_key(str(e))
    return f"{type(e).__name__}: {text}" if text else type(e).__name__

T = TypeVar('T')
logger = logging.getLogger(__name__)

def _is_retryable(error: Exception) -> bool:
    """Errors can opt out of retries with a ``retryable`` attribute (4xx API errors do)."""
    return getattr(error, "retryable", True)


def _attempt_limit(args: tuple, default: int) -> int:
    """Use ``self.config.max_retries`` (total attempts) when the wrapped method has one."""
    config = getattr(args[0], "config", None) if args else None
    value = getattr(config, "max_retries", None)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return default


def retry(max_attempts: int = 3, base_delay: float = 1.0, backoff_factor: float = 2.0):
    """
    Decorator for retrying a function if it raises an exception.
    
    Args:
        max_attempts: Maximum number of attempts to try the function
        base_delay: Initial delay between retries in seconds
        backoff_factor: Multiplicative factor to increase delay between retries
        
    Returns:
        Decorated function
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            attempts = 0
            delay = base_delay
            
            limit = _attempt_limit(args, max_attempts)
            while attempts < limit:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    attempts += 1
                    if not _is_retryable(e):
                        raise
                    if attempts >= limit:
                        logger.error(f"Failed after {limit} attempts: {describe_error(e)}")
                        raise
                    
                    logger.warning(f"Attempt {attempts} failed: {describe_error(e)}. Retrying in {delay:.1f}s...")
                    time.sleep(delay)
                    delay *= backoff_factor
            
            # This should never be reached, but just in case
            raise RuntimeError(f"Failed after {limit} attempts")
        
        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> T:
            attempts = 0
            delay = base_delay
            
            limit = _attempt_limit(args, max_attempts)
            while attempts < limit:
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    attempts += 1
                    if not _is_retryable(e):
                        raise
                    if attempts >= limit:
                        logger.error(f"Failed after {limit} attempts: {describe_error(e)}")
                        raise
                    
                    logger.warning(f"Attempt {attempts} failed: {describe_error(e)}. Retrying in {delay:.1f}s...")
                    await asyncio.sleep(delay)
                    delay *= backoff_factor
            
            # This should never be reached, but just in case
            raise RuntimeError(f"Failed after {limit} attempts")
        
        # Return the appropriate wrapper based on whether the function is async or not
        if inspect.iscoroutinefunction(func):
            return async_wrapper
        else:
            return wrapper
    
    return decorator

# Export the functions
__all__ = ['retry', 'get_realtime_info'] 