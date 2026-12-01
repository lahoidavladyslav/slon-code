"""Retry policy shared by HTTP adapters: retry only on 429 and 5xx."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

import httpx

from slon.llm.types import LLMError

T = TypeVar("T")

RETRYABLE = {429, 500, 502, 503, 504}


class RetryableStatus(Exception):
    def __init__(self, status: int, retry_after: float | None) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after


def raise_for_status(resp: httpx.Response) -> None:
    if resp.status_code in RETRYABLE:
        ra = resp.headers.get("retry-after")
        try:
            retry_after = float(ra) if ra else None
        except ValueError:
            retry_after = None
        raise RetryableStatus(resp.status_code, retry_after)
    if resp.status_code >= 400:
        resp.read()
        raise LLMError(f"HTTP {resp.status_code}: {resp.text[:500]}")


def with_retries[T](
    fn: Callable[[], T],
    *,
    attempts: int = 4,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run fn; on RetryableStatus back off exponentially. Other errors propagate at once."""
    for i in range(attempts):
        try:
            return fn()
        except RetryableStatus as e:
            if i == attempts - 1:
                raise LLMError(f"giving up after {attempts} attempts: {e}") from e
            sleep(e.retry_after if e.retry_after is not None else base_delay * 2**i)
    raise AssertionError("unreachable")
