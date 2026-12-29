### improvement: draft Python str.count calls

- Python drafts now translate `s.count(needle)` for string arguments into Blood `.count(needle).to_i64()`, with an empty-needle branch returning `s.len() + 1` to match Python's semantics (Blood's count returns 0 for an empty needle).
- Covered by drafted and gated `count_a` and `count_needle` functions.
