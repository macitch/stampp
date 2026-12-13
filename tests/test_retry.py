import pytest

from stampp.agent.retry import RetryPolicy, call_with_retry
from stampp.llm.base import ModelError
from tests.fakes import FakeClock

POLICY = RetryPolicy(max_attempts=4, deadline_seconds=60, base_delay_seconds=1, max_delay_seconds=8)


class Flaky:
    """Raises the given errors in turn, then answers."""

    def __init__(self, *errors: ModelError) -> None:
        self.errors = list(errors)
        self.timeouts: list[float] = []

    def __call__(self, timeout: float) -> str:
        self.timeouts.append(timeout)
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def run(call: Flaky, clock: FakeClock, policy: RetryPolicy = POLICY, jitter: float = 1.0) -> str:
    return call_with_retry(
        call, policy, clock, request_timeout=30, run_deadline=1000, rng=lambda: jitter
    )


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 529, None])
def test_transient_errors_are_retried(status: int | None) -> None:
    call = Flaky(ModelError("busy", status=status))
    assert run(call, FakeClock()) == "ok"
    assert len(call.timeouts) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
def test_client_errors_are_never_retried(status: int) -> None:
    call = Flaky(ModelError("bad request", status=status))
    with pytest.raises(ModelError):
        run(call, FakeClock())
    assert len(call.timeouts) == 1


def test_a_spend_limit_429_is_not_retried() -> None:
    call = Flaky(ModelError("cap", status=429, code="enforced_spend_limit_reached"))
    with pytest.raises(ModelError):
        run(call, FakeClock())
    assert len(call.timeouts) == 1


@pytest.mark.parametrize(("status", "hint", "calls"), [(400, True, 2), (500, False, 1)])
def test_the_servers_retry_hint_wins(status: int, hint: bool, calls: int) -> None:
    call = Flaky(ModelError("x", status=status, should_retry=hint))
    if calls == 1:
        with pytest.raises(ModelError):
            run(call, FakeClock())
    else:
        run(call, FakeClock())
    assert len(call.timeouts) == calls


def test_delays_double_and_are_capped() -> None:
    clock = FakeClock()
    policy = POLICY.model_copy(update={"max_attempts": 6, "max_delay_seconds": 4})
    run(Flaky(*[ModelError("busy", status=529)] * 5), clock, policy)
    assert clock.sleeps == [1, 2, 4, 4, 4]


@pytest.mark.parametrize(("jitter", "expected"), [(0.0, 0.5), (0.5, 0.75)])
def test_jitter_shortens_a_delay_by_up_to_half(jitter: float, expected: float) -> None:
    clock = FakeClock()
    run(Flaky(ModelError("busy", status=529)), clock, jitter=jitter)
    assert clock.sleeps == [expected]


def test_retry_after_is_honoured() -> None:
    clock = FakeClock()
    run(Flaky(ModelError("slow down", status=429, retry_after=7)), clock)
    assert clock.sleeps == [7]


def test_it_gives_up_after_the_maximum_attempts() -> None:
    call = Flaky(*[ModelError("busy", status=529)] * 9)
    with pytest.raises(ModelError):
        run(call, FakeClock())
    assert len(call.timeouts) == 4


def test_it_does_not_sleep_past_the_deadline() -> None:
    clock = FakeClock()
    call = Flaky(ModelError("slow down", status=429, retry_after=120))
    with pytest.raises(ModelError):
        run(call, clock)
    assert clock.sleeps == []


def test_each_attempt_gets_no_more_time_than_is_left() -> None:
    clock = FakeClock()
    call = Flaky(ModelError("slow down", status=429, retry_after=45))
    run(call, clock)
    assert call.timeouts == [30, 15]


def test_the_retry_callback_sees_each_retry() -> None:
    seen: list[tuple[int, float]] = []
    call_with_retry(
        Flaky(ModelError("busy", status=529)),
        POLICY,
        FakeClock(),
        request_timeout=30,
        run_deadline=1000,
        rng=lambda: 1.0,
        on_retry=lambda attempt, delay, error: seen.append((attempt, delay)),
    )
    assert seen == [(1, 1.0)]
