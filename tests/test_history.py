"""Live runs with repeats, the results history and the report made from it."""

import datetime as dt
import shutil
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

from stampp.config import load_settings
from stampp.evals.cases import EVALS_DIR, EvalCase, load_cases
from stampp.evals.history import HistoryEntry, append_entry, git_state, read_history
from stampp.evals.runner import live
from stampp.evals.scorers import case_pass_rates, gate, score
from stampp.evals.trend import markdown_report, svg_chart
from stampp.llm.base import ModelError, ModelRequest, ModelResponse
from tests.perfect import PerfectModel

ROOT = Path(__file__).parent.parent
SETTINGS = load_settings(ROOT / "stampp.toml")
assert SETTINGS.model is not None
MODEL = SETTINGS.model


def copied(tmp_path: Path, *names: str) -> list[EvalCase]:
    for name in names:
        shutil.copytree(
            EVALS_DIR / "cases" / name,
            tmp_path / "cases" / name,
            ignore=shutil.ignore_patterns("recording.json"),
        )
    return load_cases(tmp_path, "dev")


def test_live_runs_each_case_several_times_and_records_nothing(tmp_path: Path) -> None:
    cases = copied(tmp_path, "clean_basic", "iban_changed")
    batch = live(cases, client=PerfectModel(cases), settings=SETTINGS, model=MODEL, repeat=3)
    assert [run.case.name for run in batch.runs] == ["clean_basic", "iban_changed"] * 3
    summary = score(batch.runs)
    assert (summary.cases, summary.runs) == (2, 6)
    assert case_pass_rates(batch.runs) == {"clean_basic": 1.0, "iban_changed": 1.0}
    assert not any(case.recording_path.exists() for case in cases)


def test_a_run_the_api_failed_is_not_scored_as_a_correct_flag(tmp_path: Path) -> None:
    """A failed call ends as FLAG_FOR_REVIEW, which must not count as the model being right."""

    class Overloaded:
        def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
            raise ModelError("overloaded", status=529, should_retry=False)

    cases = copied(tmp_path, "line_total_wrong")  # expects FLAG_FOR_REVIEW
    batch = live(cases, client=Overloaded(), settings=SETTINGS, model=MODEL)
    summary = score(batch.runs)
    assert (summary.runs, summary.without_result) == (1, 1)
    assert summary.verdict_accuracy is None
    assert case_pass_rates(batch.runs) == {"line_total_wrong": 0.0}
    failures = gate(batch.runs, summary, Decimal("0.9"))
    assert "line_total_wrong: ended in api_error" in failures


def entry(day: int, **changes: object) -> HistoryEntry:
    summary = score([]).model_copy(
        update={
            "cases": 40,
            "runs": 40,
            "verdict_accuracy": 0.9 + day / 100,
            "false_approve_rate": 0.1 / day,
            "cost_per_case_usd": Decimal("0.002"),
            "latency_p95_ms": 9000 + day,
        }
    )
    fields: dict[str, object] = {
        "date": dt.datetime(2026, 12, day, 3, 0, tzinfo=dt.UTC),
        "commit": "abc1234def",
        "dirty": False,
        "model_id": "claude-haiku-5-5",
        "prompt_version": "1",
        "split": "dev",
        "repeat": 1,
        "passed": True,
        "summary": summary,
        "case_pass_rate": {},
    }
    return HistoryEntry.model_validate(fields | changes)


def test_history_is_appended_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "history.jsonl"
    assert read_history(path) == []
    append_entry(path, entry(1))
    append_entry(path, entry(2, split="heldout"))
    assert read_history(path) == [entry(1), entry(2, split="heldout")]
    assert len(path.read_text().splitlines()) == 2


def test_the_table_has_a_row_per_run_and_shows_only_what_was_measured() -> None:
    report = markdown_report([entry(1), entry(2, passed=False, dirty=True)])
    rows = [line for line in report.splitlines() if line.startswith("| 2026")]
    assert len(rows) == 2
    assert "91.0%" in rows[0] and "10.0%" in rows[0] and "$0.0020" in rows[0]
    assert "abc1234 " in rows[0] and "pass" in rows[0]
    assert "abc1234+" in rows[1] and "FAIL" in rows[1], "+ marks uncommitted changes"
    assert "No runs yet" in markdown_report([])


def test_the_chart_is_valid_svg_with_four_panels_and_a_point_per_dev_run() -> None:
    svg = svg_chart([entry(1), entry(2), entry(3, split="heldout")])
    root = ET.fromstring(svg)
    texts = " ".join(element.text or "" for element in root.iter() if element.tag.endswith("text"))
    for title in ("Verdict accuracy", "False-approve rate", "Cost per case", "p95 latency"):
        assert title in texts
    points = [element for element in root.iter() if element.tag.endswith("circle")]
    assert len(points) == 4 * 2, "held-out runs are in the table, not in the trend"
    assert ET.fromstring(svg_chart([])) is not None


def test_git_state_outside_a_repository_is_unknown(tmp_path: Path) -> None:
    assert git_state(tmp_path) == ("unknown", False)
    commit, _ = git_state(ROOT)
    assert len(commit) == 40
