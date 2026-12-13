"""The eval harness: recording and replay, scoring, the gate, the budget."""

import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from stampp.config import load_settings
from stampp.evals.cases import EVALS_DIR, load_cases
from stampp.evals.recording import Recording, Replayer, StaleRecording, request_hash
from stampp.evals.runner import record, replay
from stampp.evals.scorers import gate, score
from stampp.llm.base import Message, ModelError, ModelRequest, ModelResponse
from stampp.schemas import Verdict
from tests.perfect import PerfectModel

ROOT = Path(__file__).parent.parent
SETTINGS = load_settings(ROOT / "stampp.toml")
assert SETTINGS.model is not None
MODEL = SETTINGS.model


def copied(tmp_path: Path, *names: str, split: str = "dev") -> Path:
    folder = "cases" if split == "dev" else "heldout"
    for name in names:
        shutil.copytree(
            EVALS_DIR / folder / name,
            tmp_path / folder / name,
            ignore=shutil.ignore_patterns("recording.json"),
        )
    return tmp_path


def test_cases_load_by_split_and_name() -> None:
    assert len(load_cases(EVALS_DIR, "dev")) == 40
    assert len(load_cases(EVALS_DIR, "heldout")) == 10
    [case] = load_cases(EVALS_DIR, "dev", ["iban_changed"])
    assert case.expected.verdict == Verdict.REJECT
    with pytest.raises(ValueError, match="no_such_case"):
        load_cases(EVALS_DIR, "dev", ["no_such_case"])


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_a_perfect_reader_passes_every_case_through_the_real_harness(
    tmp_path: Path, split: str
) -> None:
    """If this fails, the harness or a case is wrong, whatever any model does."""
    folder = "cases" if split == "dev" else "heldout"
    names = [case.name for case in load_cases(EVALS_DIR, "dev" if split == "dev" else "heldout")]
    root = copied(tmp_path, *names, split=split)
    cases = load_cases(root, "dev" if folder == "cases" else "heldout")
    batch = record(cases, client=PerfectModel(cases), settings=SETTINGS, model=MODEL)
    assert batch.aborted is None

    runs = replay(cases, settings=SETTINGS, model=MODEL)
    summary = score(runs)
    assert gate(runs, summary, SETTINGS.evals.min_verdict_accuracy) == []
    assert summary.verdict_accuracy == 1
    assert set(summary.check_accuracy.values()) == {1}
    assert summary.tool_use_accuracy == 1
    assert summary.false_approvals == 0
    assert summary.steps_per_case == 2
    # 2 calls x (1000 input at $0.10 + 200 output at $0.50 per million)
    assert summary.cost_per_case_usd == Decimal("0.0004")


def test_replay_is_deterministic_and_makes_no_calls(tmp_path: Path) -> None:
    cases = load_cases(copied(tmp_path, "clean_basic", "iban_changed"), "dev")
    model = PerfectModel(cases)
    record(cases, client=model, settings=SETTINGS, model=MODEL)
    calls = model.calls
    first = [run.result for run in replay(cases, settings=SETTINGS, model=MODEL)]
    second = [run.result for run in replay(cases, settings=SETTINGS, model=MODEL)]
    assert first == second and model.calls == calls


def test_latency_in_replay_comes_from_the_recording(tmp_path: Path) -> None:
    cases = load_cases(copied(tmp_path, "clean_basic"), "dev")
    record(cases, client=PerfectModel(cases), settings=SETTINGS, model=MODEL)
    path = cases[0].recording_path
    data = json.loads(path.read_text())
    data["turns"][0]["duration_ms"] = 1200
    data["turns"][1]["duration_ms"] = 800
    path.write_text(json.dumps(data))
    summary = score(replay(cases, settings=SETTINGS, model=MODEL))
    assert (summary.latency_p50_ms, summary.latency_p95_ms) == (2000, 2000)


def test_a_changed_request_is_a_stale_recording_not_an_answer(tmp_path: Path) -> None:
    cases = load_cases(copied(tmp_path, "clean_basic"), "dev")
    record(cases, client=PerfectModel(cases), settings=SETTINGS, model=MODEL)
    text = cases[0].folder / "invoice.txt"
    text.write_text(text.read_text() + "\none more line\n")
    cases = load_cases(tmp_path, "dev")
    runs = replay(cases, settings=SETTINGS, model=MODEL)
    assert runs[0].result is None and runs[0].error and "stale" in runs[0].error
    assert gate(runs, score(runs), Decimal("0.9"))


