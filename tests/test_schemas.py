from decimal import Decimal

import pytest
from pydantic import ValidationError

from stampp.schemas import (
    CheckName,
    CheckResult,
    CheckStatus,
    Evidence,
    ExtractedInvoice,
    InvoiceLine,
    Line,
    Verdict,
    VerdictSubmission,
)


def line(**overrides: object) -> Line:
    data: dict[str, object] = {"description": "Bolt", "quantity": "2", "unit_price": "3.50"}
    return Line.model_validate(data | overrides)


def test_decimal_strings_are_parsed_exactly() -> None:
    assert line(unit_price="0.10").unit_price == Decimal("0.10")


@pytest.mark.parametrize(
    "bad", [3.5, True, "1,234.50", "1e3", "NaN", " 2 ", "1234567890123456", "0.1234567"]
)
def test_money_rejects_floats_and_unnormalised_strings(bad: object) -> None:
    with pytest.raises(ValidationError):
        line(unit_price=bad)


def test_decimals_are_serialised_as_strings() -> None:
    assert line().model_dump(mode="json")["unit_price"] == "3.50"


def test_json_schema_tells_the_model_to_send_strings() -> None:
    assert Line.model_json_schema()["properties"]["unit_price"]["type"] == "string"


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        line(discount="1")


def extracted() -> ExtractedInvoice:
    return ExtractedInvoice(
        invoice_number="INV-1",
        vendor_name=None,
        vat_number=None,
        iban=None,
        po_number=None,
        issue_date=None,
        due_date=None,
        currency=None,
        lines=[InvoiceLine(description="Bolt", quantity=None, unit_price=None, line_total=None)],
        subtotal=None,
        vat_rate_percent=None,
        vat_amount=None,
        total=None,
    )


def check(name: CheckName) -> CheckResult:
    return CheckResult(
        check=name,
        status=CheckStatus.passed,
        evidence=[Evidence(source="invoice", detail="seen")],
    )


def submission(checks: list[CheckResult], confidence: float = 0.9) -> VerdictSubmission:
    return VerdictSubmission(
        extracted=extracted(), checks=checks, verdict=Verdict.APPROVE, confidence=confidence
    )


def test_submission_needs_each_check_exactly_once() -> None:
    everything = [check(name) for name in CheckName]
    assert len(submission(everything).checks) == 5
    with pytest.raises(ValidationError, match="sanity"):
        submission(everything[:-1])
    with pytest.raises(ValidationError, match="arithmetic"):
        submission([*everything, check(CheckName.arithmetic)])


def test_a_check_needs_evidence() -> None:
    with pytest.raises(ValidationError):
        CheckResult(check=CheckName.sanity, status=CheckStatus.passed, evidence=[])


@pytest.mark.parametrize("bad", [-0.1, 1.1])
def test_confidence_is_between_zero_and_one(bad: float) -> None:
    with pytest.raises(ValidationError):
        submission([check(name) for name in CheckName], confidence=bad)


def test_omitted_extracted_field_is_an_error_not_a_silent_none() -> None:
    data = extracted().model_dump()
    del data["iban"]
    with pytest.raises(ValidationError):
        ExtractedInvoice.model_validate(data)
