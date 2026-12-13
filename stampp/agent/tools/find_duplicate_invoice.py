"""Check whether an invoice number was already processed for a vendor."""

from pydantic import Field, field_validator

from stampp.agent.tools.errors import ToolInputError
from stampp.repository import Repository
from stampp.schemas import Model


def _key(invoice_number: str) -> str:
    """Ignore case, spaces and punctuation, which are easy to vary when resubmitting."""
    return "".join(char for char in invoice_number.casefold() if char.isalnum())


class Input(Model):
    vendor_id: str = Field(
        description="The vendor_id that get_vendor returns. Not the VAT number or the name, "
        "so call get_vendor first."
    )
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
    # "Not a duplicate" for a vendor that does not exist would switch the check off unnoticed.
    if args.vendor_id not in {vendor.vendor_id for vendor in repo.vendors()}:
        raise ToolInputError(
            "no vendor has that vendor_id. Call get_vendor, then use the vendor_id it returns"
        )
    wanted = _key(args.invoice_number)
    matched = next(
        (n for n in repo.processed_invoice_numbers(args.vendor_id) if _key(n) == wanted), None
    )
    return Output(duplicate=matched is not None, matched_number=matched)
