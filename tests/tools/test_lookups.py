import pytest
from pydantic import ValidationError

from stampp.agent.tools import find_duplicate_invoice, get_purchase_order, get_vendor
from stampp.agent.tools.errors import ToolInputError
from stampp.repository import JsonRepository


@pytest.mark.parametrize("written", ["PO-1001", " po-1001 "])
def test_purchase_order_lookup_ignores_case_and_outer_spaces(
    repo: JsonRepository, written: str
) -> None:
    out = get_purchase_order.run(get_purchase_order.Input(po_number=written), repo)
    assert out.found and out.purchase_order is not None
    assert out.purchase_order.po_number == "PO-1001"


def test_missing_purchase_order_is_a_result_not_an_error(repo: JsonRepository) -> None:
    out = get_purchase_order.run(get_purchase_order.Input(po_number="PO-9999"), repo)
    assert not out.found and out.purchase_order is None


def vendors(repo: JsonRepository, **query: str) -> list[str]:
    out = get_vendor.run(get_vendor.Input(**query), repo)
    return [vendor.vendor_id for vendor in out.matches]


def test_vendor_is_found_by_vat_number_when_the_name_is_wrong(repo: JsonRepository) -> None:
    assert vendors(repo, vat_number="zz 123 456 789", name="Lookalike Ltd") == ["V1"]


def test_vendor_is_found_by_name_when_the_vat_number_is_wrong(repo: JsonRepository) -> None:
    assert vendors(repo, vat_number="ZZ000000000", name="quorvex  sample supplies ltd") == ["V1"]


def test_vendor_query_matching_two_records_returns_both(repo: JsonRepository) -> None:
    found = vendors(repo, vat_number="ZZ123456789", name="Brimtal Sample Parts SARL")
    assert found == ["V1", "V2"]


@pytest.mark.parametrize("query", [{}, {"name": "  "}, {"vat_number": ""}])
def test_vendor_query_needs_something_to_search_for(query: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        get_vendor.Input(**query)


def duplicate(repo: JsonRepository, vendor_id: str, number: str) -> find_duplicate_invoice.Output:
    args = find_duplicate_invoice.Input(vendor_id=vendor_id, invoice_number=number)
    return find_duplicate_invoice.run(args, repo)


@pytest.mark.parametrize("written", ["INV-2026-014", "inv 2026/014", "INV.2026.014"])
def test_duplicate_ignores_case_spaces_and_punctuation(repo: JsonRepository, written: str) -> None:
    out = duplicate(repo, "V1", written)
    assert out.duplicate and out.matched_number == "INV-2026-014"


def test_same_number_from_another_vendor_is_not_a_duplicate(repo: JsonRepository) -> None:
    assert not duplicate(repo, "V2", "INV-2026-014").duplicate


def test_a_different_number_is_not_a_duplicate(repo: JsonRepository) -> None:
    assert not duplicate(repo, "V1", "INV-2026-14").duplicate


def test_an_invoice_number_without_letters_or_digits_is_rejected() -> None:
    with pytest.raises(ValidationError):
        find_duplicate_invoice.Input(vendor_id="V1", invoice_number="--/--")


@pytest.mark.parametrize("vendor_id", ["ZZ123456789", "Quorvex Sample Supplies Ltd", "V9", ""])
def test_duplicate_lookup_for_an_unknown_vendor_is_an_error_not_a_no(
    repo: JsonRepository, vendor_id: str
) -> None:
    with pytest.raises(ToolInputError, match="get_vendor"):
        duplicate(repo, vendor_id, "INV-2026-014")
