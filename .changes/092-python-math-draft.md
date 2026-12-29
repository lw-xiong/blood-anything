### improvement: draft Python math.floor, math.ceil and math.sqrt calls

- Python drafts translate `math.floor(x)` and `math.ceil(x)` (integer arguments pass through, floats get `.floor()`/`.ceil().to_i64()`) and `math.sqrt(x)` (`.sqrt()`, converting integers with `.to_f64()`).
- Negative `math.sqrt` inputs record as `ValueError` exceptions and therefore stay manual unless explicit raises match; covered by drafted and gated positive functions.
