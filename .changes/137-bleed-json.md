### improvement: bleed --json output

- `bleed` gains `--json`, printing the bled unit key, blood function name, case/error/skipped counts and port/test paths, or `{ "key": ..., "already_prepared": true }` when the unit was already recorded.
- Covered by a test bleeding a unit with `--json` and re-running it.
