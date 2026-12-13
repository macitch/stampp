# Security

stampp reads documents written by third parties and decides whether money should be paid. This
page says what it defends against, how, and where the defences stop.

It is a portfolio project on synthetic data. It is not ready to handle real invoices.

## Reporting a problem

Report it privately to [contact@macitch.ch](mailto:contact@macitch.ch). Do not put exploit details in a
public issue.

## What is protected

1. **The verdict.** A bad invoice must not be approved.
2. **The API key,** and the money it can spend.
3. **Bank details** that appear in traces.

## Threats and defences

| Threat | Defence | Where |
|---|---|---|
| Invoice text gives the model instructions (prompt injection) | The text is wrapped in tags named after its own hash and declared untrusted; code checks run afterwards | `agent/prompts.py`, `agent/guardrails.py` |
| Changed bank account | Code compares every IBAN in the raw text with the vendor's and forces REJECT, whatever the model says | `agent/guardrails.py` |
| Model approves a bad invoice | Code can only make a verdict stricter | `agent/guardrails.py` |
| Model is talked into acting | Every tool only reads. There is nothing to pay, send, write or delete | `agent/tools/` |
| Malformed or missing answer | Schema validation; a run without a valid verdict is flagged, never approved | `agent/loop.py`, `schemas.py` |
| Runaway cost | Limits per run, and a budget reserved before each eval run starts | `agent/loop.py`, `evals/runner.py` |
| Bank details leaking through traces | IBANs are cut to the last four characters before writing | `iban.py`, `agent/tracing.py` |
| Escape codes printed to a terminal | Control characters are stripped from printed output | `terminal.py` |
| Run ID used to read other files | Run IDs are limited to letters, digits, `_` and `-` | `cli.py` |
| Key leaking from CI | Pull request checks get no secrets; the live workflow gives the key to one step only | `.github/workflows/` |
| Compromised CI action | Actions are pinned to commit hashes | `.github/workflows/` |

Prompt injection is not solved by a prompt. The defence that holds is the one that does not ask
the model: the checks in code. In the first recorded run all four development injection cases
got the expected verdict, but one run of four cases proves little.

## Known gaps

- **Two checks rest on the model.** Code does not re-check the purchase order match or the
  vendor name. An injection that convinces the model to pass a price difference would not be
  caught.
- **Figures are only loosely grounded.** A reported number must appear on the invoice, not in
  the right place.
- **IBAN detection is a pattern.** One split across lines, or written as an image, is not seen.
- **No limit on invoice size.** A very large invoice is sent before the token limit can act.
- **Redaction covers IBANs only,** and only in traces. Names, VAT numbers and amounts stay.
  Recordings are not redacted, because replay needs the exact content.
- **Invoice content leaves your machine.** It is sent to the model provider.
- **No authentication, access control or audit store.** It is a local command.

## Handling secrets

- Never commit a key. `.env` is ignored by git.
- Prefer `ant auth login` on your own machine over a long-lived key.
- In CI, use a repository secret with a spending limit set at the provider.
