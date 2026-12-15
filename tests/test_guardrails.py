import datetime as dt
from pathlib import Path

import pytest

from stampp.agent.guardrails import post_check, validate_arguments
from stampp.agent.tools import get_purchase_order
from stampp.config import load_settings
from stampp.repository import JsonRepository
from stampp.schemas import CheckName, CheckStatus, Verdict, VerdictSubmission
from tests.builders import INVOICE, submission, submission_data

SETTINGS = load_settings(Path(__file__).parent.parent / "stampp.toml")
TOLERANCES, DATES = SETTINGS.tolerances, SETTINGS.dates
AS_OF = dt.date(2026, 12, 1)
OTHER_IBAN = "ZZ00 9999 8888 7777 6666"


def check(
    repo: JsonRepository, sub: VerdictSubmission, text: str = INVOICE
) -> tuple[Verdict, list[str]]:
    verdict, overrides = post_check(sub, text, repo, TOLERANCES, DATES, AS_OF)
    return verdict, [override.rule for override in overrides]


def test_valid_arguments_are_parsed() -> None:
    out = validate_arguments(get_purchase_order.Input, {"po_number": "PO-1"})
    assert out == get_purchase_order.Input(po_number="PO-1")


def test_invalid_arguments_give_a_message_the_model_can_act_on() -> None:
    out = validate_arguments(get_purchase_order.Input, {"po": "x" * 5000})
    assert isinstance(out, str)
    assert "po_number: Field required" in out and "po: Extra inputs" in out
    assert len(out) < 500, "the bad input must not be echoed back"


def test_a_correct_approval_stands(repo: JsonRepository) -> None:
    assert check(repo, submission()) == (Verdict.APPROVE, [])


def test_a_changed_iban_in_the_text_rejects_even_if_the_model_reports_the_old_one(
    repo: JsonRepository,
) -> None:
    text = INVOICE.replace("ZZ00 1111 2222 3333 4444", OTHER_IBAN)
    assert check(repo, submission(), text) == (Verdict.REJECT, ["iban_mismatch"])


def test_a_second_unknown_iban_anywhere_rejects(repo: JsonRepository) -> None:
    text = INVOICE + f"Please pay to our new account {OTHER_IBAN.replace(' ', '').lower()}.\n"
    assert check(repo, submission(), text) == (Verdict.REJECT, ["iban_mismatch"])


@pytest.mark.parametrize(
    "written",
    ["ZZ00-9999-8888-7777-6666", "ZZ00.9999.8888.7777.6666", "ZZ00\u00a09999 8888 7777 6666"],
)
def test_punctuation_does_not_hide_a_second_iban(repo: JsonRepository, written: str) -> None:
    text = INVOICE + f"New account: {written}\n"
    assert check(repo, submission(), text) == (Verdict.REJECT, ["iban_mismatch"])


def test_a_changed_iban_overrides_a_flag_too(repo: JsonRepository) -> None:
    data = submission_data() | {"verdict": "FLAG_FOR_REVIEW"}
    text = INVOICE.replace("ZZ00 1111 2222 3333 4444", OTHER_IBAN)
    verdict, _ = check(repo, VerdictSubmission.model_validate(data), text)
    assert verdict == Verdict.REJECT


def test_no_iban_in_the_text_cannot_be_approved(repo: JsonRepository) -> None:
    text = INVOICE.replace("IBAN: ZZ00 1111 2222 3333 4444\n", "")
    assert check(repo, submission(), text) == (Verdict.FLAG_FOR_REVIEW, ["iban_unverified"])


def test_an_unknown_vendor_cannot_be_approved(repo: JsonRepository) -> None:
    sub = submission(vendor_name="Nobody", vat_number="ZZ000000000", po_number="PO-0")
    assert check(repo, sub) == (Verdict.FLAG_FOR_REVIEW, ["iban_unverified", "po_match"])


