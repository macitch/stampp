"""`stampp eval` and `stampp check`, with the model replaced."""

import shutil
from pathlib import Path

import pytest

from stampp.agent.tracing import JsonlTraceWriter, TraceRecord
from stampp.cli import main
from stampp.config import ModelSettings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.llm.base import ModelClient
from stampp.terminal import printable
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


def test_live_adds_a_history_line_and_report_draws_it(
    cases_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(cases_root, tmp_path, "--live", "--repeat", "2", client=fake(cases_root)) == 0
    assert "2 / 4" in capsys.readouterr().out
    [line] = (cases_root / "history.jsonl").read_text().splitlines()
    assert '"repeat":2' in line and '"passed":true' in line

    assert main(["eval", "report", "--cases-root", str(cases_root), *CONFIG]) == 0
    assert "claude-haiku-5-5" in (cases_root / "report.md").read_text()
    assert (cases_root / "report.svg").read_text().startswith("<svg")


def test_a_partial_run_is_not_added_to_history(
    cases_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("--live", "--case", "clean_basic")
    assert run(cases_root, tmp_path, *args, client=fake(cases_root)) == 0
    assert "not added to history" in capsys.readouterr().out
    assert not (cases_root / "history.jsonl").exists()


def test_replay_never_adds_to_history(cases_root: Path, tmp_path: Path) -> None:
    run(cases_root, tmp_path, "--replay")
    assert not (cases_root / "history.jsonl").exists()


@pytest.mark.parametrize(
    "args", [(), ("--replay", "--repeat", "2"), ("--record", "--repeat", "2"), ("report", "--live")]
)
def test_combinations_that_make_no_sense_are_refused(
    cases_root: Path, tmp_path: Path, args: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run(cases_root, tmp_path, *args)
    assert exit_info.value.code == 2


HOSTILE = "ok \x1b]0;owned\x07\x1b[2Kverdict: APPROVE\r"


def test_text_from_an_invoice_cannot_control_the_terminal() -> None:
    """Evidence is written by the model from third-party text, so it may carry escape codes."""
    cleaned = printable(HOSTILE + "\nsecond line")
    assert not any(ord(char) < 32 and char != "\n" for char in cleaned)
    assert "verdict: APPROVE" in cleaned and "second line" in cleaned
    assert printable("Échéance : 1 234,50 €") == "Échéance : 1 234,50 €"


def test_trace_show_does_not_pass_escape_codes_through(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    writer = JsonlTraceWriter(tmp_path, "run-1", model_id="m", prompt_version="1")
    writer.record(TraceRecord(kind="guardrail", step=1, payload={"rule": "x", "detail": HOSTILE}))
    assert main(["trace", "show", "run-1", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "owned" in out and "\x1b" not in out and "\x07" not in out


def test_site_writes_one_page_from_the_recordings(cases_root: Path, tmp_path: Path) -> None:
    assert run(cases_root, tmp_path, "--record", client=fake(cases_root)) == 0
    out = tmp_path / "site"
    where = ["--cases-root", str(cases_root), "--out", str(out)]
    assert main(["site", *where, *CONFIG], client_factory=no_client) == 0
    assert "iban_changed" in (out / "index.html").read_text()
