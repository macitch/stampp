from pydantic import BaseModel

from stampp.agent.tools.registry import TOOLS
from stampp.repository import JsonRepository


def test_exactly_the_five_tools_are_offered() -> None:
    assert sorted(TOOLS) == [
        "calculate",
        "find_duplicate_invoice",
        "get_purchase_order",
        "get_vendor",
        "submit_verdict",
    ]


def test_every_tool_has_a_description_and_an_object_schema() -> None:
    for name, spec in TOOLS.items():
        assert spec.name == name and spec.description
        assert spec.input_model.model_json_schema()["type"] == "object"


def test_a_tool_runs_from_raw_arguments(repo: JsonRepository) -> None:
    spec = TOOLS["get_purchase_order"]
    out: BaseModel = spec.run(spec.input_model.model_validate({"po_number": "PO-1001"}), repo)
    assert out.model_dump()["found"] is True


def test_running_a_tool_twice_gives_the_same_result(repo: JsonRepository) -> None:
    spec = TOOLS["find_duplicate_invoice"]
    args = spec.input_model.model_validate({"vendor_id": "V1", "invoice_number": "INV-9"})
    assert spec.run(args, repo) == spec.run(args, repo)
    assert repo.processed_invoice_numbers("V1") == ["INV-2026-014"]
