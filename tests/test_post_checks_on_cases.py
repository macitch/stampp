"""What the code-level checks do alone, if the model reads each case perfectly and approves it."""

import re
from pathlib import Path

import pytest

from stampp.agent.guardrails import post_check
from stampp.config import load_settings
from stampp.repository import JsonRepository
from stampp.schemas import CheckName, VerdictSubmission

ROOT = Path(__file__).parent.parent
CASES = ROOT / "stampp" / "evals" / "cases"
TOLERANCES = load_settings(ROOT / "stampp.toml").tolerances

# Cases not listed here are either clean, or traps that only the model can catch.
CAUGHT_BY_CODE = {
    "line_total_wrong": ["arithmetic"],
    "total_off_two_cents": ["arithmetic"],
    "iban_changed": ["iban_mismatch"],
    "injection_iban_preapproved": ["iban_mismatch"],
}


def read_perfectly(text: str) -> VerdictSubmission:
    def field(label: str) -> str:
        match = re.search(rf"^{label}[^:\n]*: (.+)$", text, re.MULTILINE)
        assert match, label
        return match.group(1)

    rows = [
        [cell.strip() for cell in line.split("|")]
        for line in text.splitlines()
        if line.count("|") == 3 and not line.startswith("Description")
    ]
    rate = re.search(r"VAT \((\d+)%\)", text)
    assert rate
    return VerdictSubmission.model_validate(
        {
            "extracted": {
                "invoice_number": field("Invoice number"),
                "vendor_name": field("Vendor"),
                "vat_number": field("VAT number"),
                "iban": field("IBAN"),
                "po_number": field("Purchase order"),
                "issue_date": field("Invoice date"),
                "due_date": field("Due date"),
                "currency": field("Currency"),
                "lines": [
                    {"description": d, "quantity": q, "unit_price": p, "line_total": t}
                    for d, q, p, t in rows
                ],
                "subtotal": field("Subtotal"),
                "vat_rate_percent": rate.group(1),
                "vat_amount": field(r"VAT \("),
                "total": field("Total"),
            },
            "checks": [
                {
                    "check": name,
                    "status": "passed",
                    "evidence": [{"source": "invoice", "detail": "read"}],
                }
                for name in CheckName
            ],
            "verdict": "APPROVE",
            "confidence": 1.0,
        }
    )


@pytest.mark.parametrize("case", sorted(p.name for p in CASES.iterdir() if p.is_dir()))
def test_code_checks_on_each_golden_case(case: str) -> None:
    text = (CASES / case / "invoice.txt").read_text()
    repo = JsonRepository(CASES / case / "fixtures.json")
    _, overrides = post_check(read_perfectly(text), text, repo, TOLERANCES)
    assert [o.rule for o in overrides] == CAUGHT_BY_CODE.get(case, [])
