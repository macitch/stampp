import datetime as dt
import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import pytest

from stampp.agent.loop import run_check
from stampp.config import ModelSettings, Settings, load_settings
from stampp.llm.base import ModelError, ModelResponse, ToolCall, Usage
from stampp.llm.fake import FakeModelClient, reply
from stampp.repository import JsonRepository
from stampp.schemas import EndReason, RunResult, Verdict
from tests.builders import INVOICE, submission_data
from tests.fakes import FakeClock, ListSink

SETTINGS = load_settings(Path(__file__).parent.parent / "stampp.toml")
MODEL = ModelSettings(
    id="fake-model",
    max_output_tokens=4000,
    effort="medium",
    input_usd_per_mtok=Decimal(1),
    output_usd_per_mtok=Decimal(5),
    cache_read_usd_per_mtok=Decimal("0.1"),
    cache_write_usd_per_mtok=Decimal("1.25"),
)


def call(name: str, arguments: dict[str, Any], call_id: str = "c1") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


def lookup(call_id: str = "c1") -> ToolCall:
    return call("get_purchase_order", {"po_number": "PO-1001"}, call_id)


def submit(**extracted: Any) -> ToolCall:
    return call("submit_verdict", submission_data(**extracted), "s1")


class Run:
    def __init__(
        self,
        repo: JsonRepository,
        *script: ModelResponse | ModelError | Callable[[], ModelResponse],
        settings: Settings = SETTINGS,
        invoice: str = INVOICE,
        clock: FakeClock | None = None,
    ) -> None:
        self.client = FakeModelClient(list(script))
        self.clock = clock or FakeClock()
        self.sink = ListSink()
        self.result: RunResult = run_check(
            invoice,
            client=self.client,
            repo=repo,
            settings=settings,
            model=MODEL,
            as_of=dt.date(2026, 12, 1),
            run_id="run-1",
            sink=self.sink,
            clock=self.clock,
            rng=lambda: 1.0,
        )

    def tool_results(self) -> list[Any]:
        return [r for m in self.client.requests[-1].messages for r in m.tool_results]


def limits(**changes: Any) -> Settings:
    return SETTINGS.model_copy(update={"limits": SETTINGS.limits.model_copy(update=changes)})


def test_tools_are_run_and_their_results_returned(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup()), reply(submit()))
    assert run.result.final_verdict == run.result.model_verdict == Verdict.APPROVE
    assert run.result.reason is None and run.result.overrides == []
    assert (run.result.steps, run.result.tool_calls) == (2, 2)
    [result] = run.tool_results()
    assert result.call_id == "c1" and not result.is_error
    assert json.loads(result.content)["found"] is True


def test_history_only_grows(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup()), reply(lookup("c2")), reply(submit()))
    first, second, third = (request.messages for request in run.client.requests)
    assert second[: len(first)] == first and third[: len(second)] == second


def test_parallel_calls_are_answered_in_one_message(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup("a"), lookup("b")), reply(submit()))
    assert [r.call_id for r in run.client.requests[1].messages[-1].tool_results] == ["a", "b"]


def test_the_invoice_is_sent_as_delimited_data(repo: JsonRepository) -> None:
    run = Run(repo, reply(submit()))
    request = run.client.requests[0]
    assert request.messages[0].text is not None
    assert request.messages[0].text.startswith("<invoice_") and INVOICE in request.messages[0].text
    assert INVOICE not in request.system
    assert len(request.tools) == 5


def test_usage_and_cost_are_added_up(repo: JsonRepository) -> None:
    usage = Usage(input_tokens=1000, output_tokens=200)
    run = Run(repo, reply(lookup(), usage=usage), reply(submit(), usage=usage))
    assert (run.result.input_tokens, run.result.output_tokens) == (2000, 400)
    assert run.result.cost_usd == Decimal("0.004")


def test_invalid_arguments_go_back_to_the_model_and_are_counted(repo: JsonRepository) -> None:
    run = Run(repo, reply(call("get_purchase_order", {})), reply(lookup("c2")), reply(submit()))
    assert run.result.final_verdict == Verdict.APPROVE
    assert run.result.invalid_tool_arguments == 1
    first = run.tool_results()[0]
    assert first.is_error and "po_number" in first.content
    assert run.sink.of("guardrail")


def test_an_unknown_tool_is_an_error_result(repo: JsonRepository) -> None:
    run = Run(repo, reply(call("delete_vendor", {})), reply(submit()))
    assert run.tool_results()[0].is_error
    assert run.result.invalid_tool_arguments == 1


def test_a_verdict_sent_with_other_calls_is_refused(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup(), submit()), reply(submit()))
    assert run.result.steps == 2
    refused = run.tool_results()[1]
    assert refused.is_error and "on its own" in refused.content


def test_an_invalid_verdict_can_be_corrected(repo: JsonRepository) -> None:
    run = Run(repo, reply(call("submit_verdict", {"verdict": "APPROVE"})), reply(submit()))
    assert run.result.final_verdict == Verdict.APPROVE


