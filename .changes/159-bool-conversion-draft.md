### improvement: draft Python bool() conversions for numbers

- `bool(n)` for `i64`/`f64` arguments now drafts as `n != 0` / `x != 0.0`, matching Python truthiness for numbers (zero is false, everything else true).
- Covered by drafted and gated `truthy` and `nonzero` functions.
