### test/ci: regression corpus, semantic edges and compiler diagnostics

- Added permanent `corpus/` migration fixtures (arithmetic, tuples, lists and recorded exceptions) gated against the installed Blood compiler by `tests/test_corpus.py`.
- Added semantic boundary tests for negative/positive integer thresholds and floating-point scaling.
- `doctor` now reports compiler compatibility and the active versioned stdlib profile.
- `upgrade` dispatch from the CLI is covered by tests; CI matrix runs 0.0.25 and 0.0.24 with `BLOOD_TOOLCHAIN=local`; scheduled compatibility workflow runs both versions daily.
