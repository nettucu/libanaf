"""Shared Tenacity retry helper for async ANAF API calls."""

from __future__ import annotations

import logging

import httpx2
from tenacity import AsyncRetrying, before_sleep_log, retry_if_exception, stop_after_attempt, wait_exponential

from libanaf.config import RetrySettings


def is_transient(error: BaseException) -> bool:
    """Return whether a failed ANAF call is worth retrying: a transport error, a 5xx or a 429.

    Args:
        error: What the call raised.

    Returns:
        bool: ``True`` for a transient failure; a 4xx other than 429 is not retried.
    """
    if isinstance(error, httpx2.HTTPStatusError):
        status = error.response.status_code
        return status >= 500 or status == 429
    return isinstance(error, httpx2.TransportError)


def anaf_retrying(settings: RetrySettings, logger: logging.Logger) -> AsyncRetrying:
    """Return a configured ``AsyncRetrying`` context manager for ANAF API calls.

    Args:
        settings: Retry policy (count, delay, backoff_factor, max_delay).
        logger: Logger used for ``before_sleep`` warning messages.

    Returns:
        AsyncRetrying: Configured Tenacity retry context manager.
    """
    return AsyncRetrying(
        stop=stop_after_attempt(settings.count),
        wait=wait_exponential(
            multiplier=settings.backoff_factor,
            min=settings.delay,
            max=settings.max_delay,
        ),
        retry=retry_if_exception(is_transient),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
