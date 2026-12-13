# Design patterns

[Back to the README](../README.md)

The patterns stampp actually uses, why, and what each one costs.

## Structure

### 1. Ports and adapters

- **Where:** `ModelClient` ([llm/base.py](../stampp/llm/base.py)), `Repository`
  ([repository.py](../stampp/repository.py)), `TraceSink`
  ([agent/tracing.py](../stampp/agent/tracing.py)), `Clock`
  ([agent/retry.py](../stampp/agent/retry.py)).
- **Why:** the loop knows nothing about a provider, a file format or the real time. Each can be
  replaced without touching it.
- **Cost:** a translation layer. The adapter has to convert messages both ways.

### 2. Adapter

- **Where:** [llm/anthropic.py](../stampp/llm/anthropic.py), the only module that imports the SDK.
- **Why:** provider changes stay in one file.
- **Cost:** provider features have to be added to the interface on purpose.

### 3. Tool registry

- **Where:** [agent/tools/registry.py](../stampp/agent/tools/registry.py).
- **Why:** one list gives the model its tool definitions and gives the loop its functions, so
  the two cannot disagree.
- **Cost:** each tool needs explicit input and output models.

### 4. Dependency injection

- **Where:** `run_check` receives its client, records, settings, clock, random source and sink.
- **Why:** tests run the real loop with a fake model, and never sleep or use the network.
- **Cost:** long parameter lists.

## Safety

### 5. Fail closed

- **Where:** every way a run can end without a valid verdict.
- **Why:** an error must never become an approval.
- **Cost:** an outage produces reviews that a person has to clear.

### 6. Monotonic override

- **Where:** `post_check` ([agent/guardrails.py](../stampp/agent/guardrails.py)).
- **Why:** code may only move a verdict towards strict. A bug there can cause an extra review,
  but not an extra approval.
- **Cost:** code cannot rescue a good invoice that the model wrongly flagged.

### 7. Validate at the boundary

- **Where:** [schemas.py](../stampp/schemas.py): unknown fields are refused and money arrives as
  decimal strings.
- **Why:** inside the program, data is already known to be well formed.
- **Cost:** a strict schema can cost an extra model turn to correct a call.

### 8. One retry policy

- **Where:** [agent/retry.py](../stampp/agent/retry.py), with the SDK's retries turned off.
- **Why:** two layers of retries multiply attempts and hide them from the trace.
- **Cost:** the policy has to be maintained here.

## Evaluation

### 9. Record and replay

- **Where:** [evals/recording.py](../stampp/evals/recording.py). `Recorder` wraps a real client;
  `Replayer` stands in for it.
- **Why:** CI tests the harness with no key, cost or randomness.
- **Cost:** any change to what the model sees means recording again.

### 10. Budget reservation

- **Where:** [evals/runner.py](../stampp/evals/runner.py).
- **Why:** parallel runs reserve their maximum cost before starting, so they cannot race past
  the cap.
- **Cost:** near the cap, fewer runs go in parallel.

### 11. Append-only history

- **Where:** [evals/history.py](../stampp/evals/history.py).
- **Why:** reports are derived from it, so a published number always has a source.
- **Cost:** a wrong entry stays unless removed by hand.

### 12. Independent oracle

- **Where:** [tests/test_golden_cases.py](../tests/test_golden_cases.py).
- **Why:** the expected verdicts are derived a second way from the documents, so a mistake in
  the generator shows up as a test failure, not as a mysterious model failure.
- **Cost:** the rules are written twice. Both were written together, so shared mistakes can
  survive.

## Deliberately not used

| Not used | Reason |
|---|---|
| Agent framework | The loop is the part worth understanding |
| Database | JSON files behind one interface are enough here |
| Class hierarchies | Small protocols and plain functions cover every case |
| Multiple agents | One task, one loop |
