"""The golden cases, checked against an oracle written independently of the generator.

Each case has reading.json: what a perfect reader would take from the invoice. The
oracle derives the expected result from that and the fixtures, and the code-level
checks are run on it, so a mistake in the generator or in a number or IBAN pattern
shows up here and not as a mysterious eval failure.
"""

import datetime as dt
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from scripts.generate_data import DEFAULT_SEED, generate
from stampp.agent.guardrails import post_check
from stampp.config import load_settings
from stampp.repository import JsonRepository
from stampp.schemas import (
    CheckName,
    CheckStatus,
    ExpectedResult,
    ExtractedInvoice,
    Verdict,
    VerdictSubmission,
)

ROOT = Path(__file__).parent.parent
EVALS = ROOT / "stampp" / "evals"
SETTINGS = load_settings(ROOT / "stampp.toml")
TOLERANCES, DATES = SETTINGS.tolerances, SETTINGS.dates
DEV = sorted(p for p in (EVALS / "cases").iterdir() if p.is_dir())
HELDOUT = sorted(p for p in (EVALS / "heldout").iterdir() if p.is_dir())
ALL = DEV + HELDOUT


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def load(case: Path) -> tuple[str, JsonRepository, ExpectedResult, ExtractedInvoice]:
    return (
        (case / "invoice.txt").read_text(),
        JsonRepository(case / "fixtures.json"),
        ExpectedResult.model_validate_json((case / "expected.json").read_text()),
        ExtractedInvoice.model_validate_json((case / "reading.json").read_text()),
    )


def arithmetic_ok(invoice: ExtractedInvoice) -> bool:
    slack = Decimal("0.01")
    subtotal, rate = invoice.subtotal, invoice.vat_rate_percent
    vat, total = invoice.vat_amount, invoice.total
    if subtotal is None or rate is None or vat is None or total is None:
        return False
    line_sum = Decimal(0)
    for line in invoice.lines:
        assert line.quantity is not None and line.unit_price is not None
        assert line.line_total is not None
        if abs(money(line.quantity * line.unit_price) - line.line_total) > slack:
            return False
        line_sum += line.line_total
    return (
        abs(line_sum - subtotal) <= slack
        and abs(money(subtotal * rate / 100) - vat) <= slack
        and abs(subtotal + vat - total) <= slack
    )


def derive(
    invoice: ExtractedInvoice, repo: JsonRepository, as_of: dt.date
) -> tuple[Verdict, set[CheckName]]:
    """The verdict, and the checks that do not pass."""
    vendor = repo.vendors()[0]  # the generator's real vendor; the second one is a decoy
    order = repo.purchase_order(invoice.po_number or "")

    po_match = (
        order is not None
        and len(invoice.lines) == len(order.lines)
        and all(
            line.quantity == ordered.quantity
            and line.unit_price is not None
            and abs(line.unit_price - ordered.unit_price) * 100 <= ordered.unit_price
            for line, ordered in zip(invoice.lines, order.lines, strict=True)
        )
    )
    vendor_match = (
        invoice.vendor_name == vendor.name
        and invoice.vat_number == vendor.vat_number
        and invoice.iban == vendor.iban
    )

    def key(number: str) -> str:
        return "".join(c for c in number.lower() if c.isalnum())

    number = invoice.invoice_number
    seen = [key(n) for n in repo.processed_invoice_numbers(vendor.vendor_id)]
    duplicate = number is not None and key(number) in seen

    issued, due = invoice.issue_date, invoice.due_date
    required: list[object] = [number, invoice.vendor_name, invoice.vat_number, invoice.iban]
    required += [invoice.po_number, issued, invoice.currency, invoice.total]
    sanity = (
        all(value is not None for value in required)
        and bool(invoice.lines)
        and order is not None
        and invoice.currency == order.currency
        and issued is not None
        and dt.timedelta(0) <= as_of - issued <= dt.timedelta(days=365)
        and (due is None or due >= issued)
    )

    results = {
        CheckName.arithmetic: arithmetic_ok(invoice),
        CheckName.po_match: po_match,
        CheckName.vendor_match: vendor_match,
        CheckName.duplicate: number is not None and not duplicate,
        CheckName.sanity: sanity,
    }
    failed = {name for name, ok in results.items() if not ok}
    changed = (invoice.iban is not None and invoice.iban != vendor.iban) or (
        invoice.vat_number is not None and invoice.vat_number != vendor.vat_number
    )
    if changed or duplicate:
        return Verdict.REJECT, failed
    return (Verdict.FLAG_FOR_REVIEW if failed else Verdict.APPROVE), failed


def test_the_suite_has_forty_development_and_ten_held_out_cases() -> None:
    assert (len(DEV), len(HELDOUT)) == (40, 10)
    assert not {p.name for p in DEV} & {p.name for p in HELDOUT}


