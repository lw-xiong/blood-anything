### improvement: draft Python bool() conversions for strings

- `bool(s)` on a string now drafts as `s.len() != 0u64`, matching Python's empty-string falsiness.
- Covered by a drafted and gated `has_text(s)` function.
