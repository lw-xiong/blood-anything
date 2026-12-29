### feat: draft Python string repetition

- `s * n` and `"-" * n` now draft as `if n <= 0 { "" } else { std.text.repeat(s, n.to_u64()) }`, matching Python's empty result for zero or negative counts.
- Covered by drafted and gated `dashes` and `repeat_word` functions.
