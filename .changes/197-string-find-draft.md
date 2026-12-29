### feat: draft Python str.find calls

- `text.find(needle)` now drafts as a contains guard returning `(std.text.find(text, needle) ?? 0u64).to_i64()` when present and `-1i64` otherwise, matching Python's index-or-minus-one result including empty needles.
- Covered by drafted and gated `find_sub` and `has_sub` functions.
