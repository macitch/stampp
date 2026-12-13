import pytest
from pydantic import ValidationError

from stampp.agent.tools import calculate


def one(op: str, *operands: str) -> str:
    args = calculate.Input.model_validate(
        {"operations": [{"id": "a", "op": op, "operands": list(operands)}]}
    )
    return str(calculate.run(args).results[0].value)


@pytest.mark.parametrize(
    ("op", "operands", "expected"),
    [
        ("sum", ["0.10", "0.20"], "0.30"),
        ("subtract", ["5", "7.5"], "-2.50"),
        ("multiply", ["7", "42.50"], "297.50"),
        # 100.025 rounds half up; banker's rounding would give 100.02
        ("percent_of", ["10", "1000.25"], "100.03"),
        ("multiply", ["3", "0.335"], "1.01"),
        ("multiply", ["999999999999999", "999999999999999"], "999999999999998000000000000001.00"),
        ("within_percent", ["100.90", "100.00", "1"], "True"),
        ("within_percent", ["101.00", "100.00", "1"], "True"),
        ("within_percent", ["101.01", "100.00", "1"], "False"),
        ("within_percent", ["99.00", "100.00", "1"], "True"),
        ("within_amount", ["10.01", "10.00", "0.01"], "True"),
        ("within_amount", ["10.02", "10.00", "0.01"], "False"),
        ("within_amount", ["9", "10", "0"], "False"),
    ],
)
def test_operations(op: str, operands: list[str], expected: str) -> None:
    assert one(op, *operands) == expected


@pytest.mark.parametrize(
    ("op", "operands"),
    [
        ("sum", []),
        ("subtract", ["1"]),
        ("multiply", ["1", "2", "3"]),
        ("percent_of", ["1"]),
        ("within_percent", ["1", "2"]),
        ("within_amount", ["1", "2"]),
        ("within_percent", ["1", "2", "-1"]),
        ("within_amount", ["1", "2", "-0.01"]),
        ("divide", ["1", "2"]),
    ],
)
def test_bad_operations_are_rejected(op: str, operands: list[str]) -> None:
    with pytest.raises(ValidationError):
        one(op, *operands)


def test_results_keep_their_ids_and_order() -> None:
    args = calculate.Input.model_validate(
        {
            "operations": [
                {"id": "line1", "op": "multiply", "operands": ["2", "3"]},
                {"id": "line2", "op": "multiply", "operands": ["4", "5"]},
            ]
        }
    )
    assert [result.id for result in calculate.run(args).results] == ["line1", "line2"]


def test_repeated_ids_are_rejected() -> None:
    operation = {"id": "a", "op": "sum", "operands": ["1"]}
    with pytest.raises(ValidationError, match="unique"):
        calculate.Input.model_validate({"operations": [operation, operation]})
