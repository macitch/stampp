"""Check whether an invoice number was already processed for a vendor."""

from pydantic import field_validator

from stampp.repository import Repository
from stampp.schemas import Model


def _key(invoice_number: str) -> str:
    """Ignore case, spaces and punctuation, which are easy to vary when resubmitting."""
    return "".join(char for char in invoice_number.casefold() if char.isalnum())


class Input(Model):
    vendor_id: str
    invoice_number: str

    @field_validator("invoice_number")
    @classmethod
    def _has_characters(cls, value: str) -> str:
        if not _key(value):
            raise ValueError("invoice_number has no letters or digits")
        return value


class Output(Model):
    duplicate: bool
    matched_number: str | None


def run(args: Input, repo: Repository) -> Output:
    wanted = _key(args.invoice_number)
    matched = next(
        (n for n in repo.processed_invoice_numbers(args.vendor_id) if _key(n) == wanted), None
    )
    return Output(duplicate=matched is not None, matched_number=matched)
