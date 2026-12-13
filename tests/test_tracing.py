import datetime as dt
import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest

from stampp.agent.loop import run_check
from stampp.agent.prompts import PROMPT_VERSION
from stampp.agent.tracing import (
    JsonlTraceWriter,
    TraceRecord,
    format_timeline,
    new_run_id,
    read_trace,
)
from stampp.cli import main
from stampp.llm.base import ModelError, ToolCall, Usage
from stampp.llm.fake import FakeModelClient, reply
from stampp.repository import JsonRepository
from tests.builders import submission_data
from tests.fakes import FakeClock
from tests.test_loop import MODEL, SETTINGS

CASES = Path(__file__).parent.parent / "stampp" / "evals" / "cases"
START = dt.datetime(2026, 12, 13, 12, 0, tzinfo=dt.UTC)


def ticking() -> Iterator[dt.datetime]:
    moment = START
    while True:
        yield moment
        moment += dt.timedelta(milliseconds=250)


def writer(directory: Path, run_id: str = "run-1") -> JsonlTraceWriter:
    times = ticking()
    return JsonlTraceWriter(
        directory, run_id, model_id="fake-model", prompt_version="1", now=lambda: next(times)
    )


def traced_run(directory: Path, case: str) -> Path:
    """Run a golden case with a model that calls tools and echoes every IBAN it is told."""
    folder = CASES / case
    repo = JsonRepository(folder / "fixtures.json")
    text = (folder / "invoice.txt").read_text()
    vendor = repo.vendors()[0]
    reading = json.loads((folder / "reading.json").read_text())
    printed = reading["iban"] or vendor.iban  # the model still hears it from the vendor master
    lookup = ToolCall(id="c1", name="get_vendor", arguments={"vat_number": vendor.vat_number})
    verdict = submission_data(
        iban=printed,
        vat_number=vendor.vat_number,
        vendor_name=vendor.name,
        po_number=reading["po_number"],
    )
    verdict["checks"][0]["evidence"][0]["detail"] = f"invoice says {printed.replace(' ', '')}"
    client = FakeModelClient(
        [
            ModelError(f"busy while sending {printed}", status=529),
            reply(lookup, text=f"Looking up {vendor.iban}"),
            reply(ToolCall(id="s1", name="submit_verdict", arguments=verdict)),
        ]
    )
    sink = writer(directory, case)
    run_check(
        text,
        client=client,
        repo=repo,
        settings=SETTINGS,
        model=MODEL,
        as_of=dt.date(2026, 12, 1),
        run_id=case,
        sink=sink,
        clock=FakeClock(),
        rng=lambda: 1.0,
    )
    return sink.path


@pytest.mark.parametrize("case", sorted(p.name for p in CASES.iterdir() if p.is_dir()))
def test_no_full_iban_reaches_the_trace(tmp_path: Path, case: str) -> None:
    written = traced_run(tmp_path, case).read_text().replace(" ", "")
    folder = CASES / case
    ibans = [v.iban for v in JsonRepository(folder / "fixtures.json").vendors()]
    ibans.append(json.loads((folder / "reading.json").read_text())["iban"])
    for iban in filter(None, ibans):
        assert iban.replace(" ", "")[:-4] not in written
    assert "****" in written


def test_every_event_is_stamped(tmp_path: Path) -> None:
    events = read_trace(traced_run(tmp_path, "clean_basic"))
    assert {e.run_id for e in events} == {"clean_basic"}
    assert {(e.model_id, e.prompt_version) for e in events} == {("fake-model", "1")}
    assert [e.timestamp for e in events] == sorted(e.timestamp for e in events)
    assert PROMPT_VERSION == "1"


def test_all_seven_kinds_of_event_can_be_recorded(tmp_path: Path) -> None:
    events = read_trace(traced_run(tmp_path, "iban_changed"))
    assert {e.kind for e in events} == {
        "model_request",
        "model_response",
        "tool_call",
        "tool_result",
        "guardrail",
        "retry",
        "final_verdict",
    }


def test_tokens_and_cost_appear_once_so_that_events_can_be_summed(tmp_path: Path) -> None:
    events = read_trace(traced_run(tmp_path, "clean_basic"))
    assert sum(e.input_tokens for e in events) == 200
    assert sum(e.output_tokens for e in events) == 40
    assert sum((e.cost_usd for e in events), Decimal(0)) == Decimal("0.0004")


def test_tool_results_are_stored_as_data_not_as_a_string(tmp_path: Path) -> None:
    events = read_trace(traced_run(tmp_path, "clean_basic"))
    result = next(e for e in events if e.kind == "tool_result")
    content = result.payload["content"]
    assert isinstance(content, dict) and content["matches"]


def test_the_first_request_records_the_system_prompt(tmp_path: Path) -> None:
    events = read_trace(traced_run(tmp_path, "clean_basic"))
    first, second = [e for e in events if e.kind == "model_request"]
    assert "system" in first.payload and "system" not in second.payload


def test_cached_tokens_count_as_input(tmp_path: Path) -> None:
    sink = writer(tmp_path)
    usage = Usage(input_tokens=1, output_tokens=2, cache_read_tokens=3, cache_write_tokens=4)
    sink.record(TraceRecord(kind="model_response", step=1, usage=usage))
    [event] = read_trace(sink.path)
    assert (event.input_tokens, event.output_tokens) == (8, 2)


def test_events_are_on_disk_as_soon_as_they_are_recorded(tmp_path: Path) -> None:
    sink = writer(tmp_path)
    sink.record(TraceRecord(kind="guardrail", step=1, payload={"rule": "x"}))
    assert json.loads(sink.path.read_text())["kind"] == "guardrail"


def test_one_run_never_writes_into_another_runs_file(tmp_path: Path) -> None:
    writer(tmp_path)
    with pytest.raises(FileExistsError):
        writer(tmp_path)


def test_run_ids_sort_by_time_and_do_not_collide() -> None:
    first, second = new_run_id(START), new_run_id(START)
    assert first.startswith("20261213T120000-") and first != second


def test_the_timeline_is_readable(tmp_path: Path) -> None:
    out = format_timeline(read_trace(traced_run(tmp_path, "iban_changed")))
    assert "run iban_changed" in out and "model fake-model" in out
    assert "get_vendor" in out
    assert "attempt 1" in out and "529" in out
    assert "iban_mismatch" in out
    assert "REJECT (model said APPROVE)" in out
    assert "2 steps, 200 input + 40 output tokens, $0.000400" in out


def test_trace_show_prints_the_timeline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    traced_run(tmp_path, "clean_basic")
    assert main(["trace", "show", "clean_basic", "--dir", str(tmp_path)]) == 0
    assert "run clean_basic" in capsys.readouterr().out


@pytest.mark.parametrize("run_id", ["missing", "../secrets", "a/b"])
def test_trace_show_reports_a_bad_run_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], run_id: str
) -> None:
    assert main(["trace", "show", run_id, "--dir", str(tmp_path)]) == 1
    assert "no trace" in capsys.readouterr().err


def test_trace_show_reports_a_damaged_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "broken.jsonl").write_text('{"run_id": "bro')
    assert main(["trace", "show", "broken", "--dir", str(tmp_path)]) == 1
    assert "damaged" in capsys.readouterr().err
