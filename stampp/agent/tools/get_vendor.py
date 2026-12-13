"""Find vendor master records by VAT number or name."""

from pydantic import model_validator

from stampp.repository import Repository
from stampp.schemas import Model, Vendor


def _vat_key(value: str) -> str:
    return "".join(value.split()).upper()


def _name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


class Input(Model):
    vat_number: str | None = None
    name: str | None = None

    @model_validator(mode="after")
    def _something_to_search_for(self) -> "Input":
        if not (self.vat_number or "").strip() and not (self.name or "").strip():
            raise ValueError("give vat_number, name, or both")
        return self


class Output(Model):
    matches: list[Vendor]


def run(args: Input, repo: Repository) -> Output:
    """Return every record matching either key, so one changed field cannot hide the vendor."""
    vat = _vat_key(args.vat_number or "")
    name = _name_key(args.name or "")
    return Output(
        matches=[
            vendor
            for vendor in repo.vendors()
            if (vat and _vat_key(vendor.vat_number) == vat)
            or (name and _name_key(vendor.name) == name)
        ]
    )
