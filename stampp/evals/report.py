"""The plain-text result of one eval command."""

from stampp.evals.runner import CaseRun
from stampp.evals.scorers import Summary, case_pass_rates, verdict_correct


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def format_results(runs: list[CaseRun], summary: Summary, failures: list[str]) -> str:
    checks = ", ".join(f"{name} {_percent(rate)}" for name, rate in summary.check_accuracy.items())
    rows = [
        ("cases / runs", f"{summary.cases} / {summary.runs}"),
        ("without a result", str(summary.without_result)),
        ("verdict accuracy", _percent(summary.verdict_accuracy)),
        ("  model alone", _percent(summary.model_verdict_accuracy)),
        ("per check", checks or "n/a"),
        (
            "false approvals",
            f"{summary.false_approvals} of {summary.must_not_approve_runs} "
            f"({_percent(summary.false_approve_rate)})",
        ),
        ("  model alone", _percent(summary.model_false_approve_rate)),
        ("tool use correct", _percent(summary.tool_use_accuracy)),
        ("cost total", f"${summary.total_cost_usd:.6f}"),
        ("cost per case", f"${summary.cost_per_case_usd:.6f}"),
        ("latency p50 / p95", f"{summary.latency_p50_ms} / {summary.latency_p95_ms} ms"),
        ("tokens in / out", f"{summary.input_tokens} / {summary.output_tokens}"),
        ("steps per case", f"{summary.steps_per_case:.2f}"),
    ]
    lines = [f"{label:<22}{value}" for label, value in rows]

    wrong = [run for run in runs if run.result and not verdict_correct(run)]
    if wrong:
        lines += ["", "wrong verdicts:"]
        for run in wrong:
            assert run.result is not None
            reason = f", {run.result.reason}" if run.result.reason else ""
            lines.append(
                f"  {run.case.name}: expected {run.case.expected.verdict}, got "
                f"{run.result.final_verdict} (model said {run.result.model_verdict}{reason})"
            )

    unstable = {name: rate for name, rate in case_pass_rates(runs).items() if rate < 1}
    if unstable and summary.runs > summary.cases:
        lines += ["", "pass rate per case (the others passed every time):"]
        lines += [f"  {name}: {rate:.0%}" for name, rate in unstable.items()]

    lines += ["", "FAIL" if failures else "PASS"]
    lines += [f"  {failure}" for failure in failures]
    return "\n".join(lines)
