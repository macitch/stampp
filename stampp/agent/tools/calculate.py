"""All arithmetic goes through here, so the model never does any itself."""

from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from pydantic import Field, field_validator, model_validator

from stampp.schemas import DecimalStr, Model

Op = Literal["sum", "subtract", "multiply", "percent_of", "within_percent", "within_amount"]

_OPERANDS: dict[Op, str] = {
    "subtract": "[a, b], gives a - b",
    "multiply": "[a, b]",
    "percent_of": "[percent, base]",
    "within_percent": "[actual, expected, tolerance_percent]",
    "within_amount": "[actual, expected, max_difference]",
}
_COUNTS: dict[Op, int] = {
    "subtract": 2,
    "multiply": 2,
    "percent_of": 2,
    "within_percent": 3,
    "within_amount": 3,
}
_CENT = Decimal("0.01")


class Operation(Model):
    id: str
    op: Op
    operands: list[DecimalStr] = Field(
        min_length=1,
        description="sum: any number of values; "
        + "; ".join(f"{op}: {shape}" for op, shape in _OPERANDS.items()),
    )

    @model_validator(mode="after")
    def _operand_count(self) -> "Operation":
        expected = _COUNTS.get(self.op)
        if expected is not None and len(self.operands) != expected:
            raise ValueError(f"{self.op} needs {_OPERANDS[self.op]}")
        if self.op.startswith("within_") and self.operands[2] < 0:
            raise ValueError("the tolerance cannot be negative")
        return self


class Input(Model):
    operations: list[Operation] = Field(min_length=1, max_length=100)

    @field_validator("operations")
    @classmethod
    def _unique_ids(cls, operations: list[Operation]) -> list[Operation]:
        if len({operation.id for operation in operations}) != len(operations):
            raise ValueError("operation ids must be unique")
        return operations


class Result(Model):
    id: str
    value: bool | Decimal


class Output(Model):
    results: list[Result]


def round_money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _evaluate(operation: Operation) -> bool | Decimal:
    values = operation.operands
    match operation.op:
        case "within_percent":
            actual, expected, percent = values
            return abs(actual - expected) * 100 <= abs(expected) * percent
        case "within_amount":
            actual, expected, limit = values
            return abs(actual - expected) <= limit
        case "sum":
            exact = sum(values, Decimal(0))
        case "subtract":
            exact = values[0] - values[1]
        case "multiply":
            exact = values[0] * values[1]
        case "percent_of":
            exact = values[0] * values[1] / 100
    return round_money(exact)


def run(args: Input) -> Output:
    # The default 28 digits cannot hold the product of two maximum-size operands.
    with localcontext(prec=50):
        return Output(results=[Result(id=op.id, value=_evaluate(op)) for op in args.operations])
