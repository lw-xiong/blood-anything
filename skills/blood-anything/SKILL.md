---
name: blood-anything
description: Move Python functions into Blood with recorded behavior and replay tests.
---

# Blood Anything

Use when porting Python code to Blood.

1. Install Blood and check tools: `blood-anything doctor`.
2. Pick a mode:
   - `blood-anything bleed <project> -- python3 <workload.py>` profiles the workload and ports the hottest function.
   - `blood-anything bleed <project> --unit module:func` ports a named function.
   - `blood-anything transfuse <project>` prepares every recordable function.
3. Edit `blood/port.blood`. Keep each generated signature. Replace the stub body with Blood code.
4. Run `blood-anything gate <project>`. Fix any failing case and rerun until it passes.
5. `blood-anything status <project>` shows stub or ported per unit.

Blood syntax reminders: no semicolons, `let` is mutable, strings are double quoted, `str.push` appends, `std.text.is_ascii_upper(b)` tests bytes, `for i in 0..s.len()` walks bytes, `if` is an expression.
