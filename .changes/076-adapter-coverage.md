### improvement: count adapter units in coverage reports

- `coverage` now adds recorded and skipped adapter units from state as discovered rows with the `adapter` language, so adapter projects no longer report 100% regardless of skipped signatures and `--fail-under` reflects them.
- Covered by a two-unit adapter where one unit records and one is skipped, expecting 50% coverage.
