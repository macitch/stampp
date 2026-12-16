# Changelog

Nothing has been released yet. This lists what has been built, newest first.

## Unreleased

### Added

- Code checks of the purchase order (items, quantities, unit prices) and the currency, so
  an approval that differs from its order is flagged whatever the model said.
- `stampp check`, `stampp eval` (`--live`, `--replay`, `--record`, `report`) and
  `stampp trace show`.
- The Claude adapter, running Claude Haiku 5.5.
- 40 development and 10 held-out cases.
- `stampp site`: a static results page that works on phones and desktops.
- Recorded runs on both sets, with the figures in the history.
- Regression gate, results history, report and chart.
- CI on pull requests and a nightly live eval.
- Documentation, and tests that keep it in step with the code.
- A record of the main decisions and the settings still to be settled.
- Schemas, tools, the agent loop, code checks, retries and tracing.

### Fixed

- A duplicate lookup for a vendor that does not exist is refused instead of answered "no".
- Code checks dates and duplicate invoice numbers, which the model got wrong in the first run.
- Cases no longer require lookups that an invoice makes impossible.

### Security

- Control characters are stripped from printed output.
- CI actions are pinned to commit hashes.
