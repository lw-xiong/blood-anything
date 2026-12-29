### feat: draft Python len() on scalar tuples

- `len(pair)` for a scalar tuple parameter now drafts as the constant tuple arity (for example `3`), while string/list/map lengths keep the `.len().to_i64()` conversion.
- Covered by a drafted and gated `tuple_len(pair)` function.
