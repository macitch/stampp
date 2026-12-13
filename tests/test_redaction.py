from typing import cast

import pytest
from pydantic import JsonValue

from stampp.iban import redact

IBAN = "ZZ00 1111 2222 3333 4444"


@pytest.mark.parametrize(
    "written",
    [
        IBAN,
        "ZZ00111122223333 4444",
        "zz00111122223333 4444",
        "ZZ00-1111-2222-3333-4444",
        "ZZ00ABCDEFGHJKLM4444",
    ],
)
def test_only_the_last_four_characters_survive(written: str) -> None:
    out = redact(f"pay to {written} today")
    assert out == "pay to ****4444 today"


def test_an_iban_after_an_escaped_newline_is_still_found() -> None:
    assert redact(f"IBAN:\\n{IBAN}") == "IBAN:\\n****4444"


def test_redaction_reaches_into_nested_structures() -> None:
    data: JsonValue = {"a": [{"note": f"new account {IBAN}"}], "n": 3, "ok": True, "none": None}
    assert redact(data) == {
        "a": [{"note": "new account ****4444"}],
        "n": 3,
        "ok": True,
        "none": None,
    }


@pytest.mark.parametrize("value", ["1111 2222 3333 4444", "x-4444", "12/34"])
def test_a_field_called_iban_is_masked_whatever_its_shape(value: str) -> None:
    out = cast(dict[str, str], redact({"iban": value}))
    assert out["iban"] == "****" + "".join(c for c in value if c.isalnum())[-4:]


def test_redaction_is_stable() -> None:
    once = redact({"iban": IBAN, "text": IBAN})
    assert redact(once) == once == {"iban": "****4444", "text": "****4444"}


@pytest.mark.parametrize(
    "innocent",
    ["PO-1001", "INV-2026-1975", "ZZ473059755", "toolu_01AbCd23EfGh45IjKl67MnOp", "2026-12-01"],
)
def test_other_identifiers_are_left_alone(innocent: str) -> None:
    assert redact(innocent) == innocent
