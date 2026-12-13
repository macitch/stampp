# Using stampp

[Back to the README](../README.md)

## Install

1. Install [uv](https://docs.astral.sh/uv/). It provides Python 3.12.
2. In the repository, run `uv sync`.
3. Check the setup with `uv run pytest`. It needs no key and calls nothing.

Run commands from the repository root, where `stampp.toml` is.

## Sign in

Only commands that call the model need this.

- **Browser sign-in:** `ant auth login`, with the Anthropic CLI (`brew install anthropics/tap/ant`).
- **API key:** set `ANTHROPIC_API_KEY`. Never commit it.

## Commands

| Command | What it does | Costs money |
|---|---|---|
| `stampp check INVOICE` | Checks one invoice and prints the verdict | Yes |
| `stampp eval --replay` | Runs the golden cases from recorded responses | No |
| `stampp eval --live` | Runs the golden cases against the model | Yes |
| `stampp eval --record` | Like `--live`, and saves the responses for replay | Yes |
| `stampp eval report` | Writes the results table and chart from history | No |
| `stampp site` | Writes the results page to `site/index.html` | No |
| `stampp trace show RUN_ID` | Prints a readable timeline of one run | No |

Put `uv run` in front of each.

### check

```sh
uv run stampp check stampp/evals/cases/iban_changed/invoice.txt --as-of 2026-12-01
```

| Option | Meaning | Default |
|---|---|---|
| `--data FILE` | Vendors, orders and processed invoices | `fixtures.json` beside the invoice |
| `--as-of DATE` | What "today" is for the date rules | Today |
| `--traces DIR` | Where to write the trace | `traces` |

The synthetic cases are written for 1 December 2026, hence `--as-of` above.

### eval

| Option | Meaning |
|---|---|
| `--split dev` or `heldout` | Which cases; `dev` is the default |
| `--case NAME` | Only this case; can be repeated |
| `--repeat N` | Runs per case, with `--live` |

### site

```sh
uv run stampp site
```

Writes one self-contained page from the recorded development runs, with the held-out figures
from the history. `--out DIR` changes where. Any static host can serve it.

### trace show

```sh
uv run stampp trace show duplicate_exact --dir docs/traces
```

This reads a real run kept in the repository, so it works without a key.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | `check` produced a result, or the eval gate passed |
| 1 | An error, a failed API call, or the eval gate failed |
| 2 | The command line was not understood |

A FLAG_FOR_REVIEW or REJECT verdict is a result, so `check` exits with 0.

## Configuration

Everything is in [`stampp.toml`](../stampp.toml).

| Setting | Value | Meaning |
|---|---|---|
| `limits.max_steps` | `8` | Model requests per run |
| `limits.max_tool_calls` | `20` | Tool calls per run |
| `limits.max_tokens` | `60000` | Input plus output tokens per run |
| `limits.max_cost_usd` | `0.05` | Cost per run |
| `limits.timeout_seconds` | `90` | Wall clock per run |
| `limits.request_timeout_seconds` | `30` | Wall clock per API call |
| `limits.verdict_retries` | `2` | Invalid verdicts allowed before giving up |
| `retry.max_attempts` | `4` | Attempts per API call |
| `retry.deadline_seconds` | `60` | Time allowed for all attempts of one call |
| `retry.base_delay_seconds` | `0.5` | First backoff |
| `retry.max_delay_seconds` | `8` | Longest backoff |
| `tolerances.unit_price_percent` | `1` | Unit price difference from the order |
| `tolerances.quantity` | `0` | Quantity difference from the order |
| `tolerances.arithmetic_amount` | `0.01` | Rounding difference in totals |
| `dates.max_age_days` | `365` | Oldest acceptable invoice |
| `model.id` | `claude-haiku-5-5` | Model |
| `model.max_output_tokens` | `8000` | Longest response |
| `model.effort` | `medium` | How hard the model works |
| `model.input_usd_per_mtok` | `0.10` | Price per million input tokens |
| `model.output_usd_per_mtok` | `0.50` | Price per million output tokens |
| `model.cache_read_usd_per_mtok` | `0.01` | Price per million cached tokens read |
| `model.cache_write_usd_per_mtok` | `0.125` | Price per million cached tokens written |
| `evals.min_verdict_accuracy` | `0.90` | Regression gate threshold |
| `evals.budget_usd` | `1.00` | Cap on one eval command |
| `evals.concurrency` | `4` | Cases run at once |

Prices were read from the provider's pricing page on 2026-12-13, for prompts of up to 100,000
tokens. The limits, tolerances and budget are starting values, not tuned ones.

## Troubleshooting

| Message | Cause | What to do |
|---|---|---|
| `no recording at ...` | The case was never recorded | Run `stampp eval --record` |
| `stale recording: ...` | The prompt, a tool or the case changed since recording | Record again |
| `API credentials: ...` | No key or sign-in | See [Sign in](#sign-in) |
| `budget cap ... reached` | The eval would cost more than `evals.budget_usd` | Raise it, or run fewer cases |
| `not added to history` | Not every case of the split was run and scored | Run the whole split |
