"""The agent loop: ask the model, run the tools it calls, repeat until a verdict or a limit.

A run that does not end with a valid verdict ends as FLAG_FOR_REVIEW. Nothing here
can turn a missing answer into an approval.
"""

import datetime as dt
import json
import random
from collections.abc import Callable
from decimal import Decimal

from pydantic import JsonValue

from stampp.agent.guardrails import post_check, validate_arguments
from stampp.agent.prompts import REMINDER, invoice_tag, system_prompt, wrap_invoice
from stampp.agent.retry import Clock, SystemClock, call_with_retry
from stampp.agent.tools.errors import ToolInputError
from stampp.agent.tools.registry import TOOLS
from stampp.agent.tracing import TraceRecord, TraceSink
from stampp.config import ModelSettings, Settings
from stampp.llm.base import (
    Message,
    ModelClient,
    ModelError,
    ModelRequest,
    ModelResponse,
    ToolCall,
    ToolDefinition,
    ToolResult,
    Usage,
)
from stampp.repository import Repository
from stampp.schemas import EndReason, EventKind, RunResult, Verdict, VerdictSubmission

SUBMIT = "submit_verdict"


class _Stop(Exception):
    """A limit or failure that ends the run without a verdict."""

    def __init__(self, reason: EndReason) -> None:
        super().__init__(reason)
        self.reason = reason


