# Decisions

The choices that shape stampp: what was picked, what else was on the table, and what it
costs. [Design patterns](design-patterns.md) covers how the code is built.

## The product

| Decision | Instead of | Why | What it costs |
|---|---|---|---|
| Three verdicts, strictest wins | A score from 0 to 1 | Someone paying invoices needs an action, not a number to interpret | A borderline case cannot say how borderline it is |
| Never approve by default | Approving when nothing was found wrong | A wrong approval loses money, an extra review loses minutes | More invoices reach a person |
| A changed IBAN is always rejected, in code | Leaving it to the model | It is the usual shape of payment fraud | A real change of bank account is rejected until the vendor records are updated |
| Invoices are generated text | Real documents | No real company, person or account is exposed, and the right answer is known | Easier than scans and PDFs |

## The agent

| Decision | Instead of | Why | What it costs |
|---|---|---|---|
| A hand-written loop | An agent framework | Every limit and retry is visible and testable | Code to maintain that a framework would provide |
| Claude Haiku 5.5, effort medium | A larger model | The cheapest of the models considered, and it passed both case sets | Larger models were not compared |
| The model chooses when to submit, with one reminder | Forcing the final tool call | Forcing it is rejected by some models and switches off thinking on this one | A run can end without a verdict, which flags the invoice |
| Arithmetic is a tool | The model adding up | Money needs exact decimals | More tool calls |
| One retry policy, the SDK's own turned off | Two layers of retries | Attempts and deadlines stay predictable | The policy is ours to keep right |
| Code checks after the model, only ever stricter | A longer prompt | A prompt asks, code enforces | A bug in a check causes extra reviews |
| Order match and vendor name are left to the model | Re-checking them in code | Arithmetic, IBAN, dates and duplicates came first | Those two rest on the model alone |

## The evals

| Decision | Instead of | Why | What it costs |
|---|---|---|---|
| Replay recorded responses in CI | Calling the model on every change | No key, no cost, same result each time | A changed prompt or tool needs a paid re-record |
| The gate needs 90% accuracy and no false approval | Accuracy alone | One wrong approval matters more than several wrong flags | A single unlucky run can fail the nightly check |
| Ten cases held out | Using all fifty while improving | One set the fixes were not made from | Fewer cases to improve on |
| Score the model with and without the code checks | Only the final verdict | Shows what the checks add | Two figures to explain |

## Still to be settled

These are starting values in [`stampp.toml`](../stampp.toml). None has been tuned against
data.

| Setting | Now | The question to answer |
|---|---|---|
| Unit price tolerance | 1% | How much may a price drift from the order before a person looks? |
| Quantity tolerance | 0 | Should a short delivery billed correctly still be flagged? |
| Oldest invoice accepted | 365 days | When is an invoice too old to pay without asking? |
| Accuracy needed to pass the gate | 90% | With results at 100%, should this be higher? |
| Cost cap per run and per eval | $0.05 and $1.00 | What is a mistake allowed to cost? |
