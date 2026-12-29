### feat: draft Python sum() assignments

- `total = sum(xs)` on `list<i64>`/`list<f64>` now drafts as an annotated accumulator with a `for` loop adding each item; assigning to an already declared variable accumulates through a temporary then assigns, preserving assignment (not `+=`) semantics.
- Covered by drafted and gated `total_of` and `accumulate` functions.
