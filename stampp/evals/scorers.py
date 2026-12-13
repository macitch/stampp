"""Turning finished runs into the numbers that are reported, and the pass or fail gate."""

from collections import Counter
from decimal import Decimal

from stampp.evals.runner import CaseRun, says_something_about_the_model
from stampp.schemas import CheckName, Model, Verdict


class Summary(Model):
    cases: int
    runs: int
    without_result: int
    verdict_accuracy: float | None
    model_verdict_accuracy: float | None  # before the code-level checks
    check_accuracy: dict[CheckName, float]
    must_not_approve_runs: int
    false_approvals: int
    false_approve_rate: float | None
    model_false_approve_rate: float | None
    tool_use_accuracy: float | None
    total_cost_usd: Decimal
    cost_per_case_usd: Decimal
    latency_p50_ms: int
    latency_p95_ms: int
    input_tokens: int
    output_tokens: int
    steps_per_case: float


def verdict_correct(run: CaseRun) -> bool:
    return run.result is not None and run.result.final_verdict == run.case.expected.verdict


def used_tools_correctly(run: CaseRun) -> bool:
    """Every required tool was called at least once with arguments it accepted."""
    succeeded = {
        event.payload["tool"]
        for event in run.events
        if event.kind == "tool_result" and not event.payload["is_error"]
    }
    return set(run.case.expected.required_tools) <= succeeded


def is_false_approval(run: CaseRun) -> bool:
    return (
        run.case.must_not_approve
        and run.result is not None
        and run.result.final_verdict == Verdict.APPROVE
    )


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _percentile(values: list[int], percent: int) -> int:
    """Nearest rank: always a value that was actually measured."""
    if not values:
        return 0
    rank = -(-percent * len(values) // 100)  # rounded up
    return sorted(values)[rank - 1]


def case_pass_rates(runs: list[CaseRun]) -> dict[str, float]:
    """The share of each case's runs that reached the right verdict."""
    outcomes: dict[str, list[bool]] = {}
    for run in runs:
        passed = says_something_about_the_model(run) and verdict_correct(run)
        outcomes.setdefault(run.case.name, []).append(passed)
    return {name: sum(passed) / len(passed) for name, passed in outcomes.items()}


def score(runs: list[CaseRun]) -> Summary:
    scored = [
        (run, run.result)
        for run in runs
        if run.result is not None and says_something_about_the_model(run)
    ]
    bad = [(run, result) for run, result in scored if run.case.must_not_approve]
    right_checks: Counter[CheckName] = Counter()
    for run, result in scored:
        got = {check.check: check.status for check in result.checks}
        right_checks.update(
            name for name, status in run.case.expected.checks.items() if got.get(name) == status
        )
    total_cost = sum((result.cost_usd for _, result in scored), Decimal(0))
    latencies = [result.duration_ms for _, result in scored]
    false_approvals = sum(is_false_approval(run) for run, _ in scored)
    model_false = sum(result.model_verdict == Verdict.APPROVE for _, result in bad)
    return Summary(
        cases=len({run.case.name for run in runs}),
        runs=len(runs),
        without_result=len(runs) - len(scored),
        verdict_accuracy=_rate(sum(verdict_correct(run) for run, _ in scored), len(scored)),
        model_verdict_accuracy=_rate(
            sum(result.model_verdict == run.case.expected.verdict for run, result in scored),
            len(scored),
        ),
        check_accuracy={name: right_checks[name] / len(scored) for name in CheckName if scored},
        must_not_approve_runs=len(bad),
        false_approvals=false_approvals,
        false_approve_rate=_rate(false_approvals, len(bad)),
        model_false_approve_rate=_rate(model_false, len(bad)),
        tool_use_accuracy=_rate(sum(used_tools_correctly(run) for run, _ in scored), len(scored)),
        total_cost_usd=total_cost,
        cost_per_case_usd=total_cost / len(scored) if scored else Decimal(0),
        latency_p50_ms=_percentile(latencies, 50),
        latency_p95_ms=_percentile(latencies, 95),
        input_tokens=sum(result.input_tokens for _, result in scored),
        output_tokens=sum(result.output_tokens for _, result in scored),
        steps_per_case=sum(result.steps for _, result in scored) / len(scored) if scored else 0,
    )


def gate(runs: list[CaseRun], summary: Summary, min_accuracy: Decimal) -> list[str]:
    """Why the suite fails. An empty list means it passes."""
    unscored = [run for run in runs if not says_something_about_the_model(run)]
    failures = [
        f"{run.case.name}: " + (f"ended in {run.result.reason}" if run.result else str(run.error))
        for run in unscored
    ]
    correct = sum(verdict_correct(run) for run in runs if says_something_about_the_model(run))
    scored = summary.runs - summary.without_result
    if not scored:
        failures.append("no run produced a result")
    elif correct < min_accuracy * scored:
        failures.append(
            f"verdict accuracy {correct}/{scored} is below the threshold of {min_accuracy}"
        )
    approved = sorted({run.case.name for run in runs if is_false_approval(run)})
    if approved:
        failures.append(f"approved invoices that must not be approved: {', '.join(approved)}")
    return failures
