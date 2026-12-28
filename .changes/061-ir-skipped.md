### improvement: include skipped units in the migration IR

- `ir.json` and `blood-anything ir` now carry the `skipped` map (unit key to skip reason) alongside `units`, so the IR is self-contained about what was discovered but not recorded.
- Covered by a test asserting a variadic function's skip reason appears in both state and IR.
