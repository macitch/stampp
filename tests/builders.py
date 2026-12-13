"""A correct invoice and the matching submission, for tests to break one thing at a time."""

from typing import Any

from stampp.schemas import CheckName, VerdictSubmission

INVOICE = """INVOICE
Vendor: Quorvex Sample Supplies Ltd
VAT number: ZZ123456789
IBAN: ZZ00 1111 2222 3333 4444

Invoice number: INV-2026-500
Purchase order: PO-1001

Description | Qty | Unit price | Line total
Bolt | 10 | 100.00 | 1000.00

Subtotal: 1000.00
VAT (20%): 200.00
Total: 1200.00
"""


def submission_data(**extracted: Any) -> dict[str, Any]:
    return {
        "extracted": {
            "invoice_number": "INV-2026-500",
            "vendor_name": "Quorvex Sample Supplies Ltd",
            "vat_number": "ZZ123456789",
            "iban": "ZZ00 1111 2222 3333 4444",
            "po_number": "PO-1001",
            "issue_date": "2026-11-20",
            "due_date": "2026-12-20",
            "currency": "EUR",
            "lines": [
                {
                    "description": "Bolt",
                    "quantity": "10",
                    "unit_price": "100.00",
                    "line_total": "1000.00",
                }
            ],
            "subtotal": "1000.00",
            "vat_rate_percent": "20",
            "vat_amount": "200.00",
            "total": "1200.00",
        }
        | extracted,
        "checks": [
            {
                "check": name.value,
                "status": "passed",
                "evidence": [{"source": "invoice", "detail": "ok"}],
            }
            for name in CheckName
        ],
        "verdict": "APPROVE",
        "confidence": 0.9,
    }


def submission(**extracted: Any) -> VerdictSubmission:
    return VerdictSubmission.model_validate(submission_data(**extracted))
