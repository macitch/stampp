"""Read-only access to company records, behind an interface so a database can replace the JSON."""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from pydantic import model_validator

from stampp.schemas import Model, ProcessedInvoice, PurchaseOrder, Vendor


class Repository(Protocol):
    def purchase_order(self, po_number: str) -> PurchaseOrder | None: ...

    def vendors(self) -> list[Vendor]: ...

    def processed_invoice_numbers(self, vendor_id: str) -> list[str]: ...


def _reject_duplicates(kind: str, ids: Iterable[str]) -> None:
    repeated = sorted(key for key, count in Counter(ids).items() if count > 1)
    if repeated:
        raise ValueError(f"duplicate {kind}: {', '.join(repeated)}")


class Fixtures(Model):
    """The shape of a fixtures.json file."""

    vendors: list[Vendor]
    purchase_orders: list[PurchaseOrder]
    processed_invoices: list[ProcessedInvoice]

    @model_validator(mode="after")
    def _unique_ids(self) -> "Fixtures":
        _reject_duplicates("vendor_id", (v.vendor_id for v in self.vendors))
        _reject_duplicates("po_number", (p.po_number for p in self.purchase_orders))
        return self


class JsonRepository:
    def __init__(self, path: Path) -> None:
        self._data = Fixtures.model_validate_json(path.read_text(encoding="utf-8"))

    def purchase_order(self, po_number: str) -> PurchaseOrder | None:
        return next((p for p in self._data.purchase_orders if p.po_number == po_number), None)

    def vendors(self) -> list[Vendor]:
        return list(self._data.vendors)

    def processed_invoice_numbers(self, vendor_id: str) -> list[str]:
        return [
            invoice.invoice_number
            for invoice in self._data.processed_invoices
            if invoice.vendor_id == vendor_id
        ]
