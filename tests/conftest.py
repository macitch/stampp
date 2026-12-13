import json
from pathlib import Path

import pytest

from stampp.repository import JsonRepository

FIXTURES: dict[str, list[dict[str, object]]] = {
    "vendors": [
        {
            "vendor_id": "V1",
            "name": "Quorvex Sample Supplies Ltd",
            "vat_number": "ZZ123456789",
            "iban": "ZZ00 1111 2222 3333 4444",
        },
        {
            "vendor_id": "V2",
            "name": "Brimtal Sample Parts SARL",
            "vat_number": "ZZ987654321",
            "iban": "ZZ00 5555 6666 7777 8888",
        },
    ],
    "purchase_orders": [
        {
            "po_number": "PO-1001",
            "vendor_id": "V1",
            "currency": "EUR",
            "issued": "2026-11-01",
            "lines": [{"description": "Bolt", "quantity": "10", "unit_price": "100.00"}],
        }
    ],
    "processed_invoices": [{"vendor_id": "V1", "invoice_number": "INV-2026-014"}],
}


@pytest.fixture
def fixtures_path(tmp_path: Path) -> Path:
    path = tmp_path / "fixtures.json"
    path.write_text(json.dumps(FIXTURES))
    return path


@pytest.fixture
def repo(fixtures_path: Path) -> JsonRepository:
    return JsonRepository(fixtures_path)
