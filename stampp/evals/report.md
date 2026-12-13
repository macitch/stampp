# Eval results

Made by `stampp eval report` from `history.jsonl`.

![Trend of the development split](report.svg)

| Date (UTC) | Commit | Model | Prompt | Split | Runs | Verdict accuracy | False-approve rate | Cost per case | p95 latency | Gate |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-13 22:01 | 3687c75  | claude-haiku-5-5 | 1 | dev | 40 | 100.0% | 0.0% | $0.0026 | 10.1 s | pass |
| 2026-12-13 22:03 | 3511932  | claude-haiku-5-5 | 1 | heldout | 10 | 100.0% | 0.0% | $0.0025 | 9.5 s | pass |

A `+` after a commit means there were uncommitted changes.
