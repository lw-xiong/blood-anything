### improvement: draft Python sum() returns over integer and float lists

- A returned `sum(xs)` for a `list<i64>`/`list<f64>` and matching scalar return type now drafts as a zero-initialized accumulator, a `for` loop adding each item, and the accumulator as the result.
- Covered by drafted and gated `sum_ints` and `sum_floats` functions.
