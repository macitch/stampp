# Development

[Back to the README](../README.md)

## Project layout

```
stampp/
  agent/        the loop, tools, code checks, retries, tracing and prompt
  llm/          the model interface, the Claude adapter and a fake
  evals/        cases, recording, runner, scorers, history, reports and the results page
  cli.py        the stampp command
  terminal.py   makes outside text safe to print
  config.py     typed settings
  schemas.py    the data models shared between modules
scripts/        generates the synthetic cases
tests/          unit tests; no network and no sleeping
docs/           this documentation
stampp.toml     limits, tolerances, model and prices
```

## Checks before a pull request

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv run stampp eval --replay
```

CI runs the same five.

## Common changes

### Add an eval case

1. Add a `Case` to `DEV_CASES` in [`scripts/generate_data.py`](../scripts/generate_data.py).
2. Run `uv run python -m scripts.generate_data`.
3. Add its row to the table in [evals.md](evals.md#the-cases).
4. Run the tests. They check the expected result against the documents independently.
5. Record it: `uv run stampp eval --record --case NAME`.

### Add a tool

1. Add one file in [`stampp/agent/tools/`](../stampp/agent/tools) with `Input`, `Output` and `run`.
2. Register it in `registry.py`.
3. Test the function on its own.
4. Record the cases again, because the model now sees a different request.

### Change the prompt

1. Edit [`stampp/agent/prompts.py`](../stampp/agent/prompts.py) and raise `PROMPT_VERSION`.
2. Tune against the development cases only, never the held-out ones.
3. Record again and compare the results.

## Conventions

- Money and quantities are `Decimal`, sent as strings. Floats never touch them.
- Only `stampp/llm/anthropic.py` imports the provider's SDK.
- Model IDs and prices live in `stampp.toml`, never in code.
- Every number published comes from the results history or a trace in the repository.
- A failure is written in [failures.md](failures.md) when it is found, before it is fixed.
