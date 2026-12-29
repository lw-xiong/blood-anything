### feat: add drift command to detect changed original behavior

- `blood-anything drift <project> [--json]` re-records every stored case input against the live original and reports per-unit result/error differences, summary counts, stale sources and exits 1 when behavior changed.
