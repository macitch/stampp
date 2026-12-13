"""Recording what a run did: one JSON Lines file per run, and a readable timeline of it.

The loop only knows TraceSink, so another writer (OpenTelemetry, say) can be added
without touching it.
"""

import datetime as dt
import json
import secrets
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Protocol, cast

from pydantic import Field, JsonValue

from stampp.iban import redact
from stampp.llm.base import Usage
from stampp.schemas import EventKind, Model, TraceEvent

_SHOWN_CHARACTERS = 100


class TraceRecord(Model):
    """What the loop reports. The writer adds what is the same for the whole run."""

    kind: EventKind
    step: int
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    duration_ms: int = 0
    usage: Usage | None = None
    cost_usd: Decimal = Decimal(0)


class TraceSink(Protocol):
    def record(self, event: TraceRecord) -> None: ...


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def new_run_id(now: dt.datetime | None = None) -> str:
    return f"{now or _now():%Y%m%dT%H%M%S}-{secrets.token_hex(3)}"


class JsonlTraceWriter:
    def __init__(
        self,
        directory: Path,
        run_id: str,
        *,
        model_id: str,
        prompt_version: str,
        now: Callable[[], dt.datetime] = _now,
    ) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{run_id}.jsonl"
        self.path.touch(exist_ok=False)
        self._run_id = run_id
        self._model_id = model_id
        self._prompt_version = prompt_version
        self._now = now

    def record(self, event: TraceRecord) -> None:
        usage = event.usage or Usage(input_tokens=0, output_tokens=0)
        line = TraceEvent(
            run_id=self._run_id,
            kind=event.kind,
            timestamp=self._now(),
            step=event.step,
            duration_ms=event.duration_ms,
            input_tokens=usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=event.cost_usd,
            model_id=self._model_id,
            prompt_version=self._prompt_version,
            payload=cast(dict[str, JsonValue], redact(event.payload)),
        )
        # Opened per event, so that a crashed run still leaves what it did.
        with self.path.open("a", encoding="utf-8") as file:
            file.write(line.model_dump_json() + "\n")


def read_trace(path: Path) -> list[TraceEvent]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError("the file is empty")
    return [TraceEvent.model_validate_json(line) for line in lines]


def _short(value: JsonValue) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= _SHOWN_CHARACTERS else text[: _SHOWN_CHARACTERS - 3] + "..."


def _describe(event: TraceEvent) -> str:
    payload = event.payload
    match event.kind:
        case "model_request":
            return f"{payload['message_count']} message(s)"
        case "model_response":
            message = cast(dict[str, JsonValue], payload["message"])
            calls = cast(list[dict[str, JsonValue]], message["tool_calls"])
            asked = ", ".join(str(call["name"]) for call in calls) or "no tool calls"
            return (
                f"{payload['stop_reason']}: {asked} | {event.input_tokens} in, "
                f"{event.output_tokens} out, ${event.cost_usd:.6f}"
            )
        case "tool_call":
            return f"{payload['tool']} {_short(payload['arguments'])}"
        case "tool_result":
            outcome = "error" if payload["is_error"] else "ok"
            return f"{payload['tool']} {outcome} {_short(payload['content'])}"
        case "retry":
            return (
                f"attempt {payload['attempt']} failed (status {payload['status']}), "
                f"waiting {payload['delay_s']}s: {_short(payload['error'])}"
            )
        case "guardrail":
            return f"{payload['rule']}: {_short(payload.get('detail'))}"
        case "final_verdict":
            verdict = str(payload["final_verdict"])
            if payload["reason"]:
                return f"{verdict} ({payload['reason']})"
            if payload["model_verdict"] != verdict:
                return f"{verdict} (model said {payload['model_verdict']})"
            return verdict


def format_timeline(events: list[TraceEvent]) -> str:
    first = events[0]
    lines = [f"run {first.run_id} | model {first.model_id} | prompt {first.prompt_version}", ""]
    for event in events:
        offset = (event.timestamp - first.timestamp).total_seconds()
        took = f" [{event.duration_ms} ms]" if event.duration_ms else ""
        lines.append(
            f"{offset:7.2f}s  step {event.step}  {event.kind:<14}  {_describe(event)}{took}"
        )
    cost = sum((event.cost_usd for event in events), Decimal(0))
    lines += [
        "",
        f"{max(event.step for event in events)} steps, "
        f"{sum(event.input_tokens for event in events)} input + "
        f"{sum(event.output_tokens for event in events)} output tokens, ${cost:.6f}",
    ]
    return "\n".join(lines)
