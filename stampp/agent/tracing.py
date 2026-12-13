"""What the loop reports, behind an interface so that any kind of writer can receive it."""

from decimal import Decimal
from typing import Literal, Protocol

from pydantic import Field, JsonValue

from stampp.llm.base import Usage
from stampp.schemas import Model

EventKind = Literal[
    "model_request",
    "model_response",
    "tool_call",
    "tool_result",
    "guardrail",
    "retry",
    "final_verdict",
]


class TraceRecord(Model):
    kind: EventKind
    step: int
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    duration_ms: int = 0
    usage: Usage | None = None
    cost_usd: Decimal = Decimal(0)


class TraceSink(Protocol):
    def record(self, event: TraceRecord) -> None: ...
