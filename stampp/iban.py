"""Finding IBANs in free text, for the post-check and for keeping them out of traces."""

import re

from pydantic import JsonValue

SPACE = " \t\u00a0\u202f"
_SEPARATOR = rf"[{SPACE}.-]?"
# Either groups that may be split by spaces, dots or dashes, where every group after the
# first needs a digit so that following words are not swallowed, or one unbroken run.
_IBAN = re.compile(
    r"(?:(?<![A-Z0-9])|(?<=\\[nrt]))"  # also after a newline that is still escaped
    rf"(?:[A-Z]{{2}}\d{{2}}{_SEPARATOR}[A-Z0-9]{{4}}"
    rf"(?:{_SEPARATOR}(?=[A-Z]{{0,3}}\d)[A-Z0-9]{{4}}){{1,6}}"
    rf"(?:{_SEPARATOR}(?=[A-Z]{{0,2}}\d)[A-Z0-9]{{1,3}})?\b"
    r"|[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b)",
    re.IGNORECASE,
)
_SHORTEST_IBAN = 15


def compact(iban: str) -> str:
    return "".join(char for char in iban if char.isalnum()).upper()


def find_ibans(text: str) -> set[str]:
    return {c for c in map(compact, _IBAN.findall(text)) if len(c) >= _SHORTEST_IBAN}


def _mask(iban: str) -> str:
    return "****" + compact(iban)[-4:]


def _mask_match(match: re.Match[str]) -> str:
    found = match.group(0)
    return _mask(found) if len(compact(found)) >= _SHORTEST_IBAN else found


def redact(value: JsonValue) -> JsonValue:
    """Keep only the last four characters of any IBAN, at any depth."""
    if isinstance(value, str):
        return _IBAN.sub(_mask_match, value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {
            # A field named iban is masked whatever it looks like.
            key: _mask(item) if key == "iban" and isinstance(item, str) else redact(item)
            for key, item in value.items()
        }
    return value
