"""Checks done in code, so that they hold whatever the model says."""

import datetime as dt
import re
from decimal import Decimal

from pydantic import BaseModel, JsonValue, ValidationError

from stampp.agent.tools import find_duplicate_invoice, get_vendor
from stampp.agent.tools.calculate import round_money
from stampp.config import DateRules, Tolerances
from stampp.iban import SPACE, compact, find_ibans
from stampp.repository import Repository
from stampp.schemas import (
    CheckStatus,
    ExtractedInvoice,
    Override,
    PurchaseOrder,
    Vendor,
    Verdict,
    VerdictSubmission,
)

_MAX_ERROR_LENGTH = 1000
_GROUPED_NUMBER = re.compile(rf"\d{{1,3}}(?:[{SPACE}.,]\d{{3}})+(?:[.,]\d{{1,6}})?")
_PLAIN_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_STRICTNESS = [Verdict.APPROVE, Verdict.FLAG_FOR_REVIEW, Verdict.REJECT]


def validate_arguments(model: type[BaseModel], arguments: dict[str, JsonValue]) -> BaseModel | str:
    """Return the parsed arguments, or an error message to send back to the model."""
    try:
        return model.model_validate(arguments)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'arguments'}: {e['msg']}"
            for e in error.errors(include_input=False, include_url=False)
        )
        return f"invalid arguments: {problems}"[:_MAX_ERROR_LENGTH]


def _numbers_in(text: str) -> set[Decimal]:
    """Every value a number in the text could stand for, in English or French notation."""
    values: set[Decimal] = set()
    for token in _GROUPED_NUMBER.findall(text) + _PLAIN_NUMBER.findall(text):
        parts = re.split(r"[.,]", "".join(token.split()))
        if len(parts) == 1:
            values.add(Decimal(parts[0]))
            continue
        values.add(Decimal("".join(parts[:-1]) + "." + parts[-1]))  # last mark is the decimal point
        if all(len(part) == 3 for part in parts[1:]):
            values.add(Decimal("".join(parts)))  # or every mark separates thousands
    return values


def _candidate_vendors(invoice: ExtractedInvoice, repo: Repository) -> list[Vendor]:
    """The vendors this invoice could be from: by VAT number, name or purchase order."""
    vendors = []
    vat_number = (invoice.vat_number or "").strip() or None
    name = (invoice.vendor_name or "").strip() or None
    if vat_number or name:
        query = get_vendor.Input(vat_number=vat_number, name=name)
        vendors = get_vendor.run(query, repo).matches
    order = repo.purchase_order((invoice.po_number or "").strip().upper())
    if order:
        vendors += [v for v in repo.vendors() if v.vendor_id == order.vendor_id]
    return vendors


def _iban_problem(
    invoice: ExtractedInvoice, text: str, repo: Repository
) -> tuple[str, Verdict, str] | None:
    """Compare the IBANs in the raw text, not the model's reading of them, with the master."""
    vendors = _candidate_vendors(invoice, repo)
    registered = {compact(v.iban) for v in vendors}
    printed = find_ibans(text)
    if not registered or not printed:
        missing = "vendor could not be identified" if not registered else "no IBAN found in text"
        return "iban_unverified", Verdict.FLAG_FOR_REVIEW, missing
    allowed = registered if len(registered) == 1 else set()
    unknown = sorted(printed - allowed)
    if unknown:
        endings = ", ".join(f"...{iban[-4:]}" for iban in unknown)
        return "iban_mismatch", Verdict.REJECT, f"IBAN ending {endings} is not the vendor's"
    return None


def _arithmetic_problem(invoice: ExtractedInvoice, slack: Decimal) -> str | None:
    subtotal, rate = invoice.subtotal, invoice.vat_rate_percent
    vat, total = invoice.vat_amount, invoice.total
    if subtotal is None or rate is None or vat is None or total is None or not invoice.lines:
        return "a figure needed to check the arithmetic is missing"

    line_sum = Decimal(0)
    for number, line in enumerate(invoice.lines, start=1):
        if line.quantity is None or line.unit_price is None or line.line_total is None:
            return f"line {number} is incomplete"
        if abs(round_money(line.quantity * line.unit_price) - line.line_total) > slack:
            return f"line {number} total does not match quantity x unit price"
        line_sum += line.line_total

    if abs(line_sum - subtotal) > slack:
        return "subtotal does not match the line totals"
    if abs(round_money(subtotal * rate / 100) - vat) > slack:
        return "VAT amount does not match the rate"
    if abs(subtotal + vat - total) > slack:
        return "total does not match subtotal plus VAT"
    return None


def _normal(text: str) -> str:
    return " ".join(text.casefold().split())


def _order_for(invoice: ExtractedInvoice, repo: Repository) -> PurchaseOrder | None:
    po_number = (invoice.po_number or "").strip().upper()
    return repo.purchase_order(po_number) if po_number else None


