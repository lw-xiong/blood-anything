### feat: draft Python sum() assignments with a start value

- `total = sum(xs, start)` on `list<i64>`/`list<f64>` now initializes the drafted accumulator from the start expression instead of zero, requiring the start type to match the element type; single-argument behavior is unchanged.
- Covered by drafted and gated `total_from` and `total_float` functions.
