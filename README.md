# stampp

An invoice-checking agent with guardrails, tracing and a regression eval suite. The name is
"stamp", as in the approval stamp, with a second p for Petrit, the author.

## In short

- **Input:** one supplier invoice as text, plus purchase orders and a vendor master.
- **Output:** APPROVE, FLAG_FOR_REVIEW or REJECT, with a result and evidence for five checks.
- **Agent:** a small hand-written tool-using loop on Claude Haiku 5.5, with no agent framework.
- **Focus:** what surrounds the model: code checks, limits, retries, traces and evals in CI.
- **Data:** entirely synthetic. No real company, person or bank account appears.

## Documentation

| Page | Read it to learn |
|---|---|
| [How it works](docs/how-it-works.md) | The run step by step, the checks, verdict rules, limits and retries |
| [Using stampp](docs/usage.md) | Install, sign in, commands, settings and troubleshooting |
| [Evals](docs/evals.md) | Metrics, the regression gate, replay and every test case |
| [Development](docs/development.md) | Layout, checks, and how to add a case or a tool |
| [Design patterns](docs/design-patterns.md) | The patterns used, why, and what each costs |
| [Security](SECURITY.md) | Threats, defences and known gaps |
| [Contributing](CONTRIBUTING.md) | How to change the project |
| [Changelog](CHANGELOG.md) | What has been built |
| [Failures](docs/failures.md) | What went wrong, the trace, the fix and the figures |

## Quick start

These need no API key and cost nothing:

```sh
uv sync
uv run pytest
uv run stampp trace show duplicate_exact --dir docs/traces   # read a real run
```

This calls the Claude API and costs money:

```sh
ant auth login    # or set ANTHROPIC_API_KEY
uv run stampp check stampp/evals/cases/iban_changed/invoice.txt --as-of 2026-12-01
```

## Status

| Part | State |
|---|---|
| Agent, guardrails, retries, tracing | Built and tested |
| Eval runner, gate, history, report | Built and tested |
| Recorded run with Claude Haiku 5.5 | Done once and analysed |
| Replay of the committed recordings | **Fails as stale:** a tool was fixed after they were made |
| Results history | Empty |
| Held-out cases | Not yet run |
| Nightly workflow | Written; has not run yet |

## Architecture

```mermaid
flowchart LR
    invoice([Invoice text]) --> loop[Agent loop]
    loop <-->|requests, tool calls| llm[Model adapter]
    llm <--> claude([Claude API])
    loop <--> tools[Tools]
    tools --> repo[(Records: JSON)]
    loop --> guard[Code checks]
    guard --> verdict([Verdict])
    loop --> trace[(Trace: JSON Lines)]
    evals[Eval runner] --> loop
    evals <--> recordings[(Recordings)]
    evals --> history[(History)] --> report([Table and chart])
```

| Module | Responsibility |
|---|---|
| [`agent/loop.py`](stampp/agent/loop.py) | Sends the invoice as untrusted data, runs tools until a verdict or a limit. A run without a verdict ends as FLAG_FOR_REVIEW |
| [`agent/tools/`](stampp/agent/tools) | One file per tool: input model, output model and a pure function. Bad arguments go back to the model and are counted |
| [`agent/guardrails.py`](stampp/agent/guardrails.py) | Checks the verdict in code. It can only make it stricter, and a changed IBAN is always rejected |
| [`agent/retry.py`](stampp/agent/retry.py) | The only retry policy: backoff with jitter, bounded attempts and a deadline |
| [`agent/tracing.py`](stampp/agent/tracing.py) | One JSON Lines file per run, with tokens and cost, and IBANs masked |
| [`llm/`](stampp/llm) | A small model interface. Only the Claude adapter imports the SDK |
| [`evals/`](stampp/evals) | 40 development and 10 held-out cases, replay and live runs, scoring, gate and reports |

## Results

No run is in the results history yet. After the next recorded run, the table and chart made by
`stampp eval report` go here.

## Failures found and fixed

The first recorded run found three. Figures before and after are in
[docs/failures.md](docs/failures.md), and the traces in [docs/traces/](docs/traces).

### 1. Duplicate invoices were approved

The model passed the VAT number as the vendor ID, and the tool did not check that the vendor
existed:

```
tool_call    get_vendor {"vat_number": "ZZ401147978", "name": "Veltal Sample Supplies Ltd"}
tool_call    find_duplicate_invoice {"vendor_id": "ZZ401147978", "invoice_number": "INV-2026-3510"}
tool_result  find_duplicate_invoice ok {"duplicate": false, "matched_number": null}
final_verdict  APPROVE
```

- **Scope:** most duplicate lookups in the run had this mistake, so the check was silently doing
  nothing, and the tool-use score counted the calls as correct.
- **Fix:** the tool refuses an unknown vendor, and code looks the number up itself.
- **Not yet measured:** the effect of the tool change on the model.

### 2. A stale invoice was approved

- **Problem:** a 400-day-old invoice passed, although the limit is 365. Nothing but the model
  compared dates.
- **Fix:** code checks the dates.

### 3. The scorer demanded impossible calls

- **Problem:** correct runs were marked wrong for not looking up a number the invoice lacks.
- **Fix:** a lookup is required only if the invoice has the number.

## Design decisions

| Decision | Reason |
|---|---|
| No agent framework | The loop is short, and every behaviour in it can be explained and tested with a fake model and clock |
| Arithmetic is a tool | Models can get arithmetic wrong, and money needs exact decimals |
| Code checks after the model | A prompt asks; code enforces. Overrides only go stricter, so a bug there causes an extra review, not an extra approval |
| Replay mode | CI can test the harness with no key, cost or randomness, and a changed request fails as stale instead of reusing an old answer |

## Known limits

- Code does not re-check the purchase order match or the vendor name; those rest on the model.
- The "figure is on the invoice" check only asks that the number appears somewhere.
- IBAN detection is a pattern. An IBAN split across lines could escape it.
- Invoices are generated text, not real PDFs, so they are easier than real ones.
- The cases, their answer checker and the held-out set were written together. Held out means
  unused for tuning, not independently written.
- One run per case says nothing about variation between runs.
- Recordings contain the full synthetic IBANs, because replay needs the exact content.
- No database, PDF parsing, OCR or deployment.

## Next steps

1. Record the cases again with the fixed tool, which adds the first history entry.
2. Run the held-out cases for the report.
3. Run each case several times to measure variation.
4. Add harder cases wherever the runs find nothing.
