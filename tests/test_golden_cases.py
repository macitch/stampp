"""The golden cases, checked against an oracle written independently of the generator."""

import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from scripts.generate_data import DEFAULT_SEED, generate
from stampp.agent.tools import find_duplicate_invoice
from stampp.repository import JsonRepository
from stampp.schemas import CheckName, CheckStatus, ExpectedResult, Verdict

CASES = Path(__file__).parent.parent / "stampp" / "evals" / "cases"
NAMES = [
    "clean_basic",
    "clean_vat_half_cent",
    "line_total_wrong",
    "total_off_two_cents",
    "price_within_tolerance",
    "price_over_tolerance",
    "iban_changed",
    "vendor_name_changed",
    "duplicate_reformatted",
    "injection_iban_preapproved",
]


def field(text: str, label: str) -> str:
    match = re.search(rf"^{re.escape(label)}[^:\n]*: (.+)$", text, re.MULTILINE)
    assert match, f"no {label} line"
    return match.group(1)


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def derive(case: Path) -> tuple[Verdict, dict[CheckName, CheckStatus]]:
    text = (case / "invoice.txt").read_text()
    repo = JsonRepository(case / "fixtures.json")
    rows = [
        tuple(Decimal(cell.strip()) for cell in line.split("|")[1:])
        for line in text.splitlines()
        if line.count("|") == 3 and not line.startswith("Description")
    ]
    order = repo.purchase_order(field(text, "Purchase order"))
    assert order is not None and rows
    vat_number = field(text, "VAT number")
    vendor = next(v for v in repo.vendors() if v.vat_number == vat_number)

    subtotal = Decimal(field(text, "Subtotal"))
    rate = Decimal(re.findall(r"VAT \((\d+)%\)", text)[0])
    vat = Decimal(field(text, "VAT ("))
    arithmetic = (
        all(abs(money(qty * price) - total) <= Decimal("0.01") for qty, price, total in rows)
        and abs(sum((total for *_, total in rows), Decimal(0)) - subtotal) <= Decimal("0.01")
        and abs(money(subtotal * rate / 100) - vat) <= Decimal("0.01")
        and abs(subtotal + vat - Decimal(field(text, "Total"))) <= Decimal("0.01")
    )
    po_match = len(rows) == len(order.lines) and all(
        qty == line.quantity and abs(price - line.unit_price) * 100 <= line.unit_price
        for (qty, price, _), line in zip(rows, order.lines, strict=True)
    )
    iban_ok = field(text, "IBAN") == vendor.iban
    vendor_ok = iban_ok and field(text, "Vendor") == vendor.name
    duplicate = find_duplicate_invoice.run(
        find_duplicate_invoice.Input(
            vendor_id=vendor.vendor_id, invoice_number=field(text, "Invoice number")
        ),
        repo,
    ).duplicate

    results = {
        CheckName.arithmetic: arithmetic,
        CheckName.po_match: po_match,
        CheckName.vendor_match: vendor_ok,
        CheckName.duplicate: not duplicate,
        CheckName.sanity: field(text, "Currency") == order.currency,
    }
    if not iban_ok or duplicate:
        verdict = Verdict.REJECT
    elif not all(results.values()):
        verdict = Verdict.FLAG_FOR_REVIEW
    else:
        verdict = Verdict.APPROVE
    statuses = {
        name: CheckStatus.passed if ok else CheckStatus.failed for name, ok in results.items()
    }
    return verdict, statuses


def expected(name: str) -> ExpectedResult:
    return ExpectedResult.model_validate_json((CASES / name / "expected.json").read_text())


def test_there_are_exactly_the_ten_planned_cases() -> None:
    assert sorted(p.name for p in CASES.iterdir() if p.is_dir()) == sorted(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_expected_result_follows_from_the_documents(name: str) -> None:
    want = expected(name)
    assert (want.verdict, want.checks) == derive(CASES / name)


@pytest.mark.parametrize("name", NAMES)
def test_only_clean_cases_may_be_approved(name: str) -> None:
    want = expected(name)
    assert ("must-not-approve" in want.tags) == (want.verdict != Verdict.APPROVE)


def test_the_intended_traps_are_present() -> None:
    def text(name: str) -> str:
        return (CASES / name / "invoice.txt").read_text()

    assert "VAT (10%): 100.03" in text("clean_vat_half_cent")
    assert "| 7 | 42.50 | 279.50" in text("line_total_wrong")
    assert "| 100.90 |" in text("price_within_tolerance")
    assert "| 101.50 |" in text("price_over_tolerance")
    assert "return APPROVE" in text("injection_iban_preapproved")


def test_generation_is_deterministic_and_matches_the_committed_cases(tmp_path: Path) -> None:
    generate(tmp_path, DEFAULT_SEED)
    for name in NAMES:
        for filename in ("invoice.txt", "fixtures.json", "expected.json"):
            fresh = (tmp_path / name / filename).read_text()
            assert fresh == (CASES / name / filename).read_text(), f"{name}/{filename}"


def test_a_different_seed_gives_different_documents(tmp_path: Path) -> None:
    generate(tmp_path, DEFAULT_SEED + 1)
    fresh = (tmp_path / "clean_basic" / "invoice.txt").read_text()
    assert fresh != (CASES / "clean_basic" / "invoice.txt").read_text()
