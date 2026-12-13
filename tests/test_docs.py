"""The documentation states facts about the code. These tests keep them true."""

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.schemas import CheckName, EndReason

ROOT = Path(__file__).parent.parent
PAGES = [*sorted(ROOT.glob("*.md")), *sorted((ROOT / "docs").glob("*.md"))]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def shipped(target: Path) -> bool:
    """Whether a clone would get it: a file that exists only here can still be ignored."""
    listed = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", str(target)]
    return bool(subprocess.run(listed, cwd=ROOT, capture_output=True, check=True).stdout)


def anchors(page: Path) -> set[str]:
    """The anchors GitHub makes from headings."""
    headings = re.findall(r"^#{1,6} (.+)$", page.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_local_link_leads_somewhere(page: Path) -> None:
    text = re.sub(r"```.*?```", "", page.read_text(encoding="utf-8"), flags=re.DOTALL)
    for link in re.findall(r"\]\(([^)\s]+)\)", text):
        if link.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, anchor = link.partition("#")
        target = (page.parent / path).resolve() if path else page
        assert target.exists(), f"{page.name}: {link}"
        assert shipped(target), f"{page.name}: {link} is ignored by git, so nobody else has it"
        if anchor:
            assert anchor in anchors(target), f"{page.name}: no heading for {link}"


def test_every_setting_is_documented_with_its_current_value() -> None:
    usage = read("docs/usage.md")
    with (ROOT / "stampp.toml").open("rb") as file:
        config = tomllib.load(file)
    for section, values in config.items():
        for key, value in values.items():
            assert f"| `{section}.{key}` | `{value}` |" in usage, f"{section}.{key} = {value}"


def test_every_guardrail_rule_end_reason_and_check_is_explained() -> None:
    source = read("stampp/agent/guardrails.py") + read("stampp/agent/loop.py")
    patterns = [
        r'findings\.append\(\("(\w+)"',
        r'return "(iban_\w+)"',
        r'"rule": "(\w+)"',
        r'error_result\(\s*call,\s*"(\w+)"',
    ]
    rules = {rule for pattern in patterns for rule in re.findall(pattern, source)}
    assert len(rules) >= 12, rules
    page = read("docs/how-it-works.md")
    for name in [*rules, *EndReason, *CheckName]:
        assert f"`{name}`" in page, name


def test_every_case_is_listed_with_its_expected_verdict() -> None:
    page = read("docs/evals.md")
    for case in load_cases(EVALS_DIR, "dev") + load_cases(EVALS_DIR, "heldout"):
        assert f"| `{case.name}` | {case.expected.verdict} |" in page, case.name
