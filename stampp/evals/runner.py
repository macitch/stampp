"""Running cases, either from recordings or against a real model within a budget."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from stampp.agent.loop import run_check
from stampp.agent.prompts import PROMPT_VERSION
from stampp.agent.retry import Clock, SystemClock
from stampp.agent.tracing import JsonlTraceWriter, TraceRecord, TraceSink, new_run_id
from stampp.config import ModelSettings, Settings
from stampp.evals.cases import EvalCase
from stampp.evals.recording import Recorder, Recording, Replayer, StaleRecording
from stampp.llm.base import ModelClient
from stampp.schemas import EndReason, RunResult

# Errors that every following case would hit too: bad request, key, permission or model.
_FATAL_STATUSES = {400, 401, 403, 404}


@dataclass(frozen=True)
class CaseRun:
    case: EvalCase
    result: RunResult | None
    events: list[TraceRecord]
    error: str | None = None  # why there is no result


@dataclass(frozen=True)
class Batch:
    runs: list[CaseRun]
    aborted: str | None = None


def says_something_about_the_model(run: CaseRun) -> bool:
    """A run cut short by the network or the clock does not."""
    reason = run.result.reason if run.result else EndReason.api_error
    return reason not in (EndReason.api_error, EndReason.timeout)


class _Collector:
    """Keeps the events for scoring and passes them on to a trace file, if there is one."""

    def __init__(self, forward: TraceSink | None) -> None:
        self.events: list[TraceRecord] = []
        self._forward = forward

    def record(self, event: TraceRecord) -> None:
        self.events.append(event)
        if self._forward:
            self._forward.record(event)


def run_case(
    case: EvalCase,
    client: ModelClient,
    *,
    settings: Settings,
    model: ModelSettings,
    clock: Clock,
    run_id: str,
    sink: TraceSink | None = None,
) -> CaseRun:
    collector = _Collector(sink)
    result = run_check(
        case.invoice_text,
        client=client,
        repo=case.repository(),
        settings=settings,
        model=model,
        as_of=case.expected.as_of,
        run_id=run_id,
        sink=collector,
        clock=clock,
    )
    return CaseRun(case, result, collector.events)


def replay(cases: list[EvalCase], *, settings: Settings, model: ModelSettings) -> list[CaseRun]:
    """No network, no cost, and the same output every time."""
    runs = []
    for case in cases:
        if not case.recording_path.is_file():
            runs.append(CaseRun(case, None, [], f"no recording at {case.recording_path}"))
            continue
        recording = Recording.model_validate_json(case.recording_path.read_text(encoding="utf-8"))
        replayer = Replayer(recording, model)
        try:
            run = run_case(
                case,
                replayer,
                settings=settings,
                model=model,
                clock=replayer,
                run_id=f"replay-{case.name}",
            )
        except StaleRecording as error:
            run = CaseRun(case, None, [], f"stale recording: {error}")
        runs.append(run)
    return runs


class _Budget:
    """Reserves the per-run maximum before a run starts, so the total cannot pass the cap."""

    def __init__(self, cap: Decimal, per_run: Decimal) -> None:
        self._cap = cap
        self._per_run = per_run
        self._spent = Decimal(0)
        self._in_flight = 0
        self._changed = threading.Condition()

    def reserve(self) -> bool:
        with self._changed:
            while self._spent + (self._in_flight + 1) * self._per_run > self._cap:
                if not self._in_flight:
                    return False
                self._changed.wait()  # a running case may cost less than its reservation
            self._in_flight += 1
            return True

    def settle(self, cost: Decimal) -> None:
        with self._changed:
            self._in_flight -= 1
            self._spent += cost
            self._changed.notify_all()


def _fatal_error(run: CaseRun) -> str | None:
    for event in run.events:
        if event.kind == "guardrail" and event.payload.get("status") in _FATAL_STATUSES:
            status, detail = event.payload["status"], event.payload.get("detail")
            return f"the API rejected the request ({status}): {detail}"
    return None


def live(
    cases: list[EvalCase],
    *,
    client: ModelClient,
    settings: Settings,
    model: ModelSettings,
    repeat: int = 1,
    save_recordings: bool = False,
    trace_dir: Path | None = None,
) -> Batch:
    """Call the model for each case, repeat times, within the budget cap."""
    budget = _Budget(settings.evals.budget_usd, settings.limits.max_cost_usd)
    stop = threading.Event()
    reasons: list[str] = []

    def one(case: EvalCase) -> CaseRun:
        if stop.is_set():
            return CaseRun(case, None, [], "not run: the batch was stopped")
        if not budget.reserve():
            reasons.append(f"budget cap of ${settings.evals.budget_usd} reached")
            return CaseRun(case, None, [], "not run: budget cap reached")
        cost = Decimal(0)
        try:
            run_id = new_run_id()
            sink = None
            if trace_dir:
                sink = JsonlTraceWriter(
                    trace_dir, run_id, model_id=model.id, prompt_version=PROMPT_VERSION
                )
            recorder = Recorder(client, model)
            run = run_case(
                case,
                recorder,
                settings=settings,
                model=model,
                clock=SystemClock(),
                run_id=run_id,
                sink=sink,
            )
            assert run.result is not None
            cost = run.result.cost_usd
        finally:
            budget.settle(cost)
        if fatal := _fatal_error(run):
            reasons.append(fatal)
            stop.set()
        if save_recordings and says_something_about_the_model(run):
            case.recording_path.write_text(
                recorder.recording.model_dump_json(indent=1) + "\n", encoding="utf-8"
            )
        return run

    with ThreadPoolExecutor(max_workers=settings.evals.concurrency) as pool:
        # Whole rounds, so that a budget cut leaves the cases evenly covered.
        runs = list(pool.map(one, [case for _ in range(repeat) for case in cases]))
    return Batch(runs, reasons[0] if reasons else None)


def record(
    cases: list[EvalCase],
    *,
    client: ModelClient,
    settings: Settings,
    model: ModelSettings,
    trace_dir: Path | None = None,
) -> Batch:
    """A live run that saves each case's responses next to it, for replay."""
    return live(
        cases,
        client=client,
        settings=settings,
        model=model,
        save_recordings=True,
        trace_dir=trace_dir,
    )