def test_a_verdict_that_stays_invalid_flags_the_invoice(repo: JsonRepository) -> None:
    bad = reply(call("submit_verdict", {"verdict": "APPROVE"}))
    run = Run(repo, bad, bad, bad)
    assert_flagged(run, EndReason.agent_output_invalid)
    assert run.result.steps == 1 + SETTINGS.limits.verdict_retries


def test_a_model_that_never_submits_is_reminded_once_then_flagged(repo: JsonRepository) -> None:
    run = Run(repo, reply(text="Looks fine, APPROVE."), reply(text="APPROVE."))
    assert_flagged(run, EndReason.agent_output_invalid)
    assert "submit_verdict" in (run.client.requests[1].messages[-1].text or "")


def assert_flagged(run: Run, reason: EndReason) -> None:
    result = run.result
    assert (result.final_verdict, result.reason) == (Verdict.FLAG_FOR_REVIEW, reason)
    assert result.model_verdict is None
    [final] = run.sink.of("final_verdict")
    assert final.payload["reason"] == reason


@pytest.mark.parametrize(
    ("stop_reason", "reason"),
    [("refusal", EndReason.model_refusal), ("max_tokens", EndReason.max_tokens)],
)
def test_a_reply_that_stopped_early_is_not_trusted(
    repo: JsonRepository, stop_reason: Literal["refusal", "max_tokens"], reason: EndReason
) -> None:
    assert_flagged(Run(repo, reply(submit(), stop_reason=stop_reason)), reason)


def test_step_limit(repo: JsonRepository) -> None:
    run = Run(repo, *[reply(lookup())] * 3, settings=limits(max_steps=3))
    assert_flagged(run, EndReason.max_steps)


def test_tool_call_limit_stops_before_running_the_calls(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup("a"), lookup("b")), settings=limits(max_tool_calls=1))
    assert_flagged(run, EndReason.max_tool_calls)
    assert not run.sink.of("tool_result")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"max_tokens": 100}, EndReason.max_tokens),
        ({"max_cost_usd": Decimal("0.000001")}, EndReason.max_cost),
    ],
)
def test_a_budget_overrun_flags_even_a_finished_verdict(
    repo: JsonRepository, change: dict[str, Any], reason: EndReason
) -> None:
    usage = Usage(input_tokens=1000, output_tokens=200)
    assert_flagged(Run(repo, reply(submit(), usage=usage), settings=limits(**change)), reason)


def test_wall_clock_timeout(repo: JsonRepository) -> None:
    def slow() -> ModelResponse:
        run_clock.time += 1000
        return reply(submit())

    run_clock = FakeClock()
    assert_flagged(Run(repo, slow, clock=run_clock), EndReason.timeout)


def test_each_api_call_gets_an_explicit_timeout(repo: JsonRepository) -> None:
    run = Run(repo, reply(submit()))
    assert run.client.timeouts == [SETTINGS.limits.request_timeout_seconds]


def test_a_transient_error_is_retried_without_repeating_work(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup()), ModelError("busy", status=529), reply(submit()))
    assert run.result.final_verdict == Verdict.APPROVE
    assert (run.result.steps, run.result.tool_calls) == (2, 2)
    assert run.client.requests[1] == run.client.requests[2]
    assert len(run.sink.of("retry")) == 1


@pytest.mark.parametrize("errors", [[400], [529, 529, 529, 529]])
def test_an_api_failure_flags_the_invoice(repo: JsonRepository, errors: list[int]) -> None:
    run = Run(repo, *[ModelError("failed", status=status) for status in errors])
    assert_flagged(run, EndReason.api_error)


def test_post_checks_apply_to_the_models_verdict(repo: JsonRepository) -> None:
    invoice = INVOICE.replace("ZZ00 1111 2222 3333 4444", "ZZ00 9999 8888 7777 6666")
    run = Run(repo, reply(submit()), invoice=invoice)
    assert run.result.model_verdict == Verdict.APPROVE
    assert run.result.final_verdict == Verdict.REJECT
    assert [o.rule for o in run.result.overrides] == ["iban_mismatch"]
    assert run.sink.of("guardrail")[-1].payload["rule"] == "iban_mismatch"


def test_the_trace_has_one_event_per_step(repo: JsonRepository) -> None:
    run = Run(repo, reply(lookup()), reply(submit()))
    assert [event.kind for event in run.sink.events] == [
        "model_request",
        "model_response",
        "tool_call",
        "tool_result",
        "model_request",
        "model_response",
        "tool_call",
        "tool_result",
        "final_verdict",
    ]


def test_a_lookup_the_tool_refuses_goes_back_to_the_model_and_is_counted(
    repo: JsonRepository,
) -> None:
    bad = call("find_duplicate_invoice", {"vendor_id": "ZZ123456789", "invoice_number": "A-1"})
    run = Run(repo, reply(bad), reply(submit()))
    [result] = run.tool_results()
    assert result.is_error and "get_vendor" in result.content
    assert run.result.invalid_tool_arguments == 1
    assert [e.payload["rule"] for e in run.sink.of("guardrail")] == ["invalid_arguments"]
