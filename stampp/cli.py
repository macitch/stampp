"""The stampp command: check one invoice, run the evals, show a trace."""

import argparse
import datetime as dt
import re
import sys
from collections.abc import Callable
from pathlib import Path

from stampp.agent.loop import run_check
from stampp.agent.prompts import PROMPT_VERSION
from stampp.agent.tracing import JsonlTraceWriter, format_timeline, new_run_id, read_trace
from stampp.config import ModelSettings, Settings, load_settings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.evals.report import format_results
from stampp.evals.runner import record, replay
from stampp.evals.scorers import gate, score
from stampp.llm.base import ModelClient
from stampp.repository import JsonRepository
from stampp.schemas import EndReason, RunResult

ClientFactory = Callable[[ModelSettings], ModelClient]

# Run IDs become file names, so nothing that could leave the trace directory.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]+")
_NOT_THE_MODEL = (EndReason.api_error, EndReason.timeout)


def _anthropic(model: ModelSettings) -> ModelClient:
    # Imported here so that replay and trace never load a provider SDK.
    from stampp.llm.anthropic import AnthropicClient

    return AnthropicClient(model)


def _show_trace(run_id: str, directory: Path) -> int:
    path = directory / f"{run_id}.jsonl"
    if not _RUN_ID.fullmatch(run_id) or not path.is_file():
        print(f"no trace for run {run_id!r} in {directory}", file=sys.stderr)
        return 1
    try:
        events = read_trace(path)
    except ValueError as error:
        print(f"the trace {path} is damaged: {error}", file=sys.stderr)
        return 1
    print(format_timeline(events))
    return 0


def _format_check(result: RunResult) -> str:
    lines = [f"verdict: {result.final_verdict}"]
    if result.reason:
        lines.append(f"reason: {result.reason}")
    for check in result.checks:
        lines.append(f"  {check.check:<13}{check.status:<15}{check.evidence[0].detail}")
    for override in result.overrides:
        lines.append(f"overridden from {override.before} by {override.rule}: {override.detail}")
    lines.append(
        f"{result.steps} steps, {result.tool_calls} tool calls, ${result.cost_usd:.6f}, "
        f"{result.duration_ms} ms"
    )
    return "\n".join(lines)


def _check(args: argparse.Namespace, settings: Settings, client_factory: ClientFactory) -> int:
    assert settings.model is not None
    try:
        invoice = args.invoice.read_text(encoding="utf-8")
        repo = JsonRepository(args.data or args.invoice.parent / "fixtures.json")
    except (OSError, ValueError) as error:
        print(f"cannot read the invoice or its records: {error}", file=sys.stderr)
        return 1
    run_id = new_run_id()
    writer = JsonlTraceWriter(
        args.traces, run_id, model_id=settings.model.id, prompt_version=PROMPT_VERSION
    )
    result = run_check(
        invoice,
        client=client_factory(settings.model),
        repo=repo,
        settings=settings,
        model=settings.model,
        as_of=args.as_of or dt.date.today(),
        run_id=run_id,
        sink=writer,
    )
    print(_format_check(result))
    print(f"trace: stampp trace show {run_id} --dir {args.traces}")
    if result.reason != EndReason.api_error:
        return 0
    for event in read_trace(writer.path):
        if event.payload.get("rule") == "api_error":
            print(event.payload["detail"], file=sys.stderr)
    return 1


def _eval(args: argparse.Namespace, settings: Settings, client_factory: ClientFactory) -> int:
    assert settings.model is not None
    try:
        cases = load_cases(args.cases_root, args.split, args.case)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    extra = []
    if args.record:
        print(
            f"calling {settings.model.id} for {len(cases)} case(s), "
            f"budget ${settings.evals.budget_usd}"
        )
        batch = record(
            cases,
            client=client_factory(settings.model),
            settings=settings,
            model=settings.model,
            trace_dir=args.traces,
        )
        runs = batch.runs
        if batch.aborted:
            extra.append(f"stopped early: {batch.aborted}")
        extra += [
            f"{run.case.name}: ended in {run.result.reason}, recording not saved"
            for run in runs
            if run.result and run.result.reason in _NOT_THE_MODEL
        ]
    else:
        runs = replay(cases, settings=settings, model=settings.model)
    summary = score(runs)
    failures = extra + gate(runs, summary, settings.evals.min_verdict_accuracy)
    print(format_results(runs, summary, failures))
    return 1 if failures else 0


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=Path("stampp.toml"))
    shared.add_argument("--traces", type=Path, default=Path("traces"), help="default: %(default)s")

    parser = argparse.ArgumentParser(prog="stampp", description="Check supplier invoices.")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", parents=[shared], help="check one invoice")
    check.add_argument("invoice", type=Path, help="the invoice as a text file")
    check.add_argument("--data", type=Path, help="records; default: fixtures.json beside it")
    check.add_argument("--as-of", type=dt.date.fromisoformat, help="default: today")

    evals = commands.add_parser("eval", parents=[shared], help="run the golden cases")
    mode = evals.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true", help="recorded responses, no network")
    mode.add_argument("--record", action="store_true", help="call the model; costs money")
    evals.add_argument("--split", choices=["dev", "heldout"], default="dev")
    evals.add_argument("--case", action="append", help="only this case; can be repeated")
    evals.add_argument("--cases-root", type=Path, default=EVALS_DIR)

    trace = commands.add_parser("trace", help="inspect recorded runs")
    actions = trace.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show", help="print a readable timeline of one run")
    show.add_argument("run_id")
    show.add_argument("--dir", type=Path, default=Path("traces"), help="default: %(default)s")
    return parser


def main(argv: list[str] | None = None, *, client_factory: ClientFactory = _anthropic) -> int:
    args = _parser().parse_args(argv)
    if args.command == "trace":
        return _show_trace(args.run_id, args.dir)
    try:
        settings = load_settings(args.config)
    except (OSError, ValueError) as error:
        print(f"cannot load {args.config}: {error}", file=sys.stderr)
        return 1
    if settings.model is None:
        print(f"{args.config} has no [model] section", file=sys.stderr)
        return 1
    run = _check if args.command == "check" else _eval
    return run(args, settings, client_factory)


if __name__ == "__main__":
    sys.exit(main())