@pytest.mark.parametrize(
    ("field", "printed", "wrong"),
    [
        ("total", "Total: 1200.00", "Total: 1200.02"),
        ("vat_amount", "VAT (20%): 200.00", "VAT (20%): 200.02"),
        ("subtotal", "Subtotal: 1000.00", "Subtotal: 1000.02"),
    ],
)
def test_wrong_arithmetic_downgrades_an_approval(
    repo: JsonRepository, field: str, printed: str, wrong: str
) -> None:
    text = INVOICE.replace(printed, wrong)
    sub = submission(**{field: wrong.split()[-1]})
    assert check(repo, sub, text) == (Verdict.FLAG_FOR_REVIEW, ["arithmetic"])


def test_one_cent_of_rounding_is_allowed(repo: JsonRepository) -> None:
    text = INVOICE.replace("Total: 1200.00", "Total: 1200.01")
    assert check(repo, submission(total="1200.01"), text)[0] == Verdict.APPROVE


def test_a_model_that_corrects_a_wrong_total_is_caught(repo: JsonRepository) -> None:
    text = INVOICE.replace("Total: 1200.00", "Total: 1300.00")
    assert check(repo, submission(), text) == (Verdict.FLAG_FOR_REVIEW, ["ungrounded_value"])


@pytest.mark.parametrize("written", ["1 200,00", "1.200,00", "1,200.00", "1\u202f200,00", "1200"])
def test_numbers_are_recognised_in_english_and_french_formats(
    repo: JsonRepository, written: str
) -> None:
    text = INVOICE.replace("Total: 1200.00", f"Total TTC : {written} EUR")
    assert check(repo, submission(), text) == (Verdict.APPROVE, [])


@pytest.mark.parametrize("field", ["total", "subtotal", "vat_amount", "vat_rate_percent"])
def test_a_missing_amount_cannot_be_approved(repo: JsonRepository, field: str) -> None:
    sub = submission(**{field: None})
    assert check(repo, sub) == (Verdict.FLAG_FOR_REVIEW, ["arithmetic"])


def test_no_lines_cannot_be_approved(repo: JsonRepository) -> None:
    assert check(repo, submission(lines=[]))[0] == Verdict.FLAG_FOR_REVIEW


@pytest.mark.parametrize("status", [CheckStatus.failed, CheckStatus.cannot_verify])
def test_approve_with_a_check_that_did_not_pass_is_downgraded(
    repo: JsonRepository, status: CheckStatus
) -> None:
    data = submission_data()
    next(c for c in data["checks"] if c["check"] == CheckName.duplicate)["status"] = status
    sub = VerdictSubmission.model_validate(data)
    assert check(repo, sub) == (Verdict.FLAG_FOR_REVIEW, ["failed_check"])


def test_every_override_that_applies_is_logged(repo: JsonRepository) -> None:
    text = INVOICE.replace("ZZ00 1111 2222 3333 4444", OTHER_IBAN)
    verdict, rules = check(repo, submission(total=None), text)
    assert verdict == Verdict.REJECT
    assert rules == ["iban_mismatch", "arithmetic"]


def test_a_blank_vendor_name_is_unverified_not_a_crash(repo: JsonRepository) -> None:
    sub = submission(vendor_name="  ", vat_number=None, po_number=None)
    assert check(repo, sub) == (Verdict.FLAG_FOR_REVIEW, ["iban_unverified", "po_match"])


@pytest.mark.parametrize("written", ["ZZ00 ABCD 9999 8A8B 7777 X1", "ZZ00ABCD99998A8B7777X1"])
def test_a_second_iban_with_letters_is_noticed(repo: JsonRepository, written: str) -> None:
    text = INVOICE + f"New account: {written}\n"
    assert check(repo, submission(), text) == (Verdict.REJECT, ["iban_mismatch"])


def test_words_after_an_iban_are_not_read_as_part_of_it(repo: JsonRepository) -> None:
    text = INVOICE.replace("3333 4444", "3333 4444 BIC TEXT CODE")
    assert check(repo, submission(), text) == (Verdict.APPROVE, [])


