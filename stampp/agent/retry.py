"""Exponential backoff with jitter. This is the only retry policy: adapters make one attempt."""

import time
from collections.abc import Callable
from typing import Protocol

from stampp.llm.base import ModelError
from stampp.schemas import Model

_RETRYABLE_STATUSES = {429, 500, 502, 503, 504, 529}
# A 429 that cannot succeed until someone raises the limit.
_PERMANENT_CODES = {"enforced_spend_limit_reached"}


class Clock(Protocol):
    def now(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class RetryPolicy(Model):
    max_attempts: int
    deadline_seconds: float
    base_delay_seconds: float
    max_delay_seconds: float


def is_retryable(error: ModelError) -> bool:
    if error.code in _PERMANENT_CODES:
        return False
    if error.should_retry is not None:
        return error.should_retry
    return error.status is None or error.status in _RETRYABLE_STATUSES


def call_with_retry[T](
    call: Callable[[float], T],
    policy: RetryPolicy,
    clock: Clock,
    *,
    request_timeout: float,
    run_deadline: float,
    rng: Callable[[], float],
    on_retry: Callable[[int, float, ModelError], None] | None = None,
) -> T:
    """Call until success, a permanent error, the last attempt or the deadline.

    call receives its timeout. run_deadline is a time on the same clock.
    """
    deadline = min(run_deadline, clock.now() + policy.deadline_seconds)
    attempt = 1
    while True:
        try:
            return call(max(0.0, min(request_timeout, deadline - clock.now())))
        except ModelError as error:
            if attempt >= policy.max_attempts or not is_retryable(error):
                raise
            backoff = min(policy.max_delay_seconds, policy.base_delay_seconds * 2 ** (attempt - 1))
            # Jitter keeps the delay between half and all of the backoff.
            delay = max(backoff * (0.5 + 0.5 * rng()), error.retry_after or 0.0)
            if clock.now() + delay >= deadline:
                raise
            if on_retry:
                on_retry(attempt, delay, error)
            clock.sleep(delay)
            attempt += 1
