"""The static results page."""

import datetime as dt
import json
import re
import shutil
from pathlib import Path

from stampp.agent.prompts import PROMPT_VERSION
from stampp.config import load_settings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.evals.history import HistoryEntry
from stampp.evals.runner import CaseRun, record, replay
from stampp.evals.scorers import score
from stampp.evals.site import TITLES, build_page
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


def test_each_invoice_is_presented_as_an_invoice_not_as_a_test_name(tmp_path: Path) -> None:
    [case] = data(build_page(runs(tmp_path, "clean_basic"), MODEL.id, ""))["cases"]
    assert case["vendor"].endswith("Sample Supplies Ltd")
    assert case["number"].startswith("INV-") and case["currency"] == "EUR" and case["total"]
    assert case["title"] == "Matches the order"
    assert case["issued"].startswith("2026-")
    assert case["due"].startswith("202")


def test_every_case_has_a_written_title() -> None:
    names = [c.name for split in ("dev", "heldout") for c in load_cases(EVALS_DIR, split)]
    assert sorted(names) == sorted(TITLES)


def test_the_header_does_not_advertise_the_model(tmp_path: Path) -> None:
    page = build_page(runs(tmp_path, "clean_basic"), MODEL.id, "")
    header = page[page.index('<nav class="rail"') : page.index("</nav>")]
    assert "claude" not in header.lower() and 'id="model"' not in header


def test_the_page_is_ready_to_be_put_online(tmp_path: Path) -> None:
    page = build_page(runs(tmp_path, "clean_basic"), MODEL.id, "")
    assert '<meta name="description"' in page and 'rel="icon"' in page and "<noscript>" in page
    assert "Sample data" in page, "a visitor must not mistake these for real companies"
    assert "Phosphor Icons" in page and "MIT License" in page, "the licence travels with the icons"
    assert "<script src" not in page and 'rel="stylesheet"' not in page


def test_the_page_quotes_the_held_out_run_only_if_there_was_one(tmp_path: Path) -> None:
    """A sentence about testing on unseen invoices must come from the history, not be typed."""
    only = runs(tmp_path, "clean_basic")
    assert data(build_page(only, MODEL.id, ""))["heldout"] is None

    entry = HistoryEntry(
        date=dt.datetime(2026, 12, 13, tzinfo=dt.UTC),
        commit="abc1234",
        dirty=False,
        model_id=MODEL.id,
        prompt_version=PROMPT_VERSION,
        split="heldout",
        repeat=1,
        passed=True,
        summary=score(only),
        case_pass_rate={},
    )
    shown = data(build_page(only, MODEL.id, "", heldout=entry))["heldout"]
    assert shown == {
        "date": "2026-12-13",
        "invoices": 1,
        "accuracy": 1.0,
        "falseApprovals": 0,
        "mustNotApprove": 0,
    }


def test_a_visitor_can_get_from_the_page_to_the_code(tmp_path: Path) -> None:
    page = build_page(runs(tmp_path, "clean_basic"), MODEL.id, "")
    top = page[page.index('class="sample"') - 400 : page.index('class="sample"') + 1500]
    assert 'href="https://github.com/macitch/stampp"' in top and "View the code" in top
