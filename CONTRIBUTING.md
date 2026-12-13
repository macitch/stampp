# Contributing

## Before you start

- Read [how it works](docs/how-it-works.md) and [development](docs/development.md).
- Use synthetic data only. Never add a real company, person, invoice or bank account.

## Making a change

1. Branch from `main`.
2. Write a failing test, then the code.
3. Run the [checks](docs/development.md#checks-before-a-pull-request).
4. Keep commits small, with plain messages.
5. Open one pull request per change and say what you verified.

## Rules that are not negotiable

- A run without a valid verdict is never an approval.
- Code checks may only make a verdict stricter.
- No invented results. Published numbers come from the history or a trace.
- A failure goes into [docs/failures.md](docs/failures.md) before it is fixed.
- Held-out cases are never used for tuning.

## Security problems

See [SECURITY.md](SECURITY.md).
