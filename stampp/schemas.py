"""Domain models shared across modules."""

import datetime as dt
import re
from collections import Counter
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    WithJsonSchema,
    model_validator,
)

# At most 15 integer digits and 6 decimal places: no separators, exponents or NaN.
DECIMAL_PATTERN = r"^-?\d{1,15}(\.\d{1,6})?$"


def _parse_decimal(value: object) -> Decimal:
    """Accept decimal strings only, so that a float never touches money."""
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise ValueError('send numbers as strings, for example "1234.50"')
    if re.fullmatch(DECIMAL_PATTERN, str(value)) is None:
        raise ValueError(
            f'"{value}" is not a plain decimal: use digits with an optional "." '
            "and at most 6 decimal places, with no spaces or thousands separators"
        )
    return Decimal(value)


DecimalStr = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal),
    WithJsonSchema({"type": "string", "pattern": DECIMAL_PATTERN}),
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Verdict(StrEnum):
    APPROVE = "APPROVE"
    FLAG_FOR_REVIEW = "FLAG_FOR_REVIEW"
    REJECT = "REJECT"


class CheckName(StrEnum):
    arithmetic = "arithmetic"
    po_match = "po_match"
    vendor_match = "vendor_match"
    duplicate = "duplicate"
    sanity = "sanity"


class CheckStatus(StrEnum):
    passed = "passed"
    failed = "failed"
    cannot_verify = "cannot_verify"


# Company records


class Line(Model):
    description: str
    quantity: DecimalStr
    unit_price: DecimalStr


class PurchaseOrder(Model):
    po_number: str
    vendor_id: str
    currency: str
    lines: list[Line] = Field(min_length=1)
    issued: dt.date


class Vendor(Model):
    vendor_id: str
    name: str
    vat_number: str
    iban: str


class ProcessedInvoice(Model):
    vendor_id: str
    invoice_number: str


# What the model read from the invoice. Every field must be sent; null means
# "not on the invoice", so a forgotten field cannot pass as a missing one.


class InvoiceLine(Model):
    description: str
    quantity: DecimalStr | None
    unit_price: DecimalStr | None
    line_total: DecimalStr | None


class ExtractedInvoice(Model):
    invoice_number: str | None
    vendor_name: str | None
    vat_number: str | None
    iban: str | None
    po_number: str | None
    issue_date: dt.date | None
    due_date: dt.date | None
    currency: str | None
    lines: list[InvoiceLine]
    subtotal: DecimalStr | None
    vat_rate_percent: DecimalStr | None
    vat_amount: DecimalStr | None
    total: DecimalStr | None


class Evidence(Model):
    source: Literal[
        "invoice", "purchase_order", "vendor_master", "processed_invoices", "calculation"
    ]
    detail: str


class CheckResult(Model):
    check: CheckName
    status: CheckStatus
    evidence: list[Evidence] = Field(min_length=1)


class VerdictSubmission(Model):
    extracted: ExtractedInvoice
    checks: list[CheckResult]
    verdict: Verdict
    confidence: float = Field(ge=0, le=1, description="Self-reported, not calibrated.")

    @model_validator(mode="after")
    def _each_check_once(self) -> "VerdictSubmission":
        counts = Counter(result.check for result in self.checks)
        wrong = [f"{name} ({counts[name]} results)" for name in CheckName if counts[name] != 1]
        if wrong:
            raise ValueError(f"checks needs exactly one result per check: {', '.join(wrong)}")
        return self


# Run output and tracing


class EndReason(StrEnum):
    agent_output_invalid = "agent_output_invalid"
    max_steps = "max_steps"
    max_tool_calls = "max_tool_calls"
    max_tokens = "max_tokens"
    max_cost = "max_cost"
    timeout = "timeout"
    model_refusal = "model_refusal"
    api_error = "api_error"


class Override(Model):
    rule: str
    before: Verdict
    after: Verdict
    detail: str


class RunResult(Model):
    run_id: str
    model_verdict: Verdict | None
    final_verdict: Verdict
    reason: EndReason | None
    checks: list[CheckResult]
    overrides: list[Override]
    steps: int
    tool_calls: int
    invalid_tool_arguments: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    duration_ms: int


class TraceEvent(Model):
    run_id: str
    kind: Literal[
        "model_request",
        "model_response",
        "tool_call",
        "tool_result",
        "guardrail",
        "retry",
        "final_verdict",
    ]
    timestamp: dt.datetime
    step: int
    duration_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    model_id: str
    prompt_version: str
    payload: dict[str, JsonValue]


# Evals


class ExpectedResult(Model):
    verdict: Verdict
    checks: dict[CheckName, CheckStatus]
    tags: list[str]
    required_tools: list[str]
    as_of: dt.date
