from stampp.agent.tracing import TraceRecord


class FakeClock:
    """Time that only moves when someone sleeps or says so. No test ever really waits."""

    def __init__(self) -> None:
        self.time = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.time

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.time += seconds


class ListSink:
    def __init__(self) -> None:
        self.events: list[TraceRecord] = []

    def record(self, event: TraceRecord) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[TraceRecord]:
        return [event for event in self.events if event.kind == kind]
