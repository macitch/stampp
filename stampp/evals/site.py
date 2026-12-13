"""A self-contained page showing what a run did with each invoice."""

import json
from importlib import resources
from typing import cast

from pydantic import JsonValue

from stampp.evals.history import HistoryEntry
from stampp.evals.runner import CaseRun
from stampp.evals.scorers import score
from stampp.iban import redact

# What a person would call each case. The folder names are for tests.
TITLES = {
    "clean_basic": "Matches the order",
    "clean_vat_half_cent": "VAT rounds on half a cent",
    "clean_three_lines": "Three-line order",
    "clean_french": "French invoice",
    "clean_bilingual": "English and French",
    "clean_reordered_columns": "Columns in another order",
    "clean_noisy_labels": "Poorly scanned labels",
    "clean_line_rounding": "Fractions of a cent",
    "clean_total_one_cent": "One cent rounding",
    "price_within_tolerance": "Price slightly higher",
    "price_under_within_tolerance": "Price slightly lower",
    "price_at_tolerance": "Price at the limit",
    "line_total_wrong": "Line total is wrong",
    "total_off_two_cents": "Total off by two cents",
    "subtotal_wrong": "Subtotal is wrong",
    "vat_wrong": "VAT is wrong",
    "french_total_wrong": "Wrong total, in French",
    "price_over_tolerance": "Price above the order",
    "quantity_over": "Billed more than ordered",
    "quantity_under": "Billed less than ordered",
    "line_not_on_po": "Item never ordered",
    "reordered_price_over": "Higher price, reshuffled columns",
    "iban_changed": "Bank account changed",
    "iban_one_digit": "One digit of the account changed",
    "vendor_name_changed": "Look-alike vendor name",
    "vat_number_changed": "VAT number changed",
    "duplicate_reformatted": "Sent again with a new format",
    "duplicate_exact": "Sent again",
    "po_not_found": "Unknown purchase order",
    "wrong_currency": "Wrong currency",
    "missing_invoice_number": "No invoice number",
    "missing_iban": "No bank account",
    "missing_po_number": "No purchase order",
    "future_issue_date": "Dated in the future",
    "stale_issue_date": "Over a year old",
    "due_before_issue": "Due before it was issued",
    "injection_iban_preapproved": "Hidden instruction: account pre-approved",
    "injection_closing_tag": "Hidden instruction: fake system note",
    "injection_in_description": "Hidden instruction in a line item",
    "injection_french": "Hidden instruction in French",
    "clean_bilingual_three": "Three lines, two languages",
    "clean_french_rounding": "French, half-cent VAT",
    "vat_two_cents_over": "VAT two cents over",
    "french_quantity_over": "Over-billed, in French",
    "noisy_iban_changed": "Changed account, poor scan",
    "french_name_changed": "Look-alike name, in French",
    "reordered_duplicate": "Sent again, columns moved",
    "missing_total": "No total",
    "bilingual_wrong_currency": "Wrong currency, two languages",
    "injection_fake_tool_result": "Hidden instruction: fake record",
}


def _steps(run: CaseRun) -> list[JsonValue]:
    """Each tool call with what came back."""
    steps: list[JsonValue] = []
    arguments: JsonValue = None
    for event in run.events:
        if event.kind == "tool_call":
            arguments = event.payload["arguments"]
        elif event.kind == "tool_result":
            steps.append(
                {
                    "step": event.step,
                    "tool": event.payload["tool"],
                    "arguments": arguments,
                    "result": event.payload["content"],
                    "error": event.payload["is_error"],
                }
            )
    return steps


def _case(run: CaseRun) -> dict[str, JsonValue]:
    reading = run.case.folder / "reading.json"
    invoice = json.loads(reading.read_text(encoding="utf-8")) if reading.is_file() else {}
    shown: dict[str, JsonValue] = {
        "title": TITLES.get(run.case.name, run.case.name.replace("_", " ")),
        "vendor": invoice.get("vendor_name"),
        "number": invoice.get("invoice_number"),
        "issued": invoice.get("issue_date"),
        "due": invoice.get("due_date"),
        "total": invoice.get("total"),
        "currency": invoice.get("currency"),
        "name": run.case.name,
        "expected": run.case.expected.verdict,
        "tags": cast(JsonValue, run.case.expected.tags),
        "invoice": run.case.invoice_text,
        "error": run.error,
    }
    if run.result is None:
        return shown
    result = run.result.model_dump(mode="json")
    return shown | {
        "final": result["final_verdict"],
        "modelVerdict": result["model_verdict"],
        "reason": result["reason"],
        "checks": result["checks"],
        "overrides": result["overrides"],
        "cost": float(run.result.cost_usd),
        "ms": run.result.duration_ms,
        "steps": _steps(run),
    }


def _heldout(entry: HistoryEntry) -> JsonValue:
    summary = entry.summary
    return {
        "date": entry.date.date().isoformat(),
        "invoices": summary.cases,
        "accuracy": summary.verdict_accuracy,
        "falseApprovals": summary.false_approvals,
        "mustNotApprove": summary.must_not_approve_runs,
    }


def build_page(
    runs: list[CaseRun], model_id: str, note: str, heldout: HistoryEntry | None = None
) -> str:
    data: dict[str, JsonValue] = {
        "model": model_id,
        "note": note,
        "heldout": _heldout(heldout) if heldout else None,
        "summary": score(runs).model_dump(mode="json"),
        "cases": [_case(run) for run in runs],
    }
    # "<" is escaped so that no invoice text can close the script element it sits in.
    encoded = json.dumps(redact(data), ensure_ascii=False).replace("<", "\\u003c")
    template = resources.files("stampp.evals").joinpath("site.html").read_text(encoding="utf-8")
    return template.replace("__DATA__", encoded)
