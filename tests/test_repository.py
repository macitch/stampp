import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from stampp.repository import JsonRepository
from tests.conftest import FIXTURES


def test_finds_a_purchase_order(repo: JsonRepository) -> None:
    order = repo.purchase_order("PO-1001")
    assert order is not None and order.vendor_id == "V1"
    assert repo.purchase_order("PO-9999") is None


def test_returns_processed_invoice_numbers_for_one_vendor_only(repo: JsonRepository) -> None:
    assert repo.processed_invoice_numbers("V1") == ["INV-2026-014"]
    assert repo.processed_invoice_numbers("V2") == []


@pytest.mark.parametrize("collection", ["vendors", "purchase_orders"])
def test_duplicate_ids_in_fixtures_are_an_error(tmp_path: Path, collection: str) -> None:
    broken = dict(FIXTURES, **{collection: FIXTURES[collection] + FIXTURES[collection][:1]})
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(broken))
    with pytest.raises(ValidationError, match="duplicate"):
        JsonRepository(path)
