### feat: record passing gate history in state

- Every passing `gate` now appends its `last_gate` summary (seed, held_out, compiler, tool_version, tests) to `state.gate_history`, capped at the latest 20 entries, while keeping `last_gate` unchanged.
