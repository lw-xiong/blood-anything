### improvement: transfuse --json output

- `transfuse` gains `--json`, printing `{prepared, recorded, skipped, port}` so scripts and agents can consume the summary without scraping text.
- Covered by a test transfusing a one-function project with `--json`.
