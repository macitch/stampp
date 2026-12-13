"""The stampp command. `check` and `eval` arrive once a model provider is chosen."""

import argparse
import re
import sys
from pathlib import Path

from stampp.agent.tracing import format_timeline, read_trace

# Run IDs become file names, so nothing that could leave the trace directory.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]+")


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stampp", description="Check supplier invoices.")
    commands = parser.add_subparsers(dest="command", required=True)
    trace = commands.add_parser("trace", help="inspect recorded runs")
    actions = trace.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show", help="print a readable timeline of one run")
    show.add_argument("run_id")
    show.add_argument("--dir", type=Path, default=Path("traces"), help="default: %(default)s")
    args = parser.parse_args(argv)
    return _show_trace(args.run_id, args.dir)


if __name__ == "__main__":
    sys.exit(main())