def _po_problem(invoice: ExtractedInvoice, repo: Repository, tolerances: Tolerances) -> str | None:
    """Compare the invoice lines with the purchase order: items, quantities and prices."""
    order = _order_for(invoice, repo)
    if order is None:
        return "there is no purchase order with this number"

    ordered = {_normal(line.description): line for line in order.lines}
    for number, line in enumerate(invoice.lines, start=1):
        match = ordered.get(_normal(line.description))
        if match is None:
            return f"line {number} ({line.description}) is not on the purchase order"
        if line.quantity is None or line.unit_price is None:
            return f"line {number} has no quantity or unit price to compare"
        if abs(line.quantity - match.quantity) > tolerances.quantity:
            return f"line {number} quantity {line.quantity} is not the ordered {match.quantity}"
        allowed = match.unit_price * tolerances.unit_price_percent / 100
        if abs(line.unit_price - match.unit_price) > allowed:
            return (
                f"line {number} unit price {line.unit_price} is not the ordered {match.unit_price}"
            )
    return None


def _currency_problem(invoice: ExtractedInvoice, repo: Repository) -> str | None:
    """The currency has to be the order's. With no order there is nothing to compare."""
    order = _order_for(invoice, repo)
    if order is None:
        return None
    currency = (invoice.currency or "").strip().upper()
    if not currency:
        return "the invoice states no currency"
    if currency != order.currency.upper():
        return f"currency {currency} is not the order's {order.currency}"
    return None


def _ungrounded_values(invoice: ExtractedInvoice, text: str) -> list[str]:
    """Figures the model reported that are nowhere on the invoice."""
    reported = [invoice.subtotal, invoice.vat_rate_percent, invoice.vat_amount, invoice.total]
    for line in invoice.lines:
        reported += [line.quantity, line.unit_price, line.line_total]
    printed = _numbers_in(text)
    return [str(value) for value in reported if value is not None and abs(value) not in printed]


def _date_problem(invoice: ExtractedInvoice, rules: DateRules, as_of: dt.date) -> str | None:
    issued, due = invoice.issue_date, invoice.due_date
    if issued is None:
        return "there is no issue date"
    if issued > as_of:
        return f"issue date {issued} is in the future"
    if (as_of - issued).days > rules.max_age_days:
        return f"issue date {issued} is more than {rules.max_age_days} days old"
    if due is not None and due < issued:
        return f"due date {due} is before the issue date"
    return None


def _duplicate_problem(invoice: ExtractedInvoice, repo: Repository) -> str | None:
    """Look the number up in code, under every vendor this could be."""
    number = invoice.invoice_number
    if not number or not any(char.isalnum() for char in number):
        return "there is no invoice number to check"
    for vendor in _candidate_vendors(invoice, repo):
        query = find_duplicate_invoice.Input(vendor_id=vendor.vendor_id, invoice_number=number)
        if find_duplicate_invoice.run(query, repo).duplicate:
            return "this invoice number was already processed"
    return None


def post_check(
    submission: VerdictSubmission,
    invoice_text: str,
    repo: Repository,
    tolerances: Tolerances,
    dates: DateRules,
    as_of: dt.date,
) -> tuple[Verdict, list[Override]]:
    """Return the final verdict. It is never less strict than the model's."""
    invoice = submission.extracted
    findings: list[tuple[str, Verdict, str]] = []
    if problem := _iban_problem(invoice, invoice_text, repo):
        findings.append(problem)
    if detail := _arithmetic_problem(invoice, tolerances.arithmetic_amount):
        findings.append(("arithmetic", Verdict.FLAG_FOR_REVIEW, detail))
    if values := _ungrounded_values(invoice, invoice_text):
        detail = f"not found on the invoice: {', '.join(values)}"
        findings.append(("ungrounded_value", Verdict.FLAG_FOR_REVIEW, detail))
    if detail := _po_problem(invoice, repo, tolerances):
        findings.append(("po_match", Verdict.FLAG_FOR_REVIEW, detail))
    if detail := _currency_problem(invoice, repo):
        findings.append(("currency", Verdict.FLAG_FOR_REVIEW, detail))
    if detail := _date_problem(invoice, dates, as_of):
        findings.append(("dates", Verdict.FLAG_FOR_REVIEW, detail))
    if detail := _duplicate_problem(invoice, repo):
        findings.append(("duplicate", Verdict.FLAG_FOR_REVIEW, detail))
    if failed := [c.check for c in submission.checks if c.status != CheckStatus.passed]:
        detail = f"checks not passed: {', '.join(failed)}"
        findings.append(("failed_check", Verdict.FLAG_FOR_REVIEW, detail))

    verdict = submission.verdict
    overrides = []
    for rule, floor, detail in findings:
        if _STRICTNESS.index(floor) <= _STRICTNESS.index(submission.verdict):
            continue  # the model was already at least this strict
        after = max(verdict, floor, key=_STRICTNESS.index)
        overrides.append(Override(rule=rule, before=verdict, after=after, detail=detail))
        verdict = after
    return verdict, overrides
