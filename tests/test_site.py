"""The static results page."""

import json
import re
import shutil
from pathlib import Path

from stampp.config import load_settings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.evals.runner import CaseRun, record, replay
from stampp.evals.site import build_page
from tests.perfect import PerfectModel

ROOT = Path(__file__).parent.parent
SETTINGS = load_settings(ROOT / "stampp.toml")
assert SETTINGS.model is not None
MODEL = SETTINGS.model


def runs(tmp_path: Path, *names: str) -> list[CaseRun]:
    for name in names:
        shutil.copytree(
            EVALS_DIR / "cases" / name,
            tmp_path / "cases" / name,
            ignore=shutil.ignore_patterns("recording.json"),
        )
    cases = load_cases(tmp_path, "dev")
    record(cases, client=PerfectModel(cases), settings=SETTINGS, model=MODEL)
    return replay(cases, settings=SETTINGS, model=MODEL)


def data(page: str) -> dict:  # type: ignore[type-arg]
    found = re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.DOTALL)
    assert found
    return json.loads(found.group(1))  # type: ignore[no-any-return]


def test_the_page_carries_each_case_with_its_invoice_checks_and_steps(tmp_path: Path) -> None:
    page = build_page(runs(tmp_path, "clean_basic", "iban_changed"), MODEL.id, "a note")
    shown = data(page)
    assert shown["model"] == MODEL.id and shown["note"] == "a note"
    clean, changed = shown["cases"]
    assert (changed["name"], changed["expected"], changed["final"]) == (
        "iban_changed",
        "REJECT",
        "REJECT",
    )
    assert clean["invoice"].startswith("INVOICE")
    assert len(clean["checks"]) == 5
    assert [step["tool"] for step in clean["steps"]][-1] == "submit_verdict"


def test_ibans_are_masked_as_in_traces(tmp_path: Path) -> None:
    page = build_page(runs(tmp_path, "iban_changed"), MODEL.id, "")
    assert not re.search(r"ZZ00( [0-9]{4}){4}", page)
    assert "****" in page


def test_invoice_text_cannot_end_the_data_block(tmp_path: Path) -> None:
    """Invoices are written by third parties, and end up inside our page."""
    [run] = runs(tmp_path, "clean_basic")
    hostile = run.case.__class__(
        folder=run.case.folder,
        invoice_text="</script><script>alert(1)</script>",
        expected=run.case.expected,
    )
    page = build_page([CaseRun(hostile, run.result, run.events)], MODEL.id, "")
    assert "<script>alert" not in page
    assert data(page)["cases"][0]["invoice"] == "</script><script>alert(1)</script>"
    assert "innerHTML" not in page


def test_a_case_without_a_result_says_why(tmp_path: Path) -> None:
    [run] = runs(tmp_path, "clean_basic")
    page = build_page([CaseRun(run.case, None, [], "stale recording: x")], MODEL.id, "")
    assert data(page)["cases"][0]["error"] == "stale recording: x"
