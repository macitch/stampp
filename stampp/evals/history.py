"""One line per live eval run, so that results can be compared over time."""

import datetime as dt
import subprocess
from pathlib import Path

from stampp.evals.cases import Split
from stampp.evals.scorers import Summary
from stampp.schemas import Model

# Written by the eval commands themselves, so they do not make the code "changed".
_OWN_FILES = ("history.jsonl", "report.md", "report.svg")


class HistoryEntry(Model):
    date: dt.datetime
    commit: str
    dirty: bool  # there were uncommitted changes, so the commit is not the whole story
    model_id: str
    prompt_version: str
    split: Split
    repeat: int
    passed: bool
    summary: Summary
    case_pass_rate: dict[str, float]


def append_entry(path: Path, entry: HistoryEntry) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(entry.model_dump_json() + "\n")


def read_history(path: Path) -> list[HistoryEntry]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [HistoryEntry.model_validate_json(line) for line in lines if line.strip()]


def git_state(directory: Path) -> tuple[str, bool]:
    """The commit checked out in directory, and whether the files differ from it."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(directory), *args], capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    ignore = [f":(exclude,glob)**/{name}" for name in _OWN_FILES]
    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--", ":/", *ignore))
    except (OSError, subprocess.CalledProcessError):
        return "unknown", False
    return commit, dirty
