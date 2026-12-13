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
from stampp.evals.history import HistoryEntry, append_entry, git_state, read_history
from stampp.evals.report import format_results
from stampp.evals.runner import Batch, live, replay
from stampp.evals.scorers import case_pass_rates, gate, score
from stampp.evals.site import build_page
from stampp.evals.trend import markdown_report, svg_chart
from stampp.llm.base import ModelClient
from stampp.repository import JsonRepository
from stampp.schemas import EndReason, RunResult
from stampp.terminal import printable

ClientFactory = Callable[[ModelSettings], ModelClient]

# Run IDs become file names, so nothing that could leave the trace directory.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]+")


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
    print(printable(format_timeline(events)))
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
    print(printable(_format_check(result)))
    print(f"trace: stampp trace show {run_id} --dir {args.traces}")
    if result.reason != EndReason.api_error:
        return 0
    for event in read_trace(writer.path):
        if event.payload.get("rule") == "api_error":
            print(printable(str(event.payload["detail"])), file=sys.stderr)
    return 1


def _report(cases_root: Path) -> int:
    try:
        entries = read_history(cases_root / "history.jsonl")
    except ValueError as error:
        print(f"the history is damaged: {error}", file=sys.stderr)
        return 1
    (cases_root / "report.md").write_text(markdown_report(entries), encoding="utf-8")
    (cases_root / "report.svg").write_text(svg_chart(entries), encoding="utf-8")
    print(f"wrote {cases_root / 'report.md'} and {cases_root / 'report.svg'}")
    return 0


def _site(args: argparse.Namespace, settings: Settings, client_factory: ClientFactory) -> int:
    assert settings.model is not None
    runs = replay(load_cases(args.cases_root, "dev"), settings=settings, model=settings.model)
    commit, dirty = git_state(args.cases_root)
    note = (
        f"Recorded responses from {settings.model.id}, replayed by the code at commit "
        f"{commit[:7]}{'+' if dirty else ''}. {len(runs)} development invoices."
    )
    try:
        history = read_history(args.cases_root / "history.jsonl")
    except ValueError as error:
        print(f"the history is damaged: {error}", file=sys.stderr)
        return 1
    # The newest held-out run that says something about this model and prompt.
    current = (settings.model.id, PROMPT_VERSION)
    heldout = next(
        (
            entry
            for entry in reversed(history)
            if entry.split == "heldout" and (entry.model_id, entry.prompt_version) == current
        ),
        None,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    page = args.out / "index.html"
    page.write_text(build_page(runs, settings.model.id, note, heldout), encoding="utf-8")
    missing = sum(run.result is None for run in runs)
    if missing:
        print(f"{missing} case(s) have no usable recording; the page says so", file=sys.stderr)
    print(f"wrote {page}")
    return 0


def _eval(args: argparse.Namespace, settings: Settings, client_factory: ClientFactory) -> int:
    assert settings.model is not None
    try:
        cases = load_cases(args.cases_root, args.split, args.case)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    batch: Batch | None = None
    if args.replay:
        runs = replay(cases, settings=settings, model=settings.model)
    else:
        # Read before the run, which may itself change files.
        commit, dirty = git_state(args.cases_root)
        started = dt.datetime.now(dt.UTC)
        print(
            f"calling {settings.model.id} for {len(cases)} case(s) x {args.repeat}, "
            f"budget ${settings.evals.budget_usd}"
        )
        batch = live(
            cases,
            client=client_factory(settings.model),
            settings=settings,
            model=settings.model,
            repeat=args.repeat,
            save_recordings=args.record,
            trace_dir=args.traces,
        )
        runs = batch.runs

    summary = score(runs)
    failures = gate(runs, summary, settings.evals.min_verdict_accuracy)
    if batch and batch.aborted:
        failures.insert(0, f"stopped early: {batch.aborted}")
    print(format_results(runs, summary, failures))

    if batch:
        # A point in the history must be comparable with the others: the whole split, scored.
        if args.case or batch.aborted or summary.without_result:
            print("not added to history: not every case of the split was run and scored")
        else:
            entry = HistoryEntry(
                date=started,
                commit=commit,
                dirty=dirty,
                model_id=settings.model.id,
                prompt_version=PROMPT_VERSION,
                split=args.split,
                repeat=args.repeat,
                passed=not failures,
                summary=summary,
                case_pass_rate=case_pass_rates(runs),
            )
            append_entry(args.cases_root / "history.jsonl", entry)
            print(f"added to {args.cases_root / 'history.jsonl'}")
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
    evals.add_argument(
        "action", nargs="?", choices=["report"], help="make the table and chart from history"
    )
    mode = evals.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="call the model; costs money")
    mode.add_argument("--replay", action="store_true", help="recorded responses, no network")
    mode.add_argument("--record", action="store_true", help="like --live, and save responses")
    evals.add_argument("--repeat", type=int, default=1, help="runs per case, with --live")
    evals.add_argument("--split", choices=["dev", "heldout"], default="dev")
    evals.add_argument("--case", action="append", help="only this case; can be repeated")
    evals.add_argument("--cases-root", type=Path, default=EVALS_DIR)

    site = commands.add_parser("site", parents=[shared], help="write a page of the results")
    site.add_argument("--out", type=Path, default=Path("site"), help="default: %(default)s")
    site.add_argument("--cases-root", type=Path, default=EVALS_DIR)

    trace = commands.add_parser("trace", help="inspect recorded runs")
    actions = trace.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show", help="print a readable timeline of one run")
    show.add_argument("run_id")
    show.add_argument("--dir", type=Path, default=Path("traces"), help="default: %(default)s")
    return parser


def main(argv: list[str] | None = None, *, client_factory: ClientFactory = _anthropic) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "eval":
        chosen = args.live or args.replay or args.record
        if args.action == "report":
            if chosen:
                parser.error("eval report takes none of --live, --replay or --record")
            return _report(args.cases_root)
        if not chosen:
            parser.error("eval needs --live, --replay, --record or report")
        if args.repeat < 1 or (args.repeat > 1 and not args.live):
            parser.error("--repeat needs --live and a number of at least 1")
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
    run = {"check": _check, "eval": _eval, "site": _site}[args.command]
    return run(args, settings, client_factory)


if __name__ == "__main__":
    sys.exit(main())
