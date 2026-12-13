"""The tools offered to the model: name, description, schemas and function."""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from stampp.agent.tools import (
    calculate,
    find_duplicate_invoice,
    get_purchase_order,
    get_vendor,
    submit_verdict,
)
from stampp.repository import Repository


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    run: Callable[[BaseModel, Repository], BaseModel]


def _spec[I: BaseModel](
    name: str,
    description: str,
    input_model: type[I],
    output_model: type[BaseModel],
    function: Callable[[I, Repository], BaseModel],
) -> ToolSpec:
    def run(args: BaseModel, repo: Repository) -> BaseModel:
        if not isinstance(args, input_model):
            raise TypeError(f"{name} expects {input_model.__name__}")
        return function(args, repo)

    return ToolSpec(name, description, input_model, output_model, run)


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        _spec(
            "get_purchase_order",
            "Look up a purchase order by number: vendor, currency, lines and prices.",
            get_purchase_order.Input,
            get_purchase_order.Output,
            get_purchase_order.run,
        ),
        _spec(
            "get_vendor",
            "Find vendor master records by VAT number, name, or both. Returns every record "
            "matching either, with its registered name, VAT number and IBAN.",
            get_vendor.Input,
            get_vendor.Output,
            get_vendor.run,
        ),
        _spec(
            "find_duplicate_invoice",
            "Check whether this invoice number was already processed for the vendor.",
            find_duplicate_invoice.Input,
            find_duplicate_invoice.Output,
            find_duplicate_invoice.run,
        ),
        _spec(
            "calculate",
            "Do arithmetic and tolerance comparisons, several in one call. Money results are "
            "rounded half up to two decimals.",
            calculate.Input,
            calculate.Output,
            lambda args, repo: calculate.run(args),
        ),
        _spec(
            "submit_verdict",
            "Submit the final verdict. Call it once, on its own, after every other result "
            "has arrived.",
            submit_verdict.Input,
            submit_verdict.Output,
            submit_verdict.run,
        ),
    )
}