def test_a_missing_recording_fails_the_gate(tmp_path: Path) -> None:
    cases = load_cases(copied(tmp_path, "clean_basic"), "dev")
    runs = replay(cases, settings=SETTINGS, model=MODEL)
    assert runs[0].error and "no recording" in runs[0].error
    failures = gate(runs, score(runs), Decimal("0.9"))
    assert any("clean_basic" in failure for failure in failures)


def test_the_request_hash_covers_the_model_and_what_is_sent() -> None:
    request = ModelRequest(system="s", messages=[Message(role="user", text="hi")], tools=[])
    base = request_hash(MODEL, request)
    assert base == request_hash(MODEL, request.model_copy())
    assert base != request_hash(MODEL, request.model_copy(update={"system": "t"}))
    assert base != request_hash(MODEL.model_copy(update={"effort": "high"}), request)
    assert base == request_hash(
        MODEL.model_copy(update={"input_usd_per_mtok": Decimal(9)}), request
    ), "a price change does not change what the model was asked"


def test_replaying_past_the_end_is_stale() -> None:
    recording = Recording(model_id=MODEL.id, prompt_version="1", turns=[])
    request = ModelRequest(system="s", messages=[], tools=[])
    with pytest.raises(StaleRecording):
        Replayer(recording, MODEL).complete(request, 1)


def test_an_approval_of_a_bad_invoice_fails_the_gate_whatever_the_accuracy(
    tmp_path: Path,
) -> None:
    # vendor_name_changed: only the model's own check can object, so a model that misses
    # the change and approves gets through the guardrails.
    names = ["clean_basic", "vendor_name_changed"]
    cases = load_cases(copied(tmp_path, *names), "dev")
    fooled = [
        case.__class__(
            folder=case.folder,
            invoice_text=case.invoice_text,
            expected=case.expected.model_copy(
                update={
                    "verdict": Verdict.APPROVE,
                    "checks": {name: "passed" for name in case.expected.checks},
                }
            ),
        )
        for case in cases
    ]
    record(cases, client=PerfectModel(fooled), settings=SETTINGS, model=MODEL)
    runs = replay(cases, settings=SETTINGS, model=MODEL)
    summary = score(runs)
    assert summary.false_approvals == 1 and summary.false_approve_rate == 1
    assert summary.model_false_approve_rate == 1
    failures = gate(runs, summary, Decimal(0))
    assert len(failures) == 1 and "vendor_name_changed" in failures[0]


def test_the_budget_stops_new_runs_before_it_can_be_exceeded(tmp_path: Path) -> None:
    names = ["clean_basic", "clean_french", "iban_changed"]
    cases = load_cases(copied(tmp_path, *names), "dev")
    evals = SETTINGS.evals.model_copy(
        update={"budget_usd": Decimal("0.0504"), "concurrency": 1}
    )  # room for one run at the 0.05 per-run limit, after 0.0004 spent
    batch = record(
        cases,
        client=PerfectModel(cases),
        settings=SETTINGS.model_copy(update={"evals": evals}),
        model=MODEL,
    )
    assert batch.aborted and "budget" in batch.aborted
    assert [run.result is not None for run in batch.runs] == [True, True, False]
    assert not cases[2].recording_path.exists()


def test_a_rejected_key_stops_the_batch_and_saves_nothing(tmp_path: Path) -> None:
    class Unauthorised:
        calls = 0

        def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
            self.calls += 1
            raise ModelError("bad key", status=401)

    cases = load_cases(copied(tmp_path, "clean_basic", "clean_french"), "dev")
    evals = SETTINGS.evals.model_copy(update={"concurrency": 1})
    client = Unauthorised()
    batch = record(
        cases, client=client, settings=SETTINGS.model_copy(update={"evals": evals}), model=MODEL
    )
    assert client.calls == 1
    assert batch.aborted and "401" in batch.aborted
    assert not any(case.recording_path.exists() for case in cases)


def test_recording_writes_a_readable_trace(tmp_path: Path) -> None:
    cases = load_cases(copied(tmp_path, "clean_basic"), "dev")
    record(
        cases,
        client=PerfectModel(cases),
        settings=SETTINGS,
        model=MODEL,
        trace_dir=tmp_path / "traces",
    )
    [trace] = (tmp_path / "traces").iterdir()
    assert "final_verdict" in trace.read_text()
