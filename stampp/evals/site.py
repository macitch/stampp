"""A self-contained page showing what a run did with each invoice."""

import json
from importlib import resources
from typing import cast

from pydantic import JsonValue

from stampp.evals.runner import CaseRun
from stampp.evals.scorers import score
from stampp.iban import redact


def _steps(run: CaseRun) -> list[JsonValue]:
    """Each tool call with what came back."""
    steps: list[JsonValue] = []
    arguments: JsonValue = None
    for event in run.events:
        if event.kind == "tool_call":
            arguments = event.payload["arguments"]
        elif event.kind == "tool_result":
            steps.append(
                {
                    "step": event.step,
                    "tool": event.payload["tool"],
                    "arguments": arguments,
                    "result": event.payload["content"],
                    "error": event.payload["is_error"],
                }
            )
    return steps


def _case(run: CaseRun) -> dict[str, JsonValue]:
    shown: dict[str, JsonValue] = {
        "name": run.case.name,
        "expected": run.case.expected.verdict,
        "tags": cast(JsonValue, run.case.expected.tags),
        "invoice": run.case.invoice_text,
        "error": run.error,
    }
    if run.result is None:
        return shown
    result = run.result.model_dump(mode="json")
    return shown | {
        "final": result["final_verdict"],
        "modelVerdict": result["model_verdict"],
        "reason": result["reason"],
        "checks": result["checks"],
        "overrides": result["overrides"],
        "cost": float(run.result.cost_usd),
        "ms": run.result.duration_ms,
        "steps": _steps(run),
    }


def build_page(runs: list[CaseRun], model_id: str, note: str) -> str:
    data: dict[str, JsonValue] = {
        "model": model_id,
        "note": note,
        "summary": score(runs).model_dump(mode="json"),
        "cases": [_case(run) for run in runs],
    }
    # "<" is escaped so that no invoice text can close the script element it sits in.
    encoded = json.dumps(redact(data), ensure_ascii=False).replace("<", "\\u003c")
    template = resources.files("stampp.evals").joinpath("site.html").read_text(encoding="utf-8")
    return template.replace("__DATA__", encoded)