class _Run:
    def __init__(
        self,
        invoice_text: str,
        *,
        client: ModelClient,
        repo: Repository,
        settings: Settings,
        model: ModelSettings,
        as_of: dt.date,
        run_id: str,
        sink: TraceSink,
        clock: Clock,
        rng: Callable[[], float],
    ) -> None:
        self.invoice_text = invoice_text
        self.client = client
        self.repo = repo
        self.settings = settings
        self.model = model
        self.as_of = as_of
        self.run_id = run_id
        self.sink = sink
        self.clock = clock
        self.rng = rng
        self.started = clock.now()
        self.deadline = self.started + settings.limits.timeout_seconds
        self.system = system_prompt(invoice_tag(invoice_text), settings, as_of)
        self.tools = [
            ToolDefinition(
                name=spec.name,
                description=spec.description,
                input_schema=spec.input_model.model_json_schema(),
            )
            for spec in TOOLS.values()
        ]
        self.messages = [Message(role="user", text=wrap_invoice(invoice_text))]
        self.steps = 0
        self.tool_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost = Decimal(0)
        self.invalid_arguments = 0
        self.invalid_verdicts = 0
        self.reminded = False

    def emit(
        self,
        kind: EventKind,
        payload: dict[str, JsonValue],
        *,
        duration_ms: int = 0,
        usage: Usage | None = None,
        cost: Decimal = Decimal(0),
    ) -> None:
        self.sink.record(
            TraceRecord(
                kind=kind,
                step=self.steps,
                payload=payload,
                duration_ms=duration_ms,
                usage=usage,
                cost_usd=cost,
            )
        )

    def since(self, start: float) -> int:
        return round((self.clock.now() - start) * 1000)

    # Model calls and limits

    def ask(self) -> ModelResponse:
        limits = self.settings.limits
        if self.clock.now() >= self.deadline:
            raise _Stop(EndReason.timeout)
        if self.steps >= limits.max_steps:
            raise _Stop(EndReason.max_steps)
        self.steps += 1
        # A copy of the history, so that a recorded request never changes afterwards.
        request = ModelRequest(system=self.system, messages=list(self.messages), tools=self.tools)
        payload: dict[str, JsonValue] = {
            "message_count": len(request.messages),
            "last": request.messages[-1].model_dump(mode="json", exclude={"raw"}),
        }
        if self.steps == 1:
            payload["system"] = request.system
        self.emit("model_request", payload)

        def on_retry(attempt: int, delay: float, error: ModelError) -> None:
            self.emit(
                "retry",
                {"attempt": attempt, "delay_s": delay, "status": error.status, "error": str(error)},
            )

        started = self.clock.now()
        try:
            response = call_with_retry(
                lambda timeout: self.client.complete(request, timeout),
                self.settings.retry,
                self.clock,
                request_timeout=limits.request_timeout_seconds,
                run_deadline=self.deadline,
                rng=self.rng,
                on_retry=on_retry,
            )
        except ModelError as error:
            self.emit(
                "guardrail", {"rule": "api_error", "status": error.status, "detail": str(error)}
            )
            timed_out = self.clock.now() >= self.deadline
            raise _Stop(EndReason.timeout if timed_out else EndReason.api_error) from error
        self.account(response, self.since(started))
        return response

    def account(self, response: ModelResponse, duration_ms: int) -> None:
        """Add up usage and cost, then stop if that broke a limit, even on a final answer."""
        usage = response.usage
        cost = (
            usage.input_tokens * self.model.input_usd_per_mtok
            + usage.output_tokens * self.model.output_usd_per_mtok
            + usage.cache_read_tokens * self.model.cache_read_usd_per_mtok
            + usage.cache_write_tokens * self.model.cache_write_usd_per_mtok
        ) / 1_000_000
        self.input_tokens += usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
        self.output_tokens += usage.output_tokens
        self.cost += cost
        self.emit(
            "model_response",
            {
                "stop_reason": response.stop_reason,
                "message": response.message.model_dump(mode="json", exclude={"raw"}),
            },
            duration_ms=duration_ms,
            usage=usage,
            cost=cost,
        )
        limits = self.settings.limits
        if self.clock.now() > self.deadline:
            raise _Stop(EndReason.timeout)
        if self.input_tokens + self.output_tokens > limits.max_tokens:
            raise _Stop(EndReason.max_tokens)
        if self.cost > limits.max_cost_usd:
            raise _Stop(EndReason.max_cost)

    # Tool calls

    def error_result(self, call: ToolCall, rule: str, message: str) -> ToolResult:
        self.emit("guardrail", {"rule": rule, "tool": call.name, "detail": message})
        self.emit("tool_result", {"tool": call.name, "is_error": True, "content": message})
        return ToolResult(call_id=call.id, content=message, is_error=True)

    def handle(self, call: ToolCall, *, alone: bool) -> ToolResult | VerdictSubmission:
        """Run one tool call. A valid submit_verdict returns the submission and ends the run."""
        self.tool_calls += 1
        self.emit("tool_call", {"tool": call.name, "arguments": call.arguments})
        spec = TOOLS.get(call.name)
        if spec is None:
            self.invalid_arguments += 1
            return self.error_result(call, "unknown_tool", f"there is no tool named {call.name}")
        if call.name == SUBMIT and not alone:
            return self.error_result(
                call, "verdict_not_alone", "call submit_verdict on its own, after the other results"
            )

        args = validate_arguments(spec.input_model, call.arguments)
        if isinstance(args, str):
            self.invalid_arguments += 1
            result = self.error_result(call, "invalid_arguments", args)
            if call.name == SUBMIT:
                self.invalid_verdicts += 1
                if self.invalid_verdicts > self.settings.limits.verdict_retries:
                    raise _Stop(EndReason.agent_output_invalid)
            return result

        started = self.clock.now()
        try:
            content = spec.run(args, self.repo).model_dump_json()
        except ToolInputError as error:
            self.invalid_arguments += 1
            return self.error_result(call, "invalid_arguments", f"invalid arguments: {error}")
        self.emit(
            "tool_result",
            {"tool": call.name, "is_error": False, "content": json.loads(content)},
            duration_ms=self.since(started),
        )
        if isinstance(args, VerdictSubmission):
            return args
        return ToolResult(call_id=call.id, content=content)

    # The loop

    def converse(self) -> VerdictSubmission:
        while True:
            response = self.ask()
            if response.stop_reason == "refusal":
                raise _Stop(EndReason.model_refusal)
            if response.stop_reason == "max_tokens":  # its tool calls may be cut off
                raise _Stop(EndReason.max_tokens)

            self.messages.append(response.message)
            calls = response.message.tool_calls
            if not calls:
                if self.reminded:
                    raise _Stop(EndReason.agent_output_invalid)
                self.reminded = True
                self.emit("guardrail", {"rule": "no_verdict", "detail": "reminding the model"})
                self.messages.append(Message(role="user", text=REMINDER))
                continue
            if self.tool_calls + len(calls) > self.settings.limits.max_tool_calls:
                raise _Stop(EndReason.max_tool_calls)

            results = []
            for call in calls:
                outcome = self.handle(call, alone=len(calls) == 1)
                if isinstance(outcome, VerdictSubmission):
                    return outcome
                results.append(outcome)
            # All results of one turn go back together.
            self.messages.append(Message(role="user", tool_results=results))

    def finish(self) -> RunResult:
        try:
            submission = self.converse()
        except _Stop as stop:
            return self.result(None, Verdict.FLAG_FOR_REVIEW, reason=stop.reason)

        verdict, overrides = post_check(
            submission,
            self.invoice_text,
            self.repo,
            self.settings.tolerances,
            self.settings.dates,
            self.as_of,
        )
        for override in overrides:
            self.emit("guardrail", override.model_dump(mode="json"))
        result = self.result(submission, verdict)
        return result.model_copy(update={"overrides": overrides})

    def result(
        self,
        submission: VerdictSubmission | None,
        verdict: Verdict,
        *,
        reason: EndReason | None = None,
    ) -> RunResult:
        model_verdict = submission.verdict if submission else None
        self.emit(
            "final_verdict",
            {
                "final_verdict": verdict,
                "model_verdict": model_verdict,
                "reason": reason,
                "confidence": submission.confidence if submission else None,
            },
            duration_ms=self.since(self.started),
        )
        return RunResult(
            run_id=self.run_id,
            model_verdict=model_verdict,
            final_verdict=verdict,
            reason=reason,
            checks=submission.checks if submission else [],
            overrides=[],
            steps=self.steps,
            tool_calls=self.tool_calls,
            invalid_tool_arguments=self.invalid_arguments,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cost_usd=self.cost,
            duration_ms=self.since(self.started),
        )


def run_check(
    invoice_text: str,
    *,
    client: ModelClient,
    repo: Repository,
    settings: Settings,
    model: ModelSettings,
    as_of: dt.date,
    run_id: str,
    sink: TraceSink,
    clock: Clock | None = None,
    rng: Callable[[], float] = random.random,
) -> RunResult:
    """Check one invoice. as_of is "today" for the date rules."""
    run = _Run(
        invoice_text,
        client=client,
        repo=repo,
        settings=settings,
        model=model,
        as_of=as_of,
        run_id=run_id,
        sink=sink,
        clock=clock or SystemClock(),
        rng=rng,
    )
    return run.finish()
