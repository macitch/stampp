# Roadmap

What comes next, in order. It assumes 5 to 8 hours a week. Nothing below is built unless it
says so in the [changelog](CHANGELOG.md).

Three lines of work:

- **A. Prove the evals:** find where the checker fails, and measure it properly.
- **B. Real documents:** accept PDF invoices, then scanned ones.
- **C. Stronger safeguards:** check more in code, and try harder to trick the model.

A and C come before the first job application. B follows it.

## Before applying

| Week | Line | Work | Done when |
|---|---|---|---|
| 1 | - | Publish the repository and website. Read through the loop and the code checks. Settle the [open settings](docs/decisions.md#still-to-be-settled) | The loop and checks can be explained without notes |
| 2 | A | Write 20 difficult invoices by hand, with expected answers, before running any. Seal 10 of them. Run the other 10 several times | Every failure is in [the failure log](docs/failures.md) |
| 3 | C | Check the order match and vendor name in code. Add attacks on the model. Decide whether injected text fails the sanity check | Each new rule has a test that failed first |
| 4 | A | Run the sealed 10 once, then all cases several times. Compare Claude Haiku 5.5 with Claude Sonnet 5.5 on accuracy, cost and speed | The results and their spread are in the README |

The sealed invoices are not opened to the checker until week 4. Otherwise the fixes in week 3
would be made from them, and the figure would prove nothing.

## After applying

| Step | Line | Work | Done when |
|---|---|---|---|
| 5 | B | Read text from PDF invoices | The same cases, as PDFs, are scored against the text results |
| 6 | B | Read scanned pages | Accuracy on scans is published next to the others |

## If time runs short

Cut from week 3 first. Keep the sealed run in week 4: it is the figure that shows whether
the checker works on invoices it has never seen.

## Costs

Every run that calls a model is approved before it starts. The model comparison is the
largest, at roughly $10 to $15, and needs the cap `evals.budget_usd` raised for that run.
