# How it works

[Back to the README](../README.md)

## One run, step by step

1. **Read the invoice.** The input is plain text, as extracted from a PDF.
2. **Wrap it as untrusted data.** It goes to the model between tags named after a hash of the
   text, so the text cannot contain its own closing tag. The system prompt says that nothing
   inside the tags is an instruction.
3. **Let the model use tools.** It looks up the purchase order and the vendor, checks for
   duplicates and does arithmetic. Each call is validated before it runs.
4. **Receive a verdict.** The model calls `submit_verdict` with what it read, one result per
   check, evidence, a verdict and a confidence.
5. **Check the verdict in code.** Code can make it stricter, never more lenient.
6. **Record the run.** Every request, tool call and override is written to a trace.

## The five checks

| Check | Passes when |
|---|---|
| `arithmetic` | Line totals, subtotal, VAT and grand total agree, within 0.01 |
| `po_match` | Quantities and unit prices match the purchase order, within the tolerances |
| `vendor_match` | Name, VAT number and IBAN match the vendor master |
| `duplicate` | The invoice number was not already processed for this vendor |
| `sanity` | Required fields are present, the currency matches the order and the dates are plausible |

Each check is `passed`, `failed` or `cannot_verify`, with at least one piece of evidence.

- **Required fields:** invoice number, vendor name, VAT number, IBAN, purchase order number,
  issue date, currency, at least one line and the total.
- **Plausible dates:** issued no later than the run date and no more than 365 days before it,
  with a due date not before the issue date.

## The verdict

The strictest rule that applies wins.

| Situation | Verdict |
|---|---|
| The IBAN or VAT number differs from the vendor master | REJECT |
| The invoice is a duplicate | REJECT |
| Any other check failed or could not be verified | FLAG_FOR_REVIEW |
| All five checks passed | APPROVE |

## Checks in code, after the model

These do not depend on the model being right. Each override is logged with its reason.

| Rule | Condition | Effect |
|---|---|---|
| `iban_mismatch` | An IBAN in the raw invoice text is not the vendor's | REJECT, whatever the model said |
| `iban_unverified` | The vendor cannot be identified, or the text has no IBAN | Approval becomes FLAG_FOR_REVIEW |
| `arithmetic` | The figures do not add up, or one is missing | Approval becomes FLAG_FOR_REVIEW |
| `ungrounded_value` | A figure the model reported is not on the invoice | Approval becomes FLAG_FOR_REVIEW |
| `po_match` | There is no such purchase order, or a line is not on it, or its quantity or unit price is outside the tolerance | Approval becomes FLAG_FOR_REVIEW |
| `currency` | The invoice has no currency, or not the purchase order's | Approval becomes FLAG_FOR_REVIEW |
| `dates` | No issue date, or an implausible one | Approval becomes FLAG_FOR_REVIEW |
| `duplicate` | The number was already processed, or there is no number | Approval becomes FLAG_FOR_REVIEW |
| `failed_check` | One of the model's own checks did not pass | Approval becomes FLAG_FOR_REVIEW |

A duplicate found by code is flagged, not rejected. The model is expected to reject it.

## Checks during the loop

| Rule | Condition | Effect |
|---|---|---|
| `invalid_arguments` | A tool call does not fit its schema, or the tool refuses it | The error goes back to the model and is counted |
| `unknown_tool` | The model calls a tool that does not exist | The error goes back to the model and is counted |
| `verdict_not_alone` | `submit_verdict` arrives alongside other calls | It is refused; the model submits again |
| `no_verdict` | The model answers without calling a tool | It gets one reminder |
| `api_error` | The model API fails and retrying does not help | The run ends |

## How a run can end without a verdict

All of these end as FLAG_FOR_REVIEW, with the reason named. A missing answer is never an
approval.

| Reason | Meaning |
|---|---|
| `agent_output_invalid` | No valid verdict after the allowed retries |
| `max_steps` | Too many model requests |
| `max_tool_calls` | Too many tool calls |
| `max_tokens` | Too many tokens, or a response was cut off |
| `max_cost` | The run cost more than allowed |
| `timeout` | The run took too long |
| `model_refusal` | The model declined the request |
| `api_error` | The model API failed |

The values of the limits are in the [configuration reference](usage.md#configuration).

## Tools

| Tool | Does |
|---|---|
| `get_purchase_order` | Looks up one order by number |
| `get_vendor` | Finds vendors by VAT number or name, returning every record that matches either |
| `find_duplicate_invoice` | Looks for the invoice number under a vendor, ignoring case and punctuation |
| `calculate` | Sums, products, percentages and tolerance comparisons in exact decimals |
| `submit_verdict` | Delivers the verdict |

All tools only read. The records come through one interface, so a database could replace the
JSON files.

## Retries

- **Retried:** rate limits, overload, server errors (500, 502, 503, 504, 529), network failures
  and timeouts.
- **Not retried:** other client errors, and a rate limit caused by a spend limit.
- **Delay:** exponential backoff with jitter, and at least as long as the API asks.
- **Bounds:** a maximum number of attempts and an overall deadline.
- **One policy:** the SDK's own retries are turned off.

## Traces

- One JSON Lines file per run.
- Events: model request, model response, tool call, tool result, guardrail, retry, final verdict.
- Each carries the time, step, duration, tokens, cost, model ID and prompt version.
- IBANs are cut to the last four characters.
