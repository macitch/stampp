"""`stampp eval` and `stampp check`, with the model replaced."""

import shutil
from pathlib import Path

import pytest

from stampp.cli import main
from stampp.config import ModelSettings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.llm.base import ModelClient
from tests.perfect import PerfectModel

ROOT = Path(__file__).parent.parent
CONFIG = ["--config", str(ROOT / "stampp.toml")]


@pytest.fixture
def cases_root(tmp_path: Path) -> Path:
    for name in ("clean_basic", "iban_changed"):
        shutil.copytree(
            EVALS_DIR / "cases" / name,
            tmp_path / "cases" / name,
            ignore=shutil.ignore_patterns("recording.json"),
        )
    return tmp_path


def fake(cases_root: Path) -> object:
    def factory(model: ModelSettings) -> ModelClient:
        return PerfectModel(load_cases(cases_root, "dev"))

    return factory


def no_client(model: ModelSettings) -> ModelClient:
    raise AssertionError("replay must not create a model client")


def run(cases_root: Path, tmp_path: Path, *args: str, client: object = no_client) -> int:
    where = ["--cases-root", str(cases_root), "--traces", str(tmp_path / "traces")]
    return main(["eval", *args, *where, *CONFIG], client_factory=client)  # type: ignore[arg-type]


def test_record_then_replay(
    cases_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(cases_root, tmp_path, "--record", client=fake(cases_root)) == 0
    recorded = capsys.readouterr().out
    assert run(cases_root, tmp_path, "--replay") == 0
    out = capsys.readouterr().out
    assert "verdict accuracy" in out and "false approvals       0 of 1" in out
    assert "PASS" in out and "PASS" in recorded


def test_replay_without_recordings_fails_and_says_why(
    cases_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(cases_root, tmp_path, "--replay") == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "clean_basic: no recording" in out


def test_check_prints_the_verdict_and_leaves_a_trace(
    cases_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    invoice = cases_root / "cases" / "iban_changed" / "invoice.txt"
    code = main(
        ["check", str(invoice), "--as-of", "2026-12-01", "--traces", str(tmp_path / "t"), *CONFIG],
        client_factory=fake(cases_root),  # type: ignore[arg-type]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "REJECT" in out and "vendor_match" in out and "trace show" in out
    assert len(list((tmp_path / "t").iterdir())) == 1


def test_check_of_a_missing_file_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check", str(tmp_path / "nope.txt"), *CONFIG], client_factory=no_client) == 1
    assert "nope.txt" in capsys.readouterr().err
