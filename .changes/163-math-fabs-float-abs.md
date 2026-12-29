### improvement: draft Python math.fabs and fix float abs zero literal

- `math.fabs(x)` now drafts as a float absolute value for `i64`/`f64` arguments, and builtin `abs(x)` uses `0.0` for float operands so Blood infers the comparison type (the mixed-comparison fix already covers integer literals in user code).
- Covered by drafted and gated `mag`, `imagn` and `magnitude` functions.