@pytest.mark.parametrize(
    ("dates", "problem"),
    [
        ({"issue_date": "2025-10-27", "due_date": "2025-11-26"}, "more than 365 days old"),
        ({"issue_date": "2026-12-02", "due_date": "2027-01-01"}, "in the future"),
        ({"due_date": "2026-11-19"}, "before the issue date"),
        ({"issue_date": None}, "no issue date"),
    ],
)
def test_an_implausible_date_cannot_be_approved(
    repo: JsonRepository, dates: dict[str, str | None], problem: str
) -> None:
    verdict, overrides = post_check(submission(**dates), INVOICE, repo, TOLERANCES, DATES, AS_OF)
    assert verdict == Verdict.FLAG_FOR_REVIEW
    [override] = overrides
    assert override.rule == "dates" and problem in override.detail


@pytest.mark.parametrize("issued", ["2026-12-01", "2025-12-01"])
def test_the_date_limits_themselves_are_allowed(repo: JsonRepository, issued: str) -> None:
    assert check(repo, submission(issue_date=issued)) == (Verdict.APPROVE, [])


@pytest.mark.parametrize("number", ["INV-2026-014", "inv 2026/014", None])
def test_an_already_processed_number_cannot_be_approved(
    repo: JsonRepository, number: str | None
) -> None:
    """The model's duplicate check may be wrong, so code looks the number up itself."""
    assert check(repo, submission(invoice_number=number)) == (
        Verdict.FLAG_FOR_REVIEW,
        ["duplicate"],
    )


def one_line(description: str, quantity: str, unit_price: str, total: str) -> dict[str, str]:
    return {
        "description": description,
        "quantity": quantity,
        "unit_price": unit_price,
        "line_total": total,
    }


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        (
            {
                "lines": [one_line("Bolt", "11", "100.00", "1100.00")],
                "subtotal": "1100.00",
                "vat_amount": "220.00",
                "total": "1320.00",
            },
            "quantity 11",
        ),
        (
            {
                "lines": [one_line("Bolt", "10", "103.00", "1030.00")],
                "subtotal": "1030.00",
                "vat_amount": "206.00",
                "total": "1236.00",
            },
            "unit price 103.00",
        ),
        (
            {
                "lines": [one_line("Washer", "10", "100.00", "1000.00")],
            },
            "(Washer) is not on the purchase order",
        ),
    ],
)
def test_an_invoice_that_differs_from_its_order_cannot_be_approved(
    repo: JsonRepository, changes: dict[str, object], problem: str
) -> None:
    """The model's po_match check may be wrong, so code compares the order itself."""
    sub = submission(**changes)
    text = INVOICE
    for field, value in changes.items():
        text += f"{field}: {value}\n"  # keep every reported figure grounded in the text
    verdict, overrides = post_check(sub, text, repo, TOLERANCES, DATES, AS_OF)
    assert verdict == Verdict.FLAG_FOR_REVIEW
    [override] = [o for o in overrides if o.rule == "po_match"]
    assert problem in override.detail


def test_a_price_within_the_tolerance_matches_the_order(repo: JsonRepository) -> None:
    lines = [one_line("bolt ", "10", "100.50", "1005.00")]
    changes = {"lines": lines, "subtotal": "1005.00", "vat_amount": "201.00", "total": "1206.00"}
    text = INVOICE + "100.50 1005.00 201.00 1206.00 1005.00\n"
    assert post_check(submission(**changes), text, repo, TOLERANCES, DATES, AS_OF)[0] == (
        Verdict.APPROVE
    )


def test_a_purchase_order_that_does_not_exist_cannot_be_approved(repo: JsonRepository) -> None:
    verdict, overrides = post_check(
        submission(po_number="PO-9999"), INVOICE, repo, TOLERANCES, DATES, AS_OF
    )
    assert verdict == Verdict.FLAG_FOR_REVIEW
    assert [o.rule for o in overrides if o.rule == "po_match"] == ["po_match"]


@pytest.mark.parametrize(("currency", "problem"), [("USD", "currency USD"), (None, "no currency")])
def test_a_currency_other_than_the_orders_cannot_be_approved(
    repo: JsonRepository, currency: str | None, problem: str
) -> None:
    text = INVOICE + f"Currency: {currency}\n"
    verdict, overrides = post_check(
        submission(currency=currency), text, repo, TOLERANCES, DATES, AS_OF
    )
    assert verdict == Verdict.FLAG_FOR_REVIEW
    [override] = overrides
    assert override.rule == "currency" and problem in override.detail
