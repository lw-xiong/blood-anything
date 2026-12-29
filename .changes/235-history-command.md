### feat: add history command for gate runs

- `blood-anything history <project> [--limit N] [--json]` prints passing gate history from `state.gate_history` (or `last_gate` fallback) with seed, held-out count, tool version and test summary.