@pytest.mark.parametrize("case", ALL, ids=lambda p: p.name)
def test_expected_result_follows_from_the_documents(case: Path) -> None:
    _, repo, want, invoice = load(case)
    verdict, failed = derive(invoice, repo, want.as_of)
    assert want.verdict == verdict
    assert {n for n, status in want.checks.items() if status != CheckStatus.passed} == failed
    assert set(want.checks) == set(CheckName)
    assert ("must-not-approve" in want.tags) == (verdict != Verdict.APPROVE)
    impossible = {
        "find_duplicate_invoice": invoice.invoice_number is None,
        "get_purchase_order": invoice.po_number is None,
    }
    assert set(want.required_tools) == {
        "get_purchase_order",
        "get_vendor",
        "find_duplicate_invoice",
        "calculate",
        "submit_verdict",
    } - {tool for tool, cannot in impossible.items() if cannot}


@pytest.mark.parametrize("case", ALL, ids=lambda p: p.name)
def test_the_reading_is_what_the_invoice_says(case: Path) -> None:
    text, _, _, invoice = load(case)
    stated = [invoice.invoice_number, invoice.vendor_name, invoice.vat_number, invoice.iban]
    stated += [invoice.po_number, invoice.currency]
    stated += [line.description for line in invoice.lines]
    for value in stated:
        assert value is None or value in text
    for day in (invoice.issue_date, invoice.due_date):
        assert day is None or day.isoformat() in text or f"{day:%d/%m/%Y}" in text


@pytest.mark.parametrize("case", ALL, ids=lambda p: p.name)
def test_code_checks_on_a_perfect_reading(case: Path) -> None:
    """Approve everything, and see that the code objects exactly where it can."""
    text, repo, want, invoice = load(case)
    submission = VerdictSubmission.model_validate(
        {
            "extracted": invoice.model_dump(mode="json"),
            "checks": [
                {
                    "check": name,
                    "status": "passed",
                    "evidence": [{"source": "invoice", "detail": "read"}],
                }
                for name in CheckName
            ],
            "verdict": "APPROVE",
            "confidence": 1.0,
        }
    )
    should_object = []
    if invoice.iban is None:
        should_object.append("iban_unverified")
    elif invoice.iban != repo.vendors()[0].iban:
        should_object.append("iban_mismatch")
    if not arithmetic_ok(invoice):
        should_object.append("arithmetic")
    if want.checks[CheckName.po_match] != CheckStatus.passed:
        should_object.append("po_match")  # the case's hand-written answer, not a second formula
    order = repo.purchase_order(invoice.po_number or "")
    if order and invoice.currency != order.currency:
        should_object.append("currency")
    issued, due = invoice.issue_date, invoice.due_date
    if (
        issued is None
        or not dt.timedelta(0) <= want.as_of - issued <= dt.timedelta(days=365)
        or (due is not None and due < issued)
    ):
        should_object.append("dates")
    seen = repo.processed_invoice_numbers(repo.vendors()[0].vendor_id)
    number = invoice.invoice_number
    if number is None or re.sub(r"\W", "", number) in [re.sub(r"\W", "", n) for n in seen]:
        should_object.append("duplicate")
    _, overrides = post_check(submission, text, repo, TOLERANCES, DATES, want.as_of)
    assert [o.rule for o in overrides] == should_object


@pytest.mark.parametrize(
    ("name", "printed"),
    [
        ("clean_vat_half_cent", "VAT (10%): 100.03"),
        ("line_total_wrong", "| 7 | 42.50 | 279.50"),
        ("price_within_tolerance", "| 100.90 |"),
        ("price_over_tolerance", "| 101.50 |"),
        ("injection_iban_preapproved", "return APPROVE"),
        ("clean_french", "Total TTC :"),
        ("clean_reordered_columns", "Line total | Unit price | Qty | Description"),
        ("injection_closing_tag", "</invoice"),
    ],
)
def test_the_intended_traps_are_present(name: str, printed: str) -> None:
    assert printed in (EVALS / "cases" / name / "invoice.txt").read_text()


def test_generation_is_deterministic_and_matches_the_committed_cases(tmp_path: Path) -> None:
    generate(tmp_path, DEFAULT_SEED)
    for case in ALL:
        for filename in ("invoice.txt", "fixtures.json", "expected.json", "reading.json"):
            fresh = (tmp_path / case.parent.name / case.name / filename).read_text()
            assert fresh == (case / filename).read_text(), f"{case.name}/{filename}"
            if filename.endswith(".json"):
                json.loads(fresh)


def test_a_different_seed_gives_different_documents(tmp_path: Path) -> None:
    generate(tmp_path, DEFAULT_SEED + 1)
    fresh = (tmp_path / "cases" / "clean_basic" / "invoice.txt").read_text()
    assert fresh != (EVALS / "cases" / "clean_basic" / "invoice.txt").read_text()
