---
name: blood-anything
description: Move code from any language into Blood with recorded behavior and replay tests.
---

# Blood Anything

Blood was made for AI agents. Blood Anything does the deterministic work (record, generate, gate); you write the Blood port.

1. Install Blood and check tools: `blood-anything doctor`.
2. Pick a mode:
   - `blood-anything bleed <project> -- python3 <workload.py>` profiles the workload and ports the hottest Python function.
   - `blood-anything bleed <project> --unit module:func` ports a named Python or JavaScript function.
   - `blood-anything transfuse <project>` prepares every recordable function in Python, JavaScript, and any `.blood-anything/adapter`.
3. Read `blood-anything context <project>` for JSON: units, Blood signatures, cases, stubs remaining.
4. Edit `blood/port.blood`. Keep each generated signature. Replace the stub body with Blood code.
5. Run `blood-anything gate <project>`. Fix failing cases and rerun until it passes.
6. `blood-anything status <project>` shows stub or ported per unit.

Other languages: write `.blood-anything/adapter` answering `list` and `call` with JSON. See `docs/adapters.md`. An adapter is mechanical and easy to write for any language: Go, Rust, C, C++, Zig, Java, Ruby.

Blood syntax reminders: no semicolons, `let` is mutable, strings are double quoted, `str.push` appends, `std.text.is_ascii_upper(b)` tests bytes, `for i in 0..s.len()` walks bytes, `if` is an expression.
