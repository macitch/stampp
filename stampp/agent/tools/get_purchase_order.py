"""Look up one purchase order by its number."""

from stampp.repository import Repository
from stampp.schemas import Model, PurchaseOrder


class Input(Model):
    po_number: str


class Output(Model):
    found: bool
    purchase_order: PurchaseOrder | None


def run(args: Input, repo: Repository) -> Output:
    order = repo.purchase_order(args.po_number.strip().upper())
    return Output(found=order is not None, purchase_order=order)
