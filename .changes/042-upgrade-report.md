### fix: write compatibility report when upgrade finds an unsupported compiler

- `upgrade` now routes the unsupported-compiler failure through report finalization, writing `.blood-anything/compatibility-report.json` and including the compiler error.
- Covered the failure path in the compiler compatibility test.
