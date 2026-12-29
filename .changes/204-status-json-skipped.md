### feat: include skipped units in status JSON

- `blood-anything status --json` now emits the state's `skipped` mapping (unit key to reason) next to `units`, matching `context` and `ir` output for agent callers.
