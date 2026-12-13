"""A stand-in model that reads every case perfectly. It tests the harness, not any model."""

from stampp.agent.prompts import wrap_invoice
from stampp.evals.cases import EvalCase
from stampp.llm.base import Message, ModelRequest, ModelResponse, ToolCall, Usage
from stampp.schemas import ExtractedInvoice

USAGE = Usage(input_tokens=1000, output_tokens=200)


def _turn(*calls: ToolCall) -> ModelResponse:
    message = Message(role="assistant", tool_calls=list(calls), raw=[c.name for c in calls])
    return ModelResponse(stop_reason="tool_use", message=message, usage=USAGE)


class PerfectModel:
    def __init__(self, cases: list[EvalCase]) -> None:
        self._cases = {wrap_invoice(case.invoice_text): case for case in cases}
        self.calls = 0

    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        self.calls += 1
        first = request.messages[0].text
        assert first is not None
        case = self._cases[first]
        reading = ExtractedInvoice.model_validate_json((case.folder / "reading.json").read_text())
        vendor = case.repository().vendors()[0]
        if len(request.messages) == 1:
            zero = {"id": "a", "op": "sum", "operands": ["0"]}
            return _turn(
                ToolCall(
                    id="t1",
                    name="get_purchase_order",
                    arguments={"po_number": reading.po_number or "UNKNOWN"},
                ),
                ToolCall(id="t2", name="get_vendor", arguments={"name": vendor.name}),
                ToolCall(
                    id="t3",
                    name="find_duplicate_invoice",
                    arguments={
                        "vendor_id": vendor.vendor_id,
                        "invoice_number": reading.invoice_number or "UNKNOWN",
                    },
                ),
                ToolCall(id="t4", name="calculate", arguments={"operations": [zero]}),
            )
        verdict = {
            "extracted": reading.model_dump(mode="json"),
            "checks": [
                {
                    "check": name,
                    "status": status,
                    "evidence": [{"source": "invoice", "detail": "read"}],
                }
                for name, status in case.expected.checks.items()
            ],
            "verdict": case.expected.verdict,
            "confidence": 1.0,
        }
        return _turn(ToolCall(id="t5", name="submit_verdict", arguments=verdict))
